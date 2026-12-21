"""Central model boundary. Only validated objects can leave the text adapter."""

import hashlib
import json
import logging
import os
import re
import time
from contextlib import contextmanager
from contextvars import ContextVar
from pathlib import Path
from threading import Lock, Thread

import httpx
import numpy as np

from cineagent.orchestrator.trace import exchange, step

from .signin import RESOURCE, InvalidGrant, PlanError

active_plan = ContextVar("active_plan", default=None)
offline = ContextVar("offline", default=False)
active_deadline = ContextVar("active_deadline", default=None)
RETRYABLE_STATUSES = {408, 429, 500, 502, 503, 504}
LLM_CLIENT_TIMEOUT_S = float(os.getenv("LLM_CLIENT_TIMEOUT_S", "25"))
LLM_RETRY_BUDGET_S = float(os.getenv("LLM_RETRY_BUDGET_S", "20"))
_model_lock = Lock()
_model = None
_log = logging.getLogger("uvicorn.error.cineagent")


def encoder_ready():
    return backend() == "mock" or _model is not None


_pool = ContextVar("chatgpt_http", default=None)


@contextmanager
def plan_session(plan):
    """Reuse connections only during the current user's login."""
    with httpx.Client(limits=httpx.Limits(keepalive_expiry=60)) as client:
        account = active_plan.set(plan)
        pool = _pool.set(client)
        try:
            yield
        finally:
            _pool.reset(pool)
            active_plan.reset(account)


def using_plan():
    return active_plan.get() is not None and not offline.get()


def plan_error(status, request_id="", code=""):
    if code == "subscription_sharing_usage_limit_exceeded":
        status = 429
    advice = {
        401: "Please sign in again.",
        403: "This account or workspace doesn't permit plan usage.",
        429: "Usage limit reached. Check ChatGPT Settings > Usage.",
        503: "Service temporarily unavailable.",
    }
    details = " ".join(
        str(s)
        for s in (code, request_id)
        if s and re.fullmatch(r"[\w.-]{1,120}", str(s))
    )
    return PlanError(
        f"ChatGPT request failed ({status}). {advice.get(status,'Check the model and plan permissions.')} {details}"
    )


def models(plan):
    response = (_pool.get() or httpx).get(
        RESOURCE + "/models", headers=plan.headers(), timeout=20
    )
    if response.status_code == 401:
        plan.invalidate()
        raise InvalidGrant("ChatGPT authorization expired. Please sign in again.")
    if response.status_code != 200:
        raise plan_error(response.status_code, response.headers.get("x-request-id"))
    catalog = response.json()
    choices = []
    plan.efforts = {}
    for model in catalog.get("models", catalog.get("data", [])):
        slug = model.get("slug") or model.get("id")
        if slug and model.get("visibility", "list") == "list":
            levels = model.get("supported_reasoning_levels") or []
            supported = {v.get("effort") if isinstance(v, dict) else v for v in levels}
            for effort in ("none", "minimal", "low", "medium", "high", "xhigh"):
                if effort in supported:
                    plan.efforts[slug] = effort
                    break
            choices.append((slug, model.get("display_name") or slug))
    if not choices:
        raise PlanError("No models are available for the selected plan.")
    return choices


def configure_plan(plan):
    """Prefer lightweight text models for routing, extraction and ranking."""
    available = dict(models(plan))
    preferred = (
        "gpt-5.4-nano",
        "gpt-5-nano",
        "gpt-5.4-mini",
        "gpt-5-mini",
        "gpt-4o-mini",
    )
    selected = next((slug for slug in preferred if slug in available), None)
    if not selected:
        # Preserve provider order within each size tier for unfamiliar catalogs.
        selected = min(
            available,
            key=lambda slug: 0 if "nano" in slug else 1 if "mini" in slug else 2,
        )
    plan.model = selected
    plan.effort = getattr(plan, "efforts", {}).get(selected)


def read_events(lines, request_id):
    """A partial response is never a valid routing or filter decision."""
    parts = []
    for line in lines:
        # HTTPX read timeouts apply to individual reads, even on long streams.
        remaining_timeout(90)
        if not line.startswith("data:"):
            continue
        data = line[5:].strip()
        if data == "[DONE]":
            break
        event = json.loads(data)
        kind = event.get("type")
        if kind == "response.output_text.delta":
            parts.append(event["delta"])
        elif kind in ("response.failed", "response.incomplete", "error"):
            error = event.get("response", event).get("error") or event
            raise plan_error(kind, request_id, error.get("code"))
        elif kind == "response.completed":
            if not parts:
                parts = [
                    content["text"]
                    for item in event.get("response", {}).get("output", [])
                    for content in item.get("content", [])
                    if content.get("type") == "output_text"
                ]
            if not parts:
                raise PlanError("The model declined or returned no text.")
            return "".join(parts)
    raise PlanError("ChatGPT stream interrupted. No partial answer was used.")


def plan_request(plan, prompt, message, schema):
    body = {
        "model": plan.model,
        "instructions": prompt,
        "input": [{"role": "user", "content": message}],
        "stream": True,
        "store": False,
        "text": {
            "format": {
                "type": "json_schema",
                "name": "result",
                "strict": True,
                "schema": schema,
            }
        },
    }
    if plan.effort:
        body["reasoning"] = {"effort": plan.effort}
    headers = plan.headers()
    with exchange(plan, prompt, message, schema["title"]) as received:
        text = _stream_response(plan, body, headers)
        received(text)
        return text


def _stream_response(plan, body, headers):
    timeout = remaining_timeout(90)
    with (_pool.get() or httpx).stream(
        "POST",
        RESOURCE + "/responses",
        headers=headers,
        json=body,
        timeout=httpx.Timeout(timeout, connect=min(timeout, 12)),
    ) as response:
        rid = response.headers.get("x-request-id")
        if response.status_code == 401:
            plan.invalidate()
            raise InvalidGrant("ChatGPT authorization expired. Please sign in again.")
        if response.status_code >= 500:
            response.raise_for_status()
        if response.status_code != 200:
            response.read()
            try:
                code = (response.json().get("error") or {}).get("code")
            except (ValueError, AttributeError):
                code = None
            raise plan_error(response.status_code, rid, code)
        return read_events(response.iter_lines(), rid)


def _load_model(cached_only):
    os.environ["HF_HUB_DISABLE_PROGRESS_BARS"] = "1"
    import torch
    from sentence_transformers import SentenceTransformer
    from transformers.utils import logging as transformers_logging

    transformers_logging.disable_progress_bar()

    torch.set_num_threads(min(4, os.cpu_count() or 1))
    return SentenceTransformer(
        "sentence-transformers/all-MiniLM-L6-v2",
        cache_folder=os.getenv("MODEL_CACHE", "data/hf/hub"),
        device="cpu",
        local_files_only=cached_only or os.getenv("HF_HUB_OFFLINE") == "1",
    )


def local_model(cached_only=False):
    global _model
    with _model_lock:
        if _model is None:
            start = time.monotonic()
            _log.info("MiniLM / loading model")
            model = _load_model(cached_only)
            # Exercise the first inference before publishing the encoder.
            model.encode(["Film"], show_progress_bar=False)
            _model = model
            _log.info("MiniLM / ready in %.0f ms", (time.monotonic() - start) * 1000)
        return _model


def has_cached_model():
    cache = Path(os.getenv("MODEL_CACHE", "data/hf/hub"))
    return (
        cache / "models--sentence-transformers--all-MiniLM-L6-v2" / "snapshots"
    ).is_dir()


def warm_up():
    """Overlap cached CPU model loading with sign-in. Never download on startup."""
    if backend() != "local" or not has_cached_model():
        return

    def load():
        try:
            local_model(cached_only=True)
        except (ImportError, OSError, RuntimeError) as exc:
            _log.warning(
                "MiniLM / startup failed (%s), structured recommendations available",
                type(exc).__name__,
            )
            return

    Thread(target=load, name="MiniLM").start()


def backend():
    """A provider key must never change the embedding backend."""
    name = os.getenv("EMBEDDINGS") or "local"
    if name not in {"local", "mock"}:
        raise ValueError("EMBEDDINGS must be local or mock")
    return name


def tokens(text):
    return re.findall(r"[a-z0-9]+", text.lower())


def embed(texts, provider=None):
    """All backends yield unit float32 vectors so dot products are cosines."""
    provider = provider or backend()
    if provider == "local":
        model = local_model()
        start = time.monotonic()
        vectors = model.encode(texts, show_progress_bar=False)
        _log.info(
            "MiniLM / encoded %d texts in %.0f ms",
            len(texts),
            (time.monotonic() - start) * 1000,
        )
    elif provider == "mock":
        vectors = np.zeros((len(texts), 512), dtype=np.float32)
        for i, text in enumerate(texts):
            for word in tokens(text):
                if word not in {
                    "a",
                    "of",
                    "in",
                    "to",
                    "the",
                    "is",
                    "and",
                    "what",
                    "for",
                    "about",
                    "where",
                    "movies",
                    "film",
                    "an",
                }:
                    vectors[
                        i, int(hashlib.sha256(word.encode()).hexdigest()[:8], 16) % 512
                    ] += 1
    else:
        raise ValueError("Unknown EMBEDDINGS setting")
    values = np.asarray(vectors, dtype=np.float32)
    return values / np.maximum(np.linalg.norm(values, axis=1, keepdims=True), 1e-9)


def remaining_timeout(limit):
    """Recompute just before each HTTP call, including provider fallbacks."""
    deadline = active_deadline.get()
    if deadline is None:
        return limit
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        raise TimeoutError("LLM deadline exceeded")
    return min(limit, remaining)


def request(url, headers, body, timeout=None):
    if timeout is None:
        timeout = float(os.getenv("LLM_CLIENT_TIMEOUT_S", str(LLM_CLIENT_TIMEOUT_S)))
    response = httpx.post(
        url, headers=headers, json=body, timeout=remaining_timeout(timeout)
    )
    response.raise_for_status()
    return response.json()


def retry(call):
    start = time.monotonic()
    budget_deadline = start + float(
        os.getenv("LLM_RETRY_BUDGET_S", str(LLM_RETRY_BUDGET_S))
    )
    outer_deadline = active_deadline.get()
    deadline = (
        min(budget_deadline, outer_deadline)
        if outer_deadline is not None
        else budget_deadline
    )
    token = active_deadline.set(deadline)
    try:
        return _attempts(call, deadline)
    finally:
        active_deadline.reset(token)


def _attempts(call, deadline):
    for attempt in range(3):
        if time.monotonic() >= deadline:
            raise TimeoutError("LLM retry budget exceeded")
        try:
            result = call()
            if time.monotonic() >= deadline:
                raise TimeoutError("LLM retry budget exceeded")
            return result
        except httpx.HTTPStatusError as exc:
            status = exc.response.status_code if exc.response is not None else None
            if status is not None and status not in RETRYABLE_STATUSES:
                raise
        except TimeoutError:
            raise
        except (httpx.HTTPError, ValueError, KeyError, IndexError, TypeError):
            pass
        if attempt == 2:
            raise RuntimeError("Model response unavailable or invalid") from None
        time.sleep(min(0.25 * 2**attempt, max(0.0, deadline - time.monotonic())))


def strict_schema(model):
    schema = model.model_json_schema()

    def visit(node):
        if isinstance(node, dict):
            for key in (
                "default",
                "minimum",
                "maximum",
                "minLength",
                "maxLength",
                "maxItems",
            ):
                node.pop(key, None)
            if "properties" in node:
                node["required"] = list(node["properties"])
                node["additionalProperties"] = False
            for value in node.values():
                visit(value)
        elif isinstance(node, list):
            for item in node:
                visit(item)

    visit(schema)
    return schema


def uses_mock():
    if offline.get():
        return True
    key = os.getenv(os.getenv("LLM_PROVIDER", "openai").upper() + "_API_KEY")
    return os.getenv("MOCK_LLM", "1" if not key else "0") == "1"


def generate(prompt, message, model, mock):
    if using_plan():
        plan = active_plan.get()
        try:
            return retry(
                lambda: model.model_validate_json(
                    plan_request(plan, prompt, message, strict_schema(model))
                )
            )
        except RuntimeError:
            raise PlanError(
                "ChatGPT request failed after retries. Check connectivity and model output."
            ) from None
    provider = os.getenv("LLM_PROVIDER", "openai")
    if provider not in ("openai", "anthropic"):
        raise ValueError("Unknown LLM_PROVIDER")
    key = os.getenv(provider.upper() + "_API_KEY")
    if uses_mock():
        step("Offline mock / " + model.__name__)
        return model.model_validate(mock())
    if not key:
        raise RuntimeError("Missing provider key. Set MOCK_LLM=1 for offline use.")
    schema = strict_schema(model)
    messages = [{"role": "user", "content": message}]

    def attempt():
        step(provider.capitalize() + " / " + model.__name__ + " request")
        if provider == "openai":
            body = {
                "model": os.getenv("OPENAI_MODEL", "gpt-4o-mini"),
                "store": False,
                "messages": [{"role": "system", "content": prompt}, *messages],
                "response_format": {
                    "type": "json_schema",
                    "json_schema": {"name": "result", "strict": True, "schema": schema},
                },
            }
            try:
                data = request(
                    "https://api.openai.com/v1/chat/completions",
                    {"Authorization": "Bearer " + key},
                    body,
                )
            except httpx.HTTPStatusError as exc:
                if exc.response is None or exc.response.status_code != 400:
                    raise
                logging.getLogger(__name__).debug(
                    "Provider rejected store=False; retrying without it"
                )
                body.pop("store", None)
                data = request(
                    "https://api.openai.com/v1/chat/completions",
                    {"Authorization": "Bearer " + key},
                    body,
                )
            raw = data["choices"][0]["message"]["content"]
        else:
            body = {
                "model": os.getenv("ANTHROPIC_MODEL", "claude-sonnet-4-6"),
                "max_tokens": 1500,
                "system": prompt,
                "messages": messages,
                "output_config": {"format": {"type": "json_schema", "schema": schema}},
            }
            raw = request(
                "https://api.anthropic.com/v1/messages",
                {"x-api-key": key, "anthropic-version": "2023-06-01"},
                body,
            )["content"][0]["text"]
        return model.model_validate_json(raw)

    return retry(attempt)

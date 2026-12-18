"""Central model boundary. Only validated objects can leave the text adapter."""

import hashlib
import os
import re
import time
from functools import lru_cache

import httpx
import numpy as np


@lru_cache(maxsize=1)
def local_model():
    import torch
    from sentence_transformers import SentenceTransformer

    torch.set_num_threads(min(4, os.cpu_count() or 1))
    return SentenceTransformer(
        "sentence-transformers/all-MiniLM-L6-v2",
        cache_folder=os.getenv("MODEL_CACHE", "data/hf/hub"),
        device="cpu",
        local_files_only=os.getenv("HF_HUB_OFFLINE") == "1",
    )


def backend():
    return os.getenv("EMBEDDINGS") or (
        "openai" if os.getenv("OPENAI_API_KEY") else "local"
    )


def tokens(text):
    return re.findall(r"[a-z0-9]+", text.lower())


def embed(texts, provider=None):
    """All backends yield unit float32 vectors so dot products are cosines."""
    provider = provider or backend()
    if provider == "local":
        vectors = local_model().encode(texts, show_progress_bar=False)
    elif provider == "openai":

        def fetch():
            result = request(
                "https://api.openai.com/v1/embeddings",
                {"Authorization": "Bearer " + os.environ["OPENAI_API_KEY"]},
                {"model": "text-embedding-3-small", "input": texts},
            )
            return [
                r["embedding"] for r in sorted(result["data"], key=lambda r: r["index"])
            ]

        vectors = retry(fetch)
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


def request(url, headers, body):
    response = httpx.post(url, headers=headers, json=body, timeout=12)
    response.raise_for_status()
    return response.json()


def retry(call):
    for attempt in range(3):
        try:
            return call()
        except (httpx.HTTPError, ValueError, KeyError, IndexError, TypeError):
            if attempt == 2:
                raise RuntimeError("Model response unavailable or invalid") from None
            time.sleep(0.25 * 2**attempt)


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


def generate(prompt, message, model, mock):
    provider = os.getenv("LLM_PROVIDER", "openai")
    if provider not in ("openai", "anthropic"):
        raise ValueError("Unknown LLM_PROVIDER")
    key = os.getenv(provider.upper() + "_API_KEY")
    if os.getenv("MOCK_LLM", "1" if not key else "0") == "1":
        return model.model_validate(mock())
    if not key:
        raise RuntimeError("Missing provider key. Set MOCK_LLM=1 for offline use.")
    schema = strict_schema(model)
    messages = [{"role": "user", "content": message}]

    def attempt():
        if provider == "openai":
            body = {
                "model": os.getenv("OPENAI_MODEL", "gpt-4o-mini"),
                "messages": [{"role": "system", "content": prompt}, *messages],
                "response_format": {
                    "type": "json_schema",
                    "json_schema": {"name": "result", "strict": True, "schema": schema},
                },
            }
            raw = request(
                "https://api.openai.com/v1/chat/completions",
                {"Authorization": "Bearer " + key},
                body,
            )["choices"][0]["message"]["content"]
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

"""Central model boundary. Only validated objects can leave the text adapter."""

import os
import time

import httpx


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
    if os.getenv("LLM_MOCK", "1" if not key else "0") == "1":
        return model.model_validate(mock())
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

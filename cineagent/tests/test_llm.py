import httpx
import pytest
from pydantic import BaseModel

from cineagent.llm import llm


class Reply(BaseModel):
    text: str


def _env(monkeypatch):
    monkeypatch.setenv("MOCK_LLM", "0")
    monkeypatch.setenv("LLM_PROVIDER", "openai")
    monkeypatch.setenv("OPENAI_API_KEY", "fake")


def test_store_false_fallback_on_400(monkeypatch):
    _env(monkeypatch)
    calls = []

    def fake_post(url, headers, json, timeout):
        calls.append(dict(json))
        req = httpx.Request("POST", url)
        if len(calls) == 1:
            return httpx.Response(
                400,
                json={"error": "unknown field: store"},
                request=req,
            )
        return httpx.Response(
            200,
            json={"choices": [{"message": {"content": '{"text":"hello"}'}}]},
            request=req,
        )

    monkeypatch.setattr(llm.httpx, "post", fake_post)
    result = llm.generate("system", "user", Reply, lambda: {"text": "mock"})
    assert result.text == "hello"
    assert len(calls) == 2
    assert calls[0]["store"] is False
    assert "store" not in calls[1]


def test_store_false_fallback_does_not_loop(monkeypatch):
    _env(monkeypatch)
    calls = []

    def always_400(url, headers, json, timeout):
        calls.append(dict(json))
        req = httpx.Request("POST", url)
        return httpx.Response(
            400,
            json={"error": "bad request"},
            request=req,
        )

    monkeypatch.setattr(llm.httpx, "post", always_400)
    with pytest.raises(httpx.HTTPStatusError):
        llm.generate("system", "user", Reply, lambda: {"text": "mock"})
    assert len(calls) == 2
    assert calls[0]["store"] is False
    assert "store" not in calls[1]

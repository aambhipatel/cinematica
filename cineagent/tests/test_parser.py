import pytest

from cineagent.agents.parser import Parser
from cineagent.llm import llm
from evals.metrics import cases, parsing


def test_labeled():
    assert len(cases("parsing")) >= 60
    assert parsing()["field_F1"] >= 0.85


@pytest.mark.parametrize("provider", ["openai", "anthropic"])
def test_invalid_model_output_retried(monkeypatch, provider):
    monkeypatch.setenv("LLM_MOCK", "0")
    monkeypatch.setenv("LLM_PROVIDER", provider)
    monkeypatch.setenv(provider.upper() + "_API_KEY", "fake")
    outputs = iter(
        [
            '{"filters":{"sql":"DELETE"},"reason":null}',
            '{"filters":{"limit":80},"reason":null}',
            '{"filters":{"limit":5},"reason":null}',
        ]
    )

    def fake(url, headers, body):
        raw = next(outputs)
        return {"choices": [{"message": {"content": raw}}], "content": [{"text": raw}]}

    monkeypatch.setattr(llm, "request", fake)
    monkeypatch.setattr(llm.time, "sleep", lambda _: None)
    assert Parser().handle("top five", None).data["limit"] == 5

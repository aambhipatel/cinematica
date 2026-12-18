import pytest

from cineagent.agents.parser import Parser
from cineagent.llm import llm
from evals.metrics import cases, parsing


def test_labeled():
    from cineagent.db.filters import Filters

    for row in cases("parsing") + cases("parsing20"):
        expected = row["expected"]
        if expected.get("answerable", True):
            Filters.model_validate(expected)
    assert len(cases("parsing")) >= 60
    assert parsing()["field_F1"] >= 0.85


@pytest.mark.parametrize("provider", ["openai", "anthropic"])
def test_invalid_model_output_retried(monkeypatch, provider):
    monkeypatch.setenv("MOCK_LLM", "0")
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
        schema = (
            body["response_format"]["json_schema"]["schema"]
            if provider == "openai"
            else body["output_config"]["format"]["schema"]
        )
        filters = schema["$defs"]["Filters"]
        assert not filters["additionalProperties"]
        assert set(filters["properties"]) == set(filters["required"])
        assert "sql" not in filters["properties"]
        raw = next(outputs)
        return {"choices": [{"message": {"content": raw}}], "content": [{"text": raw}]}

    monkeypatch.setattr(llm, "request", fake)
    monkeypatch.setattr(llm.time, "sleep", lambda _: None)
    assert Parser().handle("top five", None).data["limit"] == 5


def test_twenty_queries(monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "fake")
    monkeypatch.setattr(
        llm, "request", lambda *args: pytest.fail("Mock contacted provider")
    )
    assert len(cases("parsing20")) == 20
    assert parsing("parsing20")["exact"] >= 0.85
    assert "can't answer" in Parser().handle("movies my friend liked", None).text


def test_invalid_retries_exhausted(monkeypatch):
    monkeypatch.setenv("MOCK_LLM", "0")
    monkeypatch.setenv("OPENAI_API_KEY", "fake")
    attempts = []

    def invalid(*args):
        attempts.append(1)
        return {"choices": [{"message": {"content": "SELECT 1"}}]}

    monkeypatch.setattr(llm, "request", invalid)
    monkeypatch.setattr(llm.time, "sleep", lambda _: None)
    result = Parser().handle("films", None)
    assert len(attempts) == 3 and result.data == {"answerable": False}

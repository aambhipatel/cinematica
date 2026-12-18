import pytest


@pytest.fixture(autouse=True)
def offline(monkeypatch):
    monkeypatch.setenv("LLM_MOCK", "1")
    monkeypatch.setenv("EMBEDDINGS", "mock")
    monkeypatch.setenv("MAILER", "mock")
    monkeypatch.setenv("LLM_PROVIDER", "openai")

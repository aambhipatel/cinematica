import pytest

from cineagent.db.store import connect
from scripts.seed_sample import seed


@pytest.fixture
def db(tmp_path, monkeypatch):
    monkeypatch.setenv("CINE_DB", str(tmp_path / "test.db"))
    with connect() as conn:
        seed(conn, 240)
        conn.commit()
        yield conn


@pytest.fixture(autouse=True)
def offline(monkeypatch):
    monkeypatch.setenv("LLM_MOCK", "1")
    monkeypatch.setenv("EMBEDDINGS", "mock")
    monkeypatch.setenv("MAILER", "mock")
    monkeypatch.setenv("LLM_PROVIDER", "openai")

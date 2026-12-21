import pytest
from fastapi.testclient import TestClient

from cineagent.channels.http import app
from cineagent.orchestrator import trace


@pytest.fixture
def log_path(tmp_path, monkeypatch):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setenv("NODE_ENV", "development")
    for key in (
        "CINE_TRACE",
        "CINE_TRACE_FILE",
        "CINE_TRACE_PROMPTS",
        "CINE_LOCAL_LOGIN",
    ):
        monkeypatch.setenv(key, "1")
    monkeypatch.setattr(trace, "_file", None)
    yield tmp_path / "CineAgent" / "logs" / "debug.log"
    if trace._file:
        trace._file.close()


def test_saved_web_turn(db, log_path, monkeypatch):
    monkeypatch.delenv("AGENT_TOKEN", raising=False)
    with TestClient(app) as api:

        def ask(message):
            return api.post(
                "/chat", json={"session_id": "private-session", "message": message}
            )

        response = ask("top 3 movies")
        assert response.status_code == 200
        ask("/draft confidential text")
        saved = log_path.read_text(encoding="utf-8")
        assert response.headers["x-request-id"][:8] in saved
        assert "USER" in saved and "top 3 movies" in saved
        assert "ASSISTANT" in saved and response.json()["results"][0]["title"] in saved
        assert "private-session" not in saved and "confidential" not in saved
        monkeypatch.setenv("CINE_TRACE_FILE", "0")
        ask("top 4 movies")
        assert log_path.read_text(encoding="utf-8") == saved


def test_rotation_and_redaction(log_path):
    with trace.timeline(request_id="12345678"):
        trace.chat_text("USER", "password is private-value")
        trace._file.maxBytes = 100
        for _ in range(5):
            trace.chat_text("USER", "password is private-value")
    files = list(log_path.parent.iterdir())
    assert len(files) == 3
    assert all("private-value" not in p.read_text(encoding="utf-8") for p in files)


def test_unwritable_log_is_nonfatal(log_path):
    log_path.parent.parent.touch()
    with trace.timeline(request_id="12345678"):
        trace.chat_text("USER", "Drama films")
    assert not log_path.exists()

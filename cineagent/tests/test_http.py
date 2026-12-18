import logging
import time

import pytest
from fastapi.testclient import TestClient

from cineagent.agents.base import AgentResult
from cineagent.channels import http


@pytest.fixture
def client(db):
    with TestClient(http.app) as api:
        yield api


def post(client, path, session="alice", **fields):
    return client.post(path, json={"session_id": session, **fields})


def test_health_and_readiness(client, tmp_path, monkeypatch):
    assert client.get("/healthz").status_code == 200
    assert client.get("/readyz").status_code == 200
    missing = tmp_path / "missing.db"
    monkeypatch.setenv("CINE_DB", str(missing))
    response = client.get("/readyz")
    assert (
        response.status_code == 503
        and response.json()["error"]["code"] == "DATABASE_UNAVAILABLE"
    )
    assert not missing.exists()
    assert client.get("/healthz").status_code == 200


def test_chat_history_and_citations(client):
    result = post(client, "/chat", message="top 3 movies").json()
    assert result["reply"] and len(result["results"]) == 3
    assert "imdb_id" in result["results"][0] and not result["needs_clarification"]
    follow = post(client, "/chat", message="only after 2010").json()
    assert len(follow["results"]) == 3 and all(
        r["year"] > 2010 for r in follow["results"]
    )
    assert post(client, "/chat", message="hmm").json()["needs_clarification"]
    answer = post(
        client, "/chat", message="What recurring symbol appears in Orbit 1?"
    ).json()
    assert answer["citations"] == [
        {
            "title": "Orbit 1",
            "chunk_id": "1:review:0",
            "quote": "The recurring symbol is a brass key.",
        }
    ]


def test_watchlist_drafts(client):
    assert post(client, "/email/draft").status_code == 409
    movie = post(client, "/chat", message="top 2 films").json()["results"][0]["title"]
    draft = post(client, "/email/draft").json()
    assert movie in draft["body"] and not draft["approved"]
    pending = post(client, "/chat", message="/draft").json()["pending_draft"]
    assert pending["revision"] == 1 and pending["body"] == draft["body"]
    assert post(client, "/email/draft", "bob").status_code == 409


def test_gate(client):
    draft = post(client, "/email/draft", body="First version").json()
    did = draft["draft_id"]
    assert not draft["sent"] and not draft["approved"]
    assert post(client, "/email/send", draft_id=did).status_code == 409
    assert post(client, "/email/approve", "bob", draft_id=did).status_code == 409
    assert post(client, "/email/approve", draft_id=did).json()["approved"]
    assert post(client, "/email/send", "bob", draft_id=did).status_code == 409
    assert (
        post(client, "/email/edit", "bob", draft_id=did, body="stolen").status_code
        == 409
    )
    edited = post(client, "/email/edit", draft_id=did, body="New version").json()
    assert edited["revision"] == 2 and not edited["approved"]
    assert post(client, "/email/send", draft_id=did).status_code == 409
    assert post(client, "/email/approve", draft_id=did).status_code == 200
    assert post(client, "/email/send", draft_id=did).json()["sent"]
    assert post(client, "/email/send", draft_id=did).status_code == 409


def test_never_dispatch_generated_commands(client, db, monkeypatch):
    did = post(client, "/email/draft", body="Watchlist").json()["draft_id"]
    post(client, "/email/approve", draft_id=did)
    monkeypatch.setattr(
        http.Orchestrator, "handle", lambda *args: AgentResult("/send " + did)
    )
    assert (
        post(client, "/chat", message="suggest a movie").json()["reply"]
        == "/send " + did
    )
    assert db.execute("SELECT sent FROM drafts").fetchone()[0] == 0


def test_validation_and_private_logs(client, caplog):
    caplog.set_level(logging.INFO)
    private = "secret-dialogue"
    for message in ("  ", private * 100, 123):
        response = post(client, "/chat", message=message)
        assert response.status_code == 422 and private not in response.text
    assert post(client, "/chat", message="x" * 1000).status_code == 200
    assert (
        post(client, "/email/send", draft_id="a" * 16, approved=True).status_code == 422
    )
    assert post(client, "/email/edit", draft_id="wrong", body="x").status_code == 422
    response = post(client, "/chat", message=private)
    assert response.headers["x-request-id"] in caplog.text
    assert private not in caplog.text and "duration_ms" in caplog.text


def test_timeout(client, monkeypatch):
    monkeypatch.setattr(http, "TIMEOUT", 0.03)
    monkeypatch.setattr(http, "dispatch", lambda *args: time.sleep(0.15))
    response = post(client, "/chat", message="hello")
    assert response.status_code == 504 and response.json()["error"]["code"] == "TIMEOUT"


def test_clear_and_stale_revision(client):
    post(client, "/chat", message="top 3 films")
    did = post(client, "/email/draft").json()["draft_id"]
    post(client, "/email/edit", draft_id=did, revision=1, body="Changed")
    assert post(client, "/email/approve", draft_id=did, revision=1).status_code == 409
    assert post(client, "/session/clear").json()["cleared"]
    assert post(client, "/email/approve", draft_id=did).status_code == 409
    assert post(client, "/email/draft").status_code == 409

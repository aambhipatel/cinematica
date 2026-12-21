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


def test_web_timeline(client, monkeypatch, capsys):
    monkeypatch.setenv("CINE_TRACE", "1")
    response = post(client, "/chat", message="top 3 movies")
    trace = capsys.readouterr().out
    assert response.headers["x-request-id"][:8] in trace
    assert "top 3 movies" not in trace and "alice" not in trace
    assert "Offline mock" in trace and "SQLite / indexed title search" in trace
    assert trace.index("Memory / load") < trace.index("Router / classify")
    assert trace.index("Memory / save") < trace.index("Response")
    monkeypatch.setenv("CINE_TRACE", "0")
    post(client, "/chat", message="top 3 movies")
    assert "Router / classify" not in capsys.readouterr().out


def test_local_plan_is_bound_to_owner_and_model(client, monkeypatch):
    from unittest.mock import Mock

    from cineagent.channels import accounts
    from cineagent.llm import llm

    monkeypatch.setenv("CINE_LOCAL_LOGIN", "1")
    monkeypatch.setenv("AGENT_TOKEN", "internal")
    client.headers["X-Agent-Token"] = "internal"
    plan = Mock()
    monkeypatch.setattr(accounts.signin, "sign_in", lambda **kw: plan)
    monkeypatch.setattr(llm, "models", lambda p: [("allowed", "Demo")])
    assert post(client, "/account", action="login").json()["state"] == "pending"
    for _ in range(50):
        status = post(client, "/account", action="status").json()
        if status["state"] == "connected":
            break
        time.sleep(0.01)
    assert status == {"state": "connected"}
    assert post(client, "/account", "bob", action="status").json()["state"] == "offline"
    monkeypatch.setattr(http, "chat_reply", lambda *args: {"live": llm.using_plan()})

    def chat(chatgpt, owner="alice"):
        return post(client, "/chat", owner, message="test", chatgpt=chatgpt)

    assert chat(True, "bob").status_code == 409
    assert post(client, "/chat", message="test", model="unknown").status_code in (
        400,
        422,
    )
    assert chat(True).json()["live"] and plan.model == "allowed"
    assert not chat(False).json()["live"]
    assert post(client, "/account", action="logout").json()["state"] == "offline"
    plan.logout.assert_called_once()
    assert chat(True).status_code == 409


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


def test_agent_token_auth(client, monkeypatch):
    monkeypatch.setenv("AGENT_TOKEN", "secret-hop-token")
    assert client.get("/healthz").status_code == 200
    assert client.get("/readyz").status_code == 200
    missing = post(client, "/email/draft", body="hi")
    assert (
        missing.status_code == 401 and missing.json()["error"]["code"] == "UNAUTHORIZED"
    )
    wrong = client.post(
        "/email/draft",
        json={"session_id": "alice", "body": "hi"},
        headers={"X-Agent-Token": "wrong"},
    )
    assert wrong.status_code == 401 and wrong.json()["error"]["code"] == "UNAUTHORIZED"
    ok = client.post(
        "/email/draft",
        json={"session_id": "alice", "body": "hi"},
        headers={"X-Agent-Token": "secret-hop-token"},
    )
    assert ok.status_code == 200


def test_llm_deadline_releases_lock_and_no_4xx_retry(client, monkeypatch):
    import httpx

    from cineagent.llm import llm

    calls = 0

    def bad_request(*args, **kwargs):
        nonlocal calls
        calls += 1
        req = httpx.Request("POST", "https://api.openai.com/v1/chat/completions")
        resp = httpx.Response(400, request=req)
        raise httpx.HTTPStatusError("Bad request", request=req, response=resp)

    with pytest.raises(httpx.HTTPStatusError):
        llm.retry(bad_request)
    assert calls == 1

    monkeypatch.setattr(http, "TIMEOUT", 0.08)

    def slow_llm(*args, **kwargs):
        deadline = llm.active_deadline.get()
        while deadline is None or time.monotonic() < deadline:
            time.sleep(0.01)
        raise TimeoutError("deadline exceeded")

    monkeypatch.setenv("MOCK_LLM", "0")
    monkeypatch.setenv("OPENAI_API_KEY", "fake")
    monkeypatch.setattr(llm, "request", slow_llm)
    monkeypatch.setattr(llm.time, "sleep", lambda _: None)
    r1 = post(client, "/chat", message="hello")
    assert r1.status_code == 504 and r1.json()["error"]["code"] == "TIMEOUT"
    # Second request for the same session must acquire the released stripe lock cleanly.
    monkeypatch.setenv("MOCK_LLM", "1")
    monkeypatch.setattr(http, "TIMEOUT", 5.0)
    r2 = post(client, "/chat", message="top 2 movies")
    assert r2.status_code == 200


def test_f4_context_cache_miss_clear_and_ordinal_precedence(client):
    # Cache-miss deictic returns honest message without fabricating details
    miss = post(
        client,
        "/chat",
        message="what is this about?",
        page_context={"imdb_id": "tt9999999", "type": "movie", "available": False},
    )
    assert miss.status_code == 200
    assert "refresh the title page" in miss.json()["reply"]

    # Results remain reachable via ordinal even when page_context is active
    listed = post(client, "/chat", message="top 2 movies")
    assert listed.status_code == 200
    assert "results" in listed.json() and len(listed.json()["results"]) == 2
    assert all("rating" not in item for item in listed.json()["results"])

    # Context clear succeeds cleanly
    cleared = post(client, "/context/clear")
    assert cleared.status_code == 200 and cleared.json()["cleared"] is True


def test_f0_search_omits_ratings_unless_requested(client):
    default = post(client, "/chat", message="top 2 movies")
    assert default.status_code == 200
    assert "/10" not in default.json()["reply"]
    explicit = post(client, "/chat", message="90s thrillers rated above 7")
    assert explicit.status_code == 200
    if explicit.json()["results"]:
        assert "rating" in explicit.json()["results"][0]


def test_remembered_browser_lifecycle(client, monkeypatch, tmp_path, capsys):
    import os
    from unittest.mock import Mock

    import httpx

    from cineagent.channels import accounts
    from cineagent.llm import credentials, llm, signin

    if os.name != "nt":
        pytest.skip("Windows persistence")
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setenv("CINE_LOCAL_LOGIN", "1")
    monkeypatch.setenv("CINE_TRACE", "1")
    monkeypatch.setenv("AGENT_TOKEN", "internal")
    monkeypatch.setattr(accounts, "sessions", {})
    client.headers["X-Agent-Token"] = "internal"
    browser = "a" * 64
    owner = "browser:" + browser
    tokens = {
        "access_token": "fake-access",
        "token_type": "bearer",
        "scope": signin.DIRECT,
        "expires_in": 3600,
        "refresh_token": "fake-refresh",
    }

    def models(plan):
        plan.headers()
        return [("first", "First"), ("second", "Second")]

    def account(action="status", key=browser, **kwargs):
        result = post(
            client, "/account", "new-chat", action=action, browser_id=key, **kwargs
        )
        assert result.status_code == 200
        assert "fake-" not in result.text
        return result.json()

    def settle():
        for _ in range(100):
            result = account()
            if result["state"] not in ("pending", "restoring"):
                return result
            time.sleep(0.01)
        pytest.fail("Login worker did not finish")

    monkeypatch.setattr(
        signin, "sign_in", lambda **kw: signin.Plan("client", "sub", tokens)
    )
    monkeypatch.setattr(llm, "models", models)
    assert account("login", remember=True)["state"] == "pending"
    assert settle()["remembered"]
    assert accounts.sessions[owner].plan.model == "first"
    assert post(client, "/session/clear", "new-chat").json()["cleared"]
    assert account()["state"] == "connected"
    assert account(key="b" * 64)["state"] == "offline"
    accounts.sessions.clear()
    exchange = Mock(side_effect=httpx.ConnectError("offline"))
    monkeypatch.setattr(signin, "exchange", exchange)
    assert account()["state"] == "restoring"
    assert settle()["state"] == "unavailable"
    assert credentials.load(owner)["refresh"] == "fake-refresh"
    assert post(client, "/chat", chatgpt=False, message="hello").status_code == 200
    exchange.side_effect = None
    exchange.return_value = {**tokens, "refresh_token": "fake-rotated"}
    account("retry")
    assert settle()["remembered"]
    assert accounts.sessions[owner].plan.model == "first"
    assert credentials.load(owner)["refresh"] == "fake-rotated"
    accounts.sessions.clear()
    request = httpx.Request("POST", signin.ACCOUNTS + "oauth/revoke")
    revoke = Mock(return_value=httpx.Response(200, request=request))
    monkeypatch.setattr(httpx, "post", revoke)
    account("logout")
    assert revoke.call_args.kwargs["data"]["token"] == "fake-rotated"
    assert credentials.load(owner) is None
    account("login")
    assert settle()["state"] == "connected"
    assert credentials.load(owner) is None
    account("logout")
    account("login", remember=True)
    assert settle()["remembered"]
    accounts.sessions.clear()
    exchange.side_effect = signin.InvalidGrant()
    assert settle()["state"] == "expired"
    assert credentials.load(owner) is None
    trace = capsys.readouterr().out
    assert "Session restored successfully" in trace
    assert "fake-" not in trace


@pytest.mark.parametrize("ready", [False, True])
def test_cold_or_slow_encoder_returns_verified_recommendations(
    client, monkeypatch, ready
):
    from threading import Event

    from cineagent.llm import llm
    from cineagent.retrieval import index

    release = Event()
    original = llm.embed

    def slow(texts, backend):
        assert release.wait(5)
        return original(texts, "mock")

    monkeypatch.setenv("EMBEDDINGS", "local")
    monkeypatch.setattr(llm, "encoder_ready", lambda: ready)
    monkeypatch.setattr(llm, "embed", slow)
    monkeypatch.setattr(index, "WAIT_SECONDS", 0.05)
    try:
        assert client.get("/readyz").json()["encoder_ready"] is ready
        result = post(client, "/chat", message="recommend 3 drama movies").json()
        assert "catalog fields" in result["reply"]
        assert len(result["results"]) == 3
        assert all(len(row["comps"]) == 2 for row in result["results"])
    finally:
        release.set()
        index.submit(lambda: None).result(5)

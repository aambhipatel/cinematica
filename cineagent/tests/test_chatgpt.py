import json
from contextlib import contextmanager

import httpx
import pytest

from cineagent.agents.general import General
from cineagent.llm import llm, signin
from cineagent.memory.session import Session
from cineagent.orchestrator.router import Orchestrator
from cineagent.orchestrator.trace import timeline


@pytest.fixture
def plan(monkeypatch):
    monkeypatch.setenv("MOCK_LLM", "0")
    plan = signin.Plan(
        "issued",
        "subject",
        {
            "scope": signin.SCOPES,
            "token_type": "Bearer",
            "access_token": "fake",
            "expires_in": 3600,
        },
    )
    plan.model = "test-model"
    token = llm.active_plan.set(plan)
    yield plan
    llm.active_plan.reset(token)


def test_responses_only(monkeypatch, plan):
    monkeypatch.setenv("LLM_RETRY_BUDGET_S", "5")

    plan.effort = "none"

    @contextmanager
    def stream(method, url, headers, json, timeout):
        assert method == "POST" and url == "https://api.openai.com/v1/responses"
        assert headers == {"Authorization": "Bearer fake"}
        assert 0 < timeout.read <= 5 and 0 < timeout.connect <= 5
        assert json["reasoning"] == {"effort": "none"}
        assert json["stream"] and not json["store"] and json["model"] == plan.model
        assert json["text"]["format"]["strict"] and isinstance(json["input"], list)
        yield httpx.Response(
            200,
            text='data: {"type":"response.output_text.delta","delta":"{\\"answer\\":\\"film discussion\\"}"}\n\ndata: {"type":"response.completed"}\n\n',
        )

    monkeypatch.setattr(httpx, "stream", stream)
    assert "film discussion" in General().handle("Discuss film", Session("x")).text


def test_no_paid_fallback(plan, monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "unused")
    monkeypatch.setattr(
        llm, "request", lambda *args: pytest.fail("unexpected key billing")
    )

    @contextmanager
    def deny(*args, **kwargs):
        yield httpx.Response(403, json={"detail": "private diagnostic"})

    monkeypatch.setattr(httpx, "stream", deny)
    with pytest.raises(signin.PlanError, match="403"):
        General().handle("explain", Session("a"))


def test_fast_paths(db, plan, monkeypatch):
    bot = Orchestrator(db)
    requests = []

    def reply(current, prompt, message, schema):
        requests.append(schema["title"])
        if schema["title"] == "Selection":
            return '{"picks":[]}'
        return json.dumps(
            {
                "intent": "general",
                "confidence": 0.98,
                "question": "Compare styles",
                "discussion": "Two distinct styles.",
                "filters": None,
                "varied": False,
                "exclude": [],
                "favorite": None,
            }
        )

    monkeypatch.setattr(llm, "plan_request", reply)
    assert len(bot.chat("top 3 thriller movies", "a").data["results"]) == 3
    assert "citation" in bot.chat("Summarize Orbit 1", "a").data
    assert not requests
    assert "Two distinct" in bot.chat("Compare their styles", "a").text
    assert requests == ["Decision"]
    assert bot.chat("recommend movies like Orbit 1", "a").data["results"]
    assert requests == ["Decision", "Selection"]


def test_conversation(db, plan, monkeypatch):
    bot = Orchestrator(db)
    calls = []

    def decide(intent, **kwargs):
        return dict(
            {
                "intent": intent,
                "confidence": 0.98,
                "filters": {},
                "question": "Summarize Orbit 1",
                "favorite": None,
                "exclude": [],
                "varied": False,
            },
            **kwargs,
        )

    answers = iter(
        [
            decide("search", filters={"type": "movie", "year_min": 2010}),
            decide("general"),
            {"answer": "A film analysis."},
            decide(
                "recommend",
                favorite="Orbit 1",
                exclude=["Orbit 2"],
                filters={"limit": 3},
            ),
            None,
            decide("knowledge"),
        ]
    )

    def model(plan, prompt, message, schema):
        calls.append(json.loads(message))
        response = next(answers)
        if response is None:
            candidates = calls[-1]["candidates"]
            assert all(c["title"] not in ("Orbit 1", "Orbit 2") for c in candidates)
            return json.dumps(
                {
                    "picks": [
                        {"id": 999999, "reason": "invented"},
                        {"id": candidates[0]["id"], "reason": "Fits your tastes."},
                    ]
                }
            )
        return json.dumps(response)

    monkeypatch.setattr(llm, "plan_request", model)
    s = plan.account
    assert bot.chat("Find movies since 2010", s).data["results"]
    assert "film analysis" in bot.chat("Compare their styles", s).text
    assert calls[1]["filters"]["year_min"] == 2010 and calls[1]["recent"]
    picks = bot.chat("I liked Orbit 1 but disliked Orbit 2", s)
    assert (
        "invented" not in picks.text
        and "Fits your tastes" in picks.text
        and len(picks.data["results"]) == 3
    )
    did = bot.chat("/draft", s).data["draft_id"]
    assert "not approved" in bot.chat("/send " + did, s).text
    assert "[1:summary:0]" in bot.chat("Tell me the story", s).text
    assert did not in str(calls)
    assert not bot.memory.load("other").turns
    assert not db.execute("SELECT sent FROM drafts").fetchone()[0]


def test_models(monkeypatch, plan):
    monkeypatch.setattr(
        httpx,
        "get",
        lambda *a, **k: httpx.Response(
            200,
            json={
                "models": [
                    {"slug": "visible", "display_name": "Vision", "visibility": "list"},
                    {"slug": "hidden", "visibility": "hide"},
                ]
            },
        ),
    )
    assert llm.models(plan) == [("visible", "Vision")]


@pytest.mark.parametrize(
    "levels, expected",
    [(["high", "low"], "low"), (["low", "minimal", "none"], "none"), ([], None)],
)
def test_auto_selection(monkeypatch, plan, levels, expected):
    catalog = [
        {"slug": "large"},
        {"slug": "gpt-5.4-mini"},
        {
            "slug": "gpt-5.4-nano",
            "supported_reasoning_levels": [{"effort": e} for e in levels],
        },
    ]
    monkeypatch.setattr(
        httpx, "get", lambda *a, **k: httpx.Response(200, json={"models": catalog})
    )
    llm.configure_plan(plan)
    assert plan.model == "gpt-5.4-nano"
    assert plan.effort == expected
    catalog.pop()
    llm.configure_plan(plan)
    assert plan.model == "gpt-5.4-mini"
    assert plan.effort is None


def test_cli_login_through_logout(db, plan, monkeypatch, capsys):
    import sys

    from cineagent.channels import cli

    monkeypatch.setattr(cli, "sign_in", lambda *args: plan)
    monkeypatch.setattr(llm, "warm_up", lambda: None)
    monkeypatch.setattr(
        llm, "models", lambda account: [("model-a", "First"), ("model-b", "Second")]
    )
    monkeypatch.setattr(sys, "argv", ["cli", "--chatgpt"])
    prompts = iter(["Find thrillers", "/logout"])
    monkeypatch.setattr("builtins.input", lambda _: next(prompts))

    def reply(current, prompt, message, schema):
        assert current.model == "model-a"
        return json.dumps(
            {
                "intent": "search",
                "confidence": 0.91,
                "question": "Find thrillers",
                "filters": {"genres": ["thriller"]},
                "favorite": None,
                "exclude": [],
                "varied": False,
            }
        )

    monkeypatch.setattr(llm, "plan_request", reply)
    monkeypatch.setenv("EMBEDDINGS", "mock")
    cli.main()
    assert "Ledger" in capsys.readouterr().out
    assert not plan.access


def test_rejected_plan_requires_new_login(monkeypatch, plan):
    monkeypatch.setattr(httpx, "get", lambda *a, **kw: httpx.Response(401))
    with pytest.raises(signin.InvalidGrant):
        llm.models(plan)
    assert not plan.access and not plan.refresh


def test_connected_recommendation_skips_personalization_when_busy(
    db, plan, monkeypatch
):
    import time

    from cineagent.retrieval import index

    def busy(*args):
        raise index.SemanticUnavailable("queue full")

    monkeypatch.setenv("EMBEDDINGS", "local")
    monkeypatch.setattr(index, "submit", busy)
    monkeypatch.setattr(
        llm, "plan_request", lambda *args: pytest.fail("unexpected personalization")
    )
    token = llm.active_deadline.set(time.monotonic() + 60)
    try:
        answer = Orchestrator(db).chat("recommend movies like Orbit 1", "a")
    finally:
        llm.active_deadline.reset(token)
    assert "catalog fields" in answer.text
    assert len(answer.data["results"]) == 5
    assert all(row["title"] != "Orbit 1" for row in answer.data["results"])


@pytest.mark.parametrize("mode", ["verbose", "off", "production", "external"])
def test_local_exchange_trace(plan, monkeypatch, capsys, mode, tmp_path):
    from cineagent.orchestrator import trace as tracing

    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setenv("CINE_TRACE_FILE", "1")
    monkeypatch.setattr(tracing, "_file", None)
    monkeypatch.setenv("CINE_TRACE_PROMPTS", "0" if mode == "off" else "1")
    monkeypatch.setenv("CINE_LOCAL_LOGIN", "0" if mode == "external" else "1")
    monkeypatch.setenv(
        "NODE_ENV", "production" if mode == "production" else "development"
    )
    monkeypatch.setenv("CINE_TRACE_COLOR", "1")
    monkeypatch.delenv("NO_COLOR", raising=False)
    monkeypatch.setenv("TMDB_API_KEY", "catalog-secret")
    plan.refresh = "refresh-secret"
    plan.effort = "none"
    answer = '{"answer":"Cinema example user@domain.org refresh-secret"}'

    @contextmanager
    def stream(*args, **kwargs):
        event = json.dumps({"type": "response.output_text.delta", "delta": answer})
        yield httpx.Response(
            200, text="data: " + event + '\n\ndata: {"type":"response.completed"}\n\n'
        )

    monkeypatch.setattr(httpx, "stream", stream)
    message = json.dumps(
        {
            "question": "Drama films",
            "recent": [["call +1 (555) 123-4567", "Bearer PRIVATE"]],
            "candidates": [{"title": "Moon", "overview": "\x1b[2Jcatalog-secret fake"}],
            "password": "TOPSECRET",
        }
    )
    with timeline(request_id="abcd1234"):
        assert (
            llm.plan_request(plan, "Rank films", message, {"title": "Selection"})
            == answer
        )
    trace = capsys.readouterr().out
    path = tmp_path / "CineAgent" / "logs" / "debug.log"
    assert path.exists() == (mode == "verbose")
    saved = ""
    if path.exists():
        tracing._file.close()
        saved = path.read_text(encoding="utf-8")
        assert "\x1b" not in saved
    for hidden in (
        "user@domain.org",
        "catalog-secret",
        "TOPSECRET",
        "PRIVATE",
        "555",
        "fake",
        "refresh-secret",
        "\x1b[2J",
    ):
        assert hidden not in trace and hidden not in saved
    for visible in (
        "Rank films",
        "Drama films",
        "Moon",
        "Cinema example",
        '"effort": "none"',
        "test-model",
        "RESPONSE (",
        "[redacted]",
    ):
        assert (visible in trace) == (mode == "verbose")
        assert (visible in saved) == (mode == "verbose")
    if mode == "verbose":
        assert "\x1b[36m" in trace and "\x1b[32m" in trace
        assert (
            trace.index("SYSTEM PROMPT")
            < trace.index("INPUT")
            < trace.index("RESPONSE")
        )


def test_trace_error_omits_diagnostic(plan, monkeypatch, capsys):
    monkeypatch.setenv("CINE_TRACE_PROMPTS", "1")
    monkeypatch.setenv("CINE_LOCAL_LOGIN", "1")
    monkeypatch.setenv("NODE_ENV", "development")
    monkeypatch.setenv("NO_COLOR", "1")

    @contextmanager
    def denied(*args, **kwargs):
        yield httpx.Response(403, json={"error": {"code": "private-error"}})

    monkeypatch.setattr(httpx, "stream", denied)
    with pytest.raises(signin.PlanError), timeline(request_id="12345678"):
        llm.plan_request(plan, "Rank films", "{}", {"title": "Selection"})
    trace = capsys.readouterr().out
    assert "ERROR PlanError" in trace
    assert "private-error" not in trace and "\x1b" not in trace

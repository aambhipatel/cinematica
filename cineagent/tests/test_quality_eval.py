"""Regression checks for the evaluation harness, without a provider account."""

import json
from types import SimpleNamespace

import pytest

from cineagent.llm import llm, signin
from cineagent.orchestrator.router import Orchestrator
from eval import run


def test_offline_isolation_and_case_paths(monkeypatch, tmp_path, capsys):
    sentinel = tmp_path / "real.db"
    sentinel.write_bytes(b"untouched")
    monkeypatch.setenv("CINE_DB", str(sentinel))
    monkeypatch.setenv("CINE_LIVE", "1")
    monkeypatch.setattr(llm, "plan_request", lambda *args: pytest.fail("remote call"))
    labels = run.cases()
    assert len(labels) == len({case["id"] for case in labels}) == 80
    with run.fixture() as db:
        bot = Orchestrator(db)
        rows = [run.evaluate(bot, case) for case in labels]
        run.report(rows, labels)
    assert sentinel.read_bytes() == b"untouched"
    assert all(
        path in {"local rules", "direct"} for row in rows for path in row["paths"]
    )
    assert "expected" in capsys.readouterr().out


def test_cancel_before_sign_in(monkeypatch, capsys):
    monkeypatch.setattr("sys.argv", ["run.py", "--chatgpt"])
    monkeypatch.setattr("builtins.input", lambda _: "no")
    monkeypatch.setattr(signin, "sign_in", lambda **kwargs: pytest.fail("sign-in"))
    run.main()
    assert "Estimated" in capsys.readouterr().out


@pytest.mark.parametrize(
    "confidence,discussion,expected",
    [
        (0.69, "A score of 8/10.", "unclear"),
        (0.70, "A score of 8/10.", "general"),
        (0.95, None, "general"),
    ],
)
def test_simulated_discussion_and_threshold(
    monkeypatch, confidence, discussion, expected, capsys
):
    # Exercise both the inlined decision and the separate General reply.
    def reply(plan, prompt, message, schema):
        if schema["title"] == "Reply":
            return json.dumps({"answer": "A score of 8/10."})
        return json.dumps(
            {
                "intent": "general",
                "confidence": confidence,
                "question": "Compare styles",
                "filters": None,
                "favorite": None,
                "exclude": [],
                "varied": False,
                "discussion": discussion,
            }
        )

    monkeypatch.setattr(llm, "plan_request", reply)
    case = next(c for c in run.cases() if c["id"] == "compare")
    with run.fixture() as db, llm.plan_session(SimpleNamespace()):
        row = run.evaluate(Orchestrator(db), case)
        run.report([row], [case])
    assert row["paths"] == ["model-assisted"]
    assert row["actual"]["intent"] == expected
    assert row["confidence"] == confidence
    assert row.get("volunteered_score", False) == (expected == "general")
    assert "raw intent" in capsys.readouterr().out

from cineagent.orchestrator import router
from evals.agents import rag, routing
from evals.metrics import cases


def test_routes(db):
    assert len(cases("routing")) == 20
    assert routing() >= 0.9
    assert rag(db) == {"hit@3": 1, "correct_citation": 1, "answered": 30, "grounded": 1}


def test_end_to_end(db):
    chat = router.Orchestrator(db).chat
    first = chat("find thriller movies", "alice")
    assert first.data["route"] == "search"
    next_turn = chat("only after 2010", "alice")
    assert next_turn.data["filters"] == {
        "genres": ["thriller"],
        "type": "movie",
        "year_min": 2011,
    }
    chat("show me movies", "alice")
    picks = chat("more like the second one", "alice")
    assert picks.data["route"] == "recommend"
    result = chat("What happens in the first one?", "alice")
    assert result.data["route"] == "knowledge"
    assert result.data["citation"].startswith(str(picks.data["results"][0]["id"]) + ":")
    assert "citation" not in chat("What happens in the first one?", "bob").data
    assert chat("hmm", "bob").data["route"] == "unclear"


def test_confidence_override(db, monkeypatch):
    monkeypatch.setattr(
        router, "classify", lambda msg: router.Route(intent="search", confidence=0.2)
    )
    answer = router.Orchestrator(db).chat("find films", "x")
    assert answer.data["route"] == "unclear" and answer.text.endswith("?")

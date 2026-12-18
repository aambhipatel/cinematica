import pytest

from cineagent.agents.knowledge import REFUSAL, Knowledge, chunks
from cineagent.agents.search import Search
from cineagent.memory.session import Session


def test_overlap():
    assert list(chunks("one two three four five six", 4, 2)) == [
        "one two three four",
        "three four five six",
    ]
    with pytest.raises(ValueError):
        list(chunks("test", 4, 4))


def test_citations_and_refusal(db):
    s = Session("x")
    result = Knowledge(db).handle("What recurring symbol appears in Orbit 1?", s)
    assert result.data["citation"] == "1:review:0"
    assert (
        "brass key" in result.text
        and result.data["quote"] in result.data["retrieved"][result.data["citation"]]
    )
    assert (
        Knowledge(db, threshold=0.99).handle("Where does Orbit 1 open?", s).text
        == REFUSAL
    )
    for q in (
        "What is Orbit 999 about?",
        "What was the budget of Orbit 1?",
        "Where was Orbit 1 filmed?",
    ):
        assert Knowledge(db).handle(q, s).text == REFUSAL


def test_reference(db):
    s = Session("x")
    Search(db).handle("show me movies", s)
    result = Knowledge(db).handle("Where does the second one begin?", s)
    assert result.data["citation"].startswith(str(s.results[1]["id"]) + ":")

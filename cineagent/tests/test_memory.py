import pytest

from cineagent.agents.search import Search
from cineagent.memory.session import Memory, Session


def test_followups(db):
    agent = Search(db)
    session = Session("a")
    agent.handle("thriller movies", session)
    second = session.results[1]
    assert session.reference("more like the second one") == second
    assert not session.reference("the 50th one")
    agent.handle("only the ones after 2010", session)
    assert session.filters.active() == {
        "type": "movie",
        "genres": ["thriller"],
        "year_min": 2011,
    }
    agent.handle("what about TV shows instead?", session)
    assert session.filters.type == "tv" and session.filters.year_min == 2011
    agent.handle("90s thrillers", session)
    assert session.filters.year_max == 1999 and not session.filters.type
    assert "conflict" in agent.handle("only after 2010", session).text
    agent.handle("movies", session)
    director = session.results[0]["director"]
    agent.handle("that director", session)
    assert session.filters.director == director
    assert all(r["director"] == director for r in session.results)


def test_persistence_expiry(db):
    now = [10]
    mem = Memory(db, ttl=5, turns=2, clock=lambda: now[0])
    session = mem.load("a")
    Search(db).handle("comedies", session)
    for word in ("one", "two", "three"):
        mem.save(session, word, "ok")
    loaded = mem.load("a")
    assert loaded.results == session.results and loaded.filters.genres == ["comedy"]
    assert loaded.turns == [["two", "ok"], ["three", "ok"]]
    assert not mem.load("b").turns
    now[0] += 5
    assert mem.load("a") == Session("a")


@pytest.mark.parametrize(
    "messages, expected",
    [
        (
            ["thriller movies", "only after 2010", "what about TV shows?"],
            {"type": "tv", "genres": ["thriller"], "year_min": 2011},
        ),
        (
            ["movies under 120 minutes", "and over 80 minutes", "only French"],
            {"type": "movie", "language": "fr", "runtime_min": 81, "runtime_max": 119},
        ),
        (
            ["90s dramas", "after 2015 instead", "just the movies"],
            {"genres": ["drama"], "year_min": 2016, "type": "movie"},
        ),
        (
            ["horror films rated 6", "only rated 8", "what about comedies?"],
            {"genres": ["comedy"], "min_rating": 8, "type": "movie"},
        ),
        (
            ["top 3 Oscar winning movies", "only before 2000", "find 5 TV shows"],
            {"type": "tv", "limit": 5},
        ),
    ],
)
def test_scripted_conversation(db, messages, expected):
    agent = Search(db)
    for i, message in enumerate(messages):
        memory = Memory(db)
        session = memory.load("test")
        assert len(session.turns) == i
        response = agent.handle(message, session)
        assert "filters" in response.data
        memory.save(session, message, response.text)
    final = Memory(db).load("test")
    assert final.filters.active() == expected
    assert [turn[0] for turn in final.turns] == messages
    assert Memory(db).load("other") == Session("other")

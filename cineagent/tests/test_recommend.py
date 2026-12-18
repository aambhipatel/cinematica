from cineagent.agents.parser import Filters
from cineagent.agents.recommend import Recommend
from cineagent.agents.search import Search
from cineagent.memory.session import Session
from cineagent.retrieval.index import catalog


def test_response(db):
    s = Session("x")
    Search(db).handle("movies after 1990", s)
    seed = s.results[1]["id"]
    result = Recommend(db).handle("show me more like the second one", s)
    assert s.results
    for row in result.data["results"]:
        assert row["id"] != seed and row["year"] > 1990
        assert (
            db.execute("SELECT type FROM titles WHERE id=?", (row["id"],)).fetchone()[0]
            == "movie"
        )
        assert len(row["comps"]) == 2
        for comp in row["comps"]:
            assert comp["id"] not in (seed, row["id"])
            assert comp["title"] in result.text
            for tid in (row["id"], comp["id"]):
                assert db.execute(
                    "SELECT 1 FROM title_genres WHERE title_id=? AND genre=?",
                    (tid, comp["genre"]),
                ).fetchone()


def test_weights(db):
    seed = catalog(db)[0]
    a = Recommend(db, 0).rank(Filters(), seed)
    b = Recommend(db, 1).rank(Filters(), seed)
    assert a == Recommend(db, 0).rank(Filters(), seed)
    assert [r["id"] for r in a] != [r["id"] for r in b]
    assert (
        Recommend(db)
        .handle("recommend movies like Orbit 1", Session("x"))
        .data["results"]
    )
    assert (
        Recommend(db)
        .handle("recommend stories about space", Session("x"))
        .data["results"]
    )


def test_default_blend(db, monkeypatch):
    import pytest

    from cineagent.agents.recommend import structured
    from cineagent.llm.llm import embed

    monkeypatch.delenv("STRUCTURED_WEIGHT", raising=False)
    seed = catalog(db)[0]
    picks = Recommend(db).rank(Filters(), seed)
    assert picks == Recommend(db).rank(Filters(), seed)
    for row in picks:
        a, b = embed([row["overview"], seed["overview"]])
        assert row["id"] != seed["id"]
        assert row["score"] == pytest.approx(
            0.6 * structured(row, seed) + 0.4 * float(a @ b)
        )

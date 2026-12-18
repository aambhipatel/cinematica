import ast
import sqlite3
from pathlib import Path

import pytest
from pydantic import ValidationError

from cineagent.db import query_builder as qb
from cineagent.db.filters import Filters
from cineagent.db.store import query
from scripts.seed import awards, fetch
from scripts.seed_sample import seed


@pytest.mark.parametrize("field", Filters.model_fields)
def test_bind_every_field(db, field):
    payload = "x' OR 1=1; DROP TABLE titles;--"
    try:
        f = Filters(**{field: [payload] if field in ("genres", "people") else payload})
    except ValidationError:
        return
    sql, params = qb.build(f)
    assert payload not in sql
    if field != "topic":
        assert payload in params
        assert not qb.search(db, f)
    assert db.execute("SELECT count(*) FROM titles").fetchone()[0] == 240


def test_full_sample(db):
    seed(db)
    assert db.execute("SELECT count(*) FROM titles").fetchone()[0] == 2000
    assert db.execute("SELECT count(*) FROM awards").fetchone()[0] == 667
    winners = qb.search(db, Filters(award="won", sort="year"))
    assert len(winners) == 10
    years = [row["year"] for row in winners]
    assert years == sorted(years, reverse=True)
    for row in winners:
        assert db.execute(
            "SELECT 1 FROM awards WHERE imdb_id=? AND won=1", (row["imdb_id"],)
        ).fetchone()


@pytest.mark.parametrize("requested,expected", [(50, 50), (500, 50), (-1, 1)])
def test_sql_limit_without_fetch_cap(db, requested, expected):
    # model_copy bypasses normal validation and fetchall bypasses the driver's cap.
    f = Filters().model_copy(update={"limit": requested})
    assert len(db.execute(*qb.build(f)).fetchall()) == expected


def test_sql_style():
    tree = ast.parse(Path(qb.__file__).read_text())
    for n in ast.walk(tree):
        assert not isinstance(n, (ast.JoinedStr, ast.Mod))
        assert not (isinstance(n, ast.Attribute) and n.attr == "format")


@pytest.mark.parametrize(
    "filters,index",
    [
        ({"year_min": 2000, "sort": "year"}, "idx_year"),
        ({"min_rating": 8}, "idx_rating"),
        ({"genres": ["drama"]}, "genre_titles"),
        ({"people": ["Actor 2"]}, "people_name"),
        ({"award": "won"}, "award_titles"),
    ],
)
def test_indexes(db, filters, index):
    sql, params = qb.build(Filters(**filters))
    details = [r["detail"] for r in db.execute("EXPLAIN QUERY PLAN " + sql, params)]
    assert any(index in d for d in details), details


def test_cap_timeout_resume(db):
    seed(db, 240)
    assert len(list(qb.batches(db, Filters()))) == 5
    assert len(qb.search(db, Filters(limit=50, min_rating=0))) == 50
    assert not qb.search(db, Filters(year_min=2200))
    for limit in (0, 51):
        with pytest.raises(ValidationError):
            Filters(limit=limit)
    with pytest.raises(sqlite3.OperationalError, match="interrupt"):
        query(db, "SELECT count(*) FROM titles a,titles b,titles c", seconds=0)
    assert db.execute("PRAGMA journal_mode").fetchone()[0] == "wal"


def test_award_upsert(db):
    row = {
        "imdb_id": "tt1",
        "category": "Picture",
        "year": "1994",
        "nominee": "A",
        "won": "false",
    }
    awards(db, [row, dict(row, won="true"), row])
    assert (
        db.execute("SELECT sum(won) FROM awards WHERE imdb_id='tt1'").fetchone()[0] == 1
    )


def test_raw_cache(tmp_path, monkeypatch):
    import httpx

    from scripts import seed

    monkeypatch.setattr(seed, "CACHE", tmp_path)
    hits = []

    def respond(request):
        hits.append(1)
        return httpx.Response(200, json={"movies": []})

    with httpx.Client(transport=httpx.MockTransport(respond)) as client:
        for key in ["fake", "rotated"]:
            fetch(client, "https://example.invalid/", {"apikey": key}, 0)
    assert len(hits) == 1

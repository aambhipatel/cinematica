"""SQL structure is program-owned. User values only enter through bindings."""

from .filters import Filters
from .store import query

SORT = {
    "rating": "t.rating",
    "year": "t.year",
    "popularity": "t.popularity",
    "runtime": "t.runtime",
    "vote_count": "t.vote_count",
}
PROJECTION = """SELECT t.*, (SELECT p.name FROM credits c JOIN people p ON p.id=c.person_id
 WHERE c.title_id=t.id AND c.role='director' ORDER BY p.id LIMIT 1) AS director FROM titles t"""


def where(f: Filters) -> tuple[str, list]:
    clauses = []
    values = []
    for field, expression in [
        ("title", "t.title = ?"),
        ("year_min", "t.year >= ?"),
        ("year_max", "t.year <= ?"),
        ("min_rating", "t.rating >= ?"),
        ("runtime_min", "t.runtime >= ?"),
        ("runtime_max", "t.runtime <= ?"),
        ("language", "t.language = ?"),
        ("type", "t.type = ?"),
        ("country", "t.country = ?"),
    ]:
        value = getattr(f, field)
        if value is not None:
            clauses.append(expression)
            values.append(value)
    for genre in f.genres or []:
        clauses.append("t.id IN (SELECT title_id FROM title_genres WHERE genre=?)")
        values.append(genre)
    for name in f.people or []:
        clauses.append(
            "t.id IN (SELECT title_id FROM credits c JOIN people p ON p.id=c.person_id WHERE p.name=?)"
        )
        values.append(name)
    if f.director:
        clauses.append(
            "t.id IN (SELECT title_id FROM credits c JOIN people p ON p.id=c.person_id WHERE p.name=? AND c.role='director')"
        )
        values.append(f.director)
    if f.award:
        condition = "a.imdb_id=t.imdb_id"
        if f.award != "nominated":
            condition += " AND a.won=?"
            values.append(int(f.award == "won"))
        clauses.append("EXISTS (SELECT 1 FROM awards a WHERE " + condition + ")")
    return " WHERE " + (" AND ".join(clauses) or "1"), values


def build(f: Filters, after: int | None = None) -> tuple[str, list]:
    """Return a SELECT and positional bindings. Only trusted fragments form SQL."""
    predicate, params = where(f)
    if after is not None:
        return PROJECTION + predicate + " AND t.id>? ORDER BY t.id LIMIT 50", [
            *params,
            after,
        ]
    order = SORT[f.sort or "rating"]
    # SQLite treats negative LIMIT as unbounded. Defend even against unvalidated copies.
    limit = max(1, min(f.limit if f.limit is not None else 10, 50))
    return PROJECTION + predicate + " ORDER BY " + order + " DESC,t.id LIMIT ?", [
        *params,
        limit,
    ]


def search(db, f):
    return query(db, *build(f))


def batches(db, f):
    """Internal index/ranking scans use a stable keyset, never unbounded user output."""
    after = 0
    while rows := query(db, *build(f, after)):
        yield rows
        after = rows[-1]["id"]

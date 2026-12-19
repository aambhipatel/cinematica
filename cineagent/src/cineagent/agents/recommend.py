"""Rank only eligible candidates. Comparisons come from shared stored genres."""

import os
import re

from cineagent.db.query_builder import PROJECTION
from cineagent.db.store import connect, query
from cineagent.orchestrator.trace import step
from cineagent.retrieval.index import Index, catalog
from cineagent.retrieval.live import expand, named
from cineagent.safety.content import suspicious

from .base import Agent, AgentResult, standalone
from .parser import Filters, offline


def structured(row, seed):
    parts = [(row["rating"] or 0) / 10]
    if seed:
        a, b = set(row["genres"].split(",")), set(seed["genres"].split(","))
        parts.append(len(a & b) / len(a | b))
        if row["year"] and seed["year"]:
            parts.append(max(0, 1 - abs(row["year"] - seed["year"]) / 40))
        if seed["language"]:
            parts.append(float(row["language"] == seed["language"]))
    return sum(parts) / len(parts)


def comparisons(db, row, seed_id):
    """A shared genre and release years are independently checkable."""
    return query(
        db,
        """SELECT t.id,t.title,t.year,g.genre FROM titles t
        JOIN title_genres g ON g.title_id=t.id
        WHERE g.genre=? AND t.id NOT IN (?,?) ORDER BY abs(t.year-?),t.id LIMIT 2""",
        (row["genres"].split(",")[0], row["id"], seed_id, row["year"]),
    )


class Recommend(Agent):
    name = "recommend"
    description = "Blend catalog similarity and story similarity."

    def __init__(self, db, weight=None):
        self.db = db
        self.weight = (
            float(os.getenv("STRUCTURED_WEIGHT", "0.6")) if weight is None else weight
        )
        if not 0 <= self.weight <= 1:
            raise ValueError("Weight must be between zero and one")

    def rank(self, filters, seed=None, description=None, excluded=()):
        skip = {name.casefold() for name in excluded}
        pool = catalog(self.db, filters)
        if expand(self.db, filters, (filters.limit or 5) - len(pool)):
            pool = catalog(self.db, filters)
        rows = [
            r
            for r in pool
            if (not seed or r["id"] != seed["id"]) and r["title"].casefold() not in skip
        ]
        if not rows:
            return []
        scores = Index(self.db, rows).scores(
            seed["overview"] if seed else description, reusable=bool(seed)
        )
        step(f"Hybrid ranking / {len(rows)} eligible titles")
        for r, cosine in zip(rows, scores):
            r["score"] = self.weight * structured(r, seed) + (1 - self.weight) * float(
                cosine
            )
        picks = []
        step("SQLite / verify comparable titles")
        for row in sorted(rows, key=lambda r: (-r["score"], r["id"])):
            comps = comparisons(self.db, row, seed["id"] if seed else row["id"])
            if len(comps) == 2:
                picks.append({**row, "comps": comps})
            if len(picks) >= (filters.limit or 5):
                break
        return picks

    def handle(self, message, session):
        match = re.search(r"\b(?:like|similar to)\s+(.+)", message, re.IGNORECASE)
        seed = None
        filters = session.filters
        if match:
            step("Seed lookup / resolve reference and fetch title")
            target = match[1].strip(' "?.')
            if re.fullmatch(
                r"(?:the )?(?:first|second|third|fourth|fifth|last|\d+\w\w|that|this|it)(?: one| film| movie| show)?",
                target,
                re.IGNORECASE,
            ):
                ref = session.reference(target)
                found = (
                    query(self.db, PROJECTION + " WHERE t.id=?", (ref["id"],))
                    if ref
                    else []
                )
            else:
                found = named(self.db, target)
                filters = Filters()
            if len(found) != 1:
                return AgentResult("Which single title should I use as the seed?")
            seed = found[0]
            if seed.get("overview") and suspicious(seed["overview"]):
                seed = {**seed, "overview": ""}
            step("Parser / apply recommendation constraints")
            prefix = offline(message[: match.start()])
            if prefix.filters:
                filters = Filters(**(filters.active() | prefix.filters.active()))
        else:
            step("Parser / extract description filters")
            parsed = offline(message)
            if parsed.filters:
                filters = parsed.filters
        picks = self.rank(filters, seed, message)
        session.filters = filters
        return self.present(session, picks)

    def present(self, session, picks):
        session.remember(picks)
        lines = []
        for i, row in enumerate(picks, 1):
            names = " and ".join(f"{c['title']} ({c['year']})" for c in row["comps"])
            reason = row.get("reason", "")
            lines.append(
                f"{i}. {row['title']} ({row['year']}, {row['rating']}/10) {reason}\n   Shares {row['comps'][0]['genre']} with {names}."
            )
        return AgentResult(
            "\n".join(lines) or "No eligible titles with two verified comparisons.",
            {
                "results": [
                    {**r, "score": p["score"], "comps": p["comps"]}
                    for r, p in zip(session.results, picks)
                ]
            },
        )


if __name__ == "__main__":
    with connect() as db:
        standalone(Recommend(db))

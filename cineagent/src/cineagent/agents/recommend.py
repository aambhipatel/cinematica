"""Rank only eligible candidates. Comparisons come from shared stored genres."""

import os
import re

from cineagent.db.query_builder import PROJECTION
from cineagent.db.store import connect, query
from cineagent.orchestrator.trace import step
from cineagent.retrieval.index import Index, SemanticUnavailable, catalog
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
        try:
            scores = Index(self.db, rows).scores(
                seed["overview"] if seed else description, reusable=bool(seed)
            )
        except SemanticUnavailable as exc:
            step(f"Structured ranking / {exc}, {len(rows)} eligible titles")
            for row in rows:
                row["score"] = structured(row, seed)
                row["structured_only"] = True
        else:
            step(f"Hybrid ranking / {len(rows)} eligible titles")
            for r, cosine in zip(rows, scores):
                r["score"] = self.weight * structured(r, seed) + (
                    1 - self.weight
                ) * float(cosine)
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
                if ref and "id" in ref:
                    found = query(self.db, PROJECTION + " WHERE t.id=?", (ref["id"],))
                elif ref and ref.get("imdb_id"):
                    found = query(
                        self.db, PROJECTION + " WHERE t.imdb_id=?", (ref["imdb_id"],)
                    )
                    if not found and ref.get("available"):
                        found = [
                            {
                                "id": -1,
                                "title": ref.get("title") or "",
                                "year": ref.get("year"),
                                "genres": ",".join(ref.get("genres") or []),
                                "rating": None,
                                "language": None,
                                "overview": ref.get("overview") or "",
                            }
                        ]
                else:
                    found = []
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
        show_ratings = filters.min_rating is not None or bool(
            re.search(
                r"\b(rat(?:ing|ed|ings)|scores?|imdb|rotten tomatoes|metacritic|out of 10|/10)\b",
                message,
                re.IGNORECASE,
            )
        )
        return self.present(session, picks, include_ratings=show_ratings)

    def present(self, session, picks, include_ratings=False):
        session.remember(picks)
        lines = []
        if picks and picks[0].get("structured_only"):
            lines.append(
                "Story similarity is temporarily unavailable. I ranked these by catalog fields."
            )
        for i, row in enumerate(picks, 1):
            names = " and ".join(f"{c['title']} ({c['year']})" for c in row["comps"])
            reason = row.get("reason", "")
            meta = (
                f"{row['year']}, {row['rating']}/10"
                if include_ratings
                else f"{row['year']}"
            )
            lines.append(
                f"{i}. {row['title']} ({meta}) {reason}\n   Shares {row['comps'][0]['genre']} with {names}."
            )
        results = [
            {
                **(
                    r
                    if include_ratings
                    else {k: v for k, v in r.items() if k != "rating"}
                ),
                "score": p["score"],
                "comps": p["comps"],
            }
            for r, p in zip(session.results, picks)
        ]
        return AgentResult(
            "\n".join(lines) or "No eligible titles with two verified comparisons.",
            {"results": results},
        )


if __name__ == "__main__":
    with connect() as db:
        standalone(Recommend(db))

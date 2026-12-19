"""Render the aggregate rows directly to eliminate invented numerical claims."""

import re

from cineagent.agents.parser import Filters, offline
from cineagent.db.query_builder import where
from cineagent.db.store import connect, query

from .base import Agent, AgentResult, standalone


class Analytics(Agent):
    name = "analytics"
    description = "Compute catalog trends, win rates, and director rankings."

    def __init__(self, db):
        self.db = db

    def handle(self, message, session):
        s = message.lower()
        scoped = bool(re.search(r"\b(these|those|them|their|matching)\b", s))
        filters = session.filters if scoped else Filters()
        if not scoped:
            parsed = offline(
                re.sub(
                    r"by (genre|decade|director|category)|top \d+|average rating", "", s
                )
            )
            if parsed.filters:
                filters = parsed.filters
        predicate, args = where(filters)
        if "win rate" in s or "award" in s or "oscar" in s:
            label = "Share of nominations won by category (%)"
            source = "awards a"
            if filters.active():
                source += " JOIN titles t ON a.imdb_id=t.imdb_id"
            sql = (
                "SELECT category,100.0*avg(won) AS value,count(*) AS n FROM "
                + source
                + predicate
                + " GROUP BY category ORDER BY n DESC,category"
            )
        elif "director" in s:
            label = "Directors by mean title rating"
            match = re.search(r"(?:at least|minimum(?: of)?|min) (\d+)", s)
            args.append(int(match[1]) if match else 3)
            sql = (
                """SELECT p.name,avg(t.rating) AS value,count(t.rating) AS n
            FROM titles t JOIN credits c ON c.title_id=t.id JOIN people p ON p.id=c.person_id """
                + predicate
                + """
            AND c.role='director' GROUP BY p.id HAVING count(t.rating)>=? ORDER BY value DESC,p.id"""
            )
        elif "runtime" in s or "duration" in s:
            label = "Mean runtime in minutes by release decade"
            sql = (
                "SELECT year/10*10 AS decade,avg(runtime) AS value,count(runtime) AS n FROM titles t"
                + predicate
                + " AND year IS NOT NULL AND runtime IS NOT NULL GROUP BY decade ORDER BY decade"
            )
        elif "rating" in s:
            decade = "t.year/10*10 AS decade,"
            genre = "g.genre,"
            if "genre" not in s and "decade" in s:
                genre = ""
            if "decade" not in s and "genre" in s:
                decade = ""
            label = "Mean rating by " + (
                "genre and decade"
                if genre and decade
                else "genre" if genre else "decade"
            )
            group = (
                "genre,decade" if genre and decade else "genre" if genre else "decade"
            )
            join = " JOIN title_genres g ON t.id=g.title_id" if genre else ""
            sql = (
                "SELECT "
                + genre
                + decade
                + "avg(t.rating) AS value,count(t.rating) AS n FROM titles t"
                + join
                + predicate
                + " AND t.year IS NOT NULL AND t.rating IS NOT NULL GROUP BY "
                + group
                + " ORDER BY "
                + group
            )
        else:
            return AgentResult(
                "Do you want ratings, runtimes, directors or award win rates?"
            )
        limit = re.search(r"\btop (\d+)", s)
        rows = query(
            self.db, sql + " LIMIT ?", [*args, min(int(limit[1]), 50) if limit else 50]
        )
        if not rows:
            return AgentResult("No groups meet those constraints.", {"rows": []})
        lines = []
        for row in rows:
            key = " / ".join(str(v) for k, v in row.items() if k not in ("value", "n"))
            val = "N/A" if row["value"] is None else f"{row['value']:.2f}"
            lines.append(f"{key} — {val} (n={row['n']})")
        return AgentResult("\n".join([label, *lines]), {"rows": rows})


if __name__ == "__main__":
    with connect() as db:
        standalone(Analytics(db))

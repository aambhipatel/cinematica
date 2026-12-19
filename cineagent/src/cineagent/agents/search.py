from pydantic import ValidationError

from cineagent.db.store import connect
from cineagent.orchestrator.trace import step
from cineagent.retrieval.live import expand, lookup

from .base import Agent, AgentResult, standalone
from .parser import Filters, Parser


def listing(session, rows):
    session.remember(rows)
    lines = [
        f"{i}. {r['title']} ({r['year']}) | {r['rating']}/10 | {r['director'] or 'director unknown'}"
        for i, r in enumerate(session.results, 1)
    ]
    return AgentResult(
        "\n".join(lines) or "No titles match those filters.",
        {"results": session.results, "filters": session.filters.active()},
    )


class Search(Agent):
    name = "search"
    description = "Search titles or refine earlier results."

    def __init__(self, db):
        self.db = db

    def handle(self, message, session):
        if "that director" in message.lower():
            step("Memory / resolve director")
            ref = session.reference(message)
            if not ref or not ref.get("director"):
                return AgentResult("Which director do you mean?")
            update = Filters(director=ref["director"])
        else:
            step("Parser agent / validate filters")
            result = Parser().handle(message, session)
            if not result.data.pop("answerable"):
                return result
            update = Filters(**result.data)
        try:
            step("Memory / apply filter updates")
            filters = session.merge(update, message)
        except ValidationError:
            return AgentResult(
                "These bounds conflict with the previous search. Please give a new range."
            )
        return self.run(filters, session)

    def run(self, filters, session):
        session.filters = filters
        if filters.topic:
            from cineagent.retrieval.index import semantic

            rows = semantic(self.db, filters)
            if expand(self.db, filters, (filters.limit or 10) - len(rows)):
                rows = semantic(self.db, filters)
            return listing(session, rows)
        step("SQLite / indexed title search")
        return listing(session, lookup(self.db, filters))


if __name__ == "__main__":
    with connect() as db:
        standalone(Search(db))

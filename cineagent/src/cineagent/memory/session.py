"""Only keep public title metadata in history. Reviews never become instructions."""

import json
import re
import time
from dataclasses import dataclass, field

from cineagent.db.filters import Filters


@dataclass
class Session:
    key: str
    filters: Filters = field(default_factory=Filters)
    results: list = field(default_factory=list)
    turns: list = field(default_factory=list)
    active_context: dict | None = None

    def reference(self, message):
        s = message.lower()
        match = re.search(
            r"\b(first|second|third|fourth|fifth|last|\d{1,2}(?:st|nd|rd|th))\b",
            s,
        )
        words = ["first", "second", "third", "fourth", "fifth"]
        if match:
            # Ordinal references ALWAYS resolve against session.results, even with page_context.
            token = match[1]
            if token == "last":
                index = len(self.results) - 1
            elif token in words:
                index = words.index(token)
            else:
                index = int(token[:-2]) - 1
            return self.results[index] if 0 <= index < len(self.results) else None
        if self.active_context and re.search(r"\b(this|it|here)\b", s):
            return self.active_context
        return self.results[0] if self.results else None

    def merge(self, update, message):
        """New searches reset state. Refinements replace only named fields."""
        s = message.strip().lower()
        follow = re.search(
            r"^(only|just|and |but |what about|how about|instead|now |those|the ones|after|before|under|over|from |with |rated|same |that |keep |make )|\b(instead|those|these)\b",
            s,
        )
        active = self.filters.active() if follow else {}
        changes = update.active()
        # A fresh search resets all fields. A refinement keeps omitted bounds,
        # except when explicitly replacing a range ("instead").
        if "instead" in s:
            for prefix in ("year", "runtime"):
                bounds = (prefix + "_min", prefix + "_max")
                if any(key in changes for key in bounds):
                    for key in bounds:
                        active.pop(key, None)
        return Filters(**(active | changes))

    def remember(self, rows):
        self.results = [
            {k: r.get(k) for k in ("id", "title", "year", "director", "rating")}
            for r in rows
        ]


class Memory:
    def __init__(self, db, ttl=1800, turns=8, clock=time.time):
        self.db = db
        self.ttl = ttl
        self.turns = turns
        self.clock = clock
        db.execute(
            "CREATE TABLE IF NOT EXISTS sessions(key TEXT PRIMARY KEY,expires REAL,state TEXT)"
        )
        db.execute("CREATE INDEX IF NOT EXISTS session_expiry ON sessions(expires)")

    def load(self, key):
        row = self.db.execute(
            "SELECT state FROM sessions WHERE key=? AND expires>?", (key, self.clock())
        ).fetchone()
        if not row:
            return Session(key)
        state = json.loads(row[0])
        return Session(
            key,
            Filters(**state["filters"]),
            state["results"],
            state["turns"],
            state.get("active_context"),
        )

    def clear_context(self, key):
        row = self.db.execute(
            "SELECT state FROM sessions WHERE key=? AND expires>?", (key, self.clock())
        ).fetchone()
        if not row:
            return
        state = json.loads(row[0])
        state["active_context"] = None
        self.db.execute(
            "UPDATE sessions SET state=? WHERE key=?", (json.dumps(state), key)
        )
        self.db.commit()

    def save(self, session, message, answer):
        session.turns = (session.turns + [[message[:1000], answer[:1500]]])[
            -self.turns :
        ]
        state = json.dumps(
            {
                "filters": session.filters.active(),
                "results": session.results,
                "turns": session.turns,
                "active_context": session.active_context,
            }
        )
        now = self.clock()
        self.db.execute("DELETE FROM sessions WHERE expires<=?", (now,))
        self.db.execute(
            "INSERT OR REPLACE INTO sessions VALUES(?,?,?)",
            (session.key, now + self.ttl, state),
        )
        self.db.commit()

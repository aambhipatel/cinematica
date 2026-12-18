"""A session-owned, revision-bound outbox. No network delivery implementation."""

import re
import secrets

from cineagent.db.store import connect
from cineagent.safety.content import suspicious

from .base import Agent, AgentResult, standalone

HELP = "Use /draft, /edit ID new text, /approve ID or /send ID as separate commands."


class Email(Agent):
    name = "email"
    description = "Draft a watchlist and record approved sends locally."

    def __init__(self, db):
        self.db = db
        db.execute(
            """CREATE TABLE IF NOT EXISTS drafts(
        id TEXT PRIMARY KEY, owner TEXT NOT NULL, body TEXT NOT NULL,
        revision INTEGER NOT NULL DEFAULT 1, approved_revision INTEGER,
        sent INTEGER NOT NULL DEFAULT 0 CHECK(sent IN (0,1)),
        CHECK(sent=0 OR (approved_revision IS NOT NULL AND approved_revision=revision)))"""
        )
        db.execute("CREATE INDEX IF NOT EXISTS draft_owner ON drafts(owner,sent)")

    def draft(self, owner, body):
        if not body.strip() or suspicious(body):
            raise ValueError("Provide safe, nonempty draft text.")
        did = secrets.token_hex(8)
        with self.db:
            self.db.execute(
                "INSERT INTO drafts(id,owner,body) VALUES(?,?,?)", (did, owner, body)
            )
        return did

    def _change(self, sql, args):
        with self.db:
            if self.db.execute(sql, args).rowcount != 1:
                raise PermissionError(
                    "Draft missing, already sent, or not approved for this session and revision."
                )

    def edit(self, owner, did, body):
        if not body.strip() or suspicious(body):
            raise ValueError("Provide safe, nonempty draft text.")
        self._change(
            """UPDATE drafts SET body=?,revision=revision+1,approved_revision=NULL
            WHERE id=? AND owner=? AND sent=0""",
            (body, did, owner),
        )

    def approve(self, owner, did):
        self._change(
            """UPDATE drafts SET approved_revision=revision
            WHERE id=? AND owner=? AND sent=0""",
            (did, owner),
        )

    def send(self, owner, did):
        """One conditional update is both the approval check and mock delivery."""
        self._change(
            """UPDATE drafts SET sent=1
            WHERE id=? AND owner=? AND sent=0 AND approved_revision=revision""",
            (did, owner),
        )

    def handle(self, message, session):
        match = re.fullmatch(r"/(approve|send|edit) ([0-9a-f]{16})(?: (.+))?", message)
        try:
            if message in ("/draft", "email me the watchlist", "email me the results"):
                if not session.results:
                    return AgentResult("Search for titles first to build a watchlist.")
                body = "My watchlist\n" + "\n".join(
                    f"{row['title']} ({row['year']})" for row in session.results
                )
                did = self.draft(session.key, body)
                return AgentResult(
                    f"Draft {did}\n{body}\nApprove with /approve {did}",
                    {"draft_id": did},
                )
            if not match:
                return AgentResult(HELP)
            action, did, text = match.groups()
            if action == "edit" and text:
                self.edit(session.key, did, text)
                return AgentResult(f"Updated draft {did}. Approval cleared.\n{text}")
            if text or action == "edit":
                return AgentResult(HELP)
            if action == "approve":
                self.approve(session.key, did)
                return AgentResult(
                    f"Approved {did}. Use /send {did} for mock delivery."
                )
            self.send(session.key, did)
            return AgentResult(
                f"Recorded mock delivery of {did}. No email left this computer."
            )
        except (ValueError, PermissionError) as exc:
            return AgentResult(str(exc))


if __name__ == "__main__":
    with connect() as db:
        standalone(Email(db))

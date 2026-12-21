"""Local-first retrieval. The same exact SQLite filters always select the final rows."""

import hashlib
import os
import re
import sqlite3
import time
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from threading import Lock

import httpx

from cineagent.db.filters import Filters
from cineagent.db.query_builder import search
from cineagent.db.store import insert_title
from cineagent.llm import llm
from cineagent.orchestrator.trace import step
from cineagent.retrieval.index import SemanticUnavailable, queue_vectors, vectors
from cineagent.retrieval.providers import records
from cineagent.safety.content import suspicious


@dataclass
class CatalogTurn:
    enabled: bool
    added: int = 0


_turn = ContextVar("live_catalog", default=None)
_fetch_lock = Lock()


@contextmanager
def live_catalog(allow):
    """Keep permissions and the import count isolated between HTTP workers."""
    turn = CatalogTurn(allow)
    token = _turn.set(turn)
    try:
        yield turn
    finally:
        _turn.reset(token)


def enabled(db):
    turn = _turn.get()
    if (turn and not turn.enabled) or os.getenv("CINE_LIVE", "1") == "0":
        return False
    if not (os.getenv("TMDB_API_KEY") or os.getenv("OMDB_API_KEY")):
        return False
    # Synthetic titles use fabricated external IDs. Never mix the two catalogs.
    row = db.execute("SELECT value FROM metadata WHERE key='kind'").fetchone()
    return bool(row and row[0] == "real")


def title_filters(text, kind=None):
    """Accept a quoted name and an optional release year to distinguish remakes."""
    name = text.strip().rstrip("?.").strip()
    match = re.search(r"\s+\((\d{4})\)$", name)
    year = None
    if match:
        year = int(match[1])
        name = name[: match.start()]
    return Filters(title=name.strip('"“” '), type=kind, year_min=year, year_max=year)


def cache(db, record, f):
    fields, people, reviews = record
    imdb, _, kind, name, year, _, _, overview, *_ = fields
    if (
        not name
        or not overview
        or overview == "N/A"
        or suspicious(name)
        or suspicious(overview)
    ):
        return False
    if f.title and name.casefold() != f.title.casefold():
        return False
    if f.type and f.type != kind:
        return False
    if (f.year_min and (not year or year < f.year_min)) or (
        f.year_max and (not year or year > f.year_max)
    ):
        return False
    if imdb and not re.fullmatch(r"tt\d{7,10}", imdb):
        return False
    if imdb and db.execute("SELECT 1 FROM titles WHERE imdb_id=?", (imdb,)).fetchone():
        return False
    people = [p for p in people if p[1] and not suspicious(p[1])]
    reviews = {
        k: v
        for k, v in reviews.items()
        if v and not suspicious(k) and not suspicious(v)
    }
    # Mock vectors are cheap and deterministic. MiniLM can require a cold start.
    local = llm.backend() == "local"
    if not local:
        vectors(db, [overview])
    started = time.monotonic()
    with db:
        saved = bool(insert_title(db, fields, people, reviews))
    step(f"SQLite / title and credits write {(time.monotonic()-started)*1000:.1f} ms")
    if saved and local:
        try:
            queue_vectors(db, [overview])
        except SemanticUnavailable:
            step("Embeddings / queue unavailable, retry on demand")
    return saved


def expand(db, f, missing):
    """Try one bounded expansion per sparse search. Avoid repeating discovery on every turn."""
    if missing <= 0 or not enabled(db):
        return False
    if not f.title and (not os.getenv("TMDB_API_KEY") or f.award):
        return False
    if any(
        suspicious(v) or "@" in v or "://" in v
        for v in [
            f.title or "",
            f.director or "",
            *(f.people or []),
            f.language or "",
            f.country or "",
        ]
    ):
        return False
    deadline = time.monotonic() + 7
    if llm.active_deadline.get() is not None:
        deadline = min(deadline, llm.active_deadline.get() - 2)
    if deadline <= time.monotonic() or not _fetch_lock.acquire(
        timeout=max(0, deadline - time.monotonic())
    ):
        return False
    added = 0
    try:
        if f.title and search(db, f):
            return True
        key = (
            "discovery:"
            + hashlib.sha256(
                f.model_dump_json(exclude={"topic", "sort", "limit"}).encode()
            ).hexdigest()
        )
        if not f.title:
            previous = db.execute(
                "SELECT value FROM metadata WHERE key=?", (key,)
            ).fetchone()
            if previous and time.time() - float(previous[0]) < 3600:
                return False
        with httpx.Client(trust_env=False) as client:
            for record in records(db, client, f, deadline, min(4, missing)):
                if time.monotonic() >= deadline:
                    break
                if cache(db, record, f):
                    added += 1
                if added >= missing:
                    break
        if added and not f.title:
            with db:
                db.execute(
                    "INSERT OR REPLACE INTO metadata VALUES(?,?)",
                    (key, str(time.time())),
                )
    except (
        httpx.HTTPError,
        KeyError,
        TypeError,
        ValueError,
        AttributeError,
        OverflowError,
        sqlite3.Error,
        ImportError,
        OSError,
        RuntimeError,
    ):
        step("Catalog / live import unavailable, keeping local results")
    finally:
        _fetch_lock.release()
    if added:
        if turn := _turn.get():
            turn.added += added
        step(f"Catalog / saved titles ({added})")
    return bool(added)


def lookup(db, filters):
    rows = search(db, filters)
    if filters.title and rows:
        step("Catalog / local title hit")
        return rows
    # Several remakes can share a name. Return alternatives for disambiguation.
    missing = (3 if filters.title else filters.limit or 10) - len(rows)
    if expand(db, filters, missing):
        return search(db, filters)
    return rows


def named(db, text):
    try:
        filters = title_filters(text)
    except ValueError:
        return []
    return lookup(db, filters)

"""SQLite connections belong to a single unit of work, including on API threads."""

import os
import sqlite3
import time
from contextlib import contextmanager
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS titles(
 id INTEGER PRIMARY KEY, imdb_id TEXT UNIQUE, tmdb_id INTEGER,
 type TEXT CHECK(type IN ('movie','tv')), title TEXT COLLATE NOCASE,
 year INTEGER, runtime INTEGER, genres TEXT, overview TEXT, rating REAL,
 vote_count INTEGER, popularity REAL, language TEXT, country TEXT, UNIQUE(type,tmdb_id));
CREATE TABLE IF NOT EXISTS title_genres(
 title_id INTEGER REFERENCES titles,genre TEXT COLLATE NOCASE, PRIMARY KEY(title_id,genre));
CREATE INDEX IF NOT EXISTS genre_titles ON title_genres(genre,title_id);
CREATE TABLE IF NOT EXISTS people(id INTEGER PRIMARY KEY,name TEXT COLLATE NOCASE);
CREATE INDEX IF NOT EXISTS people_name ON people(name);
CREATE TABLE IF NOT EXISTS credits(title_id INTEGER REFERENCES titles,person_id INTEGER REFERENCES people,
 role TEXT,PRIMARY KEY(title_id,person_id,role));
CREATE INDEX IF NOT EXISTS person_titles ON credits(person_id,role,title_id);
CREATE INDEX IF NOT EXISTS role_titles ON credits(role,title_id,person_id);
CREATE TABLE IF NOT EXISTS awards(imdb_id TEXT,ceremony TEXT,category TEXT,year INTEGER,nominee TEXT,won INTEGER CHECK(won IN (0,1)),
 UNIQUE(imdb_id,ceremony,category,year,nominee));
CREATE INDEX IF NOT EXISTS award_titles ON awards(imdb_id,won);
CREATE INDEX IF NOT EXISTS award_status ON awards(won);
CREATE INDEX IF NOT EXISTS award_category ON awards(category);
CREATE INDEX IF NOT EXISTS award_year ON awards(year);
CREATE TABLE IF NOT EXISTS reviews_corpus(title_id INTEGER REFERENCES titles,source TEXT,text TEXT, PRIMARY KEY(title_id,source));
CREATE TABLE IF NOT EXISTS metadata(key TEXT PRIMARY KEY,value TEXT);
"""


@contextmanager
def connect(path=None):
    dest = Path(path or os.getenv("CINE_DB", "data/sample.db"))
    dest.parent.mkdir(exist_ok=True, parents=True)
    db = sqlite3.connect(dest, timeout=3)
    db.row_factory = sqlite3.Row
    try:
        db.execute("PRAGMA foreign_keys=ON")
        db.execute("PRAGMA journal_mode=WAL")
        with db:
            yield db
    finally:
        db.close()


def initialize(db, kind):
    db.executescript(SCHEMA)
    for column in (
        "type",
        "title",
        "tmdb_id",
        "year",
        "runtime",
        "rating",
        "language",
        "country",
        "popularity",
        "vote_count",
    ):
        db.execute(
            "CREATE INDEX IF NOT EXISTS idx_" + column + " ON titles(" + column + ")"
        )
    db.execute("INSERT OR IGNORE INTO metadata VALUES('kind',?)", (kind,))
    if db.execute("SELECT value FROM metadata WHERE key='kind'").fetchone()[0] != kind:
        raise ValueError("Please use separate sample and real database paths.")


def insert_title(db, fields, credits, reviews):
    """One transaction per batch keeps joins consistent after interruption."""
    row = db.execute(
        """INSERT OR IGNORE INTO titles(imdb_id,tmdb_id,type,title,year,runtime,genres,overview,rating,vote_count,popularity,language,country)
    VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?) RETURNING id""",
        fields,
    ).fetchone()
    if not row:
        return
    tid = row[0]
    db.executemany(
        "INSERT INTO title_genres VALUES(?,?)",
        [(tid, g) for g in set(fields[6].split(",")) if g],
    )
    db.executemany(
        "INSERT OR IGNORE INTO people VALUES(?,?)",
        [(pid, name) for pid, name, _ in credits],
    )
    db.executemany(
        "INSERT OR IGNORE INTO credits VALUES(?,?,?)",
        [(tid, pid, role) for pid, _, role in credits],
    )
    db.executemany(
        "INSERT OR IGNORE INTO reviews_corpus VALUES(?,?,?)",
        [(tid, s, t) for s, t in reviews.items() if t],
    )
    return tid


def query(db, sql, params=(), seconds=2):
    """Bound the VM and the visible result even for expensive aggregates."""
    deadline = time.monotonic() + seconds
    db.set_progress_handler(lambda: int(time.monotonic() >= deadline), 100)
    try:
        return [dict(r) for r in db.execute(sql, params).fetchmany(50)]
    finally:
        db.set_progress_handler(None, 0)

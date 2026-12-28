"""Report-only experiment. Run separately with python -m eval.ratings.

Only this experiment reads the optional real catalog. Copy catalog fields into
a temporary database, excluding conversations, drafts and credentials.
"""

import os
import sqlite3
import tempfile
from contextlib import closing, contextmanager
from pathlib import Path
from statistics import mean
from unittest.mock import patch

from cineagent.agents import recommend
from cineagent.db.filters import Filters
from cineagent.db.store import connect, initialize
from cineagent.llm import llm
from cineagent.retrieval.index import catalog, vectors

from .run import fixture

REAL = Path(__file__).resolve().parents[1] / "data" / "real.db"


@contextmanager
def catalog_copy(path):
    with (
        tempfile.TemporaryDirectory() as folder,
        connect(Path(folder) / "copy.db") as db,
    ):
        initialize(db, "real")
        with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as source:
            source.execute("BEGIN")
            for table in ("titles", "title_genres"):
                rows = source.execute("SELECT * FROM " + table)
                marks = ",".join("?" for _ in rows.description)
                db.executemany("INSERT INTO " + table + " VALUES (" + marks + ")", rows)
        db.commit()
        yield db


def without_rating(row, seed):
    """Remove the term and its denominator, preserving all remaining weights."""
    count = 2 + int(bool(row["year"] and seed["year"])) + int(bool(seed["language"]))
    rating = (row["rating"] or 0) / 10
    return (original(row, seed) * count - rating) / (count - 1)


original = recommend.structured


def compare(db, label):
    films = catalog(db, Filters(type="movie"))
    # Evenly spaced IDs, selected independently of rating and recommendation results.
    if len(films) < 20:
        raise ValueError("Need at least 20 eligible movies")
    seeds = [films[i * len(films) // 20] for i in range(20)]
    vectors(db, [row["overview"] for row in films])
    print(label, len(films), "eligible movies, seed IDs", [r["id"] for r in seeds])
    agent = recommend.Recommend(db, weight=0.6)
    filters = Filters(type="movie", limit=5)
    changes = order = 0
    retained = []
    for seed in seeds:

        def ids(seed):
            return [row["id"] for row in agent.rank(filters, seed)]

        before = ids(seed)
        with patch.object(recommend, "structured", without_rating):
            after = ids(seed)
        assert len(before) == len(after) == 5
        order += before != after
        changes += set(before) != set(after)
        retained.append(len(set(before) & set(after)))
        print("seed", seed["id"], "with", before, "without", after)
    print(
        label,
        "membership changes",
        changes,
        "/20, any ordering or membership change",
        order,
        "/20, mean retained",
        mean(retained),
    )


def main():
    # Offline cached weights only. Never download or call a model service.
    with patch.dict(
        os.environ, CINE_LIVE="0", MOCK_LLM="1", HF_HUB_OFFLINE="1", EMBEDDINGS="local"
    ):
        backend = "local" if llm.has_cached_model() else "mock"
        if backend == "local":
            llm.local_model(cached_only=True)
        print("Embedding backend", backend)
        with fixture() as db:
            os.environ["EMBEDDINGS"] = backend
            compare(db, "fixture")
        os.environ["EMBEDDINGS"] = backend
        if REAL.is_file():
            with catalog_copy(REAL) as db:
                compare(db, "real copy")
        else:
            print("No real catalog present")


if __name__ == "__main__":
    main()

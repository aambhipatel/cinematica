"""Content-address the expensive embeddings. Keep row IDs separate from hashes."""

import hashlib

import numpy as np

from cineagent.db.filters import Filters
from cineagent.db.query_builder import batches
from cineagent.llm import llm
from cineagent.orchestrator.trace import step
from cineagent.safety.content import suspicious

MODELS = {
    "mock": "hash-v1",
    "local": "all-MiniLM-L6-v2",
}


def vectors(db, texts):
    db.execute(
        "CREATE TABLE IF NOT EXISTS vectors(model TEXT,digest BLOB,vector BLOB,PRIMARY KEY(model,digest))"
    )
    backend = llm.backend()
    model = MODELS[backend]
    keys = [hashlib.sha256(t.encode()).digest() for t in texts]
    unique = dict(zip(keys, texts))
    cache = {}
    # Fetch several hashes per round trip. Only placeholder counts enter SQL.
    hashes = list(unique)
    for offset in range(0, len(hashes), 400):
        group = hashes[offset : offset + 400]
        marks = ",".join(["?"] * len(group))
        for key, blob in db.execute(
            "SELECT digest,vector FROM vectors WHERE model=? AND digest IN ("
            + marks
            + ")",
            [model, *group],
        ):
            cache[key] = np.frombuffer(blob, dtype=np.float32)
    missing = [key for key in unique if key not in cache]
    if missing:
        step(f"Embeddings / encode {len(missing)} uncached texts")
    for i in range(0, len(missing), 64):
        batch = missing[i : i + 64]
        encoded = llm.embed([unique[k] for k in batch], backend)
        cache.update(zip(batch, encoded, strict=True))
        db.executemany(
            "INSERT OR IGNORE INTO vectors VALUES(?,?,?)",
            [(model, k, cache[k].tobytes()) for k in batch],
        )
        db.commit()
    return np.stack([cache[k] for k in keys])


class Index:
    def __init__(self, db, rows, field="overview"):
        self.db = db
        self.rows = rows
        if rows:
            step("Vector index / read cached embeddings")
        self.matrix = vectors(db, [row[field] or "" for row in rows]) if rows else None

    def scores(self, text, *, reusable=False):
        if self.matrix is None:
            return np.array([])
        if reusable:
            # Only catalog text or fixed retrieval phrases qualify, never user queries.
            step("Vector index / look up reference embedding")
            vector = vectors(self.db, [text])[0]
        else:
            encoder = "MiniLM" if llm.backend() == "local" else "Offline vectors"
            step(f"{encoder} / encode request")
            vector = llm.embed([text])[0]
        step(f"Vector search / cosine similarity over {len(self.rows)} items")
        return np.einsum("ij,j->i", self.matrix, vector)

    def rank(self, text, k=5, *, reusable=False):
        scores = self.scores(text, reusable=reusable)
        return [
            (self.rows[i], float(scores[i]))
            for i in np.argsort(-scores, kind="stable")[: min(k, 50)]
        ]


def catalog(db, filters=None):
    step("SQLite / filter catalog and screen overviews")
    return [
        row
        for batch in batches(db, filters or Filters())
        for row in batch
        if row["overview"] and not suspicious(row["overview"])
    ]


def semantic(db, filters):
    return [
        row
        for row, score in Index(db, catalog(db, filters)).rank(
            filters.topic, filters.limit or 10
        )
        if score > 0
    ]

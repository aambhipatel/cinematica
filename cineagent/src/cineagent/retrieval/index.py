"""Content-address the expensive embeddings. Keep row IDs separate from hashes."""

import hashlib

import numpy as np

from cineagent.db.filters import Filters
from cineagent.db.query_builder import batches
from cineagent.llm import llm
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
    for key in unique:
        row = db.execute(
            "SELECT vector FROM vectors WHERE model=? AND digest=?", (model, key)
        ).fetchone()
        if row:
            cache[key] = np.frombuffer(row[0], dtype=np.float32)
    missing = [key for key in unique if key not in cache]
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
        self.rows = rows
        self.matrix = vectors(db, [row[field] or "" for row in rows]) if rows else None

    def scores(self, text):
        if self.matrix is None:
            return np.array([])
        return np.einsum("ij,j->i", self.matrix, llm.embed([text])[0])

    def rank(self, text, k=5):
        scores = self.scores(text)
        return [
            (self.rows[i], float(scores[i]))
            for i in np.argsort(-scores, kind="stable")[: min(k, 50)]
        ]


def catalog(db, filters=None):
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

"""Content-address the expensive embeddings. Keep row IDs separate from hashes."""

import hashlib
import logging
import time
from concurrent.futures import ThreadPoolExecutor
from threading import BoundedSemaphore

import numpy as np

from cineagent.db.filters import Filters
from cineagent.db.query_builder import batches
from cineagent.db.store import connect
from cineagent.llm import llm
from cineagent.orchestrator.trace import step
from cineagent.safety.content import suspicious

MODELS = {
    "mock": "hash-v1",
    "local": "all-MiniLM-L6-v2",
}


# Serialize CPU inference. Never give the worker a request connection or auth context.
_worker = ThreadPoolExecutor(max_workers=1, thread_name_prefix="catalog")
_slots = BoundedSemaphore(16)
_log = logging.getLogger("uvicorn.error.cineagent")
WAIT_SECONDS = 1.5


class SemanticUnavailable(Exception):
    """The request can still use SQL filters and verified comparisons."""


def submit(fn, *args):
    if not _slots.acquire(blocking=False):
        raise SemanticUnavailable("queue full")
    try:
        future = _worker.submit(fn, *args)
    except RuntimeError as exc:
        _slots.release()
        raise SemanticUnavailable("worker unavailable") from exc
    future.add_done_callback(lambda _: _slots.release())
    return future


def wait_for_embedding(future):
    # Reserve time for SQL comparisons and response serialization.
    remaining = llm.remaining_timeout(WAIT_SECONDS + 3) - 3
    if not llm.encoder_ready() or remaining <= 0:
        raise SemanticUnavailable("encoder warming up or deadline near")
    try:
        return future.result(timeout=remaining)
    except TimeoutError as exc:
        raise SemanticUnavailable("embedding wait timed out") from exc
    except Exception as exc:
        raise SemanticUnavailable("encoding failed") from exc


def _populate(path, texts):
    try:
        with connect(path) as db:
            return vectors(db, texts, backend="local")
    except Exception:
        _log.warning("MiniLM / indexing failed, missing vectors retry on demand")
        raise


def queue_vectors(db, texts):
    path = db.execute("PRAGMA database_list").fetchone()[2]
    if not path:
        raise SemanticUnavailable("no file-backed catalog")
    step(f"Embeddings / queue {len(texts)} texts")
    return submit(_populate, path, texts)


def vectors(db, texts, *, backend=None):
    db.execute(
        "CREATE TABLE IF NOT EXISTS vectors(model TEXT,digest BLOB,vector BLOB,PRIMARY KEY(model,digest))"
    )
    backend = backend or llm.backend()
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
    if missing and backend == "local" and llm.active_deadline.get() is not None:
        # Recheck the cache in the worker in case an earlier import is still indexing.
        encoded = wait_for_embedding(queue_vectors(db, [unique[k] for k in missing]))
        cache.update(zip(missing, encoded, strict=True))
        missing = []
    if missing:
        step(f"Embeddings / encode {len(missing)} uncached texts")
    for i in range(0, len(missing), 64):
        batch = missing[i : i + 64]
        encoded = llm.embed([unique[k] for k in batch], backend)
        cache.update(zip(batch, encoded, strict=True))
        start = time.monotonic()
        db.executemany(
            "INSERT OR IGNORE INTO vectors VALUES(?,?,?)",
            [(model, k, cache[k].tobytes()) for k in batch],
        )
        db.commit()
        if backend == "local":
            _log.info(
                "SQLite / wrote %d vectors in %.0f ms",
                len(batch),
                (time.monotonic() - start) * 1000,
            )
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
            if llm.backend() == "local" and llm.active_deadline.get() is not None:
                if not llm.encoder_ready():
                    raise SemanticUnavailable("encoder warming up")
                request = submit(llm.embed, [text], "local")
                try:
                    vector = wait_for_embedding(request)[0]
                finally:
                    request.cancel()
            else:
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

"""Offline controls isolate metadata and cache state from semantic relevance."""

import hashlib

import numpy as np
import pytest

from cineagent.agents.recommend import Recommend, comparisons, structured
from cineagent.db.filters import Filters
from cineagent.db.store import connect, initialize, insert_title
from cineagent.llm import llm
from cineagent.retrieval.index import Index, SemanticUnavailable, catalog, vectors


@pytest.fixture
def pair(tmp_path, monkeypatch):
    monkeypatch.setenv("CINE_LIVE", "0")
    monkeypatch.setenv("EMBEDDINGS", "mock")
    monkeypatch.setenv("STRUCTURED_WEIGHT", "0.6")
    # Three distinct cache keys, identical unit vectors, cosine exactly one.
    monkeypatch.setattr(
        llm,
        "embed",
        lambda texts, provider=None: np.tile(
            np.array([1, 0], dtype=np.float32), (len(texts), 1)
        ),
    )
    with connect(tmp_path / "pair.db") as db:
        initialize(db, "sample")
        for i, name in enumerate(
            ("Seed", "Complete", "Peer", "Comparison A", "Comparison B"), 1
        ):
            insert_title(
                db,
                (
                    None,
                    i,
                    "movie",
                    name,
                    2000,
                    100,
                    "drama",
                    name + " plot",
                    8.0,
                    100,
                    1,
                    "en",
                    "US",
                ),
                [],
                {},
            )
        db.commit()
        yield db


def test_sparse_language_only_does_not_outrank_complete(pair):
    seed, complete, sparse, *_ = catalog(pair)
    # Keep a usable overview to isolate missing structured metadata.
    sparse.update(
        year=None,
        genres="",
        rating=None,
        runtime=None,
        country=None,
        vote_count=None,
        popularity=None,
    )
    rows = [complete, sparse]
    similarities = Index(pair, rows).scores(seed["overview"], reusable=True)
    weight = Recommend(pair).weight
    scores = [
        weight * structured(row, seed) + (1 - weight) * float(sim)
        for row, sim in zip(rows, similarities, strict=True)
    ]
    print("Before comparisons", dict(zip(("complete", "sparse"), scores, strict=True)))
    assert scores[1] <= scores[0]
    assert scores == pytest.approx([0.97, 0.60])
    assert len(comparisons(pair, complete, seed["id"])) == 2
    assert comparisons(pair, sparse, seed["id"]) == []


@pytest.mark.parametrize("missing_id", [2, 3])
def test_missing_cache_entry_is_recomputed_without_a_ranking_advantage(
    pair, monkeypatch, missing_id
):
    seed, first, second, *_ = catalog(pair)
    agent = Recommend(pair)
    filters = Filters(limit=2)
    warm = agent.rank(filters, seed)
    missing = first if missing_id == 2 else second
    digest = hashlib.sha256(missing["overview"].encode()).digest()
    pair.execute("DELETE FROM vectors WHERE digest=?", (digest,))
    pair.commit()
    assert (
        pair.execute(
            "SELECT count(*) FROM vectors WHERE digest=?", (digest,)
        ).fetchone()[0]
        == 0
    )
    calls = []
    embed = llm.embed

    def record(texts, provider=None):
        calls.extend(texts)
        return embed(texts, provider)

    monkeypatch.setattr(llm, "embed", record)
    cold = agent.rank(filters, seed)
    print(
        "Missing ID",
        missing_id,
        "recomputed",
        calls,
        "scores",
        [(r["id"], r["score"]) for r in cold],
    )
    assert calls == [missing["overview"]]
    assert [r["id"] for r in cold] == [2, 3]
    assert cold == warm
    assert cold[0]["score"] == cold[1]["score"] == pytest.approx(0.97)
    assert (
        pair.execute(
            "SELECT count(*) FROM vectors WHERE digest=?", (digest,)
        ).fetchone()[0]
        == 1
    )


def test_unavailable_embedding_falls_back_for_entire_pool(pair, monkeypatch):
    seed, first, *_ = catalog(pair)
    vectors(pair, [seed["overview"], first["overview"]])

    def unavailable(*args):
        raise SemanticUnavailable("test timeout")

    monkeypatch.setattr(llm, "embed", unavailable)
    picks = Recommend(pair).rank(Filters(limit=2), seed)
    assert [row["id"] for row in picks] == [2, 3]
    assert all(
        row["structured_only"] and row["score"] == pytest.approx(0.95) for row in picks
    )
    print("Unavailable encoder, structured scores", [row["score"] for row in picks])

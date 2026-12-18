"""Time warm queries including tokenization/encoding but excluding index creation."""

from time import perf_counter

import numpy as np
from rank_bm25 import BM25Okapi

from cineagent.db.store import connect
from cineagent.llm.llm import backend, tokens
from cineagent.retrieval.index import Index, catalog
from scripts.seed_sample import seed

from .metrics import cases


def benchmark():
    with connect("data/benchmark.db") as db:
        seed(db, 10080)
        db.commit()
        rows = catalog(db)
        index = Index(db, rows)
        bm = BM25Okapi([tokens(r["overview"]) for r in rows])

        def keyword(q):
            scores = bm.get_scores(tokens(q))
            return [rows[i] for i in np.argsort(-scores, kind="stable")[:5]]

        def dense(q):
            return [row for row, _ in index.rank(q)]

        result = {"titles": len(rows), "backend": backend()}
        for name, rank in [("semantic", dense), ("BM25", keyword)]:
            rank("warm up")
            times = []
            scores = []
            for row in cases("relevance"):
                start = perf_counter()
                found = rank(row["query"])
                times.append((perf_counter() - start) * 1000)
                scores.append(
                    sum(r["title"].split()[0] == row["family"] for r in found) / 5
                )
            result[name] = {
                "P@5": float(np.mean(scores)),
                "mean_ms": float(np.mean(times)),
                "p95_ms": float(np.percentile(times, 95)),
            }
        return result


if __name__ == "__main__":
    print(benchmark())

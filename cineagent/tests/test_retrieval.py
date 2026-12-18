from cineagent.agents.search import Search
from cineagent.llm import llm
from cineagent.memory.session import Session
from cineagent.retrieval.index import Index, catalog
from evals.metrics import cases


def test_incremental(db, monkeypatch):
    assert len(cases("relevance")) >= 30
    rows = catalog(db)
    original = llm.embed
    seen = []

    def record(texts, provider):
        seen.extend(texts)
        return original(texts, provider)

    monkeypatch.setattr(llm, "embed", record)
    Index(db, rows)
    seen.clear()
    Index(db, rows)
    assert seen == []
    rows[0]["overview"] = "changed"
    Index(db, rows)
    assert seen == ["changed"]


def test_search(db):
    result = Search(db).handle("slow-burn space movies about isolation", Session("x"))
    assert result.data["results"][0]["title"].startswith("Orbit")


def test_no_remote_embeddings(monkeypatch):
    import pytest

    monkeypatch.delenv("EMBEDDINGS")
    monkeypatch.setenv("OPENAI_API_KEY", "fake")
    assert llm.backend() == "local"
    monkeypatch.setenv("EMBEDDINGS", "openai")
    with pytest.raises(ValueError):
        llm.embed(["never sent"])


def test_cached_recommendations_do_not_reload_encoder(db, monkeypatch):
    import pytest

    from cineagent.agents.knowledge import Knowledge
    from cineagent.agents.recommend import Recommend

    def ask():
        return [
            Recommend(db).handle("movies like Orbit 1", Session("a")).text,
            Knowledge(db).handle("Summarize Orbit 1", Session("a")).text,
        ]

    first = ask()
    monkeypatch.setattr(llm, "embed", lambda *a: pytest.fail("re-encoded cached text"))
    assert ask() == first

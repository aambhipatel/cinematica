from pathlib import Path

import pytest

from cineagent.channels.http import check_database
from cineagent.db.store import connect
from scripts.serve import prepare_catalog


def test_fresh_container_seeds_once_and_prefers_mounted_catalog(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("CINE_DB", raising=False)
    sample = prepare_catalog()
    with connect(sample) as db:
        assert db.execute("SELECT count(*) FROM titles").fetchone()[0] == 2000
    monkeypatch.setattr("scripts.serve.seed", lambda *_: pytest.fail("reseeded"))
    assert prepare_catalog() == sample
    Path("data").mkdir()
    real = Path("data/real.db")
    real.touch()
    assert prepare_catalog() == real
    monkeypatch.setenv("CINE_DB", "custom.db")
    assert prepare_catalog() == Path("custom.db")
    assert not Path("custom.db").exists()
    monkeypatch.setenv("CINE_DB", str(sample))
    assert check_database() == {"status": "ready"}


def test_empty_catalog_is_unready(tmp_path, monkeypatch):
    import sqlite3

    monkeypatch.setenv("CINE_DB", str(tmp_path / "empty.db"))
    with connect() as db:
        db.execute("CREATE TABLE titles(id INTEGER)")
    with pytest.raises(sqlite3.OperationalError, match="Empty catalog"):
        check_database()

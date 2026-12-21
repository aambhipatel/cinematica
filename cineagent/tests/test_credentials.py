import os

import pytest

from cineagent.llm import credentials


@pytest.mark.skipif(os.name != "nt", reason="Windows DPAPI")
def test_current_user_round_trip(tmp_path, monkeypatch):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    assert credentials.save("a", "client", "sub", "secret-refresh", "model")
    blob = credentials._path("a").read_bytes()
    assert b"secret-refresh" not in blob
    credentials._path("b").write_bytes(blob)
    assert credentials.load("b") is None
    assert credentials.load("a")["refresh"] == "secret-refresh"
    credentials.delete("a")
    assert credentials.load("a") is None


def test_missing_storage(monkeypatch):
    monkeypatch.delenv("LOCALAPPDATA", raising=False)
    assert not credentials.save("a", "client", "sub", "secret-refresh", None)
    assert credentials.load("a") is None

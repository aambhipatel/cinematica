from cineagent.channels.cli import demonstration, loop
from cineagent.orchestrator.router import Orchestrator


def test_loop(db, monkeypatch, capsys):
    bot = Orchestrator(db)
    messages = iter(["/help", "top 2 movies", "only after 2000", "/draft", "/quit"])
    monkeypatch.setattr("builtins.input", lambda _: next(messages))
    loop(bot, "user")
    assert "My watchlist" in capsys.readouterr().out
    assert bot.memory.load("user").filters.year_min == 2001
    assert db.execute("SELECT sent FROM drafts").fetchone()[0] == 0


def test_demo(db, capsys):
    demonstration(Orchestrator(db), "demo")
    transcript = capsys.readouterr().out
    assert "Recorded mock delivery" in transcript and "not approved" in transcript
    assert "[1:review:0]" in transcript
    assert db.execute("SELECT sum(sent) FROM drafts").fetchone()[0] == 1

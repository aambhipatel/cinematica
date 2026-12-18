import pytest

from cineagent.agents.email import Email
from cineagent.memory.session import Session


def test_direct_send_and_edit(db):
    mail = Email(db)
    did = mail.draft("alice", "first")
    with pytest.raises(PermissionError):
        mail.send("alice", did)
    mail.approve("alice", did)
    mail.edit("alice", did, "new version")
    with pytest.raises(PermissionError):
        mail.send("alice", did)
    mail.approve("alice", did)
    mail.send("alice", did)
    with pytest.raises(PermissionError):
        mail.send("alice", did)
    with pytest.raises(PermissionError):
        mail.edit("alice", did, "third")
    assert tuple(
        db.execute("SELECT body,revision,approved_revision,sent FROM drafts").fetchone()
    ) == ("new version", 2, 2, 1)


def test_scoped_approval(db):
    mail = Email(db)
    first = mail.draft("alice", "A")
    second = mail.draft("alice", "B")
    with pytest.raises(PermissionError):
        mail.approve("bob", first)
    mail.approve("alice", first)
    with pytest.raises(PermissionError):
        mail.send("bob", first)
    with pytest.raises(PermissionError):
        mail.send("alice", second)


def test_compound_commands_refused(db):
    mail = Email(db)
    s = Session("alice")
    s.remember([{"title": "Orbit 1", "year": 2002}])
    did = mail.handle("/draft", s).data["draft_id"]
    mail.handle(f"/approve {did} /send {did}", s)
    mail.handle(f"/approve {did}\n/send {did}", s)
    with pytest.raises(PermissionError):
        mail.send("alice", did)

"""Local desktop logins. Only the proxy-issued session can use its plan."""

import os
import time
from contextlib import contextmanager
from dataclasses import dataclass, field
from threading import Event, Lock, Thread

from cineagent.llm import llm, signin


@dataclass
class Login:
    cancelled: Event = field(default_factory=Event)
    state: str = "pending"
    plan: signin.Plan | None = None
    models: list = field(default_factory=list)
    touched: float = field(default_factory=time.monotonic)


sessions = {}
guard = Lock()
browser = Lock()


def enabled():
    return os.getenv("CINE_LOCAL_LOGIN") == "1" and bool(os.getenv("AGENT_TOKEN"))


def authenticate(owner, login):
    """The browser callback may take minutes. Never hold an HTTP request open."""
    plan = None
    try:
        with browser:
            plan = signin.sign_in(interactive=False, cancelled=login.cancelled)
        models = llm.models(plan)
        with guard:
            if sessions.get(owner) is login:
                login.plan, login.models, login.state = plan, models, "connected"
                plan = None
    except Exception:  # noqa: BLE001 - keep provider details off the worker stderr
        # OAuth exceptions can include credentials or callback parameters.
        with guard:
            login.state = "failed"
    finally:
        if plan:
            plan.logout()


def disconnect(owner):
    with guard:
        login = sessions.pop(owner, None)
    if login:
        login.cancelled.set()
        if login.plan:
            login.plan.logout()


def status(owner, action):
    if not enabled():
        return {"state": "disabled"}
    if action == "logout":
        disconnect(owner)
    with guard:
        login = sessions.get(owner)
        if action == "login" and (not login or login.state == "failed"):
            if any(item.state == "pending" for item in sessions.values()):
                return {"state": "busy"}
            login = sessions[owner] = Login()
            Thread(target=authenticate, args=(owner, login), daemon=True).start()
        if not login:
            return {"state": "offline"}
        login.touched = time.monotonic()
        return {"state": login.state, "models": login.models}


def expire():
    with guard:
        stale = [k for k, v in sessions.items() if time.monotonic() - v.touched > 1800]
        for key in stale:
            sessions.pop(key)


@contextmanager
def selected(owner, model):
    """An expired login must never redirect a paid request to an API key."""
    if model == "offline" or (enabled() and not model):
        token = llm.offline.set(True)
        try:
            yield
        finally:
            llm.offline.reset(token)
    elif model:
        with guard:
            login = sessions.get(owner)
            if (
                not enabled()
                or not login
                or not login.plan
                or model not in dict(login.models)
            ):
                raise signin.PlanError("Sign in again or select offline mode.")
            login.touched = time.monotonic()
            login.plan.model = model
        with llm.plan_session(login.plan):
            yield
    else:
        yield

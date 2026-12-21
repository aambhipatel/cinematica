"""Local desktop logins keyed separately from conversation history."""

import os
import time
from contextlib import contextmanager
from dataclasses import dataclass, field
from threading import Event, Lock, Thread

from cineagent.llm import credentials, llm, signin


@dataclass
class Login:
    cancelled: Event = field(default_factory=Event)
    state: str = "pending"
    plan: signin.Plan | None = None
    touched: float = field(default_factory=time.monotonic)
    remember: bool = False


sessions = {}
guard = Lock()
browser = Lock()


def enabled():
    return os.getenv("CINE_LOCAL_LOGIN") == "1" and bool(os.getenv("AGENT_TOKEN"))


def authenticate(owner, login):
    """Publish only complete logins. A failed restore must never revoke a valid grant."""
    restoring = login.state == "restoring"
    plan = login.plan
    try:
        if not restoring:
            with browser:
                plan = signin.sign_in(interactive=False, cancelled=login.cancelled)
        llm.configure_plan(plan)
        with guard:
            if sessions.get(owner) is login:
                if login.remember and not restoring:
                    plan.persist(owner)
                if restoring:
                    signin.auth_event("Session restored successfully")
                elif login.remember and not plan.owner:
                    signin.auth_event(
                        "Secure storage unavailable. Temporary login only."
                    )
                login.plan, login.state = plan, "connected"
                plan = None
    except signin.InvalidGrant:
        with guard:
            login.state = "expired"
    except Exception:  # noqa: BLE001 - Provider exceptions may contain secrets.
        with guard:
            signin.auth_event(
                "Restore unavailable. Local rules ready."
                if restoring
                else "Login failed"
            )
            login.state = "unavailable" if restoring else "failed"
    finally:
        if plan and not restoring:
            plan.logout()


def disconnect(owner):
    with guard:
        login = sessions.get(owner)
        if login:
            login.cancelled.set()
            login.state = "closing"
        plan = login.plan if login else None
        if not plan and (record := credentials.load(owner)):
            plan = signin.Plan.restored(owner, record)
    if plan:
        plan.logout()
        signin.auth_event("Signed out locally")
    elif owner.startswith("browser:") and os.name == "nt" and os.getenv("LOCALAPPDATA"):
        credentials.delete(owner)
    with guard:
        sessions.pop(owner, None)


def status(owner, action, remember=False):
    if not enabled():
        return {"state": "disabled"}
    if action == "logout":
        disconnect(owner)
        return {"state": "offline"}
    with guard:
        login = sessions.get(owner)
        if action == "login" and (not login or login.state in ("failed", "expired")):
            if any(item.state == "pending" for item in sessions.values()):
                return {"state": "busy"}
            login = sessions[owner] = Login(remember=remember)
            Thread(target=authenticate, args=(owner, login), daemon=True).start()
        if not login:
            record = credentials.load(owner)
            if not record:
                return {"state": "offline"}
            signin.auth_event("Saved credentials detected")
            login = sessions[owner] = Login(
                state="new", plan=signin.Plan.restored(owner, record), remember=True
            )
        if login.state == "new" or (login.state == "unavailable" and action == "retry"):
            login.state = "restoring"
            Thread(target=authenticate, args=(owner, login), daemon=True).start()
            return {"state": "restoring"}
        login.touched = time.monotonic()
        result = {"state": login.state}
        if login.state == "connected" and login.remember:
            result["remembered"] = bool(login.plan.owner)
        return result


def expire():
    with guard:
        stale = [
            k
            for k, v in sessions.items()
            if time.monotonic() - v.touched > 1800
            and v.state not in ("pending", "restoring", "closing")
        ]
        for key in stale:
            sessions.pop(key)


@contextmanager
def selected(owner, chatgpt):
    """An expired login must never redirect a paid request to an API key."""
    if chatgpt is False or (enabled() and not chatgpt):
        token = llm.offline.set(True)
        try:
            yield
        finally:
            llm.offline.reset(token)
    elif chatgpt:
        with guard:
            login = sessions.get(owner)
            if (
                not enabled()
                or not login
                or login.state != "connected"
                or not login.plan
            ):
                raise signin.PlanError("Please reconnect to ChatGPT.")
            login.touched = time.monotonic()
        try:
            with llm.plan_session(login.plan):
                yield
        except signin.InvalidGrant:
            with guard:
                login.state = "expired"
            raise
    else:
        yield

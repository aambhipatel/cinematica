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
    models: list = field(default_factory=list)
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
        models = llm.models(plan)
        with guard:
            if sessions.get(owner) is login:
                if login.remember and not restoring:
                    plan.select(models[0][0])
                    plan.persist(owner)
                if restoring:
                    signin.auth_event("Session restored successfully")
                    if plan.model in dict(models) or plan.model == "offline":
                        signin.auth_event("Previous model selection restored")
                    else:
                        plan.select("offline")
                        signin.auth_event(
                            "Previous model unavailable. Using local rules."
                        )
                elif login.remember and not plan.owner:
                    signin.auth_event(
                        "Secure storage unavailable. Temporary login only."
                    )
                login.plan, login.models, login.state = plan, models, "connected"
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


def status(owner, action, remember=False, model=None):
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
        result = {"state": login.state, "models": login.models}
        if login.state == "connected":
            if action == "select" and (
                model == "offline" or model in dict(login.models)
            ):
                login.plan.select(model)
            if login.remember:
                result.update(remembered=bool(login.plan.owner), model=login.plan.model)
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
                or login.state != "connected"
                or not login.plan
                or model not in dict(login.models)
            ):
                raise signin.PlanError("Sign in again or select offline mode.")
            login.touched = time.monotonic()
            if login.remember:
                login.plan.select(model)
            else:
                login.plan.model = model
        try:
            with llm.plan_session(login.plan):
                yield
        except signin.InvalidGrant:
            with guard:
                login.state = "expired"
            raise
    else:
        yield

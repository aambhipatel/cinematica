"""Loopback transport for the existing agents. Only the Node proxy supplies session IDs."""

import asyncio
import json
import logging
import os
import secrets
import sqlite3
import time
from contextlib import asynccontextmanager
from pathlib import Path
from threading import Lock
from typing import Literal
from uuid import uuid4

import uvicorn
from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field
from starlette.exceptions import HTTPException

from cineagent import __version__
from cineagent.channels import accounts
from cineagent.db.store import connect
from cineagent.llm import llm
from cineagent.llm.signin import PlanError
from cineagent.orchestrator.router import Orchestrator
from cineagent.orchestrator.trace import chat_text, timeline
from cineagent.retrieval import live
from cineagent.retrieval.index import SemanticUnavailable

log = logging.getLogger("uvicorn.error.cineagent")
TIMEOUT = float(
    os.getenv("FASTAPI_HANDLER_TIMEOUT_S", os.getenv("AGENT_TIMEOUT_SECONDS", "60"))
)
LLM_RETRY_BUDGET = float(os.getenv("LLM_RETRY_BUDGET_S", "20"))
PROXY_TIMEOUT_S = float(os.getenv("AGENT_PROXY_TIMEOUT_MS", "65000")) / 1000.0


def check_timeout_ordering():
    if not (LLM_RETRY_BUDGET < TIMEOUT < PROXY_TIMEOUT_S):
        log.warning(
            json.dumps(
                {
                    "event": "timeout_ordering_warning",
                    "llm_retry_budget_s": LLM_RETRY_BUDGET,
                    "fastapi_handler_timeout_s": TIMEOUT,
                    "agent_proxy_timeout_s": PROXY_TIMEOUT_S,
                }
            )
        )


@asynccontextmanager
async def lifespan(app: FastAPI):
    check_timeout_ordering()
    if os.getenv("CINE_TRACE") == "1":
        log.info("[CineAgent] Starting service...")
        mode = "offline mock" if llm.uses_mock() else "API provider"
        if accounts.enabled():
            mode = "offline until ChatGPT sign-in"
        log.info("CineAgent web | %s | live routing trace enabled", mode)
    llm.warm_up()

    # Requests drain via Uvicorn's --timeout-graceful-shutdown; SQLite connections
    # open and close per request under WAL mode.
    async def cleanup():
        while True:
            await asyncio.sleep(60)
            accounts.expire()

    task = asyncio.create_task(cleanup())
    if os.getenv("CINE_TRACE") == "1":
        log.info("[CineAgent] Ready")
    try:
        yield
    finally:
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)


app = FastAPI(
    title="CineAgent",
    version=__version__,
    docs_url=None,
    redoc_url=None,
    openapi_url=None,
    lifespan=lifespan,
)
# Keep a bounded set of locks so concurrent turns can't overwrite the same history.
locks = [Lock() for _ in range(64)]


class SessionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    session_id: str = Field(pattern=r"^[a-zA-Z0-9_-]{1,128}$")


class PageContext(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    imdb_id: str = Field(pattern=r"^tt\d{7,10}$")
    type: Literal["movie", "series"]
    available: bool = True
    title: str | None = Field(default=None, max_length=150)
    year: int | None = Field(default=None, ge=1888, le=2100)
    genres: list[str] = Field(default_factory=list, max_length=10)
    director: str | None = Field(default=None, max_length=120)
    overview: str | None = Field(default=None, max_length=400)


class BrowserRequest(SessionRequest):
    browser_id: str | None = Field(None, pattern=r"^[a-f0-9]{64}$")


class Chat(BrowserRequest):
    live: bool | None = None
    chatgpt: bool | None = None
    message: str = Field(min_length=1, max_length=1000, pattern=r"\S")
    page_context: PageContext | None = None


class Account(BrowserRequest):
    action: Literal["login", "status", "logout", "retry"]
    remember: bool = False


class Draft(SessionRequest):
    body: str | None = Field(None, min_length=1, max_length=5000, pattern=r"\S")


class DraftAction(SessionRequest):
    draft_id: str = Field(pattern=r"^[0-9a-f]{16}$")
    revision: int | None = Field(None, ge=1)


class Edit(DraftAction):
    body: str = Field(min_length=1, max_length=5000, pattern=r"\S")


def error(status, code, message):
    return JSONResponse(
        {"error": {"code": code, "message": message}}, status_code=status
    )


@app.exception_handler(RequestValidationError)
async def invalid_request(request, exc):
    # FastAPI's default validation details echo rejected inputs.
    return error(422, "INVALID_REQUEST", "Check the request fields and length limits.")


@app.exception_handler(HTTPException)
async def http_error(request, exc):
    return error(exc.status_code, "HTTP_ERROR", "Request not supported.")


@app.exception_handler(TimeoutError)
async def timeout_error(request, exc):
    return error(504, "TIMEOUT", "Assistant request timed out.")


@app.middleware("http")
async def boundary(request: Request, call_next):
    started = time.monotonic()
    request_id = uuid4().hex
    request.state.request_id = request_id
    request.state.deadline = started + TIMEOUT
    # Authenticates the Express -> FastAPI hop only; the browser never sees this token.
    agent_token = os.getenv("AGENT_TOKEN", "")
    if agent_token and request.url.path not in {"/healthz", "/readyz"}:
        supplied = request.headers.get("x-agent-token", "")
        if not secrets.compare_digest(supplied, agent_token):
            response = error(401, "UNAUTHORIZED", "Unauthorized.")
            response.headers["X-Request-ID"] = request_id
            response.headers["Cache-Control"] = "no-store"
            elapsed = round((time.monotonic() - started) * 1000, 1)
            log.info(json.dumps({"request_id": request_id, "duration_ms": elapsed}))
            return response
    try:
        async with asyncio.timeout(TIMEOUT):
            response = await call_next(request)
    except TimeoutError:
        log.warning("Request %s / handler timeout after %.1fs", request_id[:8], TIMEOUT)
        response = error(504, "TIMEOUT", "Assistant request timed out.")
    except sqlite3.Error:
        response = error(503, "DATABASE_UNAVAILABLE", "Assistant database unavailable.")
    except Exception:  # noqa: BLE001 - never expose provider errors or request text
        response = error(500, "ASSISTANT_ERROR", "Assistant request failed.")
    response.headers["X-Request-ID"] = request_id
    response.headers["Cache-Control"] = "no-store"
    elapsed = round((time.monotonic() - started) * 1000, 1)
    log.info(json.dumps({"request_id": request_id, "duration_ms": elapsed}))
    return response


def catalog_path():
    default = "data/real.db" if Path("data/real.db").is_file() else "data/sample.db"
    path = Path(os.getenv("CINE_DB") or default)
    if not path.is_file():
        raise sqlite3.OperationalError("Missing catalog")
    return path


@app.get("/healthz")
async def health():
    return {"status": "ok"}


def check_database():
    with connect(catalog_path()) as db:
        if db.execute("SELECT id FROM titles LIMIT 1").fetchone() is None:
            raise sqlite3.OperationalError("Empty catalog")
    return {"status": "ready"}


@app.get("/readyz")
async def ready():
    status = await asyncio.to_thread(check_database)
    return {**status, "encoder_ready": llm.encoder_ready()}


def draft_state(db, owner, did):
    row = db.execute(
        """SELECT id AS draft_id,body,revision,approved_revision,sent
           FROM drafts WHERE id=? AND owner=?""",
        (did, owner),
    ).fetchone()
    if row is None:
        raise PermissionError
    return {
        "draft_id": did,
        "body": row["body"],
        "revision": row["revision"],
        "approved": row["revision"] == row["approved_revision"],
        "sent": bool(row["sent"]),
    }


def chat_reply(db, bot, owner, payload):
    ctx = payload.page_context.model_dump() if payload.page_context else None
    answer = bot.chat(payload.message, owner, page_context=ctx)
    data = answer.data
    results = data.get("results", [])
    for item in results:
        row = db.execute(
            "SELECT imdb_id FROM titles WHERE id=?", (item["id"],)
        ).fetchone()
        item["imdb_id"] = row[0] if row else None
    citations = []
    if cid := data.get("citation"):
        row = db.execute(
            "SELECT title FROM titles WHERE id=?", (cid.split(":", 1)[0],)
        ).fetchone()
        citations.append(
            {"chunk_id": cid, "title": row[0] if row else None, "quote": data["quote"]}
        )
    reply = {
        "reply": answer.text,
        "results": results,
        "citations": citations,
        "needs_clarification": data.get("route") == "unclear",
    }
    if did := data.get("draft_id"):
        reply["pending_draft"] = draft_state(db, owner, did)
    return reply


def mail_action(db, bot, owner, action, payload):
    """All state changes go through Email, including direct HTTP sends."""
    mail = bot.email
    if action == "draft":
        if payload.body is None:
            result = mail.handle("/draft", bot.memory.load(owner))
            if not (did := result.data.get("draft_id")):
                return error(409, "NO_WATCHLIST", "Search for titles before drafting.")
        else:
            did = mail.draft(owner, payload.body)
    else:
        did = payload.draft_id
        # The per-session lock also covers this check against a stale browser tab.
        if (
            payload.revision is not None
            and draft_state(db, owner, did)["revision"] != payload.revision
        ):
            raise PermissionError
        if action == "edit":
            mail.edit(owner, did, payload.body)
        elif action == "approve":
            mail.approve(owner, did)
        elif action == "send":
            mail.send(owner, did)
        else:
            raise ValueError
    return draft_state(db, owner, did)


def dispatch(action, payload, deadline):
    """Create, use and close SQLite on one worker. Keep browser and CLI owners separate."""
    owner = "web:" + payload.session_id
    browser_id = getattr(payload, "browser_id", None)
    account_owner = "browser:" + browser_id if browser_id else owner
    lock = locks[hash(owner) % len(locks)]
    if not lock.acquire(timeout=max(0, deadline - time.monotonic())):
        raise TimeoutError
    token = llm.active_deadline.set(deadline)
    try:
        if action == "account":
            return accounts.status(
                account_owner,
                payload.action,
                payload.remember and bool(browser_id),
            )
        with connect(catalog_path()) as db:
            bot = Orchestrator(db)
            if time.monotonic() >= deadline:
                raise TimeoutError
            if action == "chat":
                use_catalog = (
                    payload.live
                    if payload.live is not None
                    else payload.chatgpt is not False
                )
                try:
                    with (
                        live.live_catalog(use_catalog) as turn,
                        accounts.selected(account_owner, payload.chatgpt),
                    ):
                        # Never persist slash commands, email drafts or approval data.
                        trace_chat = (
                            not payload.message.lstrip()
                            .lower()
                            .startswith(("/", "email ", "send ", "draft "))
                        )
                        if trace_chat:
                            chat_text("USER", payload.message, llm.active_plan.get())
                        reply = chat_reply(db, bot, owner, payload)
                        if (
                            trace_chat
                            and "pending_draft" not in reply
                            and reply.get("reply")
                        ):
                            chat_text(
                                "ASSISTANT", reply["reply"], llm.active_plan.get()
                            )
                        if turn.added:
                            reply["catalog_added"] = turn.added
                        return reply
                except SemanticUnavailable:
                    return {
                        "reply": "Semantic search is temporarily unavailable. Try a title or genre search, or retry shortly.",
                        "results": [],
                        "citations": [],
                        "needs_clarification": False,
                    }
                except PlanError:
                    return error(
                        409,
                        "PLAN_ERROR",
                        "Check ChatGPT access, sign in again or sign out for local rules.",
                    )
            if action == "clear":
                db.execute("DELETE FROM sessions WHERE key=?", (owner,))
                db.execute("DELETE FROM drafts WHERE owner=? AND sent=0", (owner,))
                return {"cleared": True}
            if action == "clear_context":
                bot.memory.clear_context(owner)
                return {"cleared": True}
            try:
                return mail_action(db, bot, owner, action, payload)
            except PermissionError:
                return error(
                    409, "DRAFT_CONFLICT", "Draft unavailable or approval required."
                )
            except ValueError:
                return error(422, "INVALID_DRAFT", "Check the draft text.")
    finally:
        llm.active_deadline.reset(token)
        lock.release()


@app.post("/account")
async def account(payload: Account, request: Request):
    return await asyncio.to_thread(dispatch, "account", payload, request.state.deadline)


@app.post("/session/clear")
async def clear(payload: SessionRequest, request: Request):
    return await asyncio.to_thread(dispatch, "clear", payload, request.state.deadline)


@app.post("/context/clear")
async def clear_context(payload: SessionRequest, request: Request):
    return await asyncio.to_thread(
        dispatch, "clear_context", payload, request.state.deadline
    )


@app.post("/chat")
async def chat(payload: Chat, request: Request):
    # to_thread carries this request's trace sink into the orchestrator worker.
    with timeline(os.getenv("CINE_TRACE") == "1", request_id=request.state.request_id):
        return await asyncio.to_thread(
            dispatch, "chat", payload, request.state.deadline
        )


@app.post("/email/draft")
async def draft(payload: Draft, request: Request):
    return await asyncio.to_thread(dispatch, "draft", payload, request.state.deadline)


@app.post("/email/approve")
async def approve(payload: DraftAction, request: Request):
    return await asyncio.to_thread(dispatch, "approve", payload, request.state.deadline)


@app.post("/email/edit")
async def edit(payload: Edit, request: Request):
    return await asyncio.to_thread(dispatch, "edit", payload, request.state.deadline)


@app.post("/email/send")
async def send(payload: DraftAction, request: Request):
    return await asyncio.to_thread(dispatch, "send", payload, request.state.deadline)


if __name__ == "__main__":
    uvicorn.run(
        app,
        host="127.0.0.1",
        port=8001,
        access_log=False,
        timeout_graceful_shutdown=10,
    )

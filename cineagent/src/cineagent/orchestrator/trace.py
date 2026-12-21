"""Live execution events. Content is opt-in at the local development boundary."""

import json
import logging
import os
import re
import sys
from contextlib import contextmanager
from contextvars import ContextVar
from logging.handlers import RotatingFileHandler
from pathlib import Path
from threading import Lock
from time import perf_counter

_sink = ContextVar("cineagent_trace", default=None)


_verbose = ContextVar("cineagent_verbose", default=False)
_file_lock = Lock()
_file = None


class DebugFile(RotatingFileHandler):
    """Never let a disk error dump a chat record to stderr."""

    def handleError(self, record):
        print("CineAgent / debug log write failed", file=sys.stderr)


def _write_debug(text):
    """Share one rotating handler across concurrent web requests."""
    global _file
    with _file_lock:
        if _file is None:
            local = os.getenv("LOCALAPPDATA")
            folder = (Path(local) / "CineAgent" if local else Path.cwd()) / "logs"
            try:
                folder.mkdir(mode=0o700, parents=True, exist_ok=True)
                _file = DebugFile(
                    folder / "debug.log",
                    maxBytes=2 * 1024 * 1024,
                    backupCount=2,
                    encoding="utf-8",
                )
                _file.setFormatter(logging.Formatter("%(asctime)s %(message)s"))
            except OSError:
                print("CineAgent / debug log unavailable", file=sys.stderr)
                return
        _file.handle(
            logging.LogRecord("cineagent", logging.INFO, "", 0, text, (), None)
        )


_PRIVATE_FIELD = re.compile(
    r"token|password|secret|api[_-]?key|authorization|cookie|email|phone|address|session_id|draft|recipient",
    re.IGNORECASE,
)
_PRIVATE_TEXT = re.compile(
    r"(?<![\w.+-])[\w.+-]+@[\w.-]+\.[a-zA-Z]{2,}"
    r"|\bBearer\s+\S+|\bsk-[\w-]{8,}"
    r"|\beyJ[\w-]+\.[\w-]+\.[\w-]+"
    r"|\b(?:\w+[_-])?(?:api[_ -]?key|password|secret|token|cookie|authorization)[\"']?\s*(?:[:=]|is\b)\s*(?:Bearer\s+)?\S+"
    r"|\b\d{3}-\d{2}-\d{4}\b"
    r"|(?<!\w)\+?(?:\d[ .()\-]*){9,15}\d(?!\w)",
    re.IGNORECASE,
)


def _clean(value, secrets):
    if isinstance(value, dict):
        return {
            _clean(k, secrets): (
                "[redacted]" if _PRIVATE_FIELD.search(k) else _clean(v, secrets)
            )
            for k, v in value.items()
        }
    if isinstance(value, list):
        return [_clean(item, secrets) for item in value]
    if not isinstance(value, str):
        return value
    for secret in secrets:
        if secret:
            value = value.replace(secret, "[redacted]")
    # Stored overviews and generated answers must never control the terminal.
    value = "".join(ch for ch in value if ch.isprintable() or ch in "\n\t")
    return _PRIVATE_TEXT.sub("[redacted]", value)


def _pretty(text, secrets):
    try:
        value = json.loads(text)
    except ValueError:
        return _clean(text, secrets)
    return json.dumps(_clean(value, secrets), ensure_ascii=False, indent=2)


def _detail(title, text, color, plan=None):
    """Only render selected text fields. Never dump HTTP headers or error bodies."""
    secrets = [plan.access, plan.refresh] if plan else []
    secrets.extend(
        value
        for key, value in os.environ.items()
        if key.endswith(("_TOKEN", "_API_KEY", "_SECRET", "_PASSWORD"))
        and len(value) >= 6
    )
    try:
        content = _pretty(text, secrets)
    except (ValueError, TypeError, RecursionError):
        content = "[content omitted]"
    _sink.get()(title + "\n" + content, color=color)


def chat_text(title, text, plan=None):
    if _verbose.get() and os.getenv("CINE_TRACE_FILE") == "1":
        _detail(title, text, 36 if title == "USER" else 32, plan)


@contextmanager
def exchange(plan, prompt, message, name):
    """Measure each attempt independently, including retries and failed streams."""
    if not _verbose.get():
        step("ChatGPT / " + name + " request")
        yield lambda _: None
        return
    title = f"ChatGPT / {name}"
    _detail(
        title + " / REQUEST",
        json.dumps({"model": plan.model, "effort": plan.effort or "provider default"}),
        36,
        plan,
    )
    _detail("SYSTEM PROMPT", prompt, 36, plan)
    _detail("INPUT", message, 36, plan)
    started = perf_counter()

    def response(text):
        elapsed = (perf_counter() - started) * 1000
        _detail(f"{title} / RESPONSE ({elapsed:.1f} ms)", text, 32, plan)

    try:
        yield response
    except Exception as exc:
        elapsed = (perf_counter() - started) * 1000
        _sink.get()(
            f"{title} / ERROR {type(exc).__name__} ({elapsed:.1f} ms)", color=31
        )
        raise


def step(label):
    sink = _sink.get()
    if sink is not None:
        sink(label)


@contextmanager
def timeline(enabled=True, *, request_id=""):
    """Show cumulative time so the gap between rows exposes the slow stage."""
    if not enabled:
        yield
        return
    try:
        "┌─│└".encode(sys.stdout.encoding or "ascii")
        top, bar, end = "┌─", "│ ", "└─"
    except UnicodeEncodeError:
        top, bar, end = "+-", "| ", "+-"
    start = perf_counter()
    tag = f"[{request_id[:8]}] " if request_id else ""

    color_enabled = (
        os.getenv("CINE_TRACE_COLOR") == "1" and "NO_COLOR" not in os.environ
    )
    verbose = (
        os.getenv("CINE_TRACE_PROMPTS") == "1"
        and os.getenv("CINE_LOCAL_LOGIN") == "1"
        and os.getenv("NODE_ENV") != "production"
        and bool(request_id)
    )

    def emit(label, prefix=bar, color=33):
        elapsed = (perf_counter() - start) * 1000
        line = f"{tag}{prefix} {elapsed:8.1f} ms  "
        indent = f"\n{tag}{bar}              "
        text = line + indent.join(label.splitlines())
        if verbose and os.getenv("CINE_TRACE_FILE") == "1":
            _write_debug(text)
        if color_enabled:
            text = f"\033[{color}m{text}\033[0m"
        print(
            text.encode(sys.stdout.encoding or "utf-8", "backslashreplace").decode(
                sys.stdout.encoding or "utf-8"
            ),
            flush=True,
        )

    print(f"\n{tag}{top} CineAgent   /   elapsed time", flush=True)
    token = _sink.set(emit)
    mode = _verbose.set(verbose)
    try:
        yield
    except TimeoutError:
        emit("Timeout / request deadline exceeded", end, 31)
        raise
    except BaseException:
        emit("Stopped", end, 31)
        raise
    else:
        emit("Response", end, 32)
    finally:
        _verbose.reset(mode)
        _sink.reset(token)

"""Live execution events. Emit only operational labels, counts and elapsed time."""

import sys
from contextlib import contextmanager
from contextvars import ContextVar
from time import perf_counter

_sink = ContextVar("cineagent_trace", default=None)


def step(label):
    sink = _sink.get()
    if sink is not None:
        sink(label)


@contextmanager
def timeline(enabled=True):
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

    def emit(label, prefix=bar):
        elapsed = (perf_counter() - start) * 1000
        print(f"{prefix} {elapsed:8.1f} ms  {label}", flush=True)

    print(f"\n{top} CineAgent   /   elapsed time", flush=True)
    token = _sink.set(emit)
    try:
        yield
    except BaseException:
        emit("Stopped", end)
        raise
    else:
        emit("Response", end)
    finally:
        _sink.reset(token)

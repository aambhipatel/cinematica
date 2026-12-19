from types import SimpleNamespace

import httpx
import pytest

from cineagent.llm import llm


@pytest.mark.parametrize("outer,limit", [(None, 3), (12, 2)])
def test_attempts_share_deadline_and_restore_context(monkeypatch, outer, limit):
    now = 10
    timeouts = []

    def advance(seconds):
        nonlocal now
        now += seconds

    def post(url, headers, json, timeout):
        timeouts.append(timeout)
        advance(0.5)
        if len(timeouts) == 1:
            raise httpx.ReadTimeout("slow")
        return httpx.Response(200, json={}, request=httpx.Request("POST", url))

    monkeypatch.setenv("LLM_RETRY_BUDGET_S", "3")
    monkeypatch.setattr(
        llm, "time", SimpleNamespace(monotonic=lambda: now, sleep=advance)
    )
    monkeypatch.setattr(llm.httpx, "post", post)
    token = llm.active_deadline.set(outer)
    try:
        llm.retry(lambda: llm.request("https://example.test", {}, {}, timeout=25))
        assert timeouts == [limit, limit - 0.75]
        assert llm.active_deadline.get() == outer
    finally:
        llm.active_deadline.reset(token)


def test_expired_budget_stops_before_next_request(monkeypatch):
    monkeypatch.setenv("LLM_RETRY_BUDGET_S", "0")
    with pytest.raises(TimeoutError):
        llm.retry(lambda: pytest.fail("called provider after deadline"))

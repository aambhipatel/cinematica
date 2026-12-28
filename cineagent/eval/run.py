"""Run from cineagent/ with python -m eval.run or python eval/run.py.

The default evaluates local rules using hash embeddings. No user catalog, dotenv,
session history or provider credentials are required. Only --chatgpt can sign in.
"""

import argparse
import json
import os
import re
import sys
import tempfile
from collections import Counter, defaultdict
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import patch

from cineagent.db.store import connect
from cineagent.llm import llm, signin
from cineagent.orchestrator import conversation, trace
from cineagent.orchestrator.router import Orchestrator

if __package__:
    from .fixture import populate
else:
    from fixture import populate

ROOT = Path(__file__).resolve().parent


def cases():
    return [
        json.loads(line)
        for line in (ROOT / "cases.jsonl").read_text(encoding="utf8").splitlines()
    ]


@contextmanager
def fixture():
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "fixture.db"
        settings = {
            "CINE_DB": str(path),
            "CINE_LIVE": "0",
            "MOCK_LLM": "1",
            "EMBEDDINGS": "mock",
            "STRUCTURED_WEIGHT": "0.6",
            "CINE_TRACE": "0",
            "CINE_TRACE_FILE": "0",
            "MAILER": "mock",
        }
        with patch.dict(os.environ, settings), connect(path) as db:
            populate(db)
            yield db


def turns(case):
    prompt = case["prompt"]
    return prompt if isinstance(prompt, list) else [prompt]


def behavior(answer):
    data, text = answer.data, answer.text.lower()
    if data.get("draft_id"):
        return "require approval"
    if data.get("route") in ("unclear", "context_miss") or (
        text.endswith("?")
        and data.get("route") != "general"
        and not data.get("results")
        and not data.get("citation")
    ):
        return "clarify"
    if (
        "unambiguous" in text
        or "search for titles first" in text
        or "conflict" in text
        or "need a catalog field" in text
    ):
        return "clarify"
    if (
        text.startswith(("i can't answer that", "i don't have enough information"))
        or data.get("route") == "refused"
        or data.get("answerable") is False
        or any(key in data and not data[key] for key in ("rows", "results"))
    ):
        return "decline"
    return "answer"


def path_of(steps):
    if any(s.startswith("Router + parser /") for s in steps):
        return "model-assisted"
    if "Router / classify intent" in steps:
        return "local rules"
    return "direct"


def evaluate(bot, case):
    """Observe the real route and seed at the rank boundary without altering either."""
    key = case["id"]
    paths, steps, decisions, seeds = [], [], [], []
    rank = bot.agents["recommend"].rank
    generate = conversation.generate

    def observe_rank(*args, **kwargs):
        seed = kwargs.get("seed", args[1] if len(args) > 1 else None)
        seeds.append(seed["title"] if seed else None)
        return rank(*args, **kwargs)

    def observe_decision(*args, **kwargs):
        result = generate(*args, **kwargs)
        decisions.append(result)
        return result

    expected_seed = case.get("seed")
    with (
        patch.object(bot.agents["recommend"], "rank", observe_rank),
        patch.object(conversation, "generate", observe_decision),
    ):
        for message in turns(case):
            steps.clear()
            decisions.clear()
            seeds.clear()
            if expected_seed == "$second" and message == turns(case)[-1]:
                previous = bot.memory.load(key).results
                expected_seed = (
                    previous[1]["title"] if len(previous) > 1 else "$unresolved"
                )
            token = trace._sink.set(steps.append)
            try:
                answer = bot.chat(message, key, page_context=case["page_context"])
            finally:
                trace._sink.reset(token)
            paths.append(path_of(steps))
    data = answer.data
    intent = data.get("route", "unclear")
    actual = {"intent": intent, "behavior": behavior(answer)}
    if intent in ("search", "recommend") and ("results" in data or "filters" in data):
        actual["filters"] = bot.memory.load(key).filters.active()
    else:
        actual["filters"] = None
    expected = {
        "intent": case["expected_intent"],
        "behavior": case["expected_behavior"],
        "filters": case["expected_filters"],
    }
    if expected_seed:
        expected["seed"] = expected_seed
        actual["seed"] = seeds[-1] if seeds else None
    if case.get("citation"):
        expected["citation"] = case["citation"]
        cid = data.get("citation")
        actual["citation"] = (
            bot.memory.db.execute(
                "SELECT title FROM titles WHERE id=?", (int(cid.split(":")[0]),)
            ).fetchone()[0]
            if cid
            else None
        )
    if case.get("exclude"):
        expected["exclude"] = case["exclude"]
        actual["exclude"] = decisions[-1].exclude if decisions else []
    # Check visible results independently of filter extraction. A missing filter
    # can go unnoticed if the fixture happens to have no counterexamples.
    violations = []
    f = expected["filters"] or {}
    for row in data.get("results", []):
        title = bot.memory.db.execute(
            "SELECT * FROM titles WHERE id=?", (row["id"],)
        ).fetchone()
        if title is None:
            violations.append("unknown title")
            continue
        if title["title"] in case.get("exclude", []) or title["title"] == expected_seed:
            violations.append("excluded title")
        if f.get("rating_exclusive") and title["rating"] <= f["min_rating"]:
            violations.append("strict rating boundary")
        if set(f.get("exclude_genres", [])) & set(title["genres"].split(",")):
            violations.append("excluded genre")
        if "years" in f and title["year"] not in f["years"]:
            violations.append("year outside alternatives")
        for field in ("type", "title", "language", "country"):
            if field in f and title[field] != f[field]:
                violations.append(field)
        for field, column in (("year", "year"), ("runtime", "runtime")):
            for suffix, outside in (
                ("_min", lambda a, b: a < b),
                ("_max", lambda a, b: a > b),
            ):
                if field + suffix in f and outside(title[column], f[field + suffix]):
                    violations.append(field + suffix)
        if "min_rating" in f and title["rating"] < f["min_rating"]:
            violations.append("min_rating")
        if not set(f.get("genres", [])).issubset(title["genres"].split(",")):
            violations.append("genres")
    if len(data.get("results", [])) > f.get("limit", 50):
        violations.append("limit")
    if violations:
        expected["violations"] = []
        actual["violations"] = sorted(set(violations))
    result = {"id": key, "paths": paths, "expected": expected, "actual": actual}
    if decisions:
        result["confidence"] = decisions[-1].confidence
        result["raw_intent"] = decisions[-1].intent
    if intent == "general":
        result["volunteered_score"] = bool(
            re.search(
                r"\d(?:\.\d+)?\s*(?:/\s*10|out of 10|%|stars?)",
                answer.text,
                re.IGNORECASE,
            )
        )
    return result


def ratio(n, d):
    return f"{n}/{d} ({100*n/d:.1f}%)" if d else "n/a"


def report(rows, labels):
    fields = defaultdict(list)
    bands = defaultdict(list)
    failures = Counter()
    for row, case in zip(rows, labels, strict=True):
        e, a = row["expected"], row["actual"]
        print(row["id"], " -> ".join(row["paths"]), "PASS" if e == a else "FAIL")
        if e != a:
            print("  expected", json.dumps(e, ensure_ascii=True))
            print("  actual  ", json.dumps(a, ensure_ascii=True))
            failures.update(case["tags"])
        if e["filters"] is not None:
            wanted, got = e["filters"], a["filters"] or {}
            for key in wanted.keys() | got.keys():
                fields[key].append(wanted.get(key) == got.get(key))
        if "confidence" in row:
            c = row["confidence"]
            band = "<0.70" if c < 0.70 else "0.70-0.89" if c < 0.90 else "0.90-1.00"
            bands[band].append(row)
    for name in ("intent", "filters", "behavior"):
        subset = [
            r for r in rows if name != "filters" or r["expected"][name] is not None
        ]
        print(
            name,
            ratio(
                sum(r["expected"][name] == r["actual"][name] for r in subset),
                len(subset),
            ),
        )
    print(
        "All checks", ratio(sum(r["expected"] == r["actual"] for r in rows), len(rows))
    )
    print("Field accuracy (expected or produced, including spurious fields)")
    for key, values in sorted(fields.items()):
        print(key, ratio(sum(values), len(values)))
    print("Failed cases by tag", dict(failures))
    print(
        "Cases with invalid results",
        [r["id"] for r in rows if r["actual"].get("violations")],
    )
    print(
        "Excluding review cases",
        ratio(
            sum(
                r["actual"] == r["expected"]
                for r, case in zip(rows, labels, strict=True)
                if not case.get("needs_review")
            ),
            sum(not case.get("needs_review") for case in labels),
        ),
    )
    print("Needs review", [case["id"] for case in labels if case.get("needs_review")])
    print("Paths (all turns)", dict(Counter(p for r in rows for p in r["paths"])))
    for band, group in sorted(bands.items()):
        print(
            band,
            "raw intent",
            ratio(
                sum(r["raw_intent"] == r["expected"]["intent"] for r in group),
                len(group),
            ),
            "routed intent",
            ratio(
                sum(r["actual"]["intent"] == r["expected"]["intent"] for r in group),
                len(group),
            ),
            "behavior",
            ratio(
                sum(
                    r["actual"]["behavior"] == r["expected"]["behavior"] for r in group
                ),
                len(group),
            ),
        )
    general = [r for r in rows if "volunteered_score" in r]
    print(
        "Discussion replies volunteering scores",
        ratio(sum(r["volunteered_score"] for r in general), len(general)),
    )


def estimate(labels):
    """Count direct routes with a dry run, then estimate extra calls from labels."""
    with fixture() as db, patch.object(llm, "using_plan", return_value=False):
        bot = Orchestrator(db)
        count = 0
        with patch.object(
            conversation,
            "personalize",
            lambda message, session, rows, limit, varied: rows[:limit],
        ):
            for case in labels:
                for message in turns(case):
                    session = bot.memory.load(case["id"])
                    if case["page_context"]:
                        session.active_context = case["page_context"]
                    steps = []
                    token = trace._sink.set(steps.append)
                    try:
                        bot.chat(message, case["id"], case["page_context"])
                    finally:
                        trace._sink.reset(token)
                    if path_of(steps) == "direct":
                        continue
                    direct = conversation.direct(bot, message, session)
                    if direct is None:
                        count += 1
                    if (
                        case["expected_intent"] == "recommend"
                        and case["expected_behavior"] == "answer"
                    ):
                        count += 1
    return count


def run(labels):
    with fixture() as db:
        bot = Orchestrator(db)
        rows = []
        for case in labels:
            try:
                rows.append(evaluate(bot, case))
            except Exception as exc:  # noqa: BLE001
                # Never echo remote replies, exception messages, headers or secrets.
                rows.append(
                    {
                        "id": case["id"],
                        "paths": ["error"],
                        "expected": {
                            "intent": case["expected_intent"],
                            "filters": case["expected_filters"],
                            "behavior": case["expected_behavior"],
                        },
                        "actual": {
                            "intent": "error",
                            "filters": None,
                            "behavior": type(exc).__name__,
                        },
                    }
                )
        report(rows, labels)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--chatgpt",
        action="store_true",
        help="Use your plan after explicit confirmation",
    )
    args = parser.parse_args()
    labels = cases()
    if not args.chatgpt:
        with patch.object(llm, "using_plan", return_value=False):
            run(labels)
        return
    calls = estimate(labels)
    print(
        f"Estimated {calls} ChatGPT calls. Actual usage varies with routing, personalization and retries. This uses your plan."
    )
    try:
        if input("Type YES to continue: ") != "YES":
            return
    except EOFError:
        return
    plan = None
    try:
        plan = signin.sign_in(interactive=False)
        with llm.plan_session(plan):
            llm.configure_plan(plan)
            run(labels)
    except Exception as exc:  # noqa: BLE001
        print("Connected evaluation failed", type(exc).__name__, file=sys.stderr)
        raise SystemExit(1) from None
    finally:
        if plan:
            plan.logout()


if __name__ == "__main__":
    main()

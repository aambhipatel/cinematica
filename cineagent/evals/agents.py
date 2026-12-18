from cineagent.agents.knowledge import Knowledge
from cineagent.memory.session import Session
from cineagent.orchestrator.router import classify

from .metrics import cases


def routing():
    rows = cases("routing")
    hits = 0
    for row in rows:
        route = classify(row["query"])
        hits += route.intent == row["expected"] and route.confidence >= 0.7
    return hits / len(rows)


def rag(db):
    rows = cases("rag")
    hits = answered = grounded = correct = 0
    agent = Knowledge(db)
    for row in rows:
        answer = agent.handle(row["query"], Session("eval"))
        result = answer.data
        hits += row["expected"] in result.get("retrieved", {})
        if "citation" in result:
            answered += 1
            cid = result["citation"]
            correct += cid == row["expected"]
            grounded += (
                result["quote"] in result["retrieved"][cid]
                and answer.text == result["quote"] + " [" + cid + "]"
            )
    return {
        "hit@3": hits / len(rows),
        "correct_citation": correct / len(rows),
        "answered": answered,
        "grounded": grounded / max(answered, 1),
    }

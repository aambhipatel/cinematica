import json
from pathlib import Path


def cases(name):
    return [
        json.loads(line)
        for line in Path(__file__)
        .with_name(name + ".jsonl")
        .read_text(encoding="utf8")
        .splitlines()
    ]


def parsing(dataset="parsing"):
    """Micro F1 counts whole field/value pairs. Lists must match as sets."""
    from cineagent.agents.parser import Parser

    def pairs(d):
        return {
            (k, tuple(sorted(v)) if isinstance(v, list) else v)
            for k, v in d.items()
            if k != "answerable" or not v
        }

    gold = pred = tp = exact = 0
    rows = cases(dataset)
    for row in rows:
        a = pairs(Parser().handle(row["query"], None).data)
        b = pairs(row["expected"])
        gold += len(b)
        pred += len(a)
        tp += len(a & b)
        exact += a == b
    return {"field_F1": 2 * tp / (gold + pred), "exact": exact / len(rows)}


if __name__ == "__main__":
    import os

    os.environ["MOCK_LLM"] = "1"
    print("20 examples", parsing("parsing20"))
    print("Extended set", parsing())

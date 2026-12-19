"""Title-scoped retrieval with verbatim evidence and stable chunk citations."""

import re

from cineagent.db.store import connect, query
from cineagent.orchestrator.trace import step
from cineagent.retrieval.index import Index
from cineagent.retrieval.live import named
from cineagent.safety.content import suspicious

from .base import Agent, AgentResult, standalone

REFUSAL = "I don't have enough information about that."


def chunks(text, size=80, overlap=16):
    """Word offsets preserve the original whitespace inside each passage."""
    if not 0 <= overlap < size:
        raise ValueError("Overlap must be smaller than the chunk")
    words = list(re.finditer(r"\S+", text))
    for start in range(0, len(words), size - overlap):
        end = min(start + size, len(words))
        yield text[words[start].start() : words[end - 1].end()]
        if end == len(words):
            break


def resolve(db, message, session):
    """Resolve a named work before retrieval to avoid citing a different film."""
    exact = re.fullmatch(
        r"(?:summarize|tell me about|what is the plot of|what is the story of|what happens in)\s+(.+)",
        message,
        re.IGNORECASE,
    )
    exact = exact or re.fullmatch(r"what is (.+) about[?.]?", message, re.IGNORECASE)
    if exact and not re.fullmatch(
        r"(?:it|that (?:film|show)|the \w+ one)[?.]?", exact[1], re.IGNORECASE
    ):
        rows = named(db, exact[1])
        return rows[0] if len(rows) == 1 else None
    if re.search(
        r"\b(?:the (?:first|second|third|last) one|it|that film|that show)\b",
        message,
        re.IGNORECASE,
    ):
        ref = session.reference(message)
        if ref:
            return ref
    quoted = re.search(r'"([^"]+)"', message)
    if quoted:
        found = named(db, quoted[1])
    else:
        # Match complete names, including the number in synthetic titles.
        normalized = " " + re.sub(r"[?!.,]+", " ", message.lower()) + " "
        found = query(
            db,
            """SELECT id,title FROM titles
            WHERE instr(?, ' ' || lower(title) || ' ')>0
            ORDER BY length(title) DESC LIMIT 2""",
            (normalized,),
        )
    if not found or (
        len(found) > 1 and len(found[0]["title"]) == len(found[1]["title"])
    ):
        return None
    return found[0]


def passages(db, tid):
    rows = query(
        db,
        "SELECT source,text FROM reviews_corpus WHERE title_id=? ORDER BY source LIMIT 50",
        (tid,),
    )
    return [
        {"id": f"{tid}:{row['source']}:{i}", "text": chunk}
        for row in rows
        if not suspicious(row["text"]) and not suspicious(row["source"])
        for i, chunk in enumerate(chunks(row["text"]))
    ]


def focus(message):
    """Use the question, not the title itself, to judge passage relevance."""
    s = message.lower()
    if re.search(r"\b(symbol|motif|object)\b", s):
        return "recurring symbol", r"\b(symbol|motif|object)\b"
    if re.search(r"\b(where|opening|location|city)\b", s):
        return "opening scene takes place", r"opening scene|takes place|begins in"
    if re.search(
        r"\b(plot|about|summary|summarize|story|premise|happens|synopsis)\b", s
    ):
        return "story summary plot", None
    return s, ""


class Knowledge(Agent):
    name = "knowledge"
    description = "Find a supporting passage and quote it with its chunk ID."

    def __init__(self, db, threshold=0.24, k=3):
        self.db = db
        self.threshold = threshold
        self.k = k

    def handle(self, message, session):
        step("SQLite / resolve title")
        title = resolve(self.db, message, session)
        if not title:
            step("Evidence / missing or ambiguous title")
            return AgentResult(REFUSAL)
        step("Retrieval / screen and chunk sources")
        docs = passages(self.db, title["id"])
        question = re.sub(re.escape(title["title"]), "", message, flags=re.IGNORECASE)
        if re.search(
            r"\b(filmed|shooting|budget|earnings|salary|box office|streaming|watch|director|directed|cast)\b",
            question,
            re.IGNORECASE,
        ):
            return AgentResult(REFUSAL)
        topic, required = focus(question)
        if required is None:
            # For broad plot questions prefer the editorial summary over criticism.
            docs = [
                d for d in docs if d["id"].split(":")[1] in ("summary", "TMDB", "OMDb")
            ]
        for doc in docs:
            label = "Plot summary. " if required is None else ""
            doc["indexed"] = label + doc["text"]
        ranked = Index(self.db, docs, "indexed").rank(
            topic, self.k, reusable=required != ""
        )
        step(f"Evidence / check {len(ranked)} retrieved chunks")
        retrieved = {doc["id"]: doc["text"] for doc, _ in ranked}
        for doc, score in ranked:
            if score < self.threshold:
                break
            if required == "":
                # For other questions, require a content word in the evidence.
                terms = [
                    w
                    for w in re.findall(r"\w{4,}", topic)
                    if w
                    not in {
                        "what",
                        "does",
                        "that",
                        "this",
                        "from",
                        "with",
                        "film",
                        "movie",
                        "show",
                        "when",
                        "which",
                        "about",
                        "have",
                        "their",
                    }
                ]
                if not terms or not all(t in doc["text"].lower() for t in terms):
                    continue
                quote = doc["text"]
            elif required is None:
                quote = doc["text"]
            else:
                sentences = re.split(r"(?<=[.!?])\s+", doc["text"])
                quote = next(
                    (s for s in sentences if re.search(required, s, re.IGNORECASE)),
                    None,
                )
            if quote:
                citation = doc["id"]
                step("Citation / extract supported passage")
                return AgentResult(
                    f"{quote} [{citation}]",
                    {
                        "citation": citation,
                        "quote": quote,
                        "retrieved": retrieved,
                        "confidence": score,
                    },
                )
        step("Evidence / insufficient support")
        return AgentResult(REFUSAL, {"retrieved": retrieved})


if __name__ == "__main__":
    with connect() as db:
        standalone(Knowledge(db))

Project: "CineAgent", a small multi-agent assistant over film/TV data. Python 3.11, SQLite, pytest. Keep it simple and readable; I must be able to explain every design decision in an interview.

Rules:
- Work on ONE phase at a time, only when I ask. Do not start the next phase.
- Be concise: no long explanations, no re-printing files, no summaries beyond 5 lines.
- Only read files you need. Only run tests relevant to the phase.
- All LLM calls go through `llm.py` with a mock mode (MOCK_LLM=1) so tests run offline and cost nothing. Default provider is configurable by env var; never commit keys.
- Embeddings: local `sentence-transformers` (all-MiniLM-L6-v2). No paid embedding calls.
- Every agent is runnable and testable on its own: `python -m cineagent.agents.<name>`.
- If you need OpenClaw, check its docs/README first; if unavailable, use a simple Agent base class (`name`, `handle(message, session)`) and note it in README.
- Commit once per phase with a conventional commit message.

Layout: src/cineagent/{agents,db,llm,memory,retrieval,safety}, tests/, scripts/, README.md

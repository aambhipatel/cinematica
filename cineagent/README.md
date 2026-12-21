# CineAgent

CineAgent is a Python 3.11+ film and TV assistant. Search a SQLite catalog, refine a watchlist in conversation, find similar stories, and ask questions with source citations. Email approval is simulated entirely on your computer.

## Continue with ChatGPT

On Windows with the project virtual environment installed, double-click `Start-CineAgent.cmd` to launch the interactive demo in the film-club session.

Install with `python -m pip install -e ".[dev,local]"`. Run `python -m scripts.seed_sample` if neither database exists. Start `make chatgpt` or `python -m cineagent.channels.cli --chatgpt`. Sign in through your browser, review the permissions, then return to the terminal. CineAgent automatically prefers GPT-5.4 nano when available. Use `/logout` to end the session.

Try “I loved Interstellar but found Tenet confusing. Suggest three different movies.” Then ask “Compare Nolan and Villeneuve without spoilers.” Recommendations come from local candidates. GPT orders them and explains its choices. General film discussion uses model knowledge and can be wrong. Questions about specific summaries still use cited catalog text.

Eligible requests can consume your ChatGPT plan allowance or credits. A turn may use multiple calls. You can review limits in ChatGPT Settings → Usage. This mode sends your questions, recent conversation, filters, title references and selected candidate metadata to OpenAI. Local embeddings, SQL and draft approvals stay in the app. No API key fallback is used. See [OpenAI's sign-in guide](https://developers.openai.com/siwc/token-sharing-open-source).

The browser redirects to a temporary listener on 127.0.0.1. CineAgent checks state, PKCE, signed identity, nonce and plan scope. Access and refresh tokens live in process memory only. A normal exit attempts to revoke the session. The host UUID, issued client IDs and hashed account identifiers live under the user's local application data directory in CineAgent/registrations.json. Sign in again on restart. Use `--chatgpt --new-account` for another account or `--chatgpt --consent` to request sharing after declining it. Histories are separated by registration and session and retained in local SQLite for the existing 30-minute window.

## Follow the route

Each prompt displays a live timeline in the terminal. Elapsed times start at submission. The gap between rows shows how long the preceding operation took. The final row includes the SQLite session save. Use `/trace` to toggle the view. The trace contains operation names, counts and timing, never raw prompts, draft text or tokens.

Exact requests like “top 5 thriller movies” and “Summarize Interstellar” can run locally. A simple “recommend movies like Interstellar” can skip remote classification and use one GPT call for personalization. General film answers can arrive in the same request as routing. The client reuses connections within a login and requests the lowest reasoning effort listed for the model. If no levels are listed, the provider default applies.

MiniLM warms up from disk during startup. The web service checks encoder readiness before waiting for new vectors. Recommendations fall back to structured fields if the encoder is cold or a vector job exceeds 1.5 seconds. Semantic-only requests can retry shortly. Cached vectors remain usable during startup. Catalog vectors and fixed retrieval phrases are cached by content. A novel user query is encoded in memory. Model-loading progress bars are suppressed.

## Choose a catalog

Interactive and scripted demos prefer `data/real.db` when present and otherwise use `data/sample.db`. The startup banner shows the active catalog and size. To override the choice, use `--db data/real.db` or `--db data/sample.db`. The command-line option takes precedence over `CINE_DB`.

For the imported catalog, try `movies directed by Christopher Nolan`, `recommend movies like Interstellar` and `Summarize Interstellar`. The fictional Orbit examples below require the sample database.

### Live retrieval and offline reuse

Install `python -m pip install -e ".[local]"` and set `TMDB_API_KEY` and/or `OMDB_API_KEY` in the shell or `cineagent/.env` for the CLI. The web launcher also checks the root `.env`. Use `EMBEDDINGS=local` to store MiniLM vectors. The first load requires the model files. If starting with no real catalog, run `python -m scripts.seed --pages 1` with a TMDB key to initialize it and import a first batch.

- Try `Find TV show "Severance" (2022)`, then `Summarize Severance`. Use quotes and an optional release year for precise lookups. A local title hit skips the provider. Multiple matches need a more specific title or year for a citation.
- Named searches, summaries and recommendation seeds can fetch missing titles. TMDB discovery can fill short result lists using supported filters such as year, genre and language. A lookup considers one page with at most four TMDB detail requests. Providers are paced, and successful discovery expansions have a one-hour cooldown for the same filters. Outages leave existing results available.
- CineAgent screens provider text, saves the title with its available credits, genres and sources in SQLite, then queues the overview for local embedding. A single worker caches vectors by model and content. The in-memory queue holds up to 16 jobs including active work. Missing vectors retry on demand after a restart or queue overflow. It rechecks results against local filters. A title without usable plot text cannot be imported. OMDb-only records may lack normalized language or country. Existing records are not automatically refreshed.
- Set `CINE_LIVE=0` to disable catalog calls. The HTTP chat field `live: false` disables them per turn. An explicit `chatgpt: false` defaults to local catalog access unless `live: true` is also supplied. The synthetic database never makes provider calls.

## Run the sample

Start in `cineagent/` with a Python 3.11+ virtual environment active. The first install requires package access. No API keys or real data are needed.

```sh
python -m pip install -e ".[dev]"
python -m scripts.seed_sample
python -m cineagent.channels.cli --offline --db data/sample.db
```

The offline switch disables live providers and remote model calls. It uses the local parser and cached MiniLM when available, falling back to hashed word vectors when the model has not been downloaded. To install the local model dependencies and run the scripted conversation, use the following commands.

```sh
python -m pip install -e ".[local]"
python -m cineagent.channels.cli --demo
python -m cineagent.channels.cli --session interview
```

MiniLM downloads on first use. Set `HF_HUB_OFFLINE=1` once cached to avoid network checks. With GNU Make, the equivalent targets are `make setup`, `make local`, `make demo` and `make run`. The scripted demo forces mock text generation. For a lightweight scripted run, use `python -m cineagent.channels.cli --demo --offline` after seeding.

## Try a conversation

```text
top 5 thriller movies
only after 2010
what about TV shows?
/analytics runtime trends
find 5 slow-burn space movies about isolation
more like the second one
What recurring symbol appears in Orbit 1?
/draft
```

The answer about Orbit 1 quotes a brass key and cites `[1:review:0]`. Use the returned draft ID in `/approve ID` and then `/send ID`. Editing with `/edit ID replacement text` clears approval. No SMTP connection exists. Use `/quit` to exit.

## How it works

OpenClaw was unavailable locally. A small `Agent.handle(message, session)` interface keeps each agent independently runnable. The router chooses search, recommendation or knowledge. Explicit commands handle analytics and email. All model access goes through `src/cineagent/llm/llm.py`.

Copy `.env.example` to `.env` only to customize settings. Set `MOCK_LLM=1` for deterministic text behavior. For live parsing and routing, set `MOCK_LLM=0` and configure `LLM_PROVIDER=openai` with `OPENAI_API_KEY` or `LLM_PROVIDER=anthropic` with `ANTHROPIC_API_KEY`. Live mode sends user queries to that provider and may incur costs. Embeddings always run locally. Never commit keys.

```sh
python -m cineagent.agents.parser "French films after 2010"
python -m cineagent.agents.search "top 5 thrillers"
python -m cineagent.agents.analytics "award win rates by category"
python -m cineagent.agents.recommend "movies like Orbit 1"
python -m cineagent.agents.knowledge "Summarize Orbit 1"
python -m cineagent.agents.email /draft
```

Each standalone command starts with empty conversation state. Use the CLI to draft from earlier search results.

## Verification

Run `make lint`, `make test` and `make eval` after installing both extras. Python equivalents for tests and evaluation are `python -m pytest -q` and `python -m evals.run`. The latter uses MiniLM. Its `--offline` switch substitutes hashed vectors, so results will differ.

| Check | Measured result |
|---|---|
| pytest and lint | 117 passed, Ruff and Black passed (including simulated sign-in and model responses) |
| Mock parsing exact matches | 20/20 and 68/68 extended |
| Mock routing | 20/20 |
| MiniLM precision@5, warm p95 | 100%, 38.27 ms |
| BM25 precision@5, warm p95 | 84.44%, 32.92 ms |
| Expected RAG citations and verbatim support | 30/30 each |
| Email and injection checks | 7/7 |

These are development fixtures. The mock grammar was refined against them. The retrieval test uses 36 queries over 10,080 synthetic titles with recurring themes. Timings exclude model loading and index construction. Live provider accuracy and real-world relevance remain unmeasured.

## Limits and next steps

The CLI trusts local session names. The sample corpus has short, repetitive summaries. Knowledge answers quote passages and may refuse unsupported questions. Add blind human relevance labels, broader negative tests and authenticated sessions before considering a shared service.

See the [implementation and evaluation report](docs/REPORT.md) for the phase breakdown, safety model, data provenance, and benchmark methodology. [Assumptions](docs/ASSUMPTIONS.md) records configuration decisions.

## Local debug log

Restart `npm run dev:all` to log web chat turns, routing, timings and ChatGPT exchanges. The launcher prints the path. Windows uses `%LOCALAPPDATA%\CineAgent\logs\debug.log`. Without `LOCALAPPDATA`, the fallback is the Git-ignored `cineagent/logs/debug.log`. Files rotate at approximately 2 MiB with two backups. Each turn has a short request ID.

The log is plaintext. Common secrets, email addresses and phone numbers are masked, but other private details can remain. Treat it as chat history. Set `CINE_TRACE_FILE=0` in the root `.env` or shell and restart to keep terminal tracing only. Production and remote agent launches do not enable file logging. Clearing chat does not delete logs. To erase saved traces, stop the server and delete `debug.log`, `debug.log.1` and `debug.log.2` in that folder.

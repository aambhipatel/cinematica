# Cinematica

**Version 2.6.1** · [Release notes](#261)

A lightweight movie and TV lookup app that hides ratings by default. They stay hidden until you choose to reveal them, so you can learn about a title before seeing what others think.

[What you can do](#what-you-can-do) · [Changelog](#changelog) · [Why Cinematica?](#why-cinematica) · [Run locally](#run-locally) · [Technical reference](#technical-reference) · [Deployment](#deployment)

## What you can do

- **Find the right title.** Search by name or IMDb ID, filter by type and year, and choose the exact match. Your last ten searches are saved in your browser, and Spotlight offers five random picks.
- **Explore the facts.** See cast, crew, runtime, production, budget, and box office, each with its source. Click a poster to enlarge it.
- **Browse a series.** Switch seasons and open episode synopses, air dates, and runtimes.
- **Reveal ratings on your terms.** Compare labeled scores from IMDb, Rotten Tomatoes, Metacritic, TMDB, and TVMaze, plus Oscar and Primetime Emmy honors, only when you open them. Episode ratings have their own toggle.
- **Find where to watch.** See streaming, rental, and purchase options for your region.
- **Explore Oscar history.** Open any ceremony and filter by category, winners, or nominees.
- **Keep a watchlist.** Save up to 200 titles in your browser, mark them watched, rate them in half-star steps, and import or export your list as JSON.
- **Ask Matinée.** Ask follow-up questions about the title you're viewing, such as "Something like this."

## Why Cinematica?

Many movie sites lead with a score, which shapes your opinion before you've read anything else. Cinematica puts the title first.

- **Facts before opinions.** Cast, production details, and episode guides come up front. Ratings and awards load only when you open them.
- **Sources you can see.** Data from OMDb, TMDB, TVMaze, and Wikidata is combined on one page, and every score keeps its own label and scale.
- **No guesswork.** Missing information stays missing. Cinematica does not invent scores, award recipients, or production figures.
- **Yours to keep.** Your watchlist and search history stay in your browser.

## NEW FEATURE: Matinée

**Matinée** is a built-in AI assistant available as a floating chat panel on every page of Cinematica. It lets you search the catalog, get recommendations, ask plot and theme questions, run analytics, and draft watchlist emails without leaving the app.

### What Matinée can do

- **Natural-language search & follow-ups:** Ask for titles by genre, year, director, runtime, or mood, then refine results conversationally (e.g., *"90s thrillers rated above 7"*).
- **Hybrid recommendations:** Blends structured filters with local MiniLM similarity to suggest similar titles and explain why they match.
- **Context-aware Q&A:** When you're viewing a title page, Matinée knows which title is open (enriched safely from the server's cache with no extra OMDb call). You can ask *"Something like this"* or *"What themes stand out here (no spoilers)?"*, and dismiss the context chip anytime.
- **Source-cited answers:** Knowledge answers cite retrieved passages as expandable chips showing the quoted text.
- **Ratings stay opt-in:** Just like the main app, Matinée hides `/10` ratings by default unless you explicitly ask for ratings or scores.
- **Explicit email draft gate:** Watchlist emails are mock-only and require separate **Draft**, **Edit**, **Approve**, and **Send** steps. Editing a draft resets its approval.
- **Safe & local-first:** The browser only communicates with Express (`/api/agent/*`), never directly with Python. If Matinée is offline, Cinematica continues working normally.

### How to use it

1. **Start both services together:**
   ```bash
   npm run dev:all
   ```
   This launches the Node web app and the Python FastAPI Matinée service on loopback with a shared local token. (To run via Docker Compose instead, use `docker compose up --build`.)
2. **Open the chat panel:** Click the **Ask Matinée** button in the bottom-right corner of any page (press `Escape` to close).
3. **Optional — sign in or expand the catalog:**
   - On localhost, click **Continue with ChatGPT** to connect automatically. Stay signed out to use local rules.
   - With TMDB or OMDb configured, Matinée automatically saves missing titles and additional matches to SQLite for offline use.
4. **Ask a question:** Try one of the starter prompts, ask a follow-up about the current title, or click a returned title card to jump straight to its Cinematica page.
5. Use **Sign out** in the chat header to disconnect ChatGPT.

For full architecture, Docker Compose, environment variables, and CLI details, see [Matinée assistant](#matinée-assistant) below.

## Changelog

### 2.6.1

- Updated the top navbar search placeholder to `"Search movie/TV show..."` (with a matching `aria-label`).
- Replaced the horizontal rating bars in **Scores** with a centered editorial score strip: hairline-divided equal columns featuring enlarged logo-only source marks (`32px` height), `36px` **Instrument Serif** numerals (`32px` on mobile), and native scales (`/10`, `%`, `/100`).
- Moved vote counts directly beneath each score, rounded TMDB ratings to the nearest tenth, and removed the visible `Viewer score` / `Critic score` and `via OMDb` / `via TMDB` labels (source attribution remains in hover tooltips and image `alt` text).

### 2.6.0

- Redesigned the TV show **Episodes & Seasons** header and ratings view. Replaced the old dropdown, Previous/Next buttons, season average box, and bar chart with equal-width season buttons (`1–6` in a single row, `7–16` in an equal-column grid with short `S1`/`S2` labels and full accessible names, `17+` as a full-width dropdown), a divider header, and a bordered **Show ratings** switch.
- When **Show ratings** is off, only a short notice appears and no episode or previous-season rating data is fetched.
- When **Show ratings** is on, four stat cards show **Season average**, **Lowest rated**, **Highest rated** (handling ties), and **vs Season N-1** (signed difference using the same rating source, falling back to **Premiere to finale**, **First to latest** while airing, or omitted when fewer than two episodes are rated).
- Added the **Episodes at a glance** heatmap with five labeled score bands (**Weak**, **Fair**, **Good**, **Great**, **Excellent**), a matching legend, and neutral **Not rated** / **Upcoming** tiles excluded from stats. Clicking a tile scrolls to and opens its episode row (respecting reduced-motion preferences).
- Moved TV series pages onto a viewport-locked 3-column horizontal layout on desktop (`xl+`): poster rail on the left, title/plot/**Where to Watch**/**Ratings & awards** with **Cast & Crew** and **Specifications** tabs in the center, and **Episodes & Seasons** in a dedicated scrollable column on the right. Movie pages stay on the classic scrolling 2-column layout.

### 2.5.0

- The Oscars archive shows film posters and acting nominees' headshots when available. With a TMDB key, the server imports image URLs in the background, newest ceremony first, at up to two calls per second. Reload to see newly cached images. The Git-ignored `.oscar-cache/images.json` survives restarts, and Docker Compose uses the `oscar-images` volume.
- Enlarged Oscar artwork and adjusted the layout for narrow screens. Nominations for the same film can share a TMDB ID when the title and eligibility year identify it uniquely.
- **Where to Watch** starts collapsed. Its TV icon and rotating chevron match the layout of the ratings drawer.
- Matinée now offers three starter prompts featuring *The Matrix*, *Inception*, and *Interstellar*. The header groups ChatGPT status and sign-out controls, adds an info icon with a short explanation, and removes the Clear chat button.
- Added an [80-case evaluation suite](cineagent/eval/README.md) for Matinée. It runs offline by default and requires confirmation before using ChatGPT. Separate tests cover sparse metadata and missing embeddings, and a rating experiment compares top-five recommendations with and without ratings.

### 2.4.0

- Renamed Cinematica's film and TV assistant to **Matinée**. While a request is being processed, recognized titles can display a poster alongside **Analyzing [title]** when a poster is available locally.

- Local `npm run dev:all` traces now show ChatGPT instructions, input, output, model, reasoning effort and per-call timing. Set `CINE_TRACE_PROMPTS=0` to keep only the route timeline.

- Local development saves redacted chat traces to a rotating, Git-ignored debug log. Set `CINE_TRACE_FILE=0` to disable file logging.

- Catalog imports now save titles immediately and queue MiniLM indexing. Recommendations can use catalog fields while the encoder warms up. The default service and proxy timeouts are now 60 and 65 seconds.

### 2.3.1

- Removed the **Manage usage** link and the catalog lookup checkbox from the Matinée panel. The sign-in notice still explains plan usage.
- When configured, TMDB and OMDb lookups now run automatically for missing titles or too few matches, even if lookup was previously unchecked. Matinée saves imported titles and overview embeddings for offline use.
- Web and CLI sign-ins now choose the model automatically, including after a saved login is restored. Matinée prefers GPT-5.4 nano for routing, extraction and ranking, then other lightweight models available to the account. It requests the lowest advertised reasoning effort and leaves effort unset when the catalog lists no recognized levels.

### 2.3.0

- **Keep me signed in** lets a Windows browser restore ChatGPT and the selected model after restarting Cinematica. The option starts unchecked.
- **Clear chat** leaves the account connected. **Sign out** removes the saved login and requests revocation.
- The account panel shows reconnection progress and keeps local rules available during outages. Authentication trace messages omit credentials.

### 2.2.0

#### Watchlists, ratings, and discovery

- Added a browser-local watchlist with saved and watched filters, JSON import and export, and five interactive stars. Half-star steps preserve existing ratings on the ten-point storage scale.
- Moved public ratings and awards out of the initial title page HTML. The browser requests them when you open the panel.
- Added regional **Where to watch** listings with a labeled US fallback, plus TMDB-to-IMDb links.
- Added an Oscars archive with ceremony navigation, category filters, and separate views for wins and nominations.
- Matinée can use the current title for follow-up questions. The proxy looks up context in its server cache without issuing another OMDb request.

#### Search and TV

- Renamed CineScope to Cinematica and introduced the amber interface.
- Added paginated title search with year and type filters. Selecting a result opens its exact IMDb record. Back and Forward restore filters, results, and scroll position.
- Added season and episode guides, opt-in episode ratings, runtime and watch-time estimates, and Primetime Emmy honors. The app combines available OMDb, TMDB, TVMaze, and Wikidata records and labels partial results.

#### Matinée

- Added a live timeline to `npm run dev:all`. Each web chat request has a short ID and elapsed times for routing, model calls, database lookups, retrieval, and session updates. Set `CINE_TRACE=0` to disable it.
- Added **Continue with ChatGPT** to the localhost panel. Choose a model available to your account, check the connection indicator, switch to local rules, or sign out. Credentials stay in server memory for the session. Failed plan requests never fall back to API-key billing.
- Added [live catalog expansion](#try-live-catalog-expansion). Matinée checks SQLite first, then uses TMDB for missing titles and sparse filtered searches. OMDb provides a fallback for named titles. Include the release year to distinguish remakes.
- New titles, available credits, source passages, and MiniLM overview vectors persist across restarts. The panel reports how many titles were saved. Turn off live lookup independently of ChatGPT, or set `CINE_LIVE=0` for the whole service. The offline CLI now reuses cached MiniLM weights when available.
- Added regression tests for session isolation, model selection, provider outages, rate limits, duplicate imports, and offline retrieval after reopening the database.
- Added [Ask Matinée](#matinée-assistant) across the site. The keyboard-accessible panel supports linked title cards, expandable source quotes, and tab-scoped history. On small screens it fills the display.
- Added natural-language catalog search, follow-up filters, and SQL analytics. Validated filters produce parameterized SQLite queries capped at 50 titles. Sessions expire after inactivity.
- Combined structured filters with local MiniLM similarity for recommendations. Each suggestion includes comparable titles. Knowledge answers cite retrieved passages and decline questions with insufficient evidence.
- Added watchlist email drafts with separate approval and mock delivery. Editing a draft invalidates its approval. Clear chat now waits for server confirmation so a failed deletion can be retried.
- Added optional browser sign-in for ChatGPT in the [CLI](cineagent/README.md), saved registration reuse, and a live timeline of agent decisions. Cached embeddings, background model loading, and faster routing reduce waiting without printing model-loading progress bars.

#### Running and testing

- Added a FastAPI service behind the Express proxy. The proxy assigns session IDs, checks request origins, limits traffic, and keeps service credentials out of the browser. The site remains usable when the assistant is offline.
- Added `npm run dev:all` with shared connection settings and a local service token. Model requests and retries share a time budget bounded by the request deadline.
- Added isolated Docker Compose networking and a catalog readiness check. On a fresh installation, Compose seeds 2,000 synthetic titles in a separate volume. Existing real and sample catalogs take precedence.
- Added offline agent, proxy, and browser tests, including approval and prompt-injection checks. Restored missing npm lockfile dependencies so clean installs work across the Node CI matrix.

#### Title pages and awards

- Refreshed title pages, poster backgrounds, rating graphics, and the episode guide. Added a Specials section when available and a compact Matinée launcher for narrow screens.
- Updated Oscar records through award year 2025 and added individual and shared recipients. Missing IMDb IDs are filled only when the title and award year identify one record unambiguously.

#### Reliability and security

- Search and title lookups now share provider cooldowns and respect Retry-After headers. Search can serve cached results while OMDb limits requests.
- Added per-request script nonces, escaped embedded JSON, and validated outbound IMDb links. Cache resets now require a bearer token.
- Added configurable reverse-proxy trust. The assistant starts a new session when the client IP or browser user agent changes.
- Separated CLI session names from web sessions, improved recovery from unreadable sign-in registrations, excluded suspicious seed overviews from recommendations, and handled missing analytics values.
- Added a fallback for OpenAI requests that reject the storage setting and a graceful shutdown timeout for the HTTP service.
- Expanded regression coverage for awards, TV specials, provider throttling, browser security, session isolation, and model requests. Added image credits and documented the remaining [Tailwind build work](docs/issues/tailwind-prebuild.md).

### 2.1.0

- Added structured request logs, request IDs, quieter health checks, and validation for downloaded Oscar data.
- Introduced Jest and Supertest coverage, a GitHub Actions matrix for Node 18, 20, and 22, and a Docker build check.
- Made ratings and awards opt-in. Improved keyboard navigation, tab and drawer accessibility, responsive ratings, and history storage when browser storage is restricted.

### 2.0.0

- Indexed Oscar nominations by IMDb ID, introduced bounded caching, and moved data loading to asynchronous file operations.
- Added HTTPS for OMDb, security headers, rate limits, and validation for search inputs and telemetry. Added four-second provider timeouts, startup warnings for missing keys, and graceful shutdown.
- Added health and readiness endpoints, configurable ports, and a multi-stage Docker image running as an unprivileged user.

## Run locally

You need **Node.js 22 or 24**, npm, and an [OMDb API key](https://www.omdbapi.com/apikey.aspx). A [TMDB API key](https://www.themoviedb.org/settings/api) is optional; it adds richer cast, production, and TV information.

### 1. Install

```bash
git clone https://github.com/aambhipatel/cinematica.git
cd cinematica
npm ci
```

### 2. Add your API key

Copy [.env.example](.env.example) to a file named `.env` in the project root. On macOS/Linux:

```bash
cp .env.example .env
```

On PowerShell, use `Copy-Item .env.example .env` instead.

Set your OMDb key in `.env`:

```env
OMDB_API_KEY=your_omdb_api_key_here
PORT=3000
```

If you have a TMDB key, replace its placeholder in `.env`. Otherwise, leave `TMDB_API_KEY` blank. TVMaze and Wikidata are optional public sources that do not need keys.

### 3. Start the app

```bash
npm start
```

Open [localhost:3000](http://localhost:3000). For automatic restarts while editing, use `npm run dev` instead.
## Technical reference

Implementation, configuration, and API notes.

### Project structure

```text
app.js                  Express routes, middleware, logging, health checks
aggregation.js          Provider fallbacks, TV metadata, episode merging, caching
search-results.js       Search validation and result mapping
validators.js           ID validation and safe JSON embedding
oscars-browser.js       Ceremony index and award filtering
agent-proxy.js          Matinée session proxy
cineagent/              Python agents, FastAPI service, CLI, SQLite catalog
public/                 Browser scripts and images
views/                  EJS templates (index.ejs holds the main UI, CSS, and JS)
oscar-nominations.json  Bundled Oscar records
imdb-top-100.json       Local recommendation pool
tests/                  Jest and Supertest suites
.github/workflows/      CI: tests and Docker build
Dockerfile              Multi-stage production image
```

Express and EJS, with no frontend framework or build step. Tailwind CSS, Outfit, and Font Awesome load from CDNs.

### Configuration

| Variable | Default | Purpose |
| --- | --- | --- |
| `OMDB_API_KEY` | None | Required for search and primary title records. |
| `TMDB_API_KEY` | None | Optional enrichment for movies and TV. |
| `PORT` | 3000 | HTTP port. |
| `TVMAZE_ENABLED` | true | Set to false to disable TVMaze fallbacks. |
| `WIKIDATA_ENABLED` | true | Set to false to disable Wikidata fallbacks. |
| `LOG_LEVEL` | info | Pino log level (silent in tests). |
| `NODE_ENV` | Unset | Set to production when deployed. |

API keys stay on the server. Only OMDb is required; optional sources can fail without breaking a page.

### How a request flows

```text
Browser search -> /api/search -> OMDb search -> matching titles
                                              |
                                      user chooses a title
                                              |
                                  /search?title=tt... -> OMDb details
                                              |
                              optional enrichment + local Oscar index
                                              |
                                         EJS details page
```

Search uses OMDb's `s` parameter. Choosing a result fetches details by IMDb ID (`i`), which avoids ambiguous title lookups, and only for that title. Legacy title-only links (`t`) still work.

### Sources and data rules

| Information | Source and behavior |
| --- | --- |
| Search and primary records | OMDb. |
| IMDb, Rotten Tomatoes, Metacritic | OMDb only. Rotten Tomatoes is the critic Tomatometer; there is no audience score. |
| Other viewer ratings | TMDB, plus TVMaze for TV, each shown with its own name and scale. |
| Cast and production | TMDB, with TVMaze and OMDb fallbacks. Wikidata fills some production facts. |
| Budget and box office | Budget: TMDB, then Wikidata. Box office: OMDb, TMDB, then Wikidata. Currencies are not converted. |
| Seasons and episodes | TMDB, TVMaze, and OMDb, merged by season and episode. Episode ratings can come from OMDb. |
| Posters | OMDb, then TMDB, then TVMaze. |
| Oscars | Bundled records for 1927/28 through 2025, indexed by IMDb ID. Missing IDs are filled only when a title and year match exactly one record. |
| Primetime Emmys | OMDb award counts, then Wikidata honors. Wikidata coverage is incomplete and labeled as such. |

Cinematica does not scrape provider sites. A missing Rotten Tomatoes or Metacritic score is left blank, never replaced by another source's rating. Fresh/Rotten icons use a 60% threshold, and Certified Fresh is never inferred.

**TV figures:** Average runtime uses regular-episode runtimes, falling back to provider figures. Watch time sums aired regular episodes (specials and unaired episodes excluded) and may estimate missing runtimes. Estimates are marked with ~.

**Episode ratings:** A season average uses one source and shows how many episodes were rated. Sources are never averaged together. Synopses and scores stay hidden until you open or enable them.

### URLs and browser state

| View | Example |
| --- | --- |
| Search results | `/search?q=batman&page=2&type=movie&year=1989` |
| Exact title details | `/search?title=tt0096895` |
| Details with a return link | `/search?title=tt0096895&from=%2Fsearch%3Fq%3Dbatman` |
| Legacy title-only details | `/search?title=Oppenheimer` |

`/` also accepts `q`. The `from` value must be a local results URL; anything else is discarded.

The History API records searches, filters, and pages, so Back and Forward restore results and scroll position. Up to 20 result pages are cached in the browser for an hour. Your ten most recent submitted searches are kept in localStorage; opening a result doesn't add one.

### Search API

```http
GET /api/search?q=batman&page=1&type=all&year=1989
```

| Parameter | Rules |
| --- | --- |
| `q` | Required, 1-100 characters after trimming. |
| `page` | Integer 1-100, default 1. |
| `type` | `all` (default), `movie`, or `series`. The API also accepts `episode`; the UI does not offer it. |
| `year` | Optional four-digit year, 1888 to the current year + 5. |

A response contains `query`, `page`, `totalResults`, `totalPages`, and `results` (each with `imdbId`, `title`, `year`, `type`, and `poster`). It never includes raw provider data, plots, runtimes, or ratings. Results are deduplicated by IMDb ID, episodes are excluded unless requested, and on page 1 exact title matches come first. `totalResults` is the provider's count before local filtering.

| Outcome | Status |
| --- | --- |
| Valid results or no matches | 200 (no matches returns an empty `results` array) |
| `q` is an IMDb ID (`tt` plus 7-10 digits) | 200 with empty results and a `redirect` to the exact title; no provider call |
| Invalid input | 400 with a validation code |
| Query too broad | 422, `REFINE_QUERY` |
| Rate limit exceeded | 429, `RATE_LIMITED` |
| Provider, key, quota, or network failure | 502, `SOURCE_UNAVAILABLE` |

Errors share one envelope:

```json
{ "error": { "code": "SOURCE_UNAVAILABLE", "message": "Search is temporarily unavailable. Please retry." } }
```

### Episode APIs and other routes

| Method and path | Purpose |
| --- | --- |
| `GET /api/title/:imdbId/signals` | Scores and awards, loaded when the viewer opens the ratings panel. |
| `GET /api/title/:imdbId/providers?region=US` | Streaming, rental, and purchase options. The chosen region is remembered in a cookie. |
| `GET /resolve/tmdb/:mediaType/:tmdbId` | Redirects a TMDB movie or TV ID to its IMDb detail page when a match exists. |
| `GET /oscars` and `GET /oscars/:ceremony` | Latest or specific ceremony; supports `category` and `status` filters. |
| `GET /api/title/:imdbId/seasons` | Season list (`imdbId`, `seasons`, `partial`). |
| `GET /api/title/:imdbId/seasons/:n` | Episodes and availability flags for one season. |
| `GET /api/spotlight` | Random picks from the local recommendation pool. |
| `GET /healthz` | Liveness and uptime. |
| `GET /readyz` | Readiness (Oscar index loaded) with index and cache counts; 503 until ready. |
| `POST /cache/reset` | Clears the search cache and reports counts. Requires a bearer token. |
| `POST /log` | Receives a client telemetry message; returns 204. |

Episode routes take an IMDb ID and a season number from 0 to 200 (0 is specials). Errors: 400 invalid input, 404 not a series or season not found, 429 throttled, 502 provider failure. An empty season returns 200 with no episodes. API routes use the JSON error envelope above; page routes may return HTML errors.

### Caching and resilience

- **Shared cache:** One in-memory LRU cache holds up to 500 entries, evicting the least recently used first. At most 100 of them are search pages. It is per process and lost on restart.
- **Expiry:** Complete records last one hour; partial results last one minute. Search errors are never cached.
- **Duplicate requests:** Identical in-flight requests share work. The browser cancels superseded search and season requests.
- **Timeouts and backoff:** Provider calls time out after four seconds. A 429 pauses that provider for its Retry-After time (60 seconds if absent) while others continue.
- **Episode ratings:** Opening a season can add one OMDb request. There is no prefetching and no per-episode fetch loop.

### Security, logging, and operations

Helmet sets security headers and the Content Security Policy.

| Request scope | Limit per IP |
| --- | --- |
| Global | 300 requests / 15 minutes |
| Rendered search pages | 30 requests / minute |
| Search API | 30 requests / minute |
| Episode APIs (shared) | 30 requests / minute |
| Client telemetry | 20 requests / 15 minutes |

Request bodies are capped at 10 KB and telemetry messages at 200 characters.

Pino writes structured logs with request IDs. Logs record query length and cache outcomes rather than raw queries, never include API keys, and skip routine health checks.

SIGTERM and SIGINT stop new connections and let active requests finish, with a five-second forced exit. `/readyz` checks the local Oscar index, not live provider connectivity.

## Deployment

The Docker image uses Node.js 20 Alpine, installs production dependencies, and runs as an unprivileged user.

```bash
docker build -t cinematica .
docker run --rm --name cinematica -p 3000:3000 --env-file .env cinematica
```

The image sets `NODE_ENV=production`. Its health check calls `/healthz`; use `/readyz` when you need startup readiness. `POST /cache/reset` is disabled unless you set `CACHE_RESET_TOKEN`; send it as a bearer token. Rate limits and caches are per process.

## Matinée assistant

An optional **Ask Matinée** chat drawer backed by the Python service in `cineagent/`. The browser talks only to same-origin Express routes (`/api/agent/*`), never to Python directly. If the service is down, the site still works and the chat shows "Assistant is unavailable right now".

```mermaid
flowchart LR
    Browser["Browser (views/cineagent.ejs + public/cineagent.js)"]
    Node["Express proxy (/api/agent/*, agent-proxy.js)"]
    Agent["Matinée FastAPI (127.0.0.1:8001)"]
    Core["Orchestrator + Email Guard"]
    DB["SQLite catalog, sessions & mock drafts"]
    CLI["CLI (cineagent.channels.cli)"]

    Browser -->|Same-origin POST + HttpOnly cookie| Node
    Node -->|Validated JSON + server session_id| Agent
    Agent --> Core
    Core --> DB
    Core -->|Missing title or too few matches| Providers[TMDB and OMDb]
    Providers -->|Screen metadata and plot| Encoder[Local MiniLM]
    Encoder -->|Persist title and vector| DB
    CLI --> Core
```

### Run Node and Matinée together

```bash
npm run dev:all
```

This starts Node and FastAPI on loopback (using `cineagent/.venv` when present) with a shared local token. A remote `AGENT_URL` skips the local Python process. Each message prints a timed route in the terminal; set `CINE_TRACE=0` to turn that off.

On local development runs, ChatGPT requests appear in cyan, completed responses in green, local steps in yellow and errors in red. Set `NO_COLOR=1` for plain text. Each call shows the system instructions and input (including recent turns and candidate films when supplied), the model and effort, and the completed output before validation. The timer measures that attempt. Local-only turns make no ChatGPT request.

**Privacy**  Treat terminal output as chat history. Headers and error bodies are excluded. Redaction masks common credentials, email addresses and phone numbers but can miss personal details. Before recording or sharing logs, set `CINE_TRACE_PROMPTS=0` in the root `.env` or shell and restart. Prompt logging stays off for production and externally hosted agents.

On localhost, open **Ask Matinée**, choose **Continue with ChatGPT**, and finish consent in your browser. When the panel says **ChatGPT connected**, start chatting. Sign out to return to local rules. ChatGPT receives your prompt, recent turns, and selected catalog context, and a failed plan request never falls back to API billing. Sign-in needs Node, Python, and your browser on the same machine, and it is disabled in Compose. By default, login lasts until the temporary session ends, the service restarts, or the account is idle for 30 minutes.

On Windows, check **Keep me signed in** before connecting. Wait for the connected status. Access tokens stay in Python memory. Matinée encrypts the refresh token and model identifier with [Windows DPAPI](https://learn.microsoft.com/en-us/windows/win32/api/dpapi/nf-dpapi-cryptprotectdata) under `%LOCALAPPDATA%\CineAgent\`. If storage is unavailable, the session stays temporary. The CLI remains temporary.

Return with the same Windows user, browser profile and hostname. The private browser cookie lasts up to a year and renews on connection. A different browser or a cleared cookie requires another login. Sign out before clearing cookies so Matinée can find and remove the saved credential. If remote revocation fails, disconnect Matinée in ChatGPT settings. Software running as your Windows user can still access your credentials.

If restoration fails while offline, use local rules and choose **Reconnect** when online. Expired or revoked authorization requires a new sign-in. See [OpenAI's plan usage guide](https://developers.openai.com/siwc/token-sharing-open-source).

### Try live catalog expansion

With a real catalog, the [local embedding dependencies](cineagent/README.md#choose-a-catalog), and a catalog API key, the panel automatically looks up missing titles on TMDB or OMDb. This works independently of ChatGPT.

1. Ask `Find movie "The Station Agent" (2003)`. On a miss, the panel reports how many titles were saved.
2. Ask `Summarize The Station Agent` or `Recommend movies like The Station Agent`. The saved records survive a restart.
3. Try `Find 2 French drama movies from 2008`. With too few matches, Matinée can find more titles on TMDB, then reapply the original SQLite filters.

Only the real catalog expands; synthetic samples and the Compose catalog stay local. Catalog providers receive search terms (titles, people, filter values), and free-form queries are ranked locally. The catalog grows on demand and stays incomplete, so analytics cover stored titles only.

### Run with Docker Compose

```bash
docker compose up --build
```

Compose publishes only port 3000. The Python `agent` service sits on an isolated internal network with no host ports, so only the Node container can reach it. The catalog comes from `cineagent/data/real.db`, then `sample.db`; with neither, Compose seeds 2,000 fictional titles once into the `sample-data` volume (an explicit `CINE_DB` disables the fallback). The agent's health check uses `/readyz` and requires a readable, non-empty catalog.

### Assistant environment variables

| Variable | Default | Purpose |
| --- | --- | --- |
| `AGENT_URL` | `http://127.0.0.1:8001` | FastAPI base URL used by `agent-proxy.js`. |
| `CINE_LIVE` | `1` | Set to `0` to block live catalog lookups. |
| `TMDB_API_KEY`, `OMDB_API_KEY` | Optional | `dev:all` reads shell values, then `cineagent/.env`, then root `.env`. TMDB powers lookup and discovery; OMDb is a title fallback. |
| `AGENT_PROXY_TIMEOUT_MS` | `65000` | Node request timeout in ms. `AGENT_TIMEOUT_MS` is the legacy name. |
| `AGENT_TOKEN` | Optional | Shared service credential; use the same value for separate launches. |
| `AGENT_RATE_LIMIT` | `30` | Requests per minute per IP on `/api/agent/*`. |
| `AGENT_ORIGIN` | Request origin | Optional explicit allowed `Origin` for the proxy's CSRF check. |
| `FASTAPI_HANDLER_TIMEOUT_S` | `60` | Python request timeout. `AGENT_TIMEOUT_SECONDS` is the legacy name. |
| `LLM_RETRY_BUDGET_S` | `20` | Shared seconds for model attempts and backoff, capped by the request deadline. |

The interactive CLI is documented in `cineagent/README.md`. Watchlist email actions are mock-only and need explicit Draft, Edit, Approve, and Send steps; editing resets approval.

## Development and verification

| Command | Purpose |
| --- | --- |
| `npm run dev` | Start with Node's file watcher. |
| `npm run dev:all` | Start Node and the local Matinée service together. |
| `npm start` | Start the HTTP server. |
| `npm test` | Run Jest/Supertest with open-handle detection. |

Tests mock all external HTTP and use dummy credentials, so no API keys or `.env` file are needed. They cover search and episode validation, provider fallbacks, rate limits, caching, Oscar indexing, TV calculations, the Matinée proxy, and chat UI security.

The 2.2.0 run passed 193 Node tests across 12 suites and 117 Python tests; Ruff and Black also passed.

GitHub Actions runs the tests and gates a Docker build on them. Its matrix lists Node 18, 20, and 22, which differs from the local requirement. Use Node 22 or 24 locally.
## Credits and licensing

- [OMDb](https://www.omdbapi.com/) supplies primary title records and selected rating data. See its [terms](https://www.omdbapi.com/legal.htm).
- [TMDB](https://www.themoviedb.org/) supplies optional enrichment. This product uses the TMDB API but is not endorsed or certified by TMDB. See its [API documentation](https://developer.themoviedb.org/docs/getting-started).
- [TVMaze](https://www.tvmaze.com/api) supplies optional TV data under [CC BY-SA](https://creativecommons.org/licenses/by-sa/4.0/).
- [Wikidata](https://www.wikidata.org/wiki/Wikidata:Data_access) supplies optional structured facts under CC0.
- [Zachary Delventhal's Oscar dataset](https://github.com/delventhalz/json-nominations) supplies the historical Oscar records. No local Emmy dataset is bundled.
- [Outfit](https://fonts.google.com/specimen/Outfit), [Font Awesome](https://fontawesome.com/), and [Tailwind CSS](https://tailwindcss.com/) support the interface.
- Image sources and ownership notices are recorded in [rating logo credits](public/images/ratings/SOURCES.md) and [award image credits](public/images/awards/SOURCES.md).

The package declares the [ISC license](https://opensource.org/license/isc). External data, logos, and award imagery retain their own licenses and ownership; the code license does not replace those terms.

# Cinematica

**Version 2.2.0** · [Release notes](#220)

Explore movies and TV shows. Form your own opinion.

Cinematica brings together cast, production details, episode guides, and awards in one place. Ratings stay hidden until you choose to reveal them, so you can learn about a title before seeing what others think.

[What you can do](#what-you-can-do) · [Run locally](#run-locally) · [Technical reference](#technical-reference) · [Deployment](#deployment) · [Changelog](#changelog)

## What you can do

- **Find the right title.** Search, filter by movie or TV series and year, then choose from the matching results.
- **Keep a watchlist.** Save up to 200 titles in your browser, mark them watched, and give them a personal rating in half-star steps. Import or export your list as JSON.
- **Find where to watch.** Choose a region to see streaming, rental, and purchase options from TMDB and JustWatch.
- **Explore Oscar history.** Open the Oscars archive and filter a ceremony by category, winners, or nominees.
- **Ask CineAgent about a title.** On a details page, try “Something like this” while the **Asking about** chip is visible. Dismiss the chip to clear the title context.
- **Explore the facts.** View available cast, crew, runtime, production, budget, and box office information, with source attribution.
- **Browse a series.** Switch seasons, open episode synopses, and see air dates and runtimes. Episode ratings have their own opt-in toggle.
- **Reveal reviews on your terms.** Compare separately labeled scores from IMDb, Rotten Tomatoes, Metacritic, TMDB, and TVMaze when available.
- **See who received an Oscar.** Browse wins and nominations, with individual and shared recipients where the records include them. TV titles can also show available Primetime Emmy honors.
- **Take a closer look.** Click a poster to enlarge it. The surrounding background picks up the poster's colors.
- **Pick up where you left off.** Revisit your ten most recent submitted searches, or explore five randomized Spotlight recommendations.

Missing information stays missing. Cinematica does not invent scores, award recipients, or production figures.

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

## Using Cinematica

1. Submit a title, such as Batman or The Office. Choose the intended result rather than accepting the first title match.
2. Narrow the results with the type and year filters, or move between pages.
3. Open a title to explore its details. Use **Back to results** or the browser Back button to return to your search.
4. Hover over **Your rating** to preview a score. Click or tap the left or right half of a star to save it. Select the same rating again to clear it. With a keyboard, use the arrow keys to adjust and Delete to clear. Open **Ratings & awards** when you want to see public scores and awards.
5. For a TV show, open **Episodes & Seasons**. Choose a season, expand an episode for its synopsis, and enable **Show ratings** if you want episode scores.

You can also search by an IMDb ID, such as tt0096895, to open that exact title directly. Search URLs can be bookmarked and shared.

Search history is stored in your browser's localStorage. Only submitted searches enter that history; opening a result or recommendation does not add another search.

## Technical reference

The sections below describe the implementation, configuration, and API behavior.

### Project structure

```text
app.js                    Express routes, middleware, logging, health, startup/shutdown
aggregation.js            Provider fallbacks, TV metadata, episode merging, caching
search-results.js         Search validation, response mapping, search-page cache policy
validators.js             Common ID validation and safe JSON embedding
oscars-browser.js         Ceremony index and award filtering
agent-proxy.js            CineAgent session proxy and cached title context
cineagent/                Python agents, FastAPI service, CLI and SQLite catalog
public/                   Browser controls for ratings, watchlists, providers and chat
views/oscars.ejs          Oscar ceremony archive
views/index.ejs           Server-rendered interface, inline CSS, and browser JavaScript
public/images/            Locally served rating logos and award imagery
oscar-nominations.json    Bundled historical Oscar records
imdb-top-100.json         Local recommendation pool
tests/                    Jest and Supertest suites
.github/workflows/ci.yml   Test matrix and Docker build checks
Dockerfile                Multi-stage production image
```

The app uses Express and EJS without a frontend framework or build step. Tailwind CSS, Outfit, and Font Awesome load from external CDNs; local images are served from public/.

### Configuration

| Variable | Default | Purpose |
| --- | --- | --- |
| `OMDB_API_KEY` | None | Required for title searches and primary records. |
| `TMDB_API_KEY` | None | Optional movie/TV enrichment. Leave blank if unused. |
| `PORT` | 3000 | HTTP listening port. |
| `TVMAZE_ENABLED` | true | Set to false to disable TVMaze fallbacks. |
| `WIKIDATA_ENABLED` | true | Set to false to disable Wikidata fallbacks. |
| `LOG_LEVEL` | info | Pino logging level; defaults to silent during tests. |
| `NODE_ENV` | Unset | Set to production for deployment; tests use test. |

The API keys remain on the server. Basic operation needs only OMDb; optional provider failures should leave the available information usable.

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

A search uses OMDb's s parameter. Selecting a result uses its IMDb ID with OMDb's i parameter, avoiding another ambiguous title lookup. Legacy title-only detail links still use t for compatibility.

The server fetches details only for the selected title, not every search result. TMDB search fallback and per-result rating enrichment are not implemented.

### Sources and data rules

| Information | Sources and behavior |
| --- | --- |
| Search results and primary records | OMDb. Search returns title, year, type, IMDb ID, and an approved poster URL. |
| IMDb, Rotten Tomatoes, Metacritic | OMDb only. Rotten Tomatoes is the critic Tomatometer score; an audience score is not supplied by the current integration. |
| Additional viewer ratings | TMDB, plus TVMaze for TV. Each keeps its own name and scale. |
| Cast and production | TMDB, with TVMaze TV cast/network fallbacks and available OMDb fields. Wikidata can fill selected production facts. |
| Movie budget / box office | Budget: TMDB then Wikidata. Box office: OMDb then TMDB then Wikidata. Sources can represent different markets; currencies are not converted. |
| Seasons and episodes | TMDB, TVMaze, and OMDb season responses, merged by season/episode identity. Selected seasons can obtain IMDb episode scores from OMDb. |
| Posters | OMDb, then TMDB, then TVMaze. Failed poster images try available alternatives. |
| Oscars | Local records indexed by IMDb ID. The bundled dataset covers award years 1927/28 through 2025. Person names appear only where recorded for individual/team categories, including Best Casting. Missing IMDb IDs are resolved only from unambiguous same-year/title records in the dataset; unresolved records cannot be linked to details. |
| Primetime Emmys | Explicit OMDb award counts, then recorded Wikidata honors. Incomplete Wikidata coverage is labeled; unrelated award totals are not treated as Emmys. |

No provider-site scraping or Trakt integration is used for title/rating data. Missing Rotten Tomatoes or Metacritic scores are not replaced with another source's rating. Fresh/Rotten critic icons use the 60% threshold; Certified Fresh is not inferred from the score alone.

**TV calculations:** Average runtime uses available regular-episode runtimes, then provider runtime fallbacks. Watch time sums known aired regular episodes and may estimate missing runtimes. Specials and future/unknown-date episodes are excluded. Approximate figures are marked with ~. An ended show's known episode count can help estimate missing coverage; an ongoing show's future-inclusive count is not multiplied into watch time.

**Episode ratings:** A season average uses one named source's ratings and shows how many episodes were rated. Different provider populations are not averaged together. Episode synopses and scores remain concealed until opened or enabled, respectively.

### URLs and browser state

| View | Example |
| --- | --- |
| Search results | `/search?q=batman&page=2&type=movie&year=1989` |
| Exact title details | `/search?title=tt0096895` |
| Details with a return link | `/search?title=tt0096895&from=%2Fsearch%3Fq%3Dbatman` |
| Legacy title-only details | `/search?title=Oppenheimer` |

The root path also accepts a q query for results. The from value must be a validated local results URL; external or malformed return links are discarded.

The History API records searches, filters, and pagination. Filter changes restart at page 1. Back/Forward restores search state and scroll position from fresh cached results. Up to 20 successful result pages are stored in memory and tab-scoped sessionStorage for one hour. Browser storage failures degrade safely.

### Search API

```http
GET /api/search?q=batman&page=1&type=all&year=1989
```

| Parameter | Rules |
| --- | --- |
| `q` | Required string, 1–100 characters after trimming. Internal whitespace is collapsed. |
| `page` | Integer 1–100, default 1. Leading-zero forms such as 01 are rejected. |
| `type` | all (default), movie, or series. The API also accepts episode explicitly; the UI offers only All / Movies / TV Series. |
| `year` | Optional four-digit year, 1888 through the current server year + 5. Blank means no filter. |

A successful response contains query, page, totalResults, totalPages, and results. Each result contains imdbId, title, year, type, and poster. Missing/unsafe posters become null. Responses contain no raw provider objects, plots, runtimes, or ratings.

Results are deduplicated by IMDb ID. Episodes are filtered out unless requested explicitly. On page 1, exact case-insensitive title matches are pinned first; other provider ordering is preserved. totalResults remains the provider's count before local filtering; totalPages is its count divided by ten, rounded up and capped at 100.

| Outcome | HTTP status / behavior |
| --- | --- |
| Valid results or no matches | 200; no matches returns an empty results array. |
| q matches tt plus 7–10 digits | 200 with an empty results envelope and a redirect field pointing to exact-ID details; no provider call. |
| Invalid input | 400 with a validation code. |
| Query too broad | 422, REFINE_QUERY. |
| Rate limit exceeded | 429, RATE_LIMITED. |
| Provider/key/quota/network failure | 502, SOURCE_UNAVAILABLE. |

API errors use a consistent envelope:

```json
{ "error": { "code": "SOURCE_UNAVAILABLE", "message": "Search is temporarily unavailable. Please retry." } }
```

### Episode APIs and other routes

| Method and path | Purpose |
| --- | --- |
| `GET /api/title/:imdbId/signals` | Loads scores and awards on demand when the viewer opens the panel. |
| `GET /api/title/:imdbId/providers?region=US` | Lists streaming, rental, and purchase options. A region selection is remembered in a cookie. |
| `GET /resolve/tmdb/:mediaType/:tmdbId` | Resolves a TMDB movie or TV ID to the IMDb detail page when a match exists. |
| `GET /oscars` and `GET /oscars/:ceremony` | Opens the latest or a specific ceremony. Supports `category` and `status` filters. |
| `GET /api/title/:imdbId/seasons` | Returns imdbId, seasons, and partial. |
| `GET /api/title/:imdbId/seasons/:n` | Returns episode metadata and availability flags for one season. |
| `GET /api/spotlight` | Returns randomized entries from the local recommendation pool. |
| `GET /healthz` | Process liveness and uptime. |
| `GET /readyz` | Oscar-index readiness plus indexed movie/cache entry counts; 503 until the index is available. |
| `POST /cache/reset` | Clears the primary search cache and reports entry counts. Requires a bearer token. |
| `POST /log` | Receives a client telemetry message; returns 204. |

Episode routes accept IMDb IDs with tt plus 7–10 digits and canonical season integers 0–200; 0 represents specials. Responses use 400 for invalid parameters, 404 for missing/non-series titles or absent seasons, 502 for provider failure, and 429 for throttling. A genuinely empty season returns 200 with an empty episodes array. The JSON error envelope above applies to these APIs; rendered page routes can return HTML errors.

### Caching and resilience

- **One shared LRU cache:** Up to 500 entries. LRU means the least recently used entries are evicted when capacity is reached.
- **Search partition:** At most 100 entries can be search-result pages, limiting browse churn against title/season data. Keys include normalized lowercase query, page, type, and year. No-match successes may be cached; search errors are not cached.
- **Expiry:** Complete records normally live for one hour. Partial/unavailable aggregation results use a one-minute expiry. Browser result caching is separate from the server cache.
- **Namespaces:** Search results and exact-ID details use v4 keys; aggregated title/search/season records use v3 keys. Reset clears all of them. The cache is in memory, per process, and is lost on restart.
- **Duplicate requests:** Matching in-flight searches/title/season requests share work. The browser aborts superseded search and season requests and ignores stale responses.
- **Bounded enrichment:** Provider calls are capped at four seconds, with bounded aggregation phases and up to four workers for season statistics. The Oscar dataset's startup download fallback has its own ten-second timeout.
- **Provider backoff:** HTTP 429 triggers a provider-host cooldown using Retry-After, or 60 seconds if absent. Other providers can continue.
- **Lazy episode upgrades:** Selecting a season can add one OMDb season request for episode ratings, reusing cached runtime data without renewing the existing successful expiry. No episode-by-episode OMDb fetch loop or next-season prefetch is used.

### Security, logging, and operations

Helmet sets security headers and the Content Security Policy. Interactive poster and guide controls use explicit event listeners compatible with the policy.

| Request scope | Limit per IP |
| --- | --- |
| Global | 300 requests / 15 minutes |
| Rendered search pages | 30 requests / minute |
| Search API | 30 requests / minute |
| Episode APIs, shared between both routes | 30 requests / minute |
| Client telemetry | 20 requests / 15 minutes |

JSON request bodies are limited to 10 KB. Telemetry messages are limited to 200 characters and stripped of control characters.

Pino emits structured logs with request IDs. Search-result events record query length, cache outcomes, and counts rather than raw query text; detail lookups record title length and whether the input was an IMDb ID. API keys and full upstream request configurations are not logged. Routine health polling is excluded from automatic request logs.

SIGTERM and SIGINT stop accepting new connections and allow active requests to finish, with a five-second forced-exit timeout. Health/readiness endpoints support process monitoring; readiness checks the local Oscar index, not live provider connectivity.

## Deployment

The Docker image uses Node.js 20 Alpine, installs production dependencies, includes local image assets, and runs as an unprivileged user.

```bash
docker build -t cinematica .
docker run --rm --name cinematica -p 3000:3000 --env-file .env cinematica
```

Set `NODE_ENV`=production for a deployed process. The image already sets it. The image's health check calls /healthz; use /readyz separately when startup readiness matters.

The server disables `POST /cache/reset` unless you set `CACHE_RESET_TOKEN`. Send the configured value as a bearer token in the Authorization header. All rate limits and caches are process-local.

## CineAgent assistant

Cinematica includes an optional **Ask CineAgent** chat drawer backed by the local Python service in `cineagent/`. The browser communicates only with same-origin Express routes (`/api/agent/*`), never with Python directly. If CineAgent is stopped or unavailable, the web app and chat button still load and show *"Assistant is unavailable right now"*.

```mermaid
flowchart LR
    Browser["Browser (views/cineagent.ejs + public/cineagent.js)"]
    Node["Express proxy (/api/agent/*, agent-proxy.js)"]
    Agent["CineAgent FastAPI (127.0.0.1:8001)"]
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

### Run Node and CineAgent together

```bash
npm run dev:all
```

`npm run dev:all` starts Node and FastAPI on loopback using `cineagent/.venv` when present. The launcher reads `AGENT_URL` from the shell or root `.env`. For local launches it shares one token, preferring the shell, root `.env`, then `cineagent/.env`, and generates a temporary token if none is set. A remote URL skips the local Python process. The web app remains usable during an assistant outage.

On localhost, open **Ask CineAgent** and choose **Continue with ChatGPT**. Complete consent in your default browser and return to the panel. Pick an available model or select **Local rules**. ChatGPT receives your prompt, recent turns and selected catalog context. Eligible calls use plan allowance or credits. Exact catalog requests can still run locally. A failed plan request never switches to API billing.

The desktop sign-in flow requires Node, Python and your browser on the same machine. It is disabled in Compose. Credentials stay in Python memory, scoped to the browser session. **Sign out** disconnects the plan. **Clear chat** also disconnects and clears history. Sign in again after a restart or 30 minutes of inactivity. See [OpenAI's plan usage guide](https://developers.openai.com/siwc/token-sharing-open-source).

The local `dev:all` terminal displays a timed route for each message. Set `CINE_TRACE=0` in the shell before launch to disable it.

### Try live catalog expansion

With a real catalog, the [local embedding dependencies](cineagent/README.md#choose-a-catalog), and a configured catalog key, the panel offers **Look up missing titles on TMDB / OMDb**. This switch works independently of ChatGPT.

1. Leave lookup enabled and ask `Find movie "The Station Agent" (2003)`. On a miss, the panel reports how many titles were saved.
2. Uncheck lookup and use local rules. Ask `Summarize The Station Agent` or `Recommend movies like The Station Agent`. The terminal shows local retrieval. The records also survive a restart and **Clear chat**.
3. Re-enable lookup and try `Find 2 French drama movies from 2008`. If there are too few matches, CineAgent can discover more titles on TMDB, then reapply the original SQLite filters.

Only the real catalog expands. Synthetic samples and the isolated Compose service stay local. The shared catalog contains titles, available credits, source text and local overview vectors. Catalog providers receive search terms such as titles, people and filter values. Free-form semantic queries rank stored descriptions locally. The catalog grows on demand and remains incomplete, so analytics describe stored titles only.

### Run with Docker Compose

```bash
docker compose up --build
```

`docker-compose.yml` publishes only port `3000` for the Node app. The Python `agent` service attaches solely to an isolated `internal: true` network (`agent-internal`) with no published host ports, so only the Node container can reach it.

Compose prefers `cineagent/data/real.db`, then `cineagent/data/sample.db`. With neither present it seeds 2,000 fictional titles once in the `sample-data` volume. An explicit `CINE_DB` disables fallback. The agent health check uses `/readyz` and requires a readable, nonempty catalog.

### Assistant environment variables

| Variable | Default | Purpose |
| --- | --- | --- |
| `AGENT_URL` | `http://127.0.0.1:8001` | Upstream FastAPI base URL used by `agent-proxy.js`. |
| `CINE_LIVE` | `1` | Set to `0` to block CineAgent catalog requests even if the panel asks for live lookup. |
| `TMDB_API_KEY`, `OMDB_API_KEY` | Optional | Local `dev:all` uses shell values, then `cineagent/.env`, then root `.env`. TMDB supports title lookup and discovery. OMDb provides a title fallback. |
| `AGENT_PROXY_TIMEOUT_MS` | `35000` | Node request timeout in ms. `AGENT_TIMEOUT_MS` is the legacy fallback. |
| `AGENT_TOKEN` | Optional | Shared service credential. Set the same value for separate launches. |
| `AGENT_RATE_LIMIT` | `30` | Per-IP requests per minute on `/api/agent/*`. |
| `AGENT_ORIGIN` | Request origin | Optional explicit allowed `Origin` for proxy CSRF checks. |
| `FASTAPI_HANDLER_TIMEOUT_S` | `30` | Python request timeout. `AGENT_TIMEOUT_SECONDS` is the legacy fallback. |
| `LLM_RETRY_BUDGET_S` | `20` | Shared seconds for attempts and backoff, capped by the request deadline. |

The interactive CLI remains available (`cineagent/README.md`). Watchlist email actions stay mock-only and require explicit Draft, Edit, Approve, and Send steps; editing resets approval.

## Development and verification

| Command | Purpose |
| --- | --- |
| `npm run dev` | Start with Node's file watcher. |
| `npm run dev:all` | Start Node and the local CineAgent FastAPI service together. |
| `npm start` | Start the HTTP server. |
| `npm test` | Run Jest/Supertest with open-handle detection. |

The JS suite mocks external HTTP globally and uses dummy test credentials, so it does not need real API keys or a local `.env` file. It covers search and episode validation, provider mapping/fallbacks, failure isolation, rate limits, telemetry, health checks, Oscar indexing, TV calculations, cache behavior, proxy session/origin/rate-limit/error handling, and JSDOM chat UI security and draft flows.

The 2.2.0 verification run passed 193 Node tests across 12 suites and 117 Python tests. Ruff and Black also passed. The suites use simulated provider responses for sign-in, catalog expansion, and regional availability.

GitHub Actions runs tests and gates a Docker build on their success. Its current matrix lists Node 18, 20, and 22; this is not the local runtime requirement, and lru-cache 11 declares support for Node 20 or Node 22 and newer. Use Node 22 or 24 for local development.

## Changelog

### 2.2.0

#### Watchlists, ratings, and discovery

- Added a browser-local watchlist with saved and watched filters, JSON import and export, and five interactive stars. Half-star steps preserve existing ratings on the ten-point storage scale.
- Moved public ratings and awards out of the initial title page HTML. The browser requests them when you open the panel.
- Added regional **Where to watch** listings with a labeled US fallback, plus TMDB-to-IMDb links.
- Added an Oscars archive with ceremony navigation, category filters, and separate views for wins and nominations.
- CineAgent can use the current title for follow-up questions. The proxy looks up context in its server cache without issuing another OMDb request.

#### Search and TV

- Renamed CineScope to Cinematica and introduced the amber interface.
- Added paginated title search with year and type filters. Selecting a result opens its exact IMDb record. Back and Forward restore filters, results, and scroll position.
- Added season and episode guides, opt-in episode ratings, runtime and watch-time estimates, and Primetime Emmy honors. The app combines available OMDb, TMDB, TVMaze, and Wikidata records and labels partial results.

#### CineAgent

- Added a live timeline to `npm run dev:all`. Each web chat request has a short ID and elapsed times for routing, model calls, database lookups, retrieval, and session updates. Set `CINE_TRACE=0` to disable it.
- Added **Continue with ChatGPT** to the localhost panel. Choose a model available to your account, check the connection indicator, switch to local rules, or sign out. Credentials stay in server memory for the session. Failed plan requests never fall back to API-key billing.
- Added [live catalog expansion](#try-live-catalog-expansion). CineAgent checks SQLite first, then uses TMDB for missing titles and sparse filtered searches. OMDb provides a fallback for named titles. Include the release year to distinguish remakes.
- New titles, available credits, source passages, and MiniLM overview vectors persist across restarts. The panel reports how many titles were saved. Turn off live lookup independently of ChatGPT, or set `CINE_LIVE=0` for the whole service. The offline CLI now reuses cached MiniLM weights when available.
- Added regression tests for session isolation, model selection, provider outages, rate limits, duplicate imports, and offline retrieval after reopening the database.
- Added [Ask CineAgent](#cineagent-assistant) across the site. The keyboard-accessible panel supports linked title cards, expandable source quotes, and tab-scoped history. On small screens it fills the display.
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

- Refreshed title pages, poster backgrounds, rating graphics, and the episode guide. Added a Specials section when available and a compact CineAgent launcher for narrow screens.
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

## Credits and licensing

- [OMDb](https://www.omdbapi.com/) supplies primary title records and selected rating data. See its [terms](https://www.omdbapi.com/legal.htm).
- [TMDB](https://www.themoviedb.org/) supplies optional enrichment. This product uses the TMDB API but is not endorsed or certified by TMDB. See its [API documentation](https://developer.themoviedb.org/docs/getting-started).
- [TVMaze](https://www.tvmaze.com/api) supplies optional TV data under [CC BY-SA](https://creativecommons.org/licenses/by-sa/4.0/).
- [Wikidata](https://www.wikidata.org/wiki/Wikidata:Data_access) supplies optional structured facts under CC0.
- [Zachary Delventhal's Oscar dataset](https://github.com/delventhalz/json-nominations) supplies the historical Oscar records. No local Emmy dataset is bundled.
- [Outfit](https://fonts.google.com/specimen/Outfit), [Font Awesome](https://fontawesome.com/), and [Tailwind CSS](https://tailwindcss.com/) support the interface.
- Image sources and ownership notices are recorded in [rating logo credits](public/images/ratings/SOURCES.md) and [award image credits](public/images/awards/SOURCES.md).

The package declares the [ISC license](https://opensource.org/license/isc). External data, logos, and award imagery retain their own licenses and ownership; the code license does not replace those terms.

# CineAgent in Cinematica

Keep the CLI. The browser will call same-origin Express routes, which forward requests to a private FastAPI service.

## Existing structure

- `app.js` is a CommonJS Express 5 entry point. It mounts routes directly and exports the app for Jest and Supertest. Axios and an LRU cache support `aggregation.js` and `search-results.js`. The home page, search results (`/search?q=…`) and details (`/search?title=…`) share `views/index.ejs`. JSON routes cover search, spotlight and TV seasons. Health, readiness, telemetry and cache reset also live in `app.js`.
- The template uses plain JavaScript, Tailwind CDN, inline CSS, Outfit and Font Awesome. Express serves `public/` at the root. No React or light-mode toggle was found. Match the current dark palette and amber accents using shared theme variables where available.
- Pino HTTP assigns request IDs. Helmet restricts browser connections to the same origin. The global IP limiter allows 300 requests per 15 minutes, with additional route-specific limiters. Express parses JSON up to 10 KB. Follow the existing JSON error envelope and redact cookies and request content from logs.
- The multi-stage Node 20 Alpine Dockerfile copies explicit files, runs as `node`, exposes port 3000 and checks `/healthz`. No Compose file exists. Preserve the current working tree, including uncommitted app and asset changes.
- The interactive CLI and demo call `Orchestrator(db).chat(message, key)`. It loads the SQLite session, dispatches the user's message, saves the turn and returns `AgentResult(text, data)`. Explicit mail commands reach `Email.handle` before model routing. Drafts use session results. Editing increments the revision and clears approval. Mock sending atomically checks owner, draft ID, unsent state and approved revision. ChatGPT sign-in is process-local to the CLI.

## Implementation sequence

1. **Python HTTP** — Add `cineagent/src/cineagent/channels/http.py` on `127.0.0.1:8001`. Validate and time-bound requests, keep SQLite connections on their owning worker, and adapt chat results, citations and owner-scoped draft state to JSON. Reuse the four mail operations and add health and database readiness probes. Never redispatch output. Test offline with pytest, including approval failures and the existing CLI suite. The current baseline is 82 tests, up from the 63 in the brief.
2. **Node proxy** — Add explicit `/api/agent/` POST routes with Axios timeouts, a dedicated IP limiter, origin checks and a random server-issued HttpOnly SameSite cookie. Ignore client session IDs. Use Pino metadata only and return a friendly unavailable error. Cover proxy and security cases with Jest and Supertest.
3. **Panel** — Mount one accessible drawer outside the template's page branches. Serve plain JS and CSS from `public/`. Render text safely, use validated IMDb IDs for detail links, expand cited passages and require separate draft, edit, approve and send actions. Test inert hostile content, keyboard focus, mobile layout and reduced motion. Use sessionStorage only. Clear chat needs an explicit session reset through both layers to invalidate old memory and rotate the cookie.
4. **Run together** — Add `npm run dev:all`, environment examples, a Mermaid diagram and tested startup instructions. Keep local Python on loopback. For Compose only, bind inside an isolated network shared with Node, publish no Python port and expose only Node to the host. Keep the web app usable during agent outages.

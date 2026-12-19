# Prebuild Tailwind CSS into `public/` and drop `unsafe-inline` from `style-src`

**Labels:** `security`, `tech-debt`, `csp`

---

**Context.** Patch 10 removed `'unsafe-inline'` from `script-src` (replaced with per-request nonces) and removed all inline `onclick`/`onerror` handlers from `views/index.ejs`. Two `'unsafe-inline'` entries remain, both in style directives:
- `style-src` — retained because `https://cdn.tailwindcss.com` is the Tailwind Play CDN, which injects `<style>` tags at runtime.
- `style-src-attr` — retained narrowly for dynamic style attributes set by JS.

The `script-src` tightening is the security-critical half and is done. This issue tracks the remaining `style-src` gap.

**Why it matters.** `style-src 'unsafe-inline'` is a weaker vector than `script-src 'unsafe-inline'` (CSS injection is not script execution in modern browsers), but it still permits style-attribute exfiltration via CSS selectors / `background-image` URLs in some configurations, and it blocks a strict CSP end-to-end. The Play CDN also cannot be SRI-pinned (dynamic script), so the current setup has an unpinned CDN dependency in the style path.

**Fix.**
1. Add a Tailwind build step: `tailwindcss -i ./src/input.css -o ./public/tailwind.css --minify` (pin the Tailwind CLI version in `package.json` `devDependencies`).
2. Replace `<script src="https://cdn.tailwindcss.com">` in `views/index.ejs` with `<link rel="stylesheet" href="/tailwind.css">` served from `public/`.
3. Move any inline `tailwind.config = {...}` script into `tailwind.config.js` at build time.
4. Drop `'unsafe-inline'` from `style-src`. Keep `style-src-attr 'unsafe-inline'` only if dynamic style attributes are still needed — scope it narrowly and document why.
5. Add the build step to the `Dockerfile` and to `npm test` / CI so a stale `public/tailwind.css` fails the build.
6. Update `tests/security.test.js` to assert `style-src` has no `'unsafe-inline'` (mirroring the existing `script-src` assertion).

**Acceptance criteria.**
- `GET /` `Content-Security-Policy` header contains no `'unsafe-inline'` in `style-src` (attr-scoped exception documented in a comment if kept).
- No `<script src="https://cdn.tailwindcss.com">` in `views/index.ejs`.
- `public/tailwind.css` is **gitignored and built in CI / Docker / local `prestart`** (not committed). Generating `public/tailwind.css` during CI, Docker builds, and `prestart`/`dev:all` keeps minified build artifacts out of git diffs and merge conflicts while guaranteeing the stylesheet always matches `views/index.ejs` and `tailwind.config.js`.
- Devtools console shows zero CSP violations on: `/`, `/search`, a title page, TV episode guide, poster modal, CineAgent drawer.

**Out of scope.** SRI on remaining CDN assets (Font Awesome, Outfit font) — separate issue if those stay on CDN.

const express = require('express');
const axios = require('axios');
const rateLimit = require('express-rate-limit');
const { randomBytes, randomUUID, createHash, timingSafeEqual } = require('crypto');
const { LRUCache } = require('lru-cache');
const { isImdbId, safeHttpsUrl } = require('./validators');
const { contextKey, searchKey } = require('./aggregation');
const { detailKey } = require('./search-results');

const POSTER_HOSTS = ['m.media-amazon.com', 'image.tmdb.org', 'static.tvmaze.com'];
const cookie = 'cineagent';
const unavailable = 'Assistant is unavailable right now';
const fail = (res, status, code, message) => res.status(status).json({ error: { code, message } });

// Keep the upstream path and payload allowlists together. Nothing in a request selects a host.
const endpoints = {
    '/chat': ['message', 'chatgpt', 'live'],
    '/account': ['action', 'remember'],
    '/email/draft': ['body'],
    '/email/edit': ['draft_id', 'body', 'revision'],
    '/email/approve': ['draft_id', 'revision'],
    '/email/send': ['draft_id', 'revision'],
    '/session/clear': [],
    '/context/clear': []
};

function extractTitleHint(message) {
    if (typeof message !== 'string') return '';
    const text = message.trim();
    if (!text) return '';
    const quoted = text.match(/["\u201c]([^"\u201d]{2,80})["\u201d]/);
    if (quoted) return quoted[1].trim();
    const patterns = [
        /\b(?:like|similar to|summarize|tell me about|what happens in|what is the plot of|what is the story of|about|analyze|review)\s+([^?.!,"]{2,60})/i,
        /\b(?:symbol|motif|ending|theme|themes)\s+(?:in|of|from)\s+([^?.!,"]{2,60})/i
    ];
    for (const re of patterns) {
        const m = text.match(re);
        if (!m) continue;
        const candidate = m[1].replace(/^(?:the (?:movie|film|show|series)|a|an)\s+/i, '').replace(/\s+\(\d{4}\)$/, '').trim();
        if (candidate && !/^(?:this|it|that|here|the (?:first|second|third|fourth|fifth|last) one|me|my|something|movies?|films?|shows?)$/i.test(candidate)) {
            return candidate;
        }
    }
    return '';
}

function lookupPreviewPoster(hint, cache, getTop100) {
    if (!hint) return { title: null, poster: null };
    const norm = hint.toLowerCase();
    // 1. Check in-memory searchCache first (0 upstream calls).
    if (cache && typeof cache.get === 'function') {
        const direct = cache.get(searchKey(hint));
        if (direct && direct.Title) {
            return { title: String(direct.Title), poster: safeHttpsUrl(direct.Poster, POSTER_HOSTS) };
        }
        if (typeof cache.values === 'function') {
            for (const val of cache.values()) {
                const movie = val?.movie || val;
                if (movie && typeof movie.Title === 'string' && movie.Title.toLowerCase() === norm) {
                    return { title: movie.Title, poster: safeHttpsUrl(movie.Poster, POSTER_HOSTS) };
                }
            }
        }
    }
    // 2. Check local IMDb Top 100 list (0 upstream calls).
    const list = typeof getTop100 === 'function' ? getTop100() : [];
    if (Array.isArray(list)) {
        const exact = list.find(item => typeof item?.title === 'string' && item.title.toLowerCase() === norm);
        if (exact) {
            return { title: exact.title, poster: safeHttpsUrl(exact.img, POSTER_HOSTS) };
        }
    }
    return { title: hint, poster: null };
}

// F4: Enrich { imdb_id, type } strictly from server-side searchCache (0 OMDb calls).
function enrichPageContext(raw, cache) {
    if (!raw || typeof raw !== 'object') return { enriched: null, miss: false };
    const imdbId = typeof raw.imdb_id === 'string' ? raw.imdb_id.trim() : '';
    const type = raw.type === 'series' ? 'series' : (raw.type === 'movie' ? 'movie' : null);
    if (!isImdbId(imdbId) || !type) return { enriched: null, miss: false };
    if (!cache || typeof cache.get !== 'function') {
        return { enriched: { imdb_id: imdbId, type, available: false }, miss: true };
    }
    const ctx = cache.get(contextKey(imdbId));
    const detail = cache.get(detailKey(imdbId));
    const movie = ctx?.movie || detail;
    if (!movie) {
        return { enriched: { imdb_id: imdbId, type, available: false }, miss: true };
    }
    const overviewRaw = ctx?.tmdb?.overview || (movie.Plot && movie.Plot !== 'N/A' ? movie.Plot : '');
    const overview = typeof overviewRaw === 'string' ? overviewRaw.slice(0, 400) : '';
    const yearRaw = String(movie.Year || '').match(/\d{4}/);
    const year = yearRaw ? Number(yearRaw[0]) : null;
    const genres = typeof movie.Genre === 'string' && movie.Genre !== 'N/A'
        ? movie.Genre.split(',').map(g => g.trim()).filter(Boolean).slice(0, 5)
        : [];
    const director = typeof movie.Director === 'string' && movie.Director !== 'N/A'
        ? movie.Director.slice(0, 120)
        : '';
    return {
        enriched: {
            imdb_id: imdbId,
            type,
            available: true,
            title: String(movie.Title || '').slice(0, 150),
            year,
            genres,
            director,
            overview
        },
        miss: false
    };
}

function clientFingerprint(req) {
    return createHash('sha256')
        .update((req.ip || '') + '|' + (req.get('user-agent') || ''))
        .digest();
}

function sameFingerprint(a, b) {
    return Buffer.isBuffer(a) && Buffer.isBuffer(b) && a.length === b.length && timingSafeEqual(a, b);
}

function createAgentProxy({
    logger,
    cache = null,
    getTop100 = null,
    max = Number(process.env.AGENT_RATE_LIMIT || 30),
    timeout = Number(process.env.AGENT_PROXY_TIMEOUT_MS || process.env.AGENT_TIMEOUT_MS || 65000),
    client = axios.create({
        baseURL: process.env.AGENT_URL || 'http://127.0.0.1:8001',
        // Authenticates the Express -> FastAPI hop only; the browser never sees this token
        // and continues to authenticate via its HttpOnly session cookie.
        headers: process.env.AGENT_TOKEN ? { 'X-Agent-Token': process.env.AGENT_TOKEN } : {},
        maxRedirects: 0, proxy: false, maxContentLength: 512 * 1024
    })
} = {}) {
    const router = express.Router();
    // Reject client-invented and previously cleared cookies, even if syntactically valid.
    // Values store { id, fingerprint, createdAt } to bind sessions to client IP + UA (Patch 3).
    const sessions = new LRUCache({ max: 10000, ttl: 30 * 60 * 1000, updateAgeOnGet: true });
    router.use(rateLimit({
        windowMs: 60000, max, standardHeaders: 'draft-7', legacyHeaders: false,
        handler: (req, res) => fail(res, 429, 'RATE_LIMITED', 'Too many messages. Try again shortly.')
    }));
    router.use((req, res, next) => {
        res.set('Cache-Control', 'no-store');
        const expected = process.env.AGENT_ORIGIN || req.protocol + '://' + req.get('host');
        if (process.env.CINE_LOCAL_LOGIN === '1' &&
            (!['127.0.0.1', '::1', '::ffff:127.0.0.1'].includes(req.socket.remoteAddress) ||
             !['localhost', '127.0.0.1', '[::1]'].includes(req.hostname))) {
            return fail(res, 403, 'LOCAL_ONLY', 'Open CineAgent on localhost.');
        }
        if (req.get('origin') !== expected) return fail(res, 403, 'ORIGIN_DENIED', 'Invalid request origin.');
        if (!req.is('application/json')) return fail(res, 415, 'INVALID_TYPE', 'JSON required.');
        next();
    });
    router.use(express.json({ limit: '10kb', inflate: false }));
    router.use((err, req, res, next) => {
        const status = err.status === 413 ? 413 : 400;
        return fail(res, status, 'INVALID_BODY', 'Check the request format and size.');
    });

    // Local-only poster preview for the CineAgent "Analyzing [movie]" indicator (0 upstream calls).
    router.post('/preview', (req, res) => {
        const message = typeof req.body?.message === 'string' ? req.body.message.slice(0, 1000) : '';
        const hint = extractTitleHint(message);
        if (!hint) return res.json({ title: null, poster: null });
        return res.json(lookupPreviewPoster(hint, cache, getTop100));
    });

    for (const [path, fields] of Object.entries(endpoints)) {
        router.post(path, async (req, res) => {
            const started = Date.now();
            const requestId = randomUUID();
            res.on('finish', () => logger?.info({
                requestId, route: path, status: res.statusCode, durationMs: Date.now() - started
            }, 'Assistant request'));
            if (path === '/chat' && /^\s*\/(?:approve|edit|send|draft)\b/i.test(req.body?.message)) {
                return fail(res, 400, 'USE_DRAFT_CONTROLS', 'Use the email controls to manage drafts.');
            }
            const token = (req.get('cookie') || '').split(/;\s*/).find(part => part.startsWith(cookie + '='))?.slice(cookie.length + 1);
            const fingerprint = clientFingerprint(req);
            const entry = token && sessions.get(token);
            let id = entry?.id;
            const origin = req.get('origin') || '';
            const isHttps = req.secure || origin.startsWith('https:');
            if (process.env.NODE_ENV === 'production' && !isHttps) {
                logger?.warn({ requestId, route: path }, 'Issuing non-Secure cineagent cookie over HTTP in production');
            }
            const options = { path: '/api/agent', httpOnly: true, sameSite: 'strict', secure: isHttps };
            const clear = path === '/session/clear';
            if (entry && !sameFingerprint(entry.fingerprint, fingerprint)) {
                logger?.warn({ requestId, route: path }, 'Session fingerprint mismatch; minting new session');
                sessions.delete(token);
                id = undefined;
            }
            if (clear && !id) {
                res.clearCookie(cookie, options);
                return res.json({ cleared: true });
            }
            if (!id) {
                id = randomUUID();
                sessions.set(id, { id, fingerprint, createdAt: Date.now() });
                res.cookie(cookie, id, options);
            }
            const payload = { session_id: id };
            const account = path === '/account';
            const signingIn = account && req.body?.action === 'login';
            const authCookie = 'cineagent_auth';
            const stored = (req.get('cookie') || '').split(/;\s*/)
                .find(part => part.startsWith(authCookie + '='))?.slice(authCookie.length + 1);
            // Mint a new secret on login. FastAPI only receives its digest.
            const secret = signingIn ? randomBytes(32).toString('hex') :
                (/^[a-f0-9]{64}$/.test(stored) ? stored : null);
            if (secret && (account || path === '/chat')) {
                payload.browser_id = createHash('sha256').update(secret).digest('hex');
            }
            for (const key of fields) {
                if (Object.hasOwn(req.body || {}, key)) payload[key] = req.body[key];
            }
            if (path === '/chat' && Object.hasOwn(req.body || {}, 'page_context') && req.body.page_context !== null) {
                const { enriched, miss } = enrichPageContext(req.body.page_context, cache);
                if (enriched) {
                    payload.page_context = enriched;
                    logger?.info({ requestId, route: path, contextHit: !miss, imdbId: enriched.imdb_id, event: 'agent_context_enrich' }, 'Enriched agent page context');
                }
            }
            try {
                const { data } = await client.post(path, payload, {
                    timeout, signal: AbortSignal.timeout(timeout)
                });
                // Keep the session reachable for a retry until Python confirms deletion.
                if (clear) {
                    if (data?.cleared !== true) return fail(res, 503, 'AGENT_UNAVAILABLE', unavailable);
                    sessions.delete(token);
                    res.clearCookie(cookie, options);
                }
                if (account && secret) {
                    if (payload.action === 'logout' || ['offline', 'failed', 'expired'].includes(data.state)) {
                        res.clearCookie(authCookie, options);
                    } else if (signingIn && data.state === 'pending') {
                        res.cookie(authCookie, secret, options);
                    } else if (data.state === 'connected') {
                        const lifetime = data.remembered ? { maxAge: 365 * 86400000 } : {};
                        res.cookie(authCookie, secret, { ...options, ...lifetime });
                    }
                }
                return res.json(data);
            } catch (err) {
                const status = err.response?.status;
                if ([400, 409, 422, 429].includes(status) && err.response.data?.error?.code) {
                    return res.status(status).json({ error: err.response.data.error });
                }
                const timedOut = ['ECONNABORTED', 'ETIMEDOUT', 'ERR_CANCELED'].includes(err.code) || status === 504;
                return fail(res, timedOut ? 504 : 503, timedOut ? 'AGENT_TIMEOUT' : 'AGENT_UNAVAILABLE', unavailable);
            }
        });
    }
    return router;
}

module.exports = { createAgentProxy };

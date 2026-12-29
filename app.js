const express = require('express');
const axios = require('axios');
const fs = require('fs');
const path = require('path');
const helmet = require('helmet');
const rateLimit = require('express-rate-limit');
const { LRUCache } = require('lru-cache');
const pino = require('pino');
const pinoHttp = require('pino-http');
const { randomUUID, randomBytes, timingSafeEqual } = require('crypto');
require('dotenv').config();
const { createAggregation, searchKey, contextKey, validId, formatWatchTime, expandWatchRegion, parseAcceptLanguageRegion, providerCacheKey, parseEmmys } = require('./aggregation');
const { createResultsSearch, validateSearch, exactId, detailKey, safeResultsURL } = require('./search-results');
const { isImdbId, safeJsonForScript } = require('./validators');
const { buildOscarBrowserIndex, getCeremonyView } = require('./oscars-browser');
const { cacheFile, readCache, importImages, withImages } = require('./oscar-images');

// --- Production Structured Logger ---
const logger = pino({
    redact: ['req.headers.cookie', 'req.headers.authorization', 'res.headers["set-cookie"]'],
    level: process.env.LOG_LEVEL || (process.env.NODE_ENV === 'test' ? 'silent' : 'info'),
    timestamp: pino.stdTimeFunctions.isoTime,
    formatters: {
        level: (label) => ({ level: label })
    }
});

const app = express();

// --- Configuration Verification ---
const API_KEY = process.env.OMDB_API_KEY;
const TMDB_KEY = process.env.TMDB_API_KEY;
const PORT = process.env.PORT || 3000;

if (!API_KEY && process.env.NODE_ENV !== 'test') {
    logger.warn('OMDB_API_KEY is not defined in environment variables! External film lookups will fail.');
}
if (!TMDB_KEY && process.env.NODE_ENV !== 'test') {
    logger.warn('TMDB_API_KEY is not defined in environment variables! Optional TMDB enrichment will be skipped.');
}

// --- Outbound HTTP Client with Resilient Timeouts ---
const httpClient = axios.create({
    timeout: 4000,
    headers: {
        'Accept-Encoding': 'gzip,deflate',
        'User-Agent': 'Cinematica/' + require('./package.json').version
    }
});

// --- In-Memory Caching (LRU) ---
const searchCache = new LRUCache({
    max: 500, // Store up to 500 unique movie search results
    ttl: 1000 * 60 * 60 // 1 hour TTL
});
const aggregation = createAggregation({ httpClient, cache: searchCache, logger });
const resultsSearch = createResultsSearch({ httpClient, cache: searchCache, logger, cooldowns: aggregation.cooldowns });

// --- In-Memory Fast Oscar Database Indexing (O(1) Map) ---
let oscarData = [];
let oscarIndex = new Map();
let oscarBrowserIndex = buildOscarBrowserIndex([]);
let oscarImages = new Map();
const imageImport = new AbortController();
let imageTask;

// --- In-Memory IMDb Top 100 Dataset for Spotlight Shuffle ---
let imdbTop100 = [];
function stripSpotlightRating(item) {
    if (!item || typeof item !== 'object') return item;
    const { rating, ...rest } = item;
    return rest;
}
try {
    const top100Path = path.join(__dirname, 'imdb-top-100.json');
    if (fs.existsSync(top100Path)) {
        imdbTop100 = JSON.parse(fs.readFileSync(top100Path, 'utf8')).map(stripSpotlightRating);
        logger.info({ count: imdbTop100.length }, 'IMDb Top 100 database loaded successfully');
    }
} catch (err) {
    logger.warn({ err: err.message }, 'Failed to load local imdb-top-100.json');
}

function getRandomSpotlight(count = 5) {
    if (!Array.isArray(imdbTop100) || imdbTop100.length === 0) {
        return [];
    }
    const arr = [...imdbTop100];
    for (let i = arr.length - 1; i > 0; i--) {
        const j = Math.floor(Math.random() * (i + 1));
        [arr[i], arr[j]] = [arr[j], arr[i]];
    }
    return arr.slice(0, count);
}

async function loadOscarData() {
    const localPath = path.join(__dirname, 'oscar-nominations.json');
    try {
        if (fs.existsSync(localPath)) {
            logger.info('Loading local Oscar database from disk...');
            const rawData = await fs.promises.readFile(localPath, 'utf8');
            oscarData = JSON.parse(rawData);
        } else {
            logger.warn('Local Oscar database missing. Fetching verified dataset from remote fallback...');
            const response = await httpClient.get(
                'https://raw.githubusercontent.com/delventhalz/json-nominations/master/oscar-nominations.json',
                { timeout: 10000, maxContentLength: 10 * 1024 * 1024 }
            );
            if (!Array.isArray(response.data)) {
                throw new Error('Invalid database format received from remote source (expected array)');
            }
            oscarData = response.data;
            await fs.promises.writeFile(localPath, JSON.stringify(oscarData, null, 2), 'utf8');
        }

        // Resolve missing IDs only from unambiguous same-year/title records.
        const identity = (award, movie) => JSON.stringify([award.year, String(movie.title || '').trim().toLowerCase()]);
        const knownIds = new Map();
        for (const award of oscarData) {
            for (const movie of Array.isArray(award?.movies) ? award.movies : []) {
                if (!movie?.imdb_id || !movie.title) continue;
                const key = identity(award, movie);
                if (!knownIds.has(key)) knownIds.set(key, new Set());
                knownIds.get(key).add(movie.imdb_id);
            }
        }
        // Build Map index for O(1) instant search lookups
        const newIndex = new Map();
        for (let i = 0; i < oscarData.length; i++) {
            const item = oscarData[i];
            if (item && item.movies && Array.isArray(item.movies)) {
                for (let j = 0; j < item.movies.length; j++) {
                    const m = item.movies[j];
                    const candidates = m?.title ? knownIds.get(identity(item, m)) : null;
                    const imdbId = m?.imdb_id || (candidates?.size === 1 ? [...candidates][0] : null);
                    if (imdbId) {
                        let list = newIndex.get(imdbId);
                        if (!list) {
                            list = [];
                            newIndex.set(imdbId, list);
                        }
                        list.push(item);
                    }
                }
            }
        }
        oscarIndex = newIndex;
        oscarBrowserIndex = buildOscarBrowserIndex(oscarData);
        logger.info({ indexedMovies: oscarIndex.size, totalNominations: oscarData.length, latestCeremony: oscarBrowserIndex.latestCeremony }, 'Oscar database indexed successfully');
    } catch (error) {
        logger.error({ err: error.message }, 'Failed to initialize Oscar database');
    }
}

// --- Request Correlation & Structured HTTP Logging ---
app.use(pinoHttp({
    logger,
    genReqId: (req) => req.headers['x-request-id'] || randomUUID(),
    autoLogging: {
        ignore: (req) => req.url === '/healthz' || req.url === '/readyz' || req.url.startsWith('/api/agent/')
    }
}));

// --- Proxy Trust Configuration (Patch 4) ---
const trustProxy = process.env.TRUST_PROXY;
if (trustProxy === 'true') app.set('trust proxy', 1);
else if (trustProxy && /^\d+$/.test(trustProxy)) app.set('trust proxy', Number(trustProxy));
else if (trustProxy) app.set('trust proxy', trustProxy); // named subnet
if (process.env.NODE_ENV === 'production' && !process.env.AGENT_ORIGIN && !trustProxy) {
    logger.warn('NODE_ENV=production with both AGENT_ORIGIN and TRUST_PROXY unset: Origin checks and rate limits will misbehave behind a reverse proxy.');
}

// --- Per-request CSP Nonce & Security Middleware (Helmet & Rate Limiting) ---
app.use((req, res, next) => {
    res.locals.cspNonce = randomBytes(16).toString('base64');
    next();
});
app.use(helmet({
    contentSecurityPolicy: {
        directives: {
            defaultSrc: ["'self'"],
            scriptSrc: ["'self'", (req, res) => `'nonce-${res.locals.cspNonce}'`, "https://cdn.tailwindcss.com"],
            scriptSrcAttr: ["'none'"],
            // styleSrc keeps 'unsafe-inline' because Tailwind Play CDN injects runtime <style> tags;
            // prebuilding Tailwind CSS removes this requirement.
            styleSrc: ["'self'", "'unsafe-inline'", "https://fonts.googleapis.com", "https://cdnjs.cloudflare.com"],
            styleSrcAttr: ["'unsafe-inline'"],
            fontSrc: ["'self'", "https://fonts.gstatic.com", "https://cdnjs.cloudflare.com"],
            imgSrc: ["'self'", "data:", "https://m.media-amazon.com", "https://image.tmdb.org", "https://www.themoviedb.org", "https://static.tvmaze.com", "https://upload.wikimedia.org", "https://images.unsplash.com"],
            connectSrc: ["'self'"]
        }
    },
    crossOriginEmbedderPolicy: false
}));

// Global Rate Limiting
const globalLimiter = rateLimit({
    windowMs: 15 * 60 * 1000,
    max: 300,
    standardHeaders: 'draft-7',
    legacyHeaders: false,
    message: 'Too many requests from this IP address. Please try again later.',
    handler: (req, res) => {
        const message = 'Too many requests from this IP address. Please try again later.';
        if (req.path.startsWith('/api/')) return res.status(429).json({ error: { code: 'RATE_LIMITED', message } });
        res.status(429).send(message);
    }
});
app.use(globalLimiter);

// Specific Search Rate Limiter to prevent API exhaustion
const searchLimiter = rateLimit({
    windowMs: 1 * 60 * 1000,
    max: 30,
    standardHeaders: 'draft-7',
    legacyHeaders: false,
    handler: (req, res) => {
        res.status(429).render('index', {
            movie: null,
            error: "Too many search requests. Please slow down and try again shortly."
        });
    }
});

// Telemetry Log Limiter
const logLimiter = rateLimit({
    windowMs: 15 * 60 * 1000,
    max: 20,
    standardHeaders: 'draft-7',
    legacyHeaders: false
});

app.use('/api/agent', require('./agent-proxy').createAgentProxy({ logger, cache: searchCache, getTop100: () => imdbTop100 }));

// Request body parser with strict size limit
app.use(express.json({ limit: '10kb' }));
app.use(express.static(path.join(__dirname, 'public')));
app.set('view engine', 'ejs');
app.locals.formatWatchTime = formatWatchTime;
app.locals.safeJsonForScript = safeJsonForScript;
app.locals.isImdbId = isImdbId;
app.locals.searchMode = false;
app.locals.localLogin = process.env.CINE_LOCAL_LOGIN === '1';
app.locals.catalogAvailable = process.env.CINE_CATALOG_AVAILABLE === '1';
app.locals.backToResults = null;
app.locals.watchProviders = null;
app.locals.maxSearchYear = new Date().getFullYear() + 5;
function parseCookie(req, name) {
    const raw = (req.get('cookie') || '').split(/;\s*/).find(part => part.startsWith(name + '='));
    return raw ? raw.slice(name.length + 1) : '';
}
function resolveRequestedRegion(req) {
    const cookieRegion = parseCookie(req, 'watchRegion').toUpperCase();
    if (/^[A-Z]{2}$/.test(cookieRegion)) return cookieRegion;
    return parseAcceptLanguageRegion(req.get('accept-language')) || 'US';
}
app.use((req, res, next) => {
    res.locals.searchMode = ['/', '/search'].includes(req.path) && req.query.q !== undefined;
    res.locals.backToResults = safeResultsURL(req.query.from);
    res.locals.watchProviders = null;
    res.locals.maxSearchYear = new Date().getFullYear() + 5;
    next();
});

const episodeLimiter = rateLimit({
    windowMs: 60 * 1000, max: 30, standardHeaders: 'draft-7', legacyHeaders: false,
    handler: (req, res) => res.status(429).json({ error: { code: 'RATE_LIMITED', message: 'Too many episode requests. Please try again shortly.' } })
});
const apiError = (res, status, code, message) => res.status(status).json({ error: { code, message } });
const resultsLimiter = rateLimit({
    windowMs: 60 * 1000, max: 30, standardHeaders: 'draft-7', legacyHeaders: false,
    handler: (req, res) => apiError(res, 429, 'RATE_LIMITED', 'Too many search requests. Please try again shortly.')
});
app.get('/api/search', resultsLimiter, async (req, res) => {
    try {
        const state = validateSearch(req.query);
        const { stale, ...body } = await resultsSearch.search(state, req.log);
        if (stale) res.set('X-Stale', 'true').set('Cache-Control', 'public, max-age=30');
        res.json(body);
    } catch (error) {
        apiError(res, error.status || 502, error.code || 'SOURCE_UNAVAILABLE', error.status ? error.message : 'Search is temporarily unavailable. Please retry.');
    }
});
function validateEpisodeRoute(req, res, next) {
    if (!validId(req.params.imdbId)) return apiError(res, 400, 'INVALID_ID', 'Use an IMDb title ID, such as tt0944947.');
    if (req.params.n !== undefined && (!/^(0|[1-9]\d{0,2})$/.test(req.params.n) || Number(req.params.n) > 200)) {
        return apiError(res, 400, 'INVALID_SEASON', 'Season must be an integer from 0 to 200.');
    }
    next();
}
const signalsLimiter = rateLimit({
    windowMs: 60 * 1000, max: 30, standardHeaders: 'draft-7', legacyHeaders: false,
    handler: (req, res) => apiError(res, 429, 'RATE_LIMITED', 'Too many ratings requests. Please try again shortly.')
});
const providerLimiter = rateLimit({
    windowMs: 60 * 1000, max: 30, standardHeaders: 'draft-7', legacyHeaders: false,
    handler: (req, res) => apiError(res, 429, 'RATE_LIMITED', 'Too many provider requests. Please try again shortly.')
});
const resolveLimiter = rateLimit({
    windowMs: 60 * 1000, max: 30, standardHeaders: 'draft-7', legacyHeaders: false,
    handler: (req, res) => apiError(res, 429, 'RATE_LIMITED', 'Too many resolve requests. Please try again shortly.')
});
const oscarsLimiter = rateLimit({
    windowMs: 60 * 1000, max: 60, standardHeaders: 'draft-7', legacyHeaders: false,
    handler: (req, res) => res.status(429).send('Too many Oscar archive requests. Please try again shortly.')
});

// F0: Lazy opt-in title ratings & awards endpoint (withheld from initial SSR HTML).
app.get('/api/title/:imdbId/signals', signalsLimiter, async (req, res) => {
    const id = req.params.imdbId;
    if (!validId(id)) return apiError(res, 400, 'INVALID_ID', 'Use an IMDb title ID, such as tt0944947.');
    try {
        let movie = searchCache.get(detailKey(id));
        const cacheHit = Boolean(movie);
        if (!movie) {
            const context = await aggregation.resolveTitle(id, req.log);
            if (!context.movie) {
                return apiError(res, context.partial ? 502 : 404, context.partial ? 'SOURCE_UNAVAILABLE' : 'NOT_FOUND', 'Could not load ratings for this title.');
            }
            movie = await aggregation.enrichMovie(context.movie, req.log);
            movie.Oscars = oscarIndex.get(id) || [];
            aggregation.remember(detailKey(id), movie, movie.Partial);
        }
        const scores = Array.isArray(movie.Scores) ? movie.Scores : [];
        const oscars = Array.isArray(movie.Oscars) ? movie.Oscars : (oscarIndex.get(id) || []);
        const emmys = movie.Emmys || (movie.Type === 'series' ? parseEmmys(movie.Awards) : null);
        const awardsSummary = (movie.Awards && movie.Awards !== 'N/A') ? movie.Awards : null;
        req.log.info({ imdbId: id, cacheHit, hasScores: scores.length > 0, hasAwards: Boolean(oscars.length || emmys || awardsSummary), event: 'title_signals_request' }, 'Title signals requested');
        res.json({ imdbId: id, isSeries: movie.Type === 'series', title: movie.Title, scores, oscars, emmys, awardsSummary });
    } catch {
        req.log.warn({ imdbId: id, event: 'title_signals_error' }, 'Title signals failed');
        apiError(res, 502, 'SOURCE_UNAVAILABLE', 'Could not load ratings right now.');
    }
});

// F1: TMDB-only watch-providers endpoint with watchRegion cookie (Invariant #7: 0 OMDb calls).
app.get('/api/title/:imdbId/providers', providerLimiter, async (req, res) => {
    const id = req.params.imdbId;
    if (!validId(id)) return apiError(res, 400, 'INVALID_ID', 'Use an IMDb title ID, such as tt0944947.');
    const rawRegion = req.query.region !== undefined ? String(req.query.region).toUpperCase() : resolveRequestedRegion(req);
    if (!/^[A-Z]{2}$/.test(rawRegion)) return apiError(res, 400, 'INVALID_REGION', 'Region must be a two-letter ISO country code, such as US.');
    try {
        const result = await aggregation.fetchWatchProviders(id, req.log);
        req.log.info({ imdbId: id, region: rawRegion, cacheHit: result.cacheHit, upstreamCalls: result.upstreamCalls, event: 'watch_providers_request' }, 'Watch providers requested');
        if (result.unavailable) return apiError(res, 503, 'PROVIDERS_UNAVAILABLE', 'Streaming availability requires a TMDB API key.');
        if (!result.regionMap) return res.json({ imdbId: id, region: rawRegion, requestedRegion: rawRegion, hasExactRegion: false, availableRegions: [], source: 'TMDB (JustWatch)', link: null, stream: [], rent: [], buy: [] });
        if (req.query.region !== undefined) {
            res.cookie('watchRegion', rawRegion, { sameSite: 'lax', path: '/', maxAge: 365 * 24 * 60 * 60 * 1000, secure: req.secure });
        }
        return res.json({ imdbId: id, ...expandWatchRegion(result.regionMap, rawRegion) });
    } catch {
        req.log.warn({ imdbId: id, event: 'watch_providers_error' }, 'Watch providers failed');
        apiError(res, 502, 'SOURCE_UNAVAILABLE', 'Could not load streaming availability.');
    }
});

// F7a: TMDB -> IMDb on-click resolve bridge (0 OMDb calls, 7-day cache).
app.get('/resolve/tmdb/:mediaType/:tmdbId', resolveLimiter, async (req, res) => {
    const { mediaType, tmdbId } = req.params;
    if (!['movie', 'tv'].includes(mediaType) || !/^[1-9]\d{0,9}$/.test(tmdbId)) {
        return apiError(res, 400, 'INVALID_TMDB_REF', 'Provide a valid media type (movie or tv) and positive TMDB ID.');
    }
    const result = await aggregation.resolveTmdbToImdb(mediaType, tmdbId, req.log);
    req.log.info({ mediaType, tmdbId: Number(tmdbId), cacheHit: result.cacheHit, found: Boolean(result.imdbId), event: 'tmdb_resolve' }, 'TMDB resolve requested');
    if (result.unavailable) return res.status(503).send('IMDb ID lookup is temporarily unavailable.');
    if (!result.imdbId) return res.status(404).send('No IMDb title ID is linked to this TMDB entry.');
    return res.redirect(302, '/search?title=' + encodeURIComponent(result.imdbId));
});

// F2: Oscar History Browser (dedicated awards archive destination, exempted from Invariant #1).
app.get('/oscars', oscarsLimiter, (req, res) => {
    const legacy = typeof req.query.year === 'string' ? req.query.year.trim() : '';
    if (legacy) {
        const mapped = oscarBrowserIndex.legacyYearToCeremony.get(legacy);
        if (mapped) return res.redirect(301, '/oscars/' + mapped);
        return res.status(404).send('Oscar ceremony year not found.');
    }
    if (!oscarBrowserIndex.latestCeremony) return res.status(503).send('Oscar database not yet loaded.');
    return res.redirect(302, '/oscars/' + oscarBrowserIndex.latestCeremony);
});
app.get('/oscars/:ceremony', oscarsLimiter, (req, res) => {
    if (!/^[1-9]\d{0,2}$/.test(req.params.ceremony)) return res.status(400).send('Invalid ceremony number.');
    const ceremonyNumber = Number(req.params.ceremony);
    const status = typeof req.query.status === 'string' ? req.query.status : 'all';
    if (!['all', 'won', 'nominated'].includes(status)) return res.status(400).send('Invalid status filter.');
    const category = typeof req.query.category === 'string' ? req.query.category : '';
    if (category && !oscarBrowserIndex.categories.includes(category)) return res.status(400).send('Invalid category filter.');
    const view = getCeremonyView(oscarBrowserIndex, ceremonyNumber, { status, category });
    if (!view) return res.status(404).send('Oscar ceremony not found.');
    req.log.info({ ceremony: ceremonyNumber, status, hasCategory: Boolean(category), event: 'oscars_browse' }, 'Oscar archive browsed');
    return res.render('oscars', {
        ...withImages(view, oscarImages),
        ceremonies: oscarBrowserIndex.ceremonies.map(num => {
            const b = oscarBrowserIndex.byCeremony.get(num);
            return { number: num, label: b.label, ceremonyYear: b.ceremonyYear, rawYear: b.rawYear };
        }),
        selectedStatus: status,
        selectedCategory: category
    });
});

function visibleEpisodes(episodes, includeRatings) {
    const valid = rating => Number.isFinite(rating) && rating > 0 && rating <= 10;
    const source = includeRatings && ['IMDb via OMDb', 'TMDB', 'TVMaze'].find(provider =>
        episodes.some(episode => episode.ratingSource === provider && valid(episode.rating))
    );
    return episodes.map(({ rating, ratingSource, ...metadata }) => {
        if (!includeRatings) return metadata;
        if (source && ratingSource === source && valid(rating)) return { ...metadata, rating, ratingSource };
        return { ...metadata, rating: null, ratingSource: null };
    });
}

async function episodeRoute(req, res) {
    try {
        const context = await aggregation.resolveTitle(req.params.imdbId, req.log);
        if (!context.movie) return apiError(res, context.partial ? 502 : 404, context.partial ? 'SOURCE_UNAVAILABLE' : 'NOT_FOUND', 'Could not load this title. Please retry.');
        if (!context.isTV) return apiError(res, 404, 'NOT_A_SERIES', 'This title has no TV seasons.');
        const includeRatings = req.query.ratings === '1';
        req.log.info({ imdbId: req.params.imdbId, season: req.params.n, includeRatings, event: 'episode_guide_request' }, 'Episode guide requested');
        if (req.params.n === undefined) return res.json({ imdbId: req.params.imdbId, seasons: context.seasons, partial: context.partial });
        const result = await aggregation.getSeason(req.params.imdbId, Number(req.params.n), context, {
            enrich: includeRatings, retry: req.query.retry === '1'
        });
        if (result.notFound) return apiError(res, 404, 'SEASON_NOT_FOUND', 'This season is not listed for this title.');
        if (result.unavailable) return apiError(res, 502, 'SOURCE_UNAVAILABLE', "Couldn't load episodes for this season. Please retry.");
        const episodes = visibleEpisodes(result.episodes, includeRatings);
        res.json({ imdbId: req.params.imdbId, number: result.number, partial: result.partial,
            hasSpecials: result.hasSpecials, unavailable: result.unavailable, episodes });
    } catch {
        req.log.warn({ event: 'episode_guide_error' }, 'Episode guide failed');
        apiError(res, 502, 'SOURCE_UNAVAILABLE', "Couldn't load episodes. Please retry.");
    }
}
app.get('/api/title/:imdbId/seasons', episodeLimiter, validateEpisodeRoute, episodeRoute);
app.get('/api/title/:imdbId/seasons/:n', episodeLimiter, validateEpisodeRoute, episodeRoute);

// --- Health & Readiness Probes ---
app.get('/healthz', (req, res) => {
    res.status(200).json({ status: 'healthy', uptime: process.uptime() });
});

app.get('/readyz', (req, res) => {
    if (oscarIndex.size === 0) {
        return res.status(503).json({ status: 'unready', reason: 'Oscar database index not yet loaded' });
    }
    res.status(200).json({
        status: 'ready',
        indexedMovies: oscarIndex.size,
        cacheEntries: searchCache.size
    });
});

// Cache Reset Endpoint (Patch 5: operator token + strict limiter)
const cacheResetLimiter = rateLimit({
    windowMs: 60 * 60 * 1000,
    max: 5,
    standardHeaders: 'draft-7',
    legacyHeaders: false,
    handler: (req, res) => apiError(res, 429, 'RATE_LIMITED', 'Too many cache reset requests. Please try again later.')
});
app.post('/cache/reset', cacheResetLimiter, (req, res) => {
    const token = process.env.CACHE_RESET_TOKEN;
    if (!token) {
        return res.status(403).json({ error: { code: 'DISABLED', message: 'Cache reset disabled.' } });
    }
    const auth = req.get('authorization') || '';
    const match = auth.match(/^Bearer\s+(.+)$/i);
    const supplied = match ? match[1] : '';
    const a = Buffer.from(supplied);
    const b = Buffer.from(token);
    if (a.length !== b.length || !timingSafeEqual(a, b)) {
        return res.status(401).json({ error: { code: 'UNAUTHORIZED', message: 'Unauthorized.' } });
    }
    const previousEntries = searchCache.size;
    searchCache.clear();
    req.log.info({ previousEntries }, 'In-memory search cache cleared');
    res.status(200).json({ status: 'cleared', previousEntries, currentEntries: searchCache.size });
});

// --- Telemetry Endpoint (Hardened against ANSI Injection & DoS) ---
app.post('/log', logLimiter, (req, res) => {
    const rawMessage = req.body && typeof req.body.message === 'string' ? req.body.message : '';
    // Strip ANSI escapes and non-printable control characters; truncate to 200 chars
    const sanitized = rawMessage.slice(0, 200).replace(/[\u001b\u0000-\u001f]/g, '').trim();
    if (sanitized) {
        req.log.warn({ telemetryEvent: sanitized }, 'Client reported telemetry event');
    }
    res.sendStatus(204);
});

// --- Main Routes ---
app.get('/', (req, res) => {
    res.render('index', {
        movie: null,
        error: null,
        spotlight: getRandomSpotlight(5),
        allTop100: imdbTop100
    });
});

app.get('/api/spotlight', (req, res) => {
    res.status(200).json(getRandomSpotlight(5));
});

app.get('/search', searchLimiter, async (req, res) => {
    if (req.query.q !== undefined) {
        try {
            const state = validateSearch(req.query);
            if (exactId(state.query)) return res.redirect('/search?title=' + state.query);
            return res.render('index', { movie: null, error: null });
        } catch (error) {
            return res.status(400).render('index', { movie: null, error: error.message });
        }
    }
    const rawTitle = req.query.title;

    // Strict input validation
    if (!rawTitle || typeof rawTitle !== 'string' || rawTitle.trim().length === 0) {
        return res.status(400).render('index', { movie: null, error: "Please enter a valid movie title." });
    }

    const movieTitle = rawTitle.trim();
    if (movieTitle.length > 100) {
        return res.status(400).render('index', { movie: null, error: "Search query is too long (maximum 100 characters)." });
    }

    const isId = exactId(movieTitle);
    const cacheKey = isId ? detailKey(movieTitle) : searchKey(movieTitle);
    const cachedResult = searchCache.get(cacheKey);
    if (cachedResult) {
        req.log.info({ cacheHit: true, titleLength: movieTitle.length, isId }, 'Cache hit resolving movie search');
        const region = resolveRequestedRegion(req);
        const wpMap = cachedResult.imdbID ? aggregation.watchProviderCache.get(providerCacheKey(cachedResult.imdbID)) : null;
        res.locals.watchProviders = wpMap ? expandWatchRegion(wpMap, region) : null;
        return res.render('index', { movie: cachedResult, error: null });
    }

    req.log.info({ cacheHit: false, titleLength: movieTitle.length, isId }, 'Cache miss fetching from upstream providers');
    try {
        const response = await httpClient.get('https://www.omdbapi.com/', {
            params: {
                ...(isId ? { i: movieTitle } : { t: movieTitle }),
                apikey: API_KEY
            }
        });

        if (response.data.Response === "False") {
            req.log.warn({ titleLength: movieTitle.length, isId }, 'Upstream OMDb reported movie not found');
            return res.render('index', { movie: null, error: "Movie not found!" });
        }

        const imdbId = response.data.imdbID;
        const populated = await aggregation.enrichMovie(response.data, req.log);

        // O(1) Instant Oscar lookup via in-memory Map
        const oscars = (imdbId && imdbId !== "N/A") ? (oscarIndex.get(imdbId) || []) : [];
        populated.Oscars = oscars;

        // Store populated movie in LRU Cache
        aggregation.remember(cacheKey, populated, populated.Partial);

        const region = resolveRequestedRegion(req);
        const wpMap = populated.imdbID ? aggregation.watchProviderCache.get(providerCacheKey(populated.imdbID)) : null;
        res.locals.watchProviders = wpMap ? expandWatchRegion(wpMap, region) : null;

        res.render('index', { movie: populated, error: null });
    } catch (error) {
        req.log.error({ status: error.response?.status || null }, 'Fatal error during external movie search');
        res.status(500).render('index', { movie: null, error: "Error fetching data. Please try again later." });
    }
});

// --- Server Bootstrap & Graceful Shutdown ---
let server;

async function bootstrap() {
    await loadOscarData();
    if (process.env.NODE_ENV !== 'test') {
        try {
            oscarImages = await readCache(cacheFile);
            imageTask = importImages(oscarBrowserIndex, oscarImages, {
                client: httpClient, apiKey: TMDB_KEY, logger, signal: imageImport.signal
            }).catch(() => logger.warn('Oscar image import unavailable'));
        } catch {
            logger.warn('Oscar image cache unavailable');
        }
    }
    server = app.listen(PORT, () => {
        logger.info({ port: PORT, env: process.env.NODE_ENV || 'development' }, 'Cinematica HTTP server operational');
    });
    return server;
}

function handleShutdown(signal) {
    logger.info({ signal }, 'Received termination signal. Starting graceful shutdown...');
    if (server) {
        imageImport.abort();
        server.close(async () => {
            await imageTask;
            logger.info('All active HTTP connections closed. Process terminating cleanly.');
            process.exit(0);
        });
        setTimeout(() => {
            logger.error('Graceful shutdown timeout exceeded. Forcing exit.');
            process.exit(1);
        }, 5000).unref();
    } else {
        process.exit(0);
    }
}

process.on('SIGTERM', () => handleShutdown('SIGTERM'));
process.on('SIGINT', () => handleShutdown('SIGINT'));

if (require.main === module) {
    bootstrap().catch(err => {
        logger.fatal({ err }, 'Fatal bootstrap initialization failure');
        process.exit(1);
    });
}

module.exports = {
    app,
    bootstrap,
    loadOscarData,
    searchCache,
    getOscarIndex: () => oscarIndex,
    getOscarBrowserIndex: () => oscarBrowserIndex,
    getRandomSpotlight,
    getImdbTop100: () => imdbTop100,
    logger,
    aggregation,
    httpClient,
    searchKey,
    episodeLimiter,
    signalsLimiter,
    providerLimiter,
    resolveLimiter,
    oscarsLimiter,
    resultsSearch,
    resultsLimiter
};

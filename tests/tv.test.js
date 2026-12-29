const request = require('supertest');
const { JSDOM } = require('jsdom');
const { LRUCache } = require('lru-cache');
const { app, searchCache, searchKey, httpClient, aggregation, episodeLimiter } = require('../app');
const { createAggregation, aggregateMetric, parseEmmys, computeTVStats, formatWatchTime, money, contextKey, seasonKey, HOUR, PARTIAL_TTL, mapLimit } = require('../aggregation');
const log = { warn: jest.fn(), info: jest.fn() };
const baseMovie = { Title: 'Test Show', Type: 'series', imdbID: 'tt1234567', Runtime: 'N/A', Poster: 'N/A', Awards: 'N/A', Ratings: [], Year: '2026', Genre: 'Drama', Oscars: [], DetailedCast: [] };
function service(env = {}, perf) {
    const cache = new LRUCache({ max: 500, ttl: HOUR, perf, ttlResolution: 0 });
    const client = { get: jest.fn() };
    const api = createAggregation({ httpClient: client, cache, logger: log, env: { OMDB_API_KEY: 'test-omdb', TMDB_API_KEY: 'test-tmdb', TVMAZE_ENABLED: 'true', WIKIDATA_ENABLED: 'false', ...env } });
    return { api, cache, client };
}
function context(overrides = {}) {
    return { movie: { ...baseMovie }, isTV: true, seasons: [{ number: 1, episodeCount: 2 }], tmdb: null, maze: null, partial: false, ...overrides };
}
function episode(number, runtime, extra = {}) {
    return { number, season: 1, runtime, airDate: '2020-01-01', special: false, sources: { runtime: 'TMDB', metadata: 'TMDB' }, ...extra };
}
beforeEach(() => { searchCache.clear(); aggregation.cooldowns.clear(); httpClient.get.mockReset(); jest.clearAllMocks(); });

describe('Emmy counts and currency normalization', () => {
    test('parses Emmy-specific wins without borrowing other awards', () => {
        expect(parseEmmys('Won 12 Primetime Emmys. Another 40 wins & 100 nominations.')).toMatchObject({ wins: 12, nominations: null, source: 'OMDb' });
        expect(parseEmmys('Nominated for 3 Primetime Emmys. 6 wins & 25 nominations total.')).toMatchObject({ wins: null, nominations: 3 });
        expect(parseEmmys('Won 1 Primetime Emmy. Nominated for 2 Primetime Emmys.')).toMatchObject({ wins: 1, nominations: 2 });
        expect(parseEmmys('Won 4 Oscars. Another 100 nominations.')).toBeNull();
        expect(parseEmmys('Won 4 Daytime Emmys.')).toBeNull();
    });
    test('does not convert currencies or display zero as money', () => {
        expect(money('$1,200,000')).toBe('$1,200,000');
        expect(money(100, 'EUR')).toBe('€100');
        expect(money(0)).toBeNull(); expect(money('N/A')).toBeNull(); expect(money('£100')).toBeNull();
    });
});

describe('Average runtime and aired watch-time math', () => {
    test('weights real episodes equally and excludes specials and future episodes from watch time', () => {
        const stats = computeTVStats(context({ seasons: [{ number: 1 }, { number: 2 }, { number: 0 }] }), [
            { number: 1, episodes: [episode(1, 40), episode(2, 50), episode(3, 100, { special: true })] },
            { number: 2, episodes: [episode(1, 60), episode(2, 30, { airDate: '2099-01-01' })] },
            { number: 0, episodes: [episode(1, 1000)] }
        ]);
        expect(stats.averageRuntime.value).toBe(45); expect(stats.watchTime.value).toBe(150); expect(stats.watchTime.episodes).toBe(3); expect(stats.watchTime.approximate).toBe(false);
    });
    test('uses available mean to estimate missing/zero runtimes', () => {
        const stats = computeTVStats(context(), [{ number: 1, episodes: [episode(1, 40), episode(2, 0)] }]);
        expect(stats.averageRuntime.value).toBe(40); expect(stats.watchTime.value).toBe(80); expect(stats.watchTime.approximate).toBe(true);
    });
    test('ordered runtime fallbacks and no fabricated count', () => {
        const c = context({ tmdb: { episode_run_time: [0, 45], last_episode_to_air: { runtime: 30 } }, maze: { averageRuntime: 20 }, movie: { ...baseMovie, Runtime: '15 min' } });
        expect(computeTVStats(c, []).averageRuntime).toEqual({ value: 45, source: 'TMDB' });
        c.tmdb.episode_run_time = []; expect(computeTVStats(c, []).averageRuntime.value).toBe(30);
        c.tmdb = null; expect(computeTVStats(c, []).averageRuntime).toEqual({ value: 20, source: 'TVMaze' });
        c.maze = null; expect(computeTVStats(c, []).averageRuntime.value).toBe(15);
        c.movie.Runtime = '15–30 min'; expect(computeTVStats(c, []).averageRuntime.value).toBeNull();
        expect(computeTVStats(c, []).watchTime.value).toBeNull();
    });
    test('uses ended TMDB count only for absent seasons, never counts unknown/future air dates', () => {
        const c = context({ tmdb: { status: 'Ended', last_air_date: '2020-01-01', number_of_episodes: 4, episode_run_time: [30] } });
        expect(computeTVStats(c, []).watchTime).toMatchObject({ value: 120, approximate: true, episodes: 4 });
        c.tmdb.status = 'Returning Series'; expect(computeTVStats(c, []).watchTime.value).toBeNull();
        const stats = computeTVStats(c, [{ number: 1, episodes: [episode(1, 30, { airDate: null }), episode(2, 30, { airDate: '2099-01-01' })] }]);
        expect(stats.watchTime.value).toBeNull();
    });
    test('formats short and multi-day watch time with explicit approximation', () => {
        expect(formatWatchTime(3260, true)).toBe('~2 days 6 hrs 20 min');
        expect(formatWatchTime(140, true)).toBe('~2 hrs 20 min');
        expect(formatWatchTime(60)).toBe('1 hr'); expect(formatWatchTime(42)).toBe('42 min'); expect(formatWatchTime(null)).toBeNull();
    });
});

describe('Provider selection, failure isolation and shared season data', () => {
    test('lazy metric chain stops at first valid source and isolates a rejection', async () => {
        const later = jest.fn(() => 99);
        const result = await aggregateMetric([{ source: 'A', get: async () => { throw new Error('offline'); } }, { source: 'B', get: () => null }, { source: 'C', get: () => 42 }, { source: 'D', get: later }], log);
        expect(result).toEqual({ value: 42, source: 'C' }); expect(later).not.toHaveBeenCalled(); expect(log.warn).toHaveBeenCalled();
    });
    test('maps a series to tv_results even when movie_results also exists', async () => {
        const { api, client } = service();
        client.get.mockImplementation(async url => {
            if (url.includes('/find/')) return { data: { movie_results: [{ id: 9 }], tv_results: [{ id: 7 }] } };
            if (url.endsWith('/tv/7')) return { data: { seasons: [{ season_number: 1, episode_count: 2 }] } };
            return { data: null };
        });
        const c = await api.resolveTitle(baseMovie.imdbID, log, { ...baseMovie });
        expect(c.tmdbId).toBe(7); expect(client.get.mock.calls.some(([url]) => url.endsWith('/movie/9'))).toBe(false);
    });
    test('merges TMDB stills and overviews, TVMaze runtimes and OMDb IMDb scores without duplicate core calls', async () => {
        const { api, client, cache } = service();
        const c = context({ tmdbId: 7, seasons: [{ number: 1, mazeId: 10, episodeCount: 1 }] });
        client.get.mockImplementation(async (url) => {
            if (url.includes('/tv/7/season/1')) return { data: { episodes: [{ episode_number: 1, name: 'Pilot', air_date: '2020-01-01', overview: 'A pilot', still_path: '/still.jpg', runtime: null, vote_count: 10, vote_average: 8 }] } };
            if (url.includes('/seasons/10/episodes')) return { data: [{ number: 1, name: 'Pilot', runtime: 43, airdate: '2020-01-01', summary: '<p>Hello <script>bad()</script></p>' }] };
            if (url.includes('omdb')) return { data: { Episodes: [{ Episode: '1', Title: 'Pilot', Released: '2020-01-01', imdbRating: '9.2' }] } };
            throw new Error('Unexpected route');
        });
        const warmed = await api.getSeason(baseMovie.imdbID, 1, c);
        expect(warmed.episodes[0]).toMatchObject({ runtime: 43, plot: 'A pilot', image: 'https://image.tmdb.org/t/p/w300/still.jpg' });
        expect(warmed.episodes[0]).not.toHaveProperty('rating');
        expect(client.get).toHaveBeenCalledTimes(2);
        const upgraded = await api.getSeason(baseMovie.imdbID, 1, c, { enrich: true });
        expect(upgraded.episodes[0].ratingSource).toBe('IMDb via OMDb'); expect(upgraded.episodes[0].rating).toBe(9.2);
        expect(client.get).toHaveBeenCalledTimes(5);
        await api.getSeason(baseMovie.imdbID, 1, c, { enrich: true }); expect(client.get).toHaveBeenCalledTimes(5);
        expect(cache.get(seasonKey(baseMovie.imdbID, 1)).episodes[0].runtime).toBe(43);
    });
    test('TMDB outage degrades to TVMaze metadata, cast, posters and episode runtimes', async () => {
        const { api, client, cache } = service();
        client.get.mockImplementation(async url => {
            if (url.includes('themoviedb')) throw { response: { status: 503 } };
            if (url.includes('/lookup/')) return { data: { id: 8, averageRuntime: 42, network: { name: 'Network' }, rating: { average: 8.2 }, image: { original: 'https://static.tvmaze.com/poster.jpg' } } };
            if (url.endsWith('/shows/8/seasons')) return { data: [{ id: 10, number: 1, episodeOrder: 2 }] };
            if (url.endsWith('/shows/8/cast')) return { data: [{ person: { name: 'Actor', image: { medium: 'https://static.tvmaze.com/actor.jpg' } }, character: { name: 'Role' } }] };
            if (url.includes('/seasons/10/episodes')) return { data: [{ number: 1, runtime: 40, airdate: '2020-01-01' }, { number: 2, runtime: 44, airdate: '2020-01-02' }] };
            throw new Error('Unexpected request');
        });
        const populated = await api.enrichMovie({ ...baseMovie });
        expect(populated.TV.averageRuntime).toEqual({ value: 42, source: 'TVMaze' });
        expect(populated.TV.watchTime.value).toBe(84); expect(populated.Partial).toBe(true);
        expect(populated.DetailedCast[0].name).toBe('Actor'); expect(populated.Poster).toBe('https://static.tvmaze.com/poster.jpg');
        expect(populated.Metrics.studio).toEqual({ value: 'Network', source: 'TVMaze' });
        expect(populated.Scores).toContainEqual(expect.objectContaining({ label: 'TVMaze', source: 'TVMaze' }));
        expect(cache.getRemainingTTL(contextKey(baseMovie.imdbID))).toBeLessThanOrEqual(PARTIAL_TTL);
    });
    test('OMDb-only configuration supplies seasons, runtime and episode IMDb ratings', async () => {
        const { api, client } = service({ TMDB_API_KEY: '', TVMAZE_ENABLED: 'false' });
        client.get.mockResolvedValue({ data: { Episodes: [{ Episode: '1', Title: 'Pilot', Released: '2020-01-01', imdbRating: '9.1' }] } });
        const result = await api.enrichMovie({ ...baseMovie, totalSeasons: '1', Runtime: '42 min', Awards: 'Won 1 Primetime Emmy.' });
        expect(result.TV.averageRuntime).toEqual({ value: 42, source: 'OMDb' });
        expect(result.TV.watchTime).toMatchObject({ value: 42, approximate: true });
        expect(result.Emmys.wins).toBe(1); expect(client.get).toHaveBeenCalledTimes(1);
    });
    test('Wikidata fallback retains currency and marks statements as recorded honors', async () => {
        const { api, client } = service({ TMDB_API_KEY: '', TVMAZE_ENABLED: 'false', WIKIDATA_ENABLED: 'true' });
        client.get.mockResolvedValue({ data: { results: { bindings: [
            { kind: { value: 'studio' }, label: { value: 'Production house' } },
            { kind: { value: 'win' }, label: { value: 'Primetime Emmy Award for Drama' }, statement: { value: 'statement1' }, date: { value: '2020-01-01' } }
        ] } } });
        const result = await api.enrichMovie({ ...baseMovie });
        expect(result.Emmys).toMatchObject({ wins: 1, nominations: null, recorded: true, source: 'Wikidata' });
        expect(result.Metrics.studio.source).toBe('Wikidata');
    });
    test('movie financial fallbacks prefer OMDb box office and TMDB budget before Wikidata', async () => {
        const { api, client } = service({ WIKIDATA_ENABLED: 'true' });
        client.get.mockImplementation(async url => {
            if (url.includes('/find/')) return { data: { movie_results: [{ id: 7 }] } };
            if (url.endsWith('/movie/7')) return { data: { budget: 10000, revenue: 50000, production_companies: [{ name: 'Studio' }], vote_average: 8, vote_count: 50 } };
            throw new Error('Lower priority source should not be called');
        });
        const result = await api.enrichMovie({ ...baseMovie, Type: 'movie', BoxOffice: '$20,000' });
        expect(result.Metrics.boxOffice).toEqual({ value: '$20,000', source: 'OMDb' });
        expect(result.Metrics.budget).toEqual({ value: '$10,000', source: 'TMDB' });
        expect(client.get).toHaveBeenCalledTimes(2);
        const fallback = service({ TMDB_API_KEY: '', WIKIDATA_ENABLED: 'true' });
        fallback.client.get.mockResolvedValue({ data: { results: { bindings: [
            { kind: { value: 'budget' }, amount: { value: '1000000' }, unitLabel: { value: 'euro' } },
            { kind: { value: 'boxOffice' }, amount: { value: '3000000' }, unitLabel: { value: 'United States dollar' } }
        ] } } });
        const wikiResult = await fallback.api.enrichMovie({ ...baseMovie, Type: 'movie', BoxOffice: 'N/A' });
        expect(wikiResult.Metrics.boxOffice).toEqual({ value: '$3,000,000', source: 'Wikidata' });
        expect(wikiResult.Metrics.budget).toEqual({ value: '€1,000,000', source: 'Wikidata' });
    });
    test('TVMaze specials are separated from regular episodes and excluded from statistics', async () => {
        const { api, client } = service({ TMDB_API_KEY: '', OMDB_API_KEY: '' });
        const c = context({ maze: { id: 8 }, seasons: [{ number: 1, mazeId: 10, episodeCount: 1 }] });
        client.get.mockResolvedValue({ data: [{ number: 1, runtime: 40, airdate: '2020-01-01', type: 'regular' }, { number: null, runtime: 100, airdate: '2020-01-01', type: 'significant_special' }] });
        const regular = await api.getSeason(baseMovie.imdbID, 1, c);
        expect(regular.episodes).toHaveLength(1);
        expect(regular.hasSpecials).toBe(true);
        // Patch 11: context.seasons is not mutated in place
        expect(c.seasons).not.toContainEqual(expect.objectContaining({ number: 0 }));
        const withSpecials = { ...c, seasons: [{ number: 0, episodeCount: null, source: 'TVMaze' }, ...c.seasons] };
        const specials = await api.getSeason(baseMovie.imdbID, 0, withSpecials);
        expect(specials.episodes).toHaveLength(1); expect(specials.episodes[0].special).toBe(true);
        expect(computeTVStats(c, [regular, specials]).watchTime.value).toBe(40);
    });
    test('malformed cast and season lists cannot fail the whole title', async () => {
        const { api, client } = service();
        client.get.mockImplementation(async url => {
            if (url.includes('/find/')) return { data: { tv_results: [{ id: 7 }] } };
            if (url.endsWith('/tv/7')) return { data: { seasons: {}, credits: { cast: {} } } };
            if (url.includes('/lookup/')) return { data: { id: 8 } };
            return { data: {} };
        });
        const result = await api.enrichMovie({ ...baseMovie });
        expect(result.DetailedCast).toEqual([]); expect(result.TV.averageRuntime.value).toBeNull();
    });
    test('429 honors Retry-After without logging secrets or retrying the host', async () => {
        const { api, client } = service();
        client.get.mockRejectedValue({ response: { status: 429, headers: { 'retry-after': '60' } }, message: 'test-tmdb leaked' });
        await api.resolveTitle('tt1', log, { ...baseMovie, imdbID: 'tt1' });
        const calls = client.get.mock.calls.length;
        await api.resolveTitle('tt2', log, { ...baseMovie, imdbID: 'tt2' });
        expect(client.get).toHaveBeenCalledTimes(calls);
        expect(JSON.stringify(log.warn.mock.calls)).not.toContain('test-tmdb');
    });
    test('bounds concurrency and deadline-skips remote calls', async () => {
        let active = 0, maximum = 0;
        await mapLimit([1, 2, 3, 4, 5, 6], 3, async () => { active++; maximum = Math.max(active, maximum); await new Promise(resolve => setTimeout(resolve, 1)); active--; });
        expect(maximum).toBe(3);
        const { api, client } = service();
        const result = await api.getSeason(baseMovie.imdbID, 1, context({ tmdbId: 7 }), { deadline: Date.now() - 1 });
        expect(result.partial).toBe(true); expect(client.get).not.toHaveBeenCalled();
    });
});

describe('TV/movie rendering and field removal', () => {
    async function render(movie) {
        searchCache.set(searchKey(movie.Title), movie);
        return (await request(app).get('/search').query({ title: movie.Title })).text;
    }
    test('series replaces box office and movie runtime, withholds Emmys from initial HTML, and shows middle guide tab (F0)', async () => {
        const html = await render({ ...baseMovie, Runtime: '120 min', BoxOffice: '$1,000', TV: { seasons: [], averageRuntime: { value: 42, source: 'TMDB' }, watchTime: { value: 3260, approximate: true, source: 'TMDB', episodes: 80, seasons: 3 } }, Emmys: parseEmmys('Won 12 Primetime Emmys.') });
        expect(html).toContain('Avg. episode runtime: ~42 min / episode'); expect(html).toContain('Total watch time'); expect(html).toContain('~2 days 6 hrs 20 min');
        expect(html).not.toContain('>Box Office<'); expect(html).not.toContain('2 hrs'); expect(html).not.toContain('Won 12 Primetime Emmys');
        expect(html.indexOf('id="toggleRatingsBtn"')).toBeLessThan(html.indexOf('id="btn-castTab"'));
        expect(html.indexOf('id="btn-castTab"')).toBeLessThan(html.indexOf('id="btn-metaTab"'));
        expect(html.indexOf('id="btn-metaTab"')).toBeLessThan(html.indexOf('id="episodesTab"'));
    });
    test('series with unavailable metrics omits fields and gray award placeholders', async () => {
        const html = await render({ ...baseMovie, TV: { seasons: [], averageRuntime: { value: null }, watchTime: { value: null } } });
        expect(html).not.toContain('data-metric="episode-runtime"'); expect(html).not.toContain('data-metric="watch-time"'); expect(html).not.toContain('data-metric="box-office"');
        expect(html).not.toContain('aria-label="Primetime Emmys"'); expect(html).not.toContain('No Academy Awards'); expect(html).not.toContain('>N/A<');
    });
    test('movie retains formatted runtime, financial fields, withholds Oscars from initial HTML, and has no episode tab (F0)', async () => {
        const html = await render({ ...baseMovie, Type: 'movie', Runtime: '120 min', BoxOffice: '$100,000', Budget: '$50,000', Oscars: [{ won: true, category: 'Best Picture' }] });
        expect(html).toContain('2 hrs'); expect(html).toContain('>Box Office<'); expect(html).toContain('$100,000'); expect(html).not.toContain('1 win · 1 nomination');
        expect(html).not.toContain('id="btn-episodesTab"'); expect(html).not.toContain('data-metric="episode-runtime"');
    });
    test('initial HTML withholds all scores until /api/title/:imdbId/signals is requested (F0)', async () => {
        const html = await render({ ...baseMovie, Scores: [{ label: 'TMDB', value: 8, max: 10, source: 'TMDB' }] });
        expect(html).not.toContain('via TMDB'); expect(html).not.toContain('>Tomatometer<'); expect(html).not.toContain('>Metacritic<');
        expect(html).toContain('id="ratingsContent"');
    });
    test('third-party text is escaped in initial HTML', async () => {
        const html = await render({ ...baseMovie, Title: '<script>alert(1)</script>', Plot: '<img src=x onerror=alert(1)>' });
        expect(html).toContain('&lt;script&gt;'); expect(html).not.toContain('<script>alert(1)</script>'); expect(html).toContain('&lt;img');
    });
    test('search renders a series through mocked upstream calls and stores new fields in the shared cache', async () => {
        httpClient.get.mockImplementation(async url => {
            if (url.includes('omdb')) return { data: { ...baseMovie, Title: 'Upstream test show', Runtime: '42 min', Awards: 'Won 3 Primetime Emmys.', Response: 'True' } };
            if (url.includes('/find/')) return { data: { tv_results: [] } };
            if (url.includes('/lookup/')) throw { response: { status: 503 } };
            if (url.includes('wikidata')) return { data: { results: { bindings: [] } } };
            throw new Error('Unexpected external provider');
        });
        const res = await request(app).get('/search').query({ title: 'Upstream test show' });
        expect(res.status).toBe(200); expect(res.text).not.toContain('Won 3 Primetime Emmys');
        const cached = searchCache.get(searchKey('Upstream test show'));
        expect(cached.Emmys.wins).toBe(3);
        expect(cached.TV.averageRuntime.value).toBe(42); expect(cached.Partial).toBe(true);
        expect(searchCache.getRemainingTTL(searchKey('Upstream test show'))).toBeLessThanOrEqual(PARTIAL_TTL);
    });
});

describe('Season routes and cache limits', () => {
    beforeEach(() => episodeLimiter.resetKey('::ffff:127.0.0.1'));
    test.each(['/api/title/bad/seasons', '/api/title/tt123/seasons/-1', '/api/title/tt123/seasons/1.5', '/api/title/tt123/seasons/201', '/api/title/tt123/seasons/01'])('rejects invalid route %s before HTTP', async route => {
        const res = await request(app).get(route);
        expect(res.status).toBe(400); expect(res.body.error.code).toMatch(/INVALID/); expect(httpClient.get).not.toHaveBeenCalled();
    });
    test('lists series seasons and serves a cached episode response', async () => {
        searchCache.set(contextKey(baseMovie.imdbID), context());
        searchCache.set(seasonKey(baseMovie.imdbID, 1), { number: 1, episodes: [episode(1, 42)], partial: false, omdbChecked: true });
        const list = await request(app).get(`/api/title/${baseMovie.imdbID}/seasons`); expect(list.status).toBe(200); expect(list.body.seasons).toHaveLength(1);
        const season = await request(app).get(`/api/title/${baseMovie.imdbID}/seasons/1`); expect(season.status).toBe(200); expect(season.body.episodes[0].runtime).toBe(42); expect(httpClient.get).not.toHaveBeenCalled();
    });
    test('a missing title returns 404 without leaking the OMDb error', async () => {
        httpClient.get.mockResolvedValue({ data: { Response: 'False', Error: 'Movie not found!' } });
        const res = await request(app).get('/api/title/tt7777777/seasons');
        expect(res.status).toBe(404); expect(res.body.error.code).toBe('NOT_FOUND');
    });
    test('returns 404 for movie/nonexistent season and 200 for a genuinely empty season', async () => {
        searchCache.set(contextKey(baseMovie.imdbID), context({ isTV: false, movie: { ...baseMovie, Type: 'movie' } }));
        expect((await request(app).get(`/api/title/${baseMovie.imdbID}/seasons`)).status).toBe(404);
        searchCache.set(contextKey(baseMovie.imdbID), context());
        expect((await request(app).get(`/api/title/${baseMovie.imdbID}/seasons/2`)).status).toBe(404);
        searchCache.set(seasonKey(baseMovie.imdbID, 1), { number: 1, episodes: [], omdbChecked: true, partial: false });
        const empty = await request(app).get(`/api/title/${baseMovie.imdbID}/seasons/1`); expect(empty.status).toBe(200); expect(empty.body.episodes).toEqual([]);
    });
    test('unavailable season returns recoverable 502 and rate limiting is JSON', async () => {
        searchCache.set(contextKey(baseMovie.imdbID), context());
        searchCache.set(seasonKey(baseMovie.imdbID, 1), { number: 1, episodes: [], omdbChecked: true, unavailable: true, partial: true });
        expect((await request(app).get(`/api/title/${baseMovie.imdbID}/seasons/1`)).status).toBe(502);
        for (let i = 0; i < 29; i++) await request(app).get(`/api/title/${baseMovie.imdbID}/seasons`);
        const blocked = await request(app).get(`/api/title/${baseMovie.imdbID}/seasons`); expect(blocked.status).toBe(429); expect(blocked.body.error.code).toBe('RATE_LIMITED');
    });
    test('versioned keys share a 500-entry cap, hour expiry, and short degraded TTL', () => {
        let time = 100;
        const { api, cache } = service({}, { now: () => time });
        for (let i = 0; i < 501; i++) api.remember(seasonKey('tt' + i, 1), { episodes: [] });
        expect(cache.size).toBe(500); expect(cache.has(seasonKey('tt0', 1))).toBe(false);
        api.remember(searchKey('show'), { Title: 'show' }, false);
        api.remember(contextKey('tt1000'), { seasons: [] }, true);
        expect(cache.getRemainingTTL(searchKey('show'))).toBeGreaterThan(HOUR - 1000);
        expect(cache.getRemainingTTL(contextKey('tt1000'))).toBeLessThanOrEqual(PARTIAL_TTL);
        expect(searchKey('SHOW')).toBe(searchKey(' show ')); expect(seasonKey('tt1', 1)).not.toBe(seasonKey('tt1', 2));
        time += PARTIAL_TTL + 1;
        expect(cache.get(contextKey('tt1000'))).toBeUndefined(); expect(cache.get(searchKey('show'))).toBeDefined();
        time += HOUR;
        expect(cache.get(searchKey('show'))).toBeUndefined();
    });
    test('cached context.seasons is not mutated when specials are discovered (Patch 11)', async () => {
        const { api, cache, client } = service({ OMDB_API_KEY: '', TMDB_API_KEY: 'tmdb', TVMAZE_ENABLED: 'true', WIKIDATA_ENABLED: 'false' });
        client.get.mockImplementation(async url => {
            if (url.includes('/find/')) return { data: { tv_results: [{ id: 10 }] } };
            if (url.includes('/tv/10/season/1')) return { data: { episodes: [{ episode_number: 1, name: 'Ep 1', runtime: 40 }] } };
            if (url.includes('/tv/10')) return { data: { seasons: [{ season_number: 1, episode_count: 1 }] } };
            if (url.includes('/lookup/')) return { data: { id: 99 } };
            if (url.includes('/shows/99/seasons')) return { data: [{ id: 55, number: 1, episodeOrder: 1 }] };
            if (url.includes('/seasons/55/episodes')) return { data: [{ number: 1, name: 'Ep 1', runtime: 40 }, { number: 2, name: 'Special', type: 'significant_special', runtime: 60 }] };
            return { data: {} };
        });
        const movie = { ...baseMovie, imdbID: 'tt9900001' };
        const first = await api.enrichMovie(movie);
        const cachedBefore = JSON.stringify(cache.get(contextKey(movie.imdbID)));
        const second = await api.enrichMovie(movie);
        const cachedAfter = JSON.stringify(cache.get(contextKey(movie.imdbID)));
        expect(cachedAfter).toBe(cachedBefore);
        expect(first.TV.seasons.some(s => s.number === 0)).toBe(true);
        expect(second.TV.seasons.some(s => s.number === 0)).toBe(true);
    });
    test('every non-null score and episode rating carries non-empty source attribution (Patch 12)', async () => {
        const { api, client } = service({ OMDB_API_KEY: '', TMDB_API_KEY: 'tmdb', TVMAZE_ENABLED: 'true', WIKIDATA_ENABLED: 'false' });
        client.get.mockImplementation(async url => {
            if (url.includes('/find/')) return { data: { tv_results: [{ id: 10 }] } };
            if (url.includes('/tv/10/season/1')) return { data: { episodes: [{ episode_number: 1, name: 'Ep 1', runtime: 40, vote_average: 8.1, vote_count: 20 }] } };
            if (url.includes('/tv/10')) return { data: { vote_average: 8.4, vote_count: 500, seasons: [{ season_number: 1, episode_count: 1 }] } };
            if (url.includes('/lookup/')) return { data: { id: 99, rating: { average: 8.2 } } };
            if (url.includes('/shows/99/seasons')) return { data: [{ id: 55, number: 1, episodeOrder: 1 }] };
            if (url.includes('/seasons/55/episodes')) return { data: [{ number: 1, name: 'Ep 1', runtime: 40, rating: { average: 7.9 } }] };
            return { data: {} };
        });
        const movie = {
            ...baseMovie, imdbID: 'tt9900002', imdbRating: '8.7', Metascore: '75',
            Ratings: [
                { Source: 'Internet Movie Database', Value: '8.7/10' },
                { Source: 'Rotten Tomatoes', Value: '92%' },
                { Source: 'Metacritic', Value: '75/100' }
            ]
        };
        const enriched = await api.enrichMovie(movie);
        expect(enriched.Scores.length).toBeGreaterThanOrEqual(4);
        for (const score of enriched.Scores) {
            if (score.value != null) {
                expect(typeof score.source).toBe('string');
                expect(score.source.trim().length).toBeGreaterThan(0);
            }
        }
        const ctx = await api.resolveTitle(movie.imdbID, undefined, movie);
        const season = await api.getSeason(movie.imdbID, 1, ctx, { enrich: true });
        for (const ep of season.episodes) {
            if (ep.rating != null) {
                expect(typeof ep.ratingSource).toBe('string');
                expect(ep.ratingSource.trim().length).toBeGreaterThan(0);
            }
        }
    });
    test('a season with six IMDb scores and two TMDB scores exposes only the six IMDb scores', async () => {
        for (const key of ['127.0.0.1', '::ffff:127.0.0.1', '::1', '::/56']) episodeLimiter.resetKey(key);
        const original = process.env.TMDB_API_KEY;
        process.env.TMDB_API_KEY = 'test-tmdb';
        try {
            const id = baseMovie.imdbID;
            searchCache.set(contextKey(id), context({ tmdbId: 7, seasons: [{ number: 1, episodeCount: 8 }] }));
            httpClient.get.mockImplementation(async url => {
                if (url.includes('/season/1')) return { data: { episodes: Array.from({ length: 8 }, (_, i) => ({
                    episode_number: i + 1, name: 'Episode ' + (i + 1), vote_count: 100, vote_average: 9.8,
                    air_date: i === 7 ? '2026-09-20' : '2026-08-02'
                })) } };
                return { data: { Episodes: Array.from({ length: 6 }, (_, i) => ({
                    Episode: String(i + 1), imdbRating: '8.0'
                })) } };
            });
            const route = '/api/title/' + id + '/seasons/1';
            const plain = await request(app).get(route);
            expect(plain.body.episodes).toHaveLength(8);
            expect(plain.body.episodes[0]).not.toHaveProperty('rating');
            expect(httpClient.get).toHaveBeenCalledTimes(1);
            const rated = await request(app).get(route + '?ratings=1');
            expect(rated.body.episodes.map(ep => ep.rating)).toEqual([8, 8, 8, 8, 8, 8, null, null]);
            expect(rated.body.episodes.map(ep => ep.ratingSource)).toEqual([
                ...Array(6).fill('IMDb via OMDb'), null, null
            ]);
            expect((await request(app).get(route)).body).toEqual(plain.body);
            expect(httpClient.get).toHaveBeenCalledTimes(3);

            // Run the actual guide against the same HTTP contract as the browser.
            const movie = { ...baseMovie, TV: { seasons: [{ number: 1, episodeCount: 8 }],
                averageRuntime: { value: null }, watchTime: { value: null } } };
            searchCache.set(searchKey(movie.Title), movie);
            const html = (await request(app).get('/search').query({ title: movie.Title })).text;
            const { window } = new JSDOM(html, { runScripts: 'outside-only' });
            try {
                const { document } = window;
                const guide = document.getElementById('episodesTab');
                const toggle = document.getElementById('guideShowRatings');
                const ready = () => new Promise(resolve => setImmediate(resolve));
                window.fetch = jest.fn(async url => ({ ok: true, json: async () => url.includes('ratings=1') ? rated.body : plain.body }));
                const script = [...document.scripts].find(node => node.textContent.includes('function initEpisodeGuide'));
                const source = script.textContent;
                window.eval(source.slice(source.indexOf('let guideInitialized'), source.indexOf('/* Submitted searches')));
                await ready();
                await window.initEpisodeGuide();
                expect(toggle.checked).toBe(false);
                expect(window.fetch.mock.calls[0][0]).toBe(route);
                expect(guide.querySelector('.episode-rating-badge, .season-stats, .season-heatmap')).toBeNull();
                expect(guide.querySelector('.ratings-note').textContent).toContain("Ratings are hidden. Turn on 'Show ratings'");
                toggle.click();
                await ready();
                expect(window.fetch.mock.calls[1][0]).toBe(route + '?ratings=1');
                const stats = guide.querySelectorAll('.season-stat');
                expect(stats).toHaveLength(4);
                expect(stats[0].textContent).toContain('6 of 8 rated');
                expect(guide.querySelector('.heat-source').textContent).toBe('IMDb via OMDb, out of 10');
                expect(guide.querySelectorAll('.episode-preview .episode-rating-badge')).toHaveLength(6);
                expect(guide.querySelectorAll('.episode-rating-unavailable')).toHaveLength(2);
                const tiles = guide.querySelectorAll('.heat-tile');
                expect(tiles).toHaveLength(8);
                expect(tiles[0].dataset.band).toBe('Great');
                expect(tiles[6].dataset.band).toBeUndefined();
                expect(tiles[6].textContent).toContain('Not rated');
                expect(tiles[7].dataset.band).toBeUndefined();
                expect(guide.textContent).not.toContain('9.8');
                const target = guide.querySelector('#guide-ep-6 summary');
                tiles[5].click();
                expect(document.activeElement).toBe(target);
                expect(target.parentElement.open).toBe(true);
                toggle.click();
                expect(guide.querySelector('.episode-rating-badge, .season-stats, .season-heatmap')).toBeNull();
                expect(guide.querySelector('.ratings-note')).not.toBeNull();
                expect(window.fetch).toHaveBeenCalledTimes(2);
            } finally {
                window.close();
            }
        } finally {
            process.env.TMDB_API_KEY = original;
        }
    });
    test('season view redesign: band boundaries, ties, unrated/upcoming, card 4 fallbacks, and button layouts', async () => {
        const movie = { ...baseMovie, TV: { seasons: [{ number: 1, episodeCount: 8 }],
            averageRuntime: { value: null }, watchTime: { value: null } } };
        searchCache.set(searchKey(movie.Title), movie);
        const html = (await request(app).get('/search').query({ title: movie.Title })).text;
        const { window } = new JSDOM(html, { runScripts: 'outside-only' });
        try {
            const { document } = window;
            const script = [...document.scripts].find(node => node.textContent.includes('function initEpisodeGuide'));
            const source = script.textContent;
            window.eval(source.slice(source.indexOf('let guideInitialized'), source.indexOf('/* Submitted searches')));

            // 1. Exact rating band boundaries (displayed to one decimal)
            expect(window.ratingBand(5.9).name).toBe('Weak');
            expect(window.ratingBand(5.94).name).toBe('Weak');
            expect(window.ratingBand(5.95).name).toBe('Fair');
            expect(window.ratingBand(6.0).name).toBe('Fair');
            expect(window.ratingBand(6.9).name).toBe('Fair');
            expect(window.ratingBand(7.0).name).toBe('Good');
            expect(window.ratingBand(7.9).name).toBe('Good');
            expect(window.ratingBand(8.0).name).toBe('Great');
            expect(window.ratingBand(8.9).name).toBe('Great');
            expect(window.ratingBand(9.0).name).toBe('Excellent');

            // 2. Season button layouts at 1, 6, 7, 16, and 17 seasons (Specials counted last)
            const makeSeasons = n => Array.from({ length: n }, (_, i) => ({ number: i + 1, episodeCount: 8 }));
            const controls = document.getElementById('seasonControls');
            for (const count of [1, 6, 7, 16, 17]) {
                window.fetch = jest.fn(async url => ({
                    ok: true,
                    json: async () => url.endsWith('/seasons') ? { seasons: makeSeasons(count) } : { episodes: [] }
                }));
                await window.initEpisodeGuide(true);
                if (count <= 6) {
                    expect(controls.dataset.layout).toBe('row');
                    expect(controls.querySelectorAll('.season-choice')).toHaveLength(count);
                    expect(controls.querySelector('.season-choice').textContent).toBe('Season 1');
                } else if (count <= 16) {
                    expect(controls.dataset.layout).toBe('grid');
                    expect(controls.querySelectorAll('.season-choice')).toHaveLength(count);
                    expect(controls.querySelector('.season-choice').textContent).toBe('S1');
                    expect(controls.querySelector('.season-choice').getAttribute('aria-label')).toBe('Season 1');
                } else {
                    expect(controls.dataset.layout).toBe('select');
                    expect(controls.querySelector('select#seasonSelect')).not.toBeNull();
                    expect(controls.querySelectorAll('option')).toHaveLength(count);
                }
            }

            // 3. Ties, unrated, and upcoming episodes excluded from all stats
            const epsTied = [
                { number: 1, title: 'A', airDate: '2023-01-01', rating: 7.0, ratingSource: 'IMDb via OMDb' },
                { number: 2, title: 'B', airDate: '2023-01-08', rating: 7.0, ratingSource: 'IMDb via OMDb' },
                { number: 3, title: 'C', airDate: '2023-01-15', rating: 9.0, ratingSource: 'IMDb via OMDb' },
                { number: 4, title: 'D', airDate: '2023-01-22', rating: 9.0, ratingSource: 'IMDb via OMDb' },
                { number: 5, title: 'E', airDate: '2023-01-29', rating: null, ratingSource: null },
                { number: 6, title: 'F', airDate: '2099-01-01', rating: 10.0, ratingSource: 'IMDb via OMDb' }
            ];
            window.renderSeasonInsights(1, epsTied, null);
            const cards = [...document.querySelectorAll('#seasonInsights .season-stat')];
            expect(cards).toHaveLength(4);
            expect(cards[0].textContent).toContain('8.0');
            expect(cards[0].textContent).toContain('4 of 6 rated');
            expect(cards[1].textContent).toContain('7.0');
            expect(cards[1].textContent).toContain('2 episodes tied');
            expect(cards[2].textContent).toContain('9.0');
            expect(cards[2].textContent).toContain('2 episodes tied');
            expect(cards[3].textContent).toContain('First to latest');
            expect(cards[3].textContent).toContain('+2.0');
            const tiles = [...document.querySelectorAll('.heat-tile')];
            expect(tiles[4].textContent).toContain('Not rated');
            expect(tiles[5].textContent).toContain('Upcoming');
            expect(tiles[5].dataset.band).toBeUndefined();

            // 4. vs Season N-1 comparison (same source) vs fallback (different source)
            window.fetch = jest.fn(async url => ({
                ok: true,
                json: async () => url.endsWith('/seasons') ? { seasons: [{ number: 1, episodeCount: 2 }, { number: 2, episodeCount: 2 }] } : { episodes: [] }
            }));
            await window.initEpisodeGuide(true);
            const s2 = [
                { number: 1, title: 'S2E1', airDate: '2024-01-01', rating: 8.0, ratingSource: 'IMDb via OMDb' },
                { number: 2, title: 'S2E2', airDate: '2024-01-08', rating: 8.0, ratingSource: 'IMDb via OMDb' }
            ];
            const s1Same = { episodes: [
                { number: 1, title: 'S1E1', airDate: '2023-01-01', rating: 7.8, ratingSource: 'IMDb via OMDb' },
                { number: 2, title: 'S1E2', airDate: '2023-01-08', rating: 7.8, ratingSource: 'IMDb via OMDb' }
            ] };
            window.renderSeasonInsights(2, s2, s1Same);
            expect(document.querySelector('[data-stat-compare="season"]').textContent).toContain('vs Season 1');
            expect(document.querySelector('[data-stat-compare="season"]').textContent).toContain('+0.2');
            expect(document.querySelector('[data-stat-compare="season"]').textContent).toContain('7.8 → 8.0');

            const s1Diff = { episodes: [{ number: 1, title: 'S1E1', airDate: '2023-01-01', rating: 7.8, ratingSource: 'TVMaze' }] };
            window.renderSeasonInsights(2, s2, s1Diff);
            expect(document.querySelector('[data-stat-compare="arc"]').textContent).toContain('Premiere to finale');

            // 5. Fewer than 2 rated episodes omits card 4
            window.renderSeasonInsights(2, [s2[0]], s1Same);
            expect(document.querySelectorAll('#seasonInsights .season-stat')).toHaveLength(3);
        } finally {
            window.close();
        }
    });
    test('F0: default season route strips ratings; ?ratings=1 returns them and enforces TMDB vote_count >= 5', async () => {
        for (const key of ['127.0.0.1', '::ffff:127.0.0.1', '::1', '::/56']) episodeLimiter.resetKey(key);
        searchCache.set(contextKey(baseMovie.imdbID), context());
        searchCache.set(seasonKey(baseMovie.imdbID, 1), {
            number: 1,
            episodes: [{ ...episode(1, 42), rating: 8.5, ratingSource: 'TMDB' }],
            partial: false,
            omdbChecked: true, ratingsLoaded: true
        });
        const defRes = await request(app).get(`/api/title/${baseMovie.imdbID}/seasons/1`);
        expect(defRes.status).toBe(200);
        expect(defRes.body.episodes[0]).not.toHaveProperty('rating');
        expect(defRes.body.episodes[0]).not.toHaveProperty('ratingSource');
        const ratedRes = await request(app).get(`/api/title/${baseMovie.imdbID}/seasons/1?ratings=1`);
        expect(ratedRes.status).toBe(200);
        expect(ratedRes.body.episodes[0]).toMatchObject({ rating: 8.5, ratingSource: 'TMDB' });

        const { api, client } = service({ OMDB_API_KEY: '', TMDB_API_KEY: 'tmdb', TVMAZE_ENABLED: 'false', WIKIDATA_ENABLED: 'false' });
        client.get.mockImplementation(async url => {
            if (url.includes('/tv/7/season/1')) {
                return { data: { episodes: [
                    { episode_number: 1, name: 'Low votes', vote_average: 9.9, vote_count: 4 },
                    { episode_number: 2, name: 'Enough votes', vote_average: 8.2, vote_count: 5 }
                ] } };
            }
            return { data: {} };
        });
        const lowRes = await api.getSeason(baseMovie.imdbID, 1, context({ tmdbId: 7 }), { enrich: true });
        expect(lowRes.episodes[0].rating).toBeNull();
        expect(lowRes.episodes[1].rating).toBe(8.2);
    });
});

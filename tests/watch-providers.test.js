const request = require('supertest');
const fs = require('fs');
const path = require('path');
const { app, aggregation, httpClient, searchCache } = require('../app');
const { normalizeWatchProviders, expandWatchRegion, parseAcceptLanguageRegion, providerCacheKey } = require('../aggregation');

const fixture = JSON.parse(fs.readFileSync(path.join(__dirname, 'fixtures', 'tmdb-watch-providers.json'), 'utf8'));

describe('F1: Where to Watch providers', () => {
    const origGet = httpClient.get;
    const origTmdbKey = process.env.TMDB_API_KEY;

    beforeEach(() => {
        searchCache.clear();
        aggregation.watchProviderCache.clear();
        process.env.TMDB_API_KEY = 'test-tmdb-key';
    });

    afterEach(() => {
        httpClient.get = origGet;
        if (origTmdbKey === undefined) delete process.env.TMDB_API_KEY;
        else process.env.TMDB_API_KEY = origTmdbKey;
    });

    test('normalizes slim logo paths and expands requested region with US fallback', () => {
        const map = normalizeWatchProviders(fixture);
        expect(map.US.s[0]).toEqual({ i: 1899, n: 'Max', p: '/97yvRBw1GzX7fXprcF80er19ot.jpg' });
        const us = expandWatchRegion(map, 'US');
        expect(us.hasExactRegion).toBe(true);
        expect(us.stream[0].logo).toBe('https://image.tmdb.org/t/p/w92/97yvRBw1GzX7fXprcF80er19ot.jpg');
        expect(us.availableRegions).toEqual(['GB', 'US']);

        const fallback = expandWatchRegion(map, 'JP');
        expect(fallback.hasExactRegion).toBe(false);
        expect(fallback.region).toBe('US');
        expect(fallback.requestedRegion).toBe('JP');
    });

    test('parses Accept-Language region subtag safely', () => {
        expect(parseAcceptLanguageRegion('en-GB,en;q=0.9')).toBe('GB');
        expect(parseAcceptLanguageRegion('fr-CA,fr;q=0.8')).toBe('CA');
        expect(parseAcceptLanguageRegion('en')).toBeNull();
        expect(parseAcceptLanguageRegion('')).toBeNull();
    });

    test('GET /api/title/:imdbId/providers cache miss is TMDB-only (0 OMDb calls) and sets watchRegion cookie', async () => {
        const calledUrls = [];
        httpClient.get = async (url) => {
            calledUrls.push(url);
            if (url.includes('/find/tt1375666')) {
                return { status: 200, data: { movie_results: [{ id: 27205 }], tv_results: [] } };
            }
            if (url.includes('/movie/27205/watch/providers')) {
                return { status: 200, data: fixture };
            }
            throw new Error('Unexpected URL: ' + url);
        };

        const res = await request(app).get('/api/title/tt1375666/providers?region=GB');
        expect(res.status).toBe(200);
        expect(res.body.region).toBe('GB');
        expect(res.body.stream[0].name).toBe('Netflix');
        expect(res.headers['set-cookie']?.some(c => c.startsWith('watchRegion=GB'))).toBe(true);
        expect(calledUrls.every(u => !u.includes('omdbapi.com'))).toBe(true);
        expect(calledUrls.length).toBe(2);

        // Cache hit makes zero upstream calls
        const res2 = await request(app).get('/api/title/tt1375666/providers?region=US');
        expect(res2.status).toBe(200);
        expect(res2.body.stream[0].name).toBe('Max');
        expect(calledUrls.length).toBe(2);
    });

    test('rejects invalid IMDb ID and invalid region', async () => {
        expect((await request(app).get('/api/title/bad/providers')).status).toBe(400);
        expect((await request(app).get('/api/title/tt1375666/providers?region=USA')).status).toBe(400);
    });

    test('uses watchRegion cookie before Accept-Language', async () => {
        aggregation.watchProviderCache.set(providerCacheKey('tt1375666'), normalizeWatchProviders(fixture));
        const res = await request(app)
            .get('/api/title/tt1375666/providers')
            .set('Cookie', 'watchRegion=GB')
            .set('Accept-Language', 'en-US');
        expect(res.status).toBe(200);
        expect(res.body.region).toBe('GB');
    });
});

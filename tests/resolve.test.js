const request = require('supertest');
const fs = require('fs');
const path = require('path');
const { app, aggregation, httpClient } = require('../app');

const fixture = JSON.parse(fs.readFileSync(path.join(__dirname, 'fixtures', 'tmdb-external-ids.json'), 'utf8'));

describe('F7a: TMDB -> IMDb resolve bridge', () => {
    const origGet = httpClient.get;
    const origTmdbKey = process.env.TMDB_API_KEY;

    beforeEach(() => {
        aggregation.imdbBridgeCache.clear();
        process.env.TMDB_API_KEY = 'test-tmdb-key';
    });

    afterEach(() => {
        httpClient.get = origGet;
        if (origTmdbKey === undefined) delete process.env.TMDB_API_KEY;
        else process.env.TMDB_API_KEY = origTmdbKey;
    });

    test('resolves movie TMDB ID to IMDb redirect with 0 OMDb calls and caches result', async () => {
        const calls = [];
        httpClient.get = async (url) => {
            calls.push(url);
            return { status: 200, data: fixture };
        };

        const res = await request(app).get('/resolve/tmdb/movie/27205');
        expect(res.status).toBe(302);
        expect(res.headers.location).toBe('/search?title=tt1375666');
        expect(calls.length).toBe(1);
        expect(calls[0]).toContain('/movie/27205/external_ids');
        expect(calls[0]).not.toContain('omdbapi.com');

        const res2 = await request(app).get('/resolve/tmdb/movie/27205');
        expect(res2.status).toBe(302);
        expect(calls.length).toBe(1);
    });

    test('caches null IMDb IDs and returns 404', async () => {
        let count = 0;
        httpClient.get = async () => {
            count++;
            return { status: 200, data: { id: 99999, imdb_id: null } };
        };
        const r1 = await request(app).get('/resolve/tmdb/tv/99999');
        expect(r1.status).toBe(404);
        const r2 = await request(app).get('/resolve/tmdb/tv/99999');
        expect(r2.status).toBe(404);
        expect(count).toBe(1);
    });

    test('rejects invalid mediaType and non-positive tmdbId', async () => {
        expect((await request(app).get('/resolve/tmdb/person/27205')).status).toBe(400);
        expect((await request(app).get('/resolve/tmdb/movie/0')).status).toBe(400);
        expect((await request(app).get('/resolve/tmdb/movie/abc')).status).toBe(400);
    });
});

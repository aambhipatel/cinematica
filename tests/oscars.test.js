const request = require('supertest');
const { app, loadOscarData, getOscarBrowserIndex } = require('../app');
const { deriveCeremony } = require('../oscars-browser');

describe('F2: Oscar History Browser', () => {
    beforeAll(async () => {
        await loadOscarData();
    });

    test('derives ceremony numbers for split and single eligibility years', () => {
        expect(deriveCeremony('1927/28')).toMatchObject({ number: 1, ceremonyYear: 1929 });
        expect(deriveCeremony('1934')).toMatchObject({ number: 7, ceremonyYear: 1935 });
        expect(deriveCeremony('2025')).toMatchObject({ number: 98, ceremonyYear: 2026 });
    });

    test('default ceremony has >= 95% linked films', () => {
        const index = getOscarBrowserIndex();
        expect(index.latestCeremony).toBeGreaterThanOrEqual(90);
        const bucket = index.byCeremony.get(index.latestCeremony);
        const pct = (bucket.linkedFilms.size / bucket.distinctFilms.size) * 100;
        expect(pct).toBeGreaterThanOrEqual(95);
    });

    test('GET /oscars redirects 302 to latest ceremony and 301 for legacy ?year=1927/28', async () => {
        const index = getOscarBrowserIndex();
        const latest = await request(app).get('/oscars');
        expect(latest.status).toBe(302);
        expect(latest.headers.location).toBe('/oscars/' + index.latestCeremony);

        const legacySlash = await request(app).get('/oscars?year=1927/28');
        expect(legacySlash.status).toBe(301);
        expect(legacySlash.headers.location).toBe('/oscars/1');

        const legacyDash = await request(app).get('/oscars?year=1927-28');
        expect(legacyDash.status).toBe(301);
        expect(legacyDash.headers.location).toBe('/oscars/1');
    });

    test('GET /oscars/:ceremony renders HTML with status and category filters', async () => {
        const res = await request(app).get('/oscars/1?status=won');
        expect(res.status).toBe(200);
        expect(res.text).toContain('1st Academy Awards');
        expect(res.text).toContain('aria-current="true">Winners</a>');
    });

    test('rejects invalid ceremony and status params', async () => {
        expect((await request(app).get('/oscars/0')).status).toBe(400);
        expect((await request(app).get('/oscars/999')).status).toBe(404);
        expect((await request(app).get('/oscars/1?status=invalid')).status).toBe(400);
    });
});

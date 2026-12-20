const fs = require('fs');
const path = require('path');
const ejs = require('ejs');
const request = require('supertest');
const { app } = require('../app');
const { isImdbId, safeJsonForScript } = require('../validators');

const templatePath = path.join(__dirname, '../views/index.ejs');
const template = fs.readFileSync(templatePath, 'utf8');

describe('Inline JSON script escaping (Patch 1)', () => {
    const payload = '</script><b>XSS</b>&line\u2028\u2029';

    test('escapes <, >, &, U+2028, and U+2029 inside #imdbTop100Data', () => {
        const html = ejs.render(template, {
            movie: null,
            error: null,
            searchMode: false,
            backToResults: null,
            maxSearchYear: 2031,
            formatWatchTime: () => '',
            isImdbId,
            safeJsonForScript,
            spotlight: [],
            allTop100: [{ title: payload, year: '2025', img: '' }]
        }, { filename: templatePath });
        const match = html.match(/<script id="imdbTop100Data"[^>]*>([\s\S]*?)<\/script>/);
        expect(match).not.toBeNull();
        expect(match[1]).not.toContain('</script><b>');
        expect(match[1]).toContain('\\u003c/script\\u003e\\u003cb\\u003eXSS\\u003c/b\\u003e\\u0026line\\u2028\\u2029');
        expect(JSON.parse(match[1])[0].title).toBe(payload);
    });

    test('escapes <, >, &, U+2028, and U+2029 inside #seriesSeasonData', () => {
        const html = ejs.render(template, {
            movie: {
                Type: 'series',
                Title: payload,
                imdbID: 'tt1234567',
                Poster: 'N/A',
                Scores: [],
                Ratings: [],
                Oscars: [],
                TV: {
                    seasons: [{ number: 1, name: payload, episodeCount: 1 }],
                    watchTime: { value: null, source: null, approximate: false, episodes: 0, seasons: 1 },
                    averageRuntime: { value: null, source: null }
                }
            },
            error: null,
            searchMode: false,
            backToResults: null,
            maxSearchYear: 2031,
            formatWatchTime: () => '',
            isImdbId,
            safeJsonForScript
        }, { filename: templatePath });
        const match = html.match(/<script id="seriesSeasonData"[^>]*>([\s\S]*?)<\/script>/);
        expect(match).not.toBeNull();
        expect(match[1]).not.toContain('</script><b>');
        expect(match[1]).toContain('\\u003c/script\\u003e\\u003cb\\u003eXSS\\u003c/b\\u003e\\u0026line\\u2028\\u2029');
        expect(JSON.parse(match[1])[0].name).toBe(payload);
    });
});

describe('CSP nonce and inline handler removal (Patch 10)', () => {
    test('GET / emits nonce-based script-src without unsafe-inline and tags inline scripts', async () => {
        const res = await request(app).get('/').expect(200);
        const csp = res.headers['content-security-policy'];
        expect(csp).toBeDefined();
        const scriptSrc = csp.split(';').map(d => d.trim()).find(d => d.startsWith('script-src '));
        expect(scriptSrc).toBeDefined();
        expect(scriptSrc).not.toContain("'unsafe-inline'");
        const nonceMatch = scriptSrc.match(/'nonce-([^']+)'/);
        expect(nonceMatch).not.toBeNull();
        expect(res.text).toContain(`<script nonce="${nonceMatch[1]}">`);
        expect(res.text).toContain(`id="imdbTop100Data" type="application/json" nonce="${nonceMatch[1]}"`);
        expect(res.text).not.toMatch(/\bon(?:click|error)\s*=/i);
    });

    test('IMDb button validates ID and sets rel=noopener noreferrer (Patch 11)', () => {
        const validHtml = ejs.render(template, {
            movie: { Type: 'movie', Title: 'Test', imdbID: 'tt0096895', Poster: 'N/A', Scores: [], Ratings: [], Oscars: [] },
            error: null, searchMode: false, backToResults: null, maxSearchYear: 2031, formatWatchTime: () => '', isImdbId, safeJsonForScript
        }, { filename: templatePath });
        expect(validHtml).toContain('href="https://www.imdb.com/title/tt0096895"');
        expect(validHtml).toContain('rel="noopener noreferrer"');

        const badHtml = ejs.render(template, {
            movie: { Type: 'movie', Title: 'Test', imdbID: 'tt123" onclick="evil()', Poster: 'N/A', Scores: [], Ratings: [], Oscars: [] },
            error: null, searchMode: false, backToResults: null, maxSearchYear: 2031, formatWatchTime: () => '', isImdbId, safeJsonForScript
        }, { filename: templatePath });
        expect(badHtml).not.toContain('id="imdbBtn"');
    });
});

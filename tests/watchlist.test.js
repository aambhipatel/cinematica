const fs = require('fs');
const path = require('path');
const { JSDOM } = require('jsdom');

const scriptSource = fs.readFileSync(path.join(__dirname, '..', 'public', 'watchlist.js'), 'utf8');

function loadWatchlistModule() {
    const dom = new JSDOM('<!doctype html><html><body></body></html>', {
        runScripts: 'dangerously',
        url: 'http://localhost/'
    });
    dom.window.eval(scriptSource);
    return dom.window.CinematicaWatchlist;
}

test('stars preview without saving, store half steps, support keys and clear on repeat', async () => {
    const { window } = new JSDOM(`<button id="wlSaveBtn" data-imdb-id="tt0111161"></button>
        <div id="wlStars">${'<span></span>'.repeat(5)}</div>`,
        { runScripts: 'outside-only', url: 'http://localhost/' });
    window.eval(scriptSource);
    await new Promise(resolve => window.document.addEventListener('DOMContentLoaded', resolve));
    const stars = window.document.getElementById('wlStars');
    stars.getBoundingClientRect = () => ({ left: 10, width: 160 });
    const point = (type, clientX) => stars.dispatchEvent(new window.MouseEvent(type, { clientX }));
    const fill = () => [...stars.children].map(s => s.style.getPropertyValue('--fill'));
    const saved = () => JSON.parse(window.localStorage.getItem('cinematica.watchlist.v1')).items[0].personalRating;
    point('pointermove', 115);
    expect(fill()).toEqual(['100%', '100%', '100%', '50%', '0%']);
    expect(stars.getAttribute('aria-valuenow')).toBe('0');
    point('click', 115);
    expect(saved()).toBe(7);
    point('pointermove', 165);
    expect(fill()[4]).toBe('100%');
    point('pointerleave', 165);
    expect(fill()[3]).toBe('50%');
    stars.dispatchEvent(new window.KeyboardEvent('keydown', { key: 'ArrowRight' }));
    expect(saved()).toBe(8);
    point('click', 132);
    expect(saved()).toBeNull();
    expect(stars.getAttribute('aria-valuetext')).toBe('Unrated');
    window.close();
});

describe('F3: Local Watchlist helpers', () => {
    test('mergeEntry uses updatedAt and never loses non-null personalRating', () => {
        const wl = loadWatchlistModule();
        const local = { imdbId: 'tt0111161', title: 'Shawshank', year: '1994', type: 'movie', poster: null, status: 'saved', personalRating: 9, addedAt: 100, updatedAt: 200 };
        const incoming = { imdbId: 'tt0111161', title: 'Shawshank', year: '1994', type: 'movie', poster: null, status: 'watched', personalRating: null, addedAt: 150, updatedAt: 500 };
        const merged = wl.mergeEntry(local, incoming);
        expect(merged.status).toBe('watched');
        expect(merged.personalRating).toBe(9);
        expect(merged.addedAt).toBe(100);
        expect(merged.updatedAt).toBe(500);
    });

    test('mergeWatchlists performs partial merge up to 200 cap and counts skipped', () => {
        const wl = loadWatchlistModule();
        const current = {
            version: 1,
            items: Array.from({ length: 199 }, (_, i) => ({
                imdbId: 'tt' + String(1000000 + i),
                title: 'Film ' + i,
                year: '2000',
                type: 'movie',
                poster: null,
                status: 'saved',
                personalRating: null,
                addedAt: 1,
                updatedAt: 1
            }))
        };
        const incoming = {
            version: 1,
            items: [
                { imdbId: 'tt2000001', title: 'New 1', year: '2024', type: 'movie' },
                { imdbId: 'tt2000002', title: 'New 2', year: '2024', type: 'movie' },
                { imdbId: 'tt2000003', title: 'New 3', year: '2024', type: 'movie' }
            ]
        };
        const res = wl.mergeWatchlists(current, incoming);
        expect(res.state.items.length).toBe(200);
        expect(res.importedNew).toBe(1);
        expect(res.skipped).toBe(2);
    });

    test('migrateWatchlist rejects bad IMDb IDs, non-integer ratings, and untrusted poster hosts', () => {
        const wl = loadWatchlistModule();
        const res = wl.migrateWatchlist({
            version: 1,
            items: [
                { imdbId: 'bad', title: 'Nope' },
                { imdbId: 'tt1375666', title: 'Inception', personalRating: 8.5, poster: 'https://evil.example/x.jpg' },
                { imdbId: 'tt0468569', title: 'The Dark Knight', personalRating: 10, poster: 'https://image.tmdb.org/t/p/w500/abc.jpg' }
            ]
        });
        expect(res.items.length).toBe(2);
        expect(res.items[0].personalRating).toBeNull();
        expect(res.items[0].poster).toBeNull();
        expect(res.items[1].personalRating).toBe(10);
        expect(res.items[1].poster).toBe('https://image.tmdb.org/t/p/w500/abc.jpg');
    });
});

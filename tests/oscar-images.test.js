const fs = require('node:fs/promises');
const path = require('node:path');
const os = require('node:os');
const { performance } = require('node:perf_hooks');
const ejs = require('ejs');
const { isImdbId } = require('../validators');
const { buildOscarBrowserIndex, getCeremonyView } = require('../oscars-browser');
const { jobsFor, importImages, readCache, withImages } = require('../oscar-images');

const film = { title: 'Film', tmdb_id: 12 };
const index = buildOscarBrowserIndex([
    { year: '2024', category: 'Best Picture', movies: [film], won: true },
    { year: '2024', category: 'Best Actor', movies: [film], nominees: ['Alex Lee'] },
    { year: '2024', category: 'Best Supporting Actress', movies: [film], nominees: ['Renée Doe'], won: true },
    { year: '2025', category: 'Best Picture', movies: [{ title: 'New Film' }] }
]);

test('jobs cover all ceremonies, newest first, with a single lookup per film', () => {
    const archive = buildOscarBrowserIndex(require('../oscar-nominations.json'));
    const jobs = jobsFor(archive);
    expect(archive.ceremonies).toHaveLength(98);
    expect(jobs.size).toBe(5231);
    expect(jobs.get('tmdb:1062722').names.has('jacobelordi')).toBe(true);
    expect(jobs.values().next().value.year).toBe('2025');
    expect(jobs.get('tmdb:1233413').names.has('michaelbjordan')).toBe(true);
    expect(jobs.get('tmdb:28966').movie.title).toBe('Wings');
});

test('paces searches, retries and credits, then reuses the disk cache for filtered views', async () => {
    const dir = await fs.mkdtemp(path.join(os.tmpdir(), 'oscars-'));
    const file = path.join(dir, 'images.json');
    const times = [];
    const client = { get: jest.fn(async url => {
        times.push(performance.now());
        if (times.length === 1) throw { response: { status: 429, headers: { 'retry-after': '1' } } };
        if (url.endsWith('/search/movie')) {
            return { data: { results: [{ id: 13, title: 'New Film', release_date: '2025-01-01' }] } };
        }
        return { data: {
            id: Number(url.split('/').pop()), poster_path: '/poster.jpg',
            credits: { cast: [
                { name: 'Renee Doe', profile_path: '/portrait.jpg' },
                { name: 'Alex Lee', profile_path: '//example.org/unsafe.jpg' }
            ] }
        } };
    }) };
    const options = { client, apiKey: 'fixture', file, logger: { warn: jest.fn() } };
    try {
        await importImages(index, new Map(), options);
        expect(times).toHaveLength(4);
        expect(times[1] - times[0]).toBeGreaterThanOrEqual(999);
        for (let i = 2; i < times.length; i++) expect(times[i] - times[i - 1]).toBeGreaterThanOrEqual(500);
        expect(client.get.mock.calls[3][1].params.append_to_response).toBe('credits');
        const saved = await readCache(file);
        await importImages(index, saved, options);
        expect(client.get).toHaveBeenCalledTimes(4);
        expect(await fs.readFile(file, 'utf8')).not.toContain('fixture');
        const view = withImages(getCeremonyView(index, 97, { status: 'won' }), saved);
        expect(view.sections).toHaveLength(2);
        expect(view.sections[0].entries[0].movies[0].poster).toMatch(/\/poster.jpg$/);
        expect(view.sections[1].entries[0].nominees[0].headshot).toMatch(/\/portrait.jpg$/);
        const actor = withImages(getCeremonyView(index, 97, { category: 'Best Actor' }), saved);
        expect(actor.sections[0].entries[0].nominees[0].headshot).toBeUndefined();
        expect(getCeremonyView(index, 97).sections[0].entries[0].nominees).toEqual(['Alex Lee']);
    } finally {
        await fs.rm(dir, { recursive: true, force: true });
    }
}, 10000);

test('missing credentials and unsafe cache entries never trigger lookups or render remote URLs', async () => {
    const client = { get: jest.fn() };
    const images = new Map([['tmdb:12', { poster: 'https://example.org/test.jpg', portraits: {} }]]);
    await importImages(index, images, { client });
    expect(client.get).not.toHaveBeenCalled();
    const view = withImages(getCeremonyView(index, 97), images);
    expect(view.sections[0].entries[0].movies[0].poster).toBeNull();
});

test('recovered IMDb IDs resolve remakes and render a poster and headshot beside the winner', async () => {
    const dir = await fs.mkdtemp(path.join(os.tmpdir(), 'oscars-'));
    const movie = { title: 'Film', imdb_id: 'tt1234567' };
    const archive = buildOscarBrowserIndex([
        { year: '2025', category: 'Best Picture', movies: [movie] },
        { year: '2025', category: 'Best Actress', movies: [{ title: 'Film' }], nominees: ['Alex Lee'], won: true }
    ]);
    const client = { get: jest.fn()
        .mockResolvedValueOnce({ data: { movie_results: [{ id: 15 }] } })
        .mockResolvedValueOnce({ data: { id: 15, poster_path: '/film.jpg',
            credits: { cast: [{ name: 'Alex Lee', profile_path: '/alex.jpg' }] } } }) };
    try {
        const images = new Map();
        await importImages(archive, images, { client, apiKey: 'fixture', file: path.join(dir, 'images.json') });
        expect(client.get.mock.calls[0][0]).toBe('https://api.themoviedb.org/3/find/tt1234567');
        const view = withImages(getCeremonyView(archive, 98, { status: 'won' }), images);
        const html = await ejs.renderFile(path.join(__dirname, '../views/oscars.ejs'), {
            ...view, ceremonies: [view], selectedStatus: 'won', selectedCategory: '', isImdbId
        });
        expect(html).toContain('https://image.tmdb.org/t/p/w185/film.jpg');
        expect(html).toContain('https://image.tmdb.org/t/p/w185/alex.jpg');
        expect(html).toContain('Alex Lee');
        expect(html).toContain('Winner');
    } finally {
        await fs.rm(dir, { recursive: true, force: true });
    }
});

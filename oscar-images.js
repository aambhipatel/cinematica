'use strict';

const fs = require('node:fs/promises');
const path = require('node:path');
const { performance } = require('node:perf_hooks');
const { setTimeout: sleep } = require('node:timers/promises');
const { isImdbId } = require('./validators');

const TMDB = 'https://api.themoviedb.org/3';
const CDN = 'https://image.tmdb.org/t/p/w185/';
const cacheFile = path.join(__dirname, '.oscar-cache', 'images.json');
const acting = category => /^Best (?:Supporting )?Act(?:or|ress)$/.test(category);

function normalize(name) {
    return String(name || '').normalize('NFKD').toLowerCase().replace(/[^\p{L}\p{N}]/gu, '');
}

function keyFor(movie, year) {
    if (movie.tmdbId) return 'tmdb:' + movie.tmdbId;
    if (isImdbId(movie.imdbId)) return 'imdb:' + movie.imdbId;
    return 'title:' + year + ':' + normalize(movie.title);
}

function imageUrl(file) {
    return typeof file === 'string' && /^\/[\w-]+\.(?:jpg|png|webp)$/.test(file)
        ? CDN + file.slice(1) : null;
}

function safeUrl(url) {
    return typeof url === 'string' && url.startsWith(CDN) && imageUrl('/' + url.slice(CDN.length)) === url
        ? url : null;
}

// Resolve films once across all categories, prioritizing the newest ceremony.
function jobsFor(index) {
    const jobs = new Map();
    for (const number of index.ceremonies) {
        const bucket = index.byCeremony.get(number);
        const year = bucket.rawYear.slice(0, 4);
        for (const [category, entries] of bucket.categories) {
            for (const entry of entries) {
                for (const movie of entry.movies) {
                    const key = keyFor(movie, year);
                    if (!jobs.has(key)) jobs.set(key, { movie, year, names: new Set() });
                    if (acting(category)) {
                        for (const name of entry.nominees) jobs.get(key).names.add(normalize(name));
                    }
                }
            }
        }
    }
    return jobs;
}

function extractImages(data, names) {
    const portraits = Object.create(null);
    for (const actor of data.credits?.cast || []) {
        const url = imageUrl(actor.profile_path);
        if (!url) continue;
        for (const name of [actor.name, actor.original_name]) {
            const key = normalize(name);
            if (names.has(key)) portraits[key] = url;
        }
    }
    return { poster: imageUrl(data.poster_path), portraits, checked: [...names] };
}

async function readCache(file) {
    try {
        const data = JSON.parse(await fs.readFile(file, 'utf8'));
        return new Map(Object.entries(data));
    } catch (error) {
        if (error.code !== 'ENOENT' && !(error instanceof SyntaxError)) throw error;
        return new Map();
    }
}

async function saveCache(file, images) {
    await fs.mkdir(path.dirname(file), { recursive: true });
    const temp = file + '.' + process.pid + '.tmp';
    await fs.writeFile(temp, JSON.stringify(Object.fromEntries(images)));
    await fs.rename(temp, file);
}

function retryDelay(error, attempt) {
    const retry = error.response?.headers?.['retry-after'];
    const seconds = Number(retry);
    const wait = Number.isFinite(seconds) ? seconds * 1000 : Date.parse(retry) - Date.now();
    return Math.max(1000 * 2 ** attempt, wait || 0);
}

function createFetcher(client, apiKey, signal) {
    let next = 0;
    return async function get(endpoint, params) {
        for (let attempt = 0; ; attempt++) {
            // Pace every HTTP request, including title searches and retries.
            while (performance.now() < next) {
                await sleep(Math.ceil(next - performance.now()), undefined, { signal });
            }
            signal?.throwIfAborted();
            next = performance.now() + 500;
            try {
                const response = await client.get(TMDB + endpoint, {
                    params: { ...params, api_key: apiKey }, signal, maxRedirects: 0
                });
                return response.data;
            } catch (error) {
                const status = error.response?.status;
                if (signal?.aborted || attempt >= 2 || (status && status !== 429 && status < 500)) throw error;
                await sleep(retryDelay(error, attempt), undefined, { signal });
            }
        }
    };
}

async function fetchImages(get, job) {
    const { movie, year, names } = job;
    let id = movie.tmdbId;
    if (!id && isImdbId(movie.imdbId)) {
        const data = await get('/find/' + movie.imdbId, { external_source: 'imdb_id' });
        if (data.movie_results.length !== 1) return null;
        id = data.movie_results[0].id;
    } else if (!id) {
        const data = await get('/search/movie', { query: movie.title, year });
        const matches = data.results.filter(result =>
            result.release_date?.slice(0, 4) === year &&
            [result.title, result.original_title].some(title => normalize(title) === normalize(movie.title))
        );
        if (matches.length !== 1) return null;
        id = matches[0].id;
    }
    if (!Number.isSafeInteger(id) || id <= 0) return null;
    const data = await get('/movie/' + id, { append_to_response: 'credits' });
    if (data.id !== id || !Array.isArray(data.credits?.cast)) throw new Error('Invalid TMDB response');
    return extractImages(data, names);
}

async function importImages(index, images, { client, apiKey, logger, signal, file = cacheFile }) {
    if (!apiKey || apiKey.startsWith('your_')) return;
    const get = createFetcher(client, apiKey, signal);
    let pending = 0;
    let failures = 0;
    try {
        for (const [key, job] of jobsFor(index)) {
            if (signal?.aborted) break;
            const cached = images.get(key);
            // A new nomination may add an actor to a previously cached film.
            if (images.has(key) && (!cached || [...job.names].every(name =>
                cached.portraits?.[name] || cached.checked?.includes(name)
            ))) continue;
            let result;
            try {
                result = await fetchImages(get, job);
            } catch (error) {
                if (signal?.aborted) break;
                const status = error.response?.status;
                if ([401, 403, 429].includes(status) || ++failures >= 5) {
                    logger.warn({ status }, 'Oscar image import paused. Retry on next startup.');
                    break;
                }
                continue;
            }
            failures = 0;
            images.set(key, result);
            pending++;
            if (pending === 10) {
                await saveCache(file, images);
                pending = 0;
            }
        }
    } finally {
        if (pending) await saveCache(file, images);
    }
}

function withImages(view, images) {
    const year = view.rawYear.slice(0, 4);
    for (const section of view.sections) {
        // Never mutate the shared ceremony index when enriching a filtered view.
        section.entries = section.entries.map(entry => {
            const records = entry.movies.map(movie => images.get(keyFor(movie, year)));
            const movies = entry.movies.map((movie, index) => ({
                ...movie, poster: safeUrl(records[index]?.poster)
            }));
            const nominees = entry.nominees.map(name => ({
                name,
                headshot: acting(section.category)
                    ? records.map(record => safeUrl(record?.portraits?.[normalize(name)])).find(Boolean)
                    : null
            }));
            return { ...entry, movies, nominees };
        });
    }
    return view;
}

module.exports = { cacheFile, readCache, importImages, withImages, jobsFor };

'use strict';

function awardOrdinal(number) {
    const mod100 = number % 100;
    const mod10 = number % 10;
    const suffix = (mod100 >= 11 && mod100 <= 13) ? 'th' : (mod10 === 1 ? 'st' : mod10 === 2 ? 'nd' : mod10 === 3 ? 'rd' : 'th');
    return number + suffix;
}

function deriveCeremony(rawYear) {
    const value = String(rawYear || '').trim();
    const match = value.match(/^(\d{4})(?:\/(\d{2}))?$/);
    if (!match) return null;
    const start = Number(match[1]);
    // 1927/28 = 1st Academy Awards (1929), 1934 = 7th (1935), 2025 = 98th (2026).
    const number = start <= 1932 ? start - 1926 : start - 1927;
    const ceremonyYear = match[2] ? start + 2 : start + 1;
    return { number, ceremonyYear, rawYear: value, label: `${awardOrdinal(number)} Academy Awards` };
}

function buildOscarBrowserIndex(oscarData) {
    // Unambiguous same-year/title IMDb ID recovery (mirrors app.js loadOscarData).
    const identity = (award, movie) => JSON.stringify([award.year, String(movie.title || '').trim().toLowerCase()]);
    const knownIds = new Map();
    const knownTmdbIds = new Map();
    for (const award of Array.isArray(oscarData) ? oscarData : []) {
        for (const movie of Array.isArray(award?.movies) ? award.movies : []) {
            if (!movie?.title) continue;
            const key = identity(award, movie);
            if (Number.isSafeInteger(movie.tmdb_id) && movie.tmdb_id > 0) {
                if (!knownTmdbIds.has(key)) knownTmdbIds.set(key, new Set());
                knownTmdbIds.get(key).add(movie.tmdb_id);
            }
            if (!movie.imdb_id) continue;
            if (!knownIds.has(key)) knownIds.set(key, new Set());
            knownIds.get(key).add(movie.imdb_id);
        }
    }

    const byCeremony = new Map();
    const legacyYearToCeremony = new Map();
    const categorySet = new Set();

    for (const award of Array.isArray(oscarData) ? oscarData : []) {
        const meta = deriveCeremony(award?.year);
        if (!meta) continue;
        if (award.category) categorySet.add(award.category);
        legacyYearToCeremony.set(meta.rawYear, meta.number);
        legacyYearToCeremony.set(meta.rawYear.replace('/', '-'), meta.number);

        let bucket = byCeremony.get(meta.number);
        if (!bucket) {
            bucket = { ...meta, categories: new Map(), rawCount: 0, distinctFilms: new Set(), linkedFilms: new Set() };
            byCeremony.set(meta.number, bucket);
        }
        const category = award.category || 'Other';
        if (!bucket.categories.has(category)) bucket.categories.set(category, []);
        const movies = (Array.isArray(award.movies) ? award.movies : []).map(m => {
            const candidates = m?.title ? knownIds.get(identity(award, m)) : null;
            const tmdbCandidates = m?.title ? knownTmdbIds.get(identity(award, m)) : null;
            const imdbId = m?.imdb_id || (candidates?.size === 1 ? [...candidates][0] : null);
            const titleKey = String(m?.title || '').trim().toLowerCase();
            if (titleKey) {
                bucket.distinctFilms.add(titleKey);
                if (imdbId) bucket.linkedFilms.add(titleKey);
            }
            return {
                title: m?.title || 'Untitled',
                imdbId: imdbId || null,
                tmdbId: Number.isSafeInteger(m?.tmdb_id) && m.tmdb_id > 0
                    ? m.tmdb_id : tmdbCandidates?.size === 1 ? [...tmdbCandidates][0] : null
            };
        });
        bucket.categories.get(category).push({
            won: Boolean(award.won),
            nominees: Array.isArray(award.nominees) ? award.nominees.filter(Boolean) : [],
            movies
        });
        bucket.rawCount += 1;
    }

    const ceremonies = [...byCeremony.keys()].sort((a, b) => b - a);
    const latestCeremony = ceremonies.length ? ceremonies[0] : null;
    const categories = [...categorySet].sort((a, b) => a.localeCompare(b));
    return { byCeremony, ceremonies, latestCeremony, categories, legacyYearToCeremony };
}

function getCeremonyView(index, ceremonyNumber, { status = 'all', category = '' } = {}) {
    const bucket = index.byCeremony.get(ceremonyNumber);
    if (!bucket) return null;
    const sections = [];
    const availableCategories = [...bucket.categories.keys()].sort((a, b) => a.localeCompare(b));
    for (const [cat, entries] of [...bucket.categories.entries()].sort((a, b) => a[0].localeCompare(b[0]))) {
        if (category && cat !== category) continue;
        const filtered = entries.filter(e => status === 'all' || (status === 'won' ? e.won : !e.won));
        if (!filtered.length) continue;
        const sorted = [...filtered].sort((a, b) => Number(b.won) - Number(a.won));
        sections.push({ category: cat, entries: sorted });
    }
    const pos = index.ceremonies.indexOf(ceremonyNumber);
    return {
        ceremony: bucket.number,
        ceremonyYear: bucket.ceremonyYear,
        rawYear: bucket.rawYear,
        label: bucket.label,
        totalFilms: bucket.distinctFilms.size,
        linkedFilms: bucket.linkedFilms.size,
        linkedPct: bucket.distinctFilms.size ? Math.round((bucket.linkedFilms.size / bucket.distinctFilms.size) * 1000) / 10 : 0,
        prevCeremony: pos < index.ceremonies.length - 1 ? index.ceremonies[pos + 1] : null,
        nextCeremony: pos > 0 ? index.ceremonies[pos - 1] : null,
        availableCategories,
        sections
    };
}

module.exports = { deriveCeremony, awardOrdinal, buildOscarBrowserIndex, getCeremonyView };

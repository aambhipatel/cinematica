'use strict';

// Single shared IMDb ID validator used across server routes, caches, and views.
const IMDB_ID_REGEX = /^tt\d{7,10}$/;
const isImdbId = value => typeof value === 'string' && IMDB_ID_REGEX.test(value);

// Escape JSON embedded inside <script type="application/json"> tags to prevent breakout.
function safeJsonForScript(value) {
    return JSON.stringify(value)
        .replace(/</g, '\\u003c')
        .replace(/>/g, '\\u003e')
        .replace(/&/g, '\\u0026')
        .replace(/\u2028/g, '\\u2028')
        .replace(/\u2029/g, '\\u2029');
}

function safeHttpsUrl(value, allowedHosts) {
    if (typeof value !== 'string' || !value) return null;
    try {
        const url = new URL(value);
        if (url.protocol !== 'https:') return null;
        if (Array.isArray(allowedHosts) && !allowedHosts.includes(url.hostname)) return null;
        return url.href;
    } catch {
        return null;
    }
}

module.exports = { IMDB_ID_REGEX, isImdbId, safeJsonForScript, safeHttpsUrl };

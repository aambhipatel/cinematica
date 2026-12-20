(() => {
    'use strict';

    const STORAGE_KEY = 'cinematica.watchlist.v1';
    const MAX_ITEMS = 200;
    const MAX_IMPORT_BYTES = 250 * 1024;
    const ALLOWED_POSTER_HOSTS = new Set(['m.media-amazon.com', 'image.tmdb.org', 'static.tvmaze.com']);
    const IMDB_ID_RE = /^tt\d{7,10}$/;

    function el(tag, className, text) {
        const node = document.createElement(tag);
        if (className) node.className = className;
        if (text !== undefined && text !== null) node.textContent = String(text);
        return node;
    }

    function safePoster(raw) {
        if (!raw || typeof raw !== 'string') return null;
        try {
            const url = new URL(raw);
            return url.protocol === 'https:' && ALLOWED_POSTER_HOSTS.has(url.hostname) ? url.href : null;
        } catch {
            return null;
        }
    }

    function parseRating(value) {
        if (value === null || value === undefined || value === '') return null;
        const n = Number(value);
        return Number.isInteger(n) && n >= 1 && n <= 10 ? n : null;
    }

    function normalizeEntry(raw) {
        if (!raw || typeof raw !== 'object') return null;
        const imdbId = typeof raw.imdbId === 'string' ? raw.imdbId.trim() : '';
        if (!IMDB_ID_RE.test(imdbId)) return null;
        const title = typeof raw.title === 'string' ? raw.title.trim().slice(0, 200) : '';
        if (!title) return null;
        const year = typeof raw.year === 'string' || typeof raw.year === 'number' ? String(raw.year).trim().slice(0, 12) : '';
        const type = raw.type === 'series' ? 'series' : 'movie';
        const status = raw.status === 'watched' ? 'watched' : 'saved';
        const now = Date.now();
        const addedAt = Number.isFinite(Number(raw.addedAt)) ? Number(raw.addedAt) : now;
        const updatedAt = Number.isFinite(Number(raw.updatedAt)) ? Number(raw.updatedAt) : addedAt;
        return {
            imdbId,
            title,
            year,
            type,
            poster: safePoster(raw.poster),
            status,
            personalRating: parseRating(raw.personalRating),
            addedAt,
            updatedAt
        };
    }

    function migrateWatchlist(raw) {
        if (!raw || typeof raw !== 'object') return { version: 1, items: [] };
        const items = Array.isArray(raw.items) ? raw.items.map(normalizeEntry).filter(Boolean) : [];
        // Deduplicate by imdbId preserving newest updatedAt and non-null personalRating.
        const map = new Map();
        for (const item of items) {
            const existing = map.get(item.imdbId);
            if (!existing) map.set(item.imdbId, item);
            else map.set(item.imdbId, mergeEntry(existing, item));
        }
        return { version: 1, items: [...map.values()].slice(0, MAX_ITEMS) };
    }

    function mergeEntry(localItem, incomingItem) {
        const localNewer = (localItem.updatedAt || 0) >= (incomingItem.updatedAt || 0);
        const winner = localNewer ? localItem : incomingItem;
        const loser = localNewer ? incomingItem : localItem;
        // Never lose a non-null personalRating during merge.
        const personalRating = winner.personalRating !== null ? winner.personalRating : loser.personalRating;
        return {
            ...winner,
            addedAt: Math.min(localItem.addedAt || Date.now(), incomingItem.addedAt || Date.now()),
            updatedAt: Math.max(localItem.updatedAt || 0, incomingItem.updatedAt || 0),
            personalRating
        };
    }

    function mergeWatchlists(current, incoming) {
        const map = new Map(current.items.map(item => [item.imdbId, item]));
        let importedNew = 0;
        let skipped = 0;
        for (const raw of incoming.items) {
            const item = normalizeEntry(raw);
            if (!item) continue;
            if (map.has(item.imdbId)) {
                map.set(item.imdbId, mergeEntry(map.get(item.imdbId), item));
            } else if (map.size < MAX_ITEMS) {
                map.set(item.imdbId, item);
                importedNew += 1;
            } else {
                skipped += 1;
            }
        }
        return { state: { version: 1, items: [...map.values()] }, importedNew, skipped };
    }

    function loadWatchlist() {
        try {
            const raw = localStorage.getItem(STORAGE_KEY);
            if (!raw) return { version: 1, items: [] };
            return migrateWatchlist(JSON.parse(raw));
        } catch {
            return { version: 1, items: [] };
        }
    }

    function saveWatchlist(state) {
        try {
            localStorage.setItem(STORAGE_KEY, JSON.stringify({ version: 1, items: state.items }));
            return true;
        } catch {
            return false;
        }
    }

    function announce(message) {
        const live = document.getElementById('watchlistStatus');
        if (live) live.textContent = message;
    }

    // Expose pure helpers for unit tests in jsdom/node.
    window.CinematicaWatchlist = {
        STORAGE_KEY,
        MAX_ITEMS,
        MAX_IMPORT_BYTES,
        migrateWatchlist,
        mergeEntry,
        mergeWatchlists,
        loadWatchlist,
        saveWatchlist
    };

    document.addEventListener('DOMContentLoaded', () => {
        let state = loadWatchlist();
        let filter = 'all';
        let confirmClear = false;
        let clearTimer = null;

        const tabHistory = document.getElementById('drawerTabHistory');
        const tabWatchlist = document.getElementById('drawerTabWatchlist');
        const panelHistory = document.getElementById('drawerPanelHistory');
        const panelWatchlist = document.getElementById('drawerPanelWatchlist');
        const listEl = document.getElementById('watchlistItems');
        const countEl = document.getElementById('watchlistCount');
        const filterButtons = [...document.querySelectorAll('[data-wl-filter]')];
        const feedbackEl = document.getElementById('watchlistFeedback');
        const clearBtn = document.getElementById('clearWatchlistBtn');
        const exportBtn = document.getElementById('exportWatchlistBtn');
        const importInput = document.getElementById('importWatchlistInput');
        const importBtn = document.getElementById('importWatchlistBtn');
        const saveBtn = document.getElementById('wlSaveBtn');
        const watchedBtn = document.getElementById('wlWatchedBtn');
        const stars = document.getElementById('wlStars');
        let savedRating = 0;

        // Keep the watchlist's ten-point scale so each point fills half a star.
        function paintStars(value) {
            [...stars.children].forEach((star, index) => {
                const halves = Math.max(0, Math.min(2, value - index * 2));
                star.style.setProperty('--fill', halves * 50 + '%');
            });
        }
        const rateNote = document.getElementById('wlPersonalRateNote');
        const personalSlot = document.getElementById('signalsPersonalRating');

        function setFeedback(text) {
            if (feedbackEl) feedbackEl.textContent = text;
            announce(text);
        }

        function updateCount() {
            if (countEl) countEl.textContent = state.items.length + '/' + MAX_ITEMS;
        }

        function currentTitleData() {
            if (!saveBtn) return null;
            const imdbId = saveBtn.dataset.imdbId || '';
            if (!IMDB_ID_RE.test(imdbId)) return null;
            return {
                imdbId,
                title: saveBtn.dataset.title || 'Untitled',
                year: saveBtn.dataset.year || '',
                type: saveBtn.dataset.type === 'series' ? 'series' : 'movie',
                poster: safePoster(saveBtn.dataset.poster || '')
            };
        }

        function syncTitleButtons() {
            const meta = currentTitleData();
            if (!meta) return;
            const item = state.items.find(i => i.imdbId === meta.imdbId);
            if (saveBtn) {
                const isSaved = Boolean(item);
                saveBtn.setAttribute('aria-pressed', String(isSaved));
                saveBtn.textContent = isSaved ? 'Saved' : 'Save';
            }
            if (watchedBtn) {
                const isWatched = item?.status === 'watched';
                watchedBtn.setAttribute('aria-pressed', String(isWatched));
                watchedBtn.textContent = isWatched ? 'Watched' : 'Mark watched';
            }
            if (stars) {
                savedRating = item?.personalRating || 0;
                stars.setAttribute('aria-valuenow', String(savedRating / 2));
                stars.setAttribute('aria-valuetext', savedRating ? savedRating / 2 + ' out of 5 stars' : 'Unrated');
                paintStars(savedRating);
            }
            if (personalSlot) {
                if (item?.personalRating) {
                    personalSlot.textContent = 'Your rating: ' + item.personalRating + '/10';
                    personalSlot.hidden = false;
                } else {
                    personalSlot.textContent = '';
                    personalSlot.hidden = true;
                }
            }
        }

        function renderList() {
            updateCount();
            if (!listEl) return;
            const rows = state.items
                .filter(item => filter === 'all' || item.status === filter)
                .sort((a, b) => (b.updatedAt || 0) - (a.updatedAt || 0));
            if (!rows.length) {
                const empty = el('div', 'flex flex-col items-center justify-center text-center py-10 space-y-2');
                empty.append(
                    el('h3', 'text-sm font-semibold text-slate-300', filter === 'all' ? 'Your watchlist is empty' : 'No ' + filter + ' titles yet'),
                    el('p', 'text-xs text-slate-400 max-w-[26ch]', 'Save titles locally in this browser. Nothing leaves your device.')
                );
                listEl.replaceChildren(empty);
                return;
            }
            const frag = document.createDocumentFragment();
            for (const item of rows) {
                const row = el('div', 'flex items-center gap-3 p-3 rounded-xl bg-slate-900/60 border border-[var(--rule)]');
                const posterBox = el('div', 'w-10 h-14 rounded overflow-hidden bg-slate-800 shrink-0 flex items-center justify-center text-slate-500');
                if (item.poster) {
                    const img = el('img', 'w-full h-full object-cover');
                    img.src = item.poster;
                    img.alt = '';
                    img.loading = 'lazy';
                    img.addEventListener('error', () => img.remove());
                    posterBox.append(img);
                } else {
                    posterBox.append(el('i', 'fas fa-film text-xs'));
                }

                const info = el('div', 'min-w-0 flex-1 space-y-0.5');
                const link = el('a', 'text-sm font-semibold text-[var(--linen)] hover:text-[var(--projector)] truncate block focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--projector)] rounded', item.title);
                link.href = '/search?title=' + encodeURIComponent(item.imdbId);
                const meta = [item.year, item.type === 'series' ? 'TV' : 'Film', item.status === 'watched' ? 'Watched' : 'Saved'].filter(Boolean);
                if (item.personalRating) meta.push('Yours: ' + item.personalRating + '/10');
                info.append(link, el('p', 'text-xs text-slate-400 truncate tabular-nums', meta.join(' \u00b7 ')));

                const actions = el('div', 'flex items-center gap-1.5 shrink-0');
                const toggleBtn = el('button', 'px-2.5 py-1.5 rounded-lg border border-[var(--rule)] text-xs text-slate-300 hover:border-amber-500/50 hover:text-[var(--projector)] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--projector)]', item.status === 'watched' ? 'Unwatch' : 'Watched');
                toggleBtn.type = 'button';
                toggleBtn.addEventListener('click', () => {
                    item.status = item.status === 'watched' ? 'saved' : 'watched';
                    item.updatedAt = Date.now();
                    saveWatchlist(state);
                    renderList();
                    syncTitleButtons();
                });
                const removeBtn = el('button', 'px-2 py-1.5 rounded-lg border border-[var(--rule)] text-xs text-slate-400 hover:text-red-400 hover:border-red-500/40 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-red-400', '\u00d7');
                removeBtn.type = 'button';
                removeBtn.setAttribute('aria-label', 'Remove ' + item.title + ' from watchlist');
                removeBtn.addEventListener('click', () => {
                    state.items = state.items.filter(i => i.imdbId !== item.imdbId);
                    saveWatchlist(state);
                    renderList();
                    syncTitleButtons();
                    setFeedback('Removed ' + item.title + ' from watchlist.');
                });
                actions.append(toggleBtn, removeBtn);

                row.append(posterBox, info, actions);
                frag.append(row);
            }
            listEl.replaceChildren(frag);
        }

        function upsertCurrent(patch) {
            const meta = currentTitleData();
            if (!meta) return false;
            const now = Date.now();
            const existing = state.items.find(i => i.imdbId === meta.imdbId);
            if (!existing) {
                if (state.items.length >= MAX_ITEMS) {
                    if (rateNote) rateNote.textContent = 'Watchlist limit reached (200 titles). Remove one to save more.';
                    announce('Watchlist limit reached.');
                    return false;
                }
                state.items.push({
                    ...meta,
                    status: patch.status || 'saved',
                    personalRating: patch.personalRating ?? null,
                    addedAt: now,
                    updatedAt: now
                });
            } else {
                Object.assign(existing, patch, { updatedAt: now });
            }
            saveWatchlist(state);
            renderList();
            syncTitleButtons();
            return true;
        }

        if (saveBtn) {
            saveBtn.addEventListener('click', () => {
                const meta = currentTitleData();
                if (!meta) return;
                const existing = state.items.find(i => i.imdbId === meta.imdbId);
                if (existing) {
                    state.items = state.items.filter(i => i.imdbId !== meta.imdbId);
                    saveWatchlist(state);
                    renderList();
                    syncTitleButtons();
                    if (rateNote) rateNote.textContent = 'Removed from watchlist.';
                } else {
                    if (upsertCurrent({ status: 'saved' }) && rateNote) rateNote.textContent = 'Saved locally in your watchlist.';
                }
            });
        }
        if (watchedBtn) {
            watchedBtn.addEventListener('click', () => {
                const meta = currentTitleData();
                if (!meta) return;
                const existing = state.items.find(i => i.imdbId === meta.imdbId);
                const nextStatus = existing?.status === 'watched' ? 'saved' : 'watched';
                if (upsertCurrent({ status: nextStatus }) && rateNote) {
                    rateNote.textContent = nextStatus === 'watched' ? 'Marked as watched.' : 'Moved back to saved.';
                }
            });
        }
        if (stars) {
            function valueAt(event) {
                const { left, width } = stars.getBoundingClientRect();
                return Math.max(1, Math.min(10, Math.ceil((event.clientX - left) * 10 / width)));
            }
            function saveRating(value) {
                if (value === savedRating) return;
                if (upsertCurrent({ personalRating: value || null })) {
                    if (rateNote) rateNote.textContent = '';
                    announce(value ? 'Saved ' + value / 2 + ' out of 5 stars.' : 'Rating cleared.');
                } else {
                    paintStars(savedRating);
                }
            }
            stars.addEventListener('pointermove', event => paintStars(valueAt(event)));
            stars.addEventListener('pointerleave', () => paintStars(savedRating));
            stars.addEventListener('pointercancel', () => paintStars(savedRating));
            stars.addEventListener('click', event => {
                const value = valueAt(event);
                saveRating(value === savedRating ? 0 : value);
            });
            stars.addEventListener('keydown', event => {
                const values = {
                    ArrowLeft: savedRating - 1, ArrowDown: savedRating - 1,
                    ArrowRight: savedRating + 1, ArrowUp: savedRating + 1,
                    Home: 0, Delete: 0, End: 10
                };
                if (!Object.hasOwn(values, event.key)) return;
                event.preventDefault();
                saveRating(Math.max(0, Math.min(10, values[event.key])));
            });
        }

        filterButtons.forEach(btn => {
            btn.addEventListener('click', () => {
                filter = btn.dataset.wlFilter || 'all';
                filterButtons.forEach(b => b.setAttribute('aria-pressed', String(b === btn)));
                renderList();
            });
        });

        function switchDrawerTab(which) {
            const isWl = which === 'watchlist';
            if (tabHistory) {
                tabHistory.setAttribute('aria-selected', String(!isWl));
                tabHistory.tabIndex = isWl ? -1 : 0;
            }
            if (tabWatchlist) {
                tabWatchlist.setAttribute('aria-selected', String(isWl));
                tabWatchlist.tabIndex = isWl ? 0 : -1;
            }
            if (panelHistory) panelHistory.hidden = isWl;
            if (panelWatchlist) panelWatchlist.hidden = !isWl;
            if (isWl) renderList();
        }
        window.switchDrawerTab = switchDrawerTab;

        if (tabHistory && tabWatchlist) {
            [tabHistory, tabWatchlist].forEach((tab, idx, arr) => {
                tab.addEventListener('click', () => switchDrawerTab(tab === tabWatchlist ? 'watchlist' : 'history'));
                tab.addEventListener('keydown', event => {
                    if (!['ArrowLeft', 'ArrowRight', 'Home', 'End'].includes(event.key)) return;
                    event.preventDefault();
                    let nextIdx = idx;
                    if (event.key === 'Home') nextIdx = 0;
                    else if (event.key === 'End') nextIdx = arr.length - 1;
                    else nextIdx = (idx + (event.key === 'ArrowRight' ? 1 : -1) + arr.length) % arr.length;
                    const next = arr[nextIdx];
                    switchDrawerTab(next === tabWatchlist ? 'watchlist' : 'history');
                    next.focus();
                });
            });
        }

        if (exportBtn) {
            exportBtn.addEventListener('click', () => {
                const blob = new Blob([JSON.stringify({ version: 1, items: state.items }, null, 2)], { type: 'application/json' });
                const url = URL.createObjectURL(blob);
                const a = el('a');
                a.href = url;
                a.download = 'cinematica-watchlist.json';
                document.body.append(a);
                a.click();
                a.remove();
                URL.revokeObjectURL(url);
                setFeedback('Exported ' + state.items.length + ' titles.');
            });
        }

        if (importBtn && importInput) {
            importBtn.addEventListener('click', () => importInput.click());
            importInput.addEventListener('change', async () => {
                const file = importInput.files?.[0];
                importInput.value = '';
                if (!file) return;
                if (file.size > MAX_IMPORT_BYTES) {
                    setFeedback('Import file is too large (maximum 250 KB).');
                    return;
                }
                try {
                    const parsed = JSON.parse(await file.text());
                    if (!parsed || typeof parsed !== 'object' || !Array.isArray(parsed.items)) {
                        setFeedback('Invalid watchlist file format.');
                        return;
                    }
                    const { state: merged, importedNew, skipped } = mergeWatchlists(state, parsed);
                    state = merged;
                    saveWatchlist(state);
                    renderList();
                    syncTitleButtons();
                    if (skipped > 0) {
                        setFeedback('Imported ' + importedNew + ' new titles; skipped ' + skipped + ' because the 200-title limit was reached.');
                    } else {
                        setFeedback('Imported ' + importedNew + ' new titles.');
                    }
                } catch {
                    setFeedback('Could not read that JSON file.');
                }
            });
        }

        if (clearBtn) {
            clearBtn.addEventListener('click', () => {
                if (!confirmClear) {
                    confirmClear = true;
                    clearBtn.textContent = 'Confirm clear all';
                    clearTimer = setTimeout(() => {
                        confirmClear = false;
                        clearBtn.textContent = 'Clear all';
                    }, 5000);
                    return;
                }
                clearTimeout(clearTimer);
                confirmClear = false;
                clearBtn.textContent = 'Clear all';
                state = { version: 1, items: [] };
                saveWatchlist(state);
                renderList();
                syncTitleButtons();
                setFeedback('Watchlist cleared.');
            });
        }

        window.addEventListener('storage', event => {
            if (event.key === STORAGE_KEY) {
                state = loadWatchlist();
                renderList();
                syncTitleButtons();
            }
        });

        // Focus trap inside #statsDrawer when open
        const drawer = document.getElementById('statsDrawer');
        if (drawer) {
            drawer.addEventListener('keydown', event => {
                if (event.key !== 'Tab' || drawer.classList.contains('translate-x-full')) return;
                const focusables = [...drawer.querySelectorAll('button:not(:disabled), a[href], input:not(:disabled), select:not(:disabled), [tabindex="0"]')]
                    .filter(node => !node.closest('[hidden]'));
                if (!focusables.length) return;
                const first = focusables[0];
                const last = focusables[focusables.length - 1];
                if (event.shiftKey && document.activeElement === first) {
                    event.preventDefault();
                    last.focus();
                } else if (!event.shiftKey && document.activeElement === last) {
                    event.preventDefault();
                    first.focus();
                }
            });
        }

        updateCount();
        syncTitleButtons();
    });
})();

(() => {
    'use strict';

    const AWARD_LABELS = {
        'Best Cinematography (Color)': 'Best Cinematography',
        'Best Production Design (Color)': 'Best Production Design',
        'Best Costume Design (Color)': 'Best Costume Design',
        'Best Live Action Short (Color)': 'Best Live Action Short',
        'Best Live Action Short (Comedy or One Reel or Regular)': 'Best Live Action Short'
    };
    const AWARD_ORDER = [
        'Best Picture', 'Unique and Artistic Production', 'Best Director', 'Best Assistant Director',
        'Best Actor', 'Best Actress', 'Best Supporting Actor', 'Best Supporting Actress',
        'Best Original Screenplay', 'Best Adapted Screenplay', 'Best Original Story',
        'Best Casting', 'Best Animated Feature', 'Best International Feature Film',
        'Best Documentary Feature', 'Best Cinematography (Color)', 'Best Cinematography (Black and White)',
        'Best Film Editing', 'Best Production Design (Color)', 'Best Production Design (Black and White)',
        'Best Costume Design (Color)', 'Best Costume Design (Black and White)', 'Best Makeup and Hairstyling',
        'Best Score', 'Best Original Musical/Secondary Score Category', 'Best Original Song',
        'Best Sound Mixing', 'Best Sound Editing', 'Best Visual/Special Effects',
        'Best Animated Short', 'Best Documentary Short', 'Best Live Action Short (Comedy or One Reel or Regular)',
        'Best Live Action Short (Two-Reel or Novelty)', 'Best Live Action Short (Color)', 'Best Dance Direction'
    ];
    const AWARD_FILM_ORDER = [
        'Best Picture', 'Best International Feature Film', 'Best Animated Feature',
        'Best Documentary Feature', 'Best Documentary Short', 'Best Animated Short',
        'Best Live Action Short (Comedy or One Reel or Regular)',
        'Best Live Action Short (Two-Reel or Novelty)', 'Best Live Action Short (Color)'
    ];
    const AWARD_COLLAPSE_LIMIT = 6;

    const RATING_LOGOS = {
        IMDb: { file: 'imdb.svg', width: 22, name: 'IMDb' },
        Metacritic: { file: 'metacritic.svg', width: 22, name: 'Metacritic' },
        TMDB: { file: 'tmdb.svg', width: 58, name: 'TMDB' },
        TVMaze: { file: 'tvmaze.png', width: 68, name: 'TVMaze' }
    };

    function el(tag, className, text) {
        const node = document.createElement(tag);
        if (className) node.className = className;
        if (text !== undefined && text !== null) node.textContent = String(text);
        return node;
    }

    function normalize(value) {
        return String(value || '').normalize('NFKC').replace(/[\u2018\u2019]/g, "'").trim().replace(/\s+/g, ' ').toLowerCase();
    }

    function normKey(value) {
        return String(value || '').normalize('NFKD').replace(/\p{M}/gu, '').toLowerCase().replace(/[^\p{L}\p{N}\s]/gu, '').trim().replace(/\s+/g, ' ');
    }

    function ordinal(number) {
        const last = number % 100;
        return number + (last >= 11 && last <= 13 ? 'th' : ({ 1: 'st', 2: 'nd', 3: 'rd' }[number % 10] || 'th'));
    }

    function plural(count, singular) {
        return count + ' ' + singular + (count === 1 ? '' : 's');
    }

    function awardCeremonyText(value) {
        const raw = String(value ?? '').trim();
        let number, year;
        if (/^\d{4}$/.test(raw) && Number(raw) >= 1934) {
            number = Number(raw) - 1927;
            year = Number(raw) + 1;
        } else {
            const split = raw.match(/^(\d{4})\/(\d{2})$/);
            if (!split) return raw;
            const start = Number(split[1]);
            let end = Math.floor(start / 100) * 100 + Number(split[2]);
            if (end < start) end += 100;
            if (start < 1927 || end !== start + 1) return raw;
            number = start - 1926;
            year = end + 1;
        }
        return ordinal(number) + ' Academy Awards \u00b7 ' + year;
    }

    function isTitleLevel(record, viewed, body) {
        if (body === 'oscars' && (/song/i.test(record.category || '') || record.category === 'Best Score')) return false;
        if (body === 'emmys' && (!Array.isArray(record.movies) || !Array.isArray(record.nominees))) {
            const cat = normKey(String(record.category || '').replace(/\s*\(\d{4}\)\s*$/, '').replace(/^Primetime Emmy Award for\s+/i, ''));
            return [
                'Outstanding Drama Series', 'Outstanding Comedy Series',
                'Outstanding Limited or Anthology Series', 'Outstanding Limited Series',
                'Outstanding Miniseries', 'Outstanding Television Movie', 'Outstanding Animated Program'
            ].some(label => normKey(label) === cat);
        }
        if (!Array.isArray(record.movies) || record.movies.length !== 1 || !Array.isArray(record.nominees)) return false;
        const m = record.movies[0];
        if (!m || !normKey(m.title)) return false;
        if (!(viewed.imdbId && m.imdb_id && String(viewed.imdbId) === String(m.imdb_id))) return false;
        return record.nominees.some(name => typeof name === 'string' && normKey(name) === normKey(m.title));
    }

    function buildRows(records, title) {
        const groups = new Map();
        for (const record of records) {
            const category = typeof record.category === 'string' ? record.category : '';
            if (!category) continue;
            if (!groups.has(category)) {
                groups.set(category, {
                    category,
                    label: Object.hasOwn(AWARD_LABELS, category) ? AWARD_LABELS[category] : category,
                    values: [],
                    song: /song/i.test(category)
                });
            }
            const group = groups.get(category);
            const filmNames = new Set([normalize(title), ...(Array.isArray(record.movies) ? record.movies : []).map(m => normalize(m?.title))]);
            for (const nominee of Array.isArray(record.nominees) ? record.nominees : []) {
                if (typeof nominee !== 'string' || !nominee.trim() || nominee === 'N/A' || (!group.song && filmNames.has(normalize(nominee)))) continue;
                if (!group.values.some(v => normalize(v) === normalize(nominee))) group.values.push(nominee.trim());
            }
        }
        const rank = cat => {
            const idx = AWARD_ORDER.indexOf(cat);
            return idx < 0 ? Infinity : idx;
        };
        return [...groups.values()].sort((a, b) => rank(a.category) - rank(b.category));
    }

    function buildSlots(records, viewed, body) {
        const film = [];
        const people = [];
        for (const rec of records) (isTitleLevel(rec, viewed, body) ? film : people).push(rec);
        const filmRows = buildRows(film, viewed.title);
        const dataOrder = [...new Set(film.map(r => r.category))];
        const rank = cat => {
            const idx = AWARD_FILM_ORDER.indexOf(cat);
            return idx < 0 ? Infinity : idx;
        };
        filmRows.sort((a, b) => {
            const ar = rank(a.category);
            const br = rank(b.category);
            return ar === Infinity && br === Infinity ? dataOrder.indexOf(a.category) - dataOrder.indexOf(b.category) : ar - br;
        });
        const slots = [];
        if (filmRows.length) slots.push({ kind: 'film', label: body === 'emmys' ? 'The show' : 'The film', rows: filmRows });
        if (people.length) slots.push({ kind: 'people', label: 'Cast and crew', rows: buildRows(people, viewed.title) });
        return slots;
    }

    function buildAwardCards(data) {
        const cards = [];
        if (data.isSeries && data.emmys && (data.emmys.wins || data.emmys.nominations)) {
            const honors = data.emmys;
            const wins = Number.isFinite(honors.wins) ? honors.wins : null;
            const noms = Number.isFinite(honors.nominations) ? honors.nominations : null;
            const sections = [];
            const addSection = (kind, heading, count, labels) => {
                const arr = (Array.isArray(labels) ? labels : []).map(category => ({ category }));
                const rows = buildRows(arr, data.title);
                if (rows.length) sections.push({ kind, heading, count, slots: buildSlots(arr, data, 'emmys') });
            };
            addSection('wins', 'Wins', wins, honors.winCategories);
            addSection('nominations', 'Nominations', noms, honors.nominationCategories);
            addSection('recorded', 'Recorded categories', null, honors.categories);
            const summary = [];
            if (wins !== null) summary.push(plural(wins, 'win'));
            if (noms !== null) {
                summary.push(honors.recorded && wins !== null ? plural(wins + noms, 'nomination') : plural(noms, 'nomination') + ' reported');
            }
            cards.push({
                id: 'emmys',
                name: 'Primetime Emmys',
                emmy: true,
                summary: summary.join(' \u00b7 '),
                meta: honors.recorded ? 'Recorded honors \u00b7 incomplete coverage' : 'Provider-reported Primetime Emmy honors',
                sections,
                source: honors.source || 'Wikidata',
                accessible: wins !== null ? 'Won ' + wins + ' Primetime ' + (wins === 1 ? 'Emmy' : 'Emmys') : ''
            });
        }
        const years = new Map();
        for (const rec of Array.isArray(data.oscars) ? data.oscars : []) {
            const y = String(rec.year ?? '');
            if (!years.has(y)) years.set(y, []);
            years.get(y).push(rec);
        }
        [...years.entries()]
            .sort((a, b) => (parseInt(a[0], 10) || Infinity) - (parseInt(b[0], 10) || Infinity))
            .forEach(([year, records], idx) => {
                const wins = records.filter(r => r.won);
                const noms = records.filter(r => !r.won);
                const sections = [];
                if (wins.length) sections.push({ kind: 'wins', heading: 'Wins', count: wins.length, slots: buildSlots(wins, data, 'oscars') });
                if (noms.length) sections.push({ kind: 'nominations', heading: 'Nominations', count: noms.length, slots: buildSlots(noms, data, 'oscars') });
                cards.push({
                    id: 'oscars-' + idx,
                    name: 'Academy Awards (Oscars)',
                    emmy: false,
                    summary: plural(wins.length, 'win') + ' \u00b7 ' + plural(records.length, 'nomination'),
                    meta: awardCeremonyText(year),
                    sections,
                    source: 'Local Oscar records'
                });
            });
        return cards;
    }

    function renderScores(scores) {
        const wrap = el('div');
        const heading = el('div', 'score-ledger-heading');
        heading.append(
            el('h4', '', 'Scores'),
            el('p', '', 'Critic and viewer scores, shown on each source\u2019s original scale.')
        );
        wrap.append(heading);

        if (!Array.isArray(scores) || !scores.length) {
            wrap.append(el('p', 'score-empty', 'No ratings are available for this title yet.'));
            return wrap;
        }

        const ledger = el('div', 'score-ledger');
        for (const score of scores) {
            const val = Number(score.value);
            const max = Number(score.max) || 10;
            if (!Number.isFinite(val) || val <= 0) continue;
            const percent = Math.min(100, Math.round((val / max) * 100));
            const isRTCritic = score.label === 'Tomatometer' || score.label === 'Rotten Tomatoes';
            const isFresh = val / max >= 0.6;
            const logo = isRTCritic
                ? { file: isFresh ? 'rt-critic-fresh.svg' : 'rt-critic-rotten.svg', width: 22, name: 'Rotten Tomatoes critics', alt: 'Rotten Tomatoes critics: ' + (isFresh ? 'Fresh' : 'Rotten') }
                : (Object.hasOwn(RATING_LOGOS, score.label) ? RATING_LOGOS[score.label] : null);
            const displayName = isRTCritic ? 'Rotten Tomatoes critics' : (logo ? logo.name : score.label);
            const kindLabel = (isRTCritic || score.label === 'Metacritic') ? 'Critic score' : (['IMDb', 'TMDB', 'TVMaze'].includes(score.label) ? 'Viewer score' : 'Rating');

            const row = el('div', 'score-row');
            row.setAttribute('role', 'group');
            row.setAttribute('aria-label', score.label + ': ' + score.value + ' out of ' + max);
            if (score.source) row.title = 'via ' + score.source;

            const brand = el('div', 'rating-source-mark');
            if (logo) {
                const img = el('img', 'rating-source-logo');
                img.src = '/images/ratings/' + logo.file;
                img.alt = logo.alt || score.label;
                img.title = logo.alt || score.label;
                img.width = logo.width;
                img.height = 22;
                img.loading = 'lazy';
                img.decoding = 'async';
                img.addEventListener('error', () => { img.style.display = 'none'; });
                brand.append(img);
            }
            brand.append(el('span', 'score-brand-label', displayName));

            const track = el('div', 'score-bar-track');
            track.setAttribute('aria-hidden', 'true');
            const fill = el('span', 'score-bar-fill');
            fill.style.width = percent + '%';
            track.append(fill);

            const valueEl = el('div', 'score-value');
            valueEl.append(el('span', '', score.value), el('span', 'score-scale', isRTCritic ? '%' : '/' + max));

            const meta = el('div', 'score-meta');
            meta.append(el('span', '', kindLabel));
            if (score.votes) {
                meta.append(el('span', '', (typeof score.votes === 'number' ? score.votes.toLocaleString('en-US') : score.votes) + ' votes'));
            }
            if (score.source) meta.append(el('span', '', 'via ' + score.source));

            row.append(brand, track, valueEl, meta);
            ledger.append(row);
        }
        wrap.append(ledger);
        return wrap;
    }

    function renderAwardCard(card) {
        const section = el('section', 'award-card');
        section.setAttribute('aria-label', card.name);
        section.dataset.awardBody = card.emmy ? 'emmys' : 'oscars';

        const header = el('header', 'award-header');
        const emblem = el('div', 'award-emblem');
        emblem.setAttribute('aria-hidden', 'true');
        if (card.emmy) {
            const svg = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
            svg.setAttribute('width', '36');
            svg.setAttribute('height', '46');
            svg.setAttribute('viewBox', '0 0 32 32');
            svg.setAttribute('fill', 'none');
            svg.setAttribute('stroke', 'currentColor');
            svg.setAttribute('stroke-width', '1.7');
            const rect = document.createElementNS(svg.namespaceURI, 'rect');
            rect.setAttribute('x', '4'); rect.setAttribute('y', '8'); rect.setAttribute('width', '24'); rect.setAttribute('height', '17'); rect.setAttribute('rx', '3');
            const p1 = document.createElementNS(svg.namespaceURI, 'path');
            p1.setAttribute('d', 'm11 3 5 5 5-5M11 29h10');
            const p2 = document.createElementNS(svg.namespaceURI, 'path');
            p2.setAttribute('d', 'm16 12 1.2 3.5H21l-3 2.2 1.2 3.6-3.2-2.2-3.2 2.2 1.2-3.6-3-2.2h3.8z');
            svg.append(rect, p1, p2);
            emblem.append(svg);
        } else {
            const img = el('img', 'oscar-statuette');
            img.src = '/images/awards/oscar-statuette.png';
            img.alt = '';
            img.width = 36;
            img.height = 92;
            img.decoding = 'async';
            emblem.append(img);
        }

        const copy = el('div', 'award-header-copy');
        copy.append(el('h4', 'award-body-name', card.name), el('p', 'award-summary', card.summary));
        if (card.meta) copy.append(el('p', 'award-meta', card.meta));
        if (card.accessible) copy.append(el('span', 'sr-only', card.accessible));
        header.append(emblem, copy);
        section.append(header);

        for (const sec of card.sections) {
            const secId = card.id + '-' + sec.kind;
            const status = sec.kind === 'wins' ? 'Won' : (sec.kind === 'nominations' ? 'Nominated' : 'Recorded');
            const secEl = el('section', 'award-section award-section--' + sec.kind);
            secEl.setAttribute('aria-labelledby', secId + '-heading');
            const h5 = el('h5', 'award-section-heading', sec.heading);
            h5.id = secId + '-heading';
            if (sec.count !== null) h5.append(el('span', 'award-section-count', sec.count));
            secEl.append(h5);

            for (const slot of sec.slots) {
                const listId = secId + '-' + slot.kind;
                const collapse = slot.kind === 'people' && sec.kind !== 'wins' && slot.rows.length > AWARD_COLLAPSE_LIMIT;
                const slotEl = el('section', 'award-slot award-slot--' + slot.kind);
                slotEl.setAttribute('aria-labelledby', listId + '-heading');
                const h6 = el('h6', 'award-slot-heading', slot.label);
                h6.id = listId + '-heading';
                slotEl.append(h6);

                const ul = el('ul', slot.kind === 'film' ? ('award-film-list' + (sec.kind !== 'wins' ? ' award-film-list--chips' : '')) : 'award-list');
                ul.id = listId;
                ul.setAttribute('aria-label', (card.emmy ? 'Emmy' : 'Oscar') + ' ' + (sec.kind === 'wins' ? 'wins' : (sec.kind === 'nominations' ? 'nominations' : 'recorded categories')) + (slot.kind === 'film' ? ': ' + slot.label : ''));

                slot.rows.forEach((row, index) => {
                    if (slot.kind === 'film') {
                        const li = el('li', sec.kind === 'wins' ? 'award-film-band' : 'award-film-chip');
                        li.setAttribute('aria-label', status + ': ' + row.label);
                        li.append(el('span', 'award-film-label', row.label));
                        if (sec.kind === 'wins') li.append(el('span', 'award-film-status', 'Won'));
                        ul.append(li);
                    } else {
                        const li = el('li', 'award-row' + (row.values.length ? ' award-row--valued' + (row.values.length >= 3 ? ' award-row--many' : '') : ''));
                        li.setAttribute('aria-label', status + ': ' + row.label + (row.values.length ? ', ' + row.values.join(', ') : ''));
                        if (collapse && index >= AWARD_COLLAPSE_LIMIT) {
                            li.hidden = true;
                            li.dataset.awardOverflow = '';
                        }
                        const catDiv = el('div', 'award-category');
                        catDiv.append(el('span', '', row.label));
                        if (sec.kind === 'wins') {
                            catDiv.append(el('span', 'sr-only', 'Won: ' + row.label + (row.values.length ? ', ' + row.values.join(', ') : '')));
                        }
                        li.append(catDiv);
                        if (row.values.length) {
                            const namesUl = el('ul', 'award-names');
                            namesUl.setAttribute('aria-label', row.song ? 'Song titles' : 'Nominees');
                            for (const val of row.values) {
                                const nameLi = el('li', 'award-name-item');
                                const person = el('span', 'award-person');
                                if (row.song) person.append(el('em', '', '\u201c' + val + '\u201d'));
                                else person.textContent = val;
                                nameLi.append(person);
                                namesUl.append(nameLi);
                            }
                            li.append(namesUl);
                        }
                        ul.append(li);
                    }
                });
                slotEl.append(ul);

                if (collapse) {
                    const toggle = el('button', 'award-expand', 'Show all ' + slot.rows.length + ' categories');
                    toggle.type = 'button';
                    toggle.setAttribute('aria-expanded', 'false');
                    toggle.setAttribute('aria-controls', listId);
                    toggle.addEventListener('click', () => {
                        const expanded = toggle.getAttribute('aria-expanded') !== 'true';
                        ul.querySelectorAll('[data-award-overflow]').forEach(r => { r.hidden = !expanded; });
                        toggle.setAttribute('aria-expanded', String(expanded));
                        toggle.textContent = expanded ? 'Show fewer categories' : 'Show all ' + slot.rows.length + ' categories';
                    });
                    slotEl.append(toggle);
                }
                secEl.append(slotEl);
            }
            section.append(secEl);
        }

        const footer = el('footer', 'award-footer');
        footer.append(el('p', '', 'via ' + card.source));
        if (!card.emmy) footer.append(el('p', '', 'Oscar statuette \u00a9A.M.P.A.S.\u00ae'));
        section.append(footer);
        return section;
    }

    function renderSignals(container, data) {
        const frag = document.createDocumentFragment();
        const personalSlot = document.getElementById('signalsPersonalRating');
        if (personalSlot) frag.append(personalSlot);
        frag.append(renderScores(data.scores));

        const cards = buildAwardCards(data);
        for (const card of cards) frag.append(renderAwardCard(card));
        if (!data.isSeries && !cards.length && data.awardsSummary) {
            frag.append(el('p', 'text-xs text-slate-300 pt-4 border-t border-[var(--rule)]', data.awardsSummary));
        }

        container.replaceChildren(frag);
        container.dispatchEvent(new CustomEvent('cinematica:signals-loaded', { bubbles: true, detail: data }));
    }

    document.addEventListener('DOMContentLoaded', () => {
        const btn = document.getElementById('toggleRatingsBtn');
        const section = document.getElementById('ratingsSection');
        const content = document.getElementById('ratingsContent');
        const btnText = document.getElementById('toggleRatingsText');
        const icon = document.getElementById('toggleRatingsIcon');
        const status = document.getElementById('signalsStatus');
        if (!btn || !section || !content) return;

        const imdbId = section.dataset.imdbId || '';
        let loaded = false;
        let loading = false;
        let lastToggle = 0;

        async function loadSignals() {
            if (loaded || loading || !/^tt\d{7,10}$/.test(imdbId)) return;
            loading = true;
            if (status) status.textContent = 'Loading ratings and awards\u2026';
            const loadingMsg = el('p', 'score-empty', 'Loading ratings and awards\u2026');
            content.replaceChildren(loadingMsg);
            try {
                const res = await fetch('/api/title/' + encodeURIComponent(imdbId) + '/signals');
                if (!res.ok) throw new Error('Signals unavailable');
                const data = await res.json();
                loaded = true;
                renderSignals(content, data);
                if (status) status.textContent = 'Ratings and awards loaded.';
            } catch {
                const errWrap = el('div', 'py-4 space-y-3');
                errWrap.append(el('p', 'text-xs text-slate-300', 'Could not load ratings and awards right now.'));
                const retry = el('button', 'guide-button', 'Try again');
                retry.type = 'button';
                retry.addEventListener('click', loadSignals);
                errWrap.append(retry);
                content.replaceChildren(errWrap);
                if (status) status.textContent = 'Could not load ratings and awards.';
            } finally {
                loading = false;
            }
        }

        function toggleSignals() {
            const now = Date.now();
            if (now - lastToggle < 150) return;
            lastToggle = now;

            const isHidden = section.classList.contains('hidden') || section.style.display === 'none';
            if (isHidden) {
                section.classList.remove('hidden');
                section.style.display = 'block';
                btn.setAttribute('aria-expanded', 'true');
                if (btnText) btnText.textContent = 'Hide ratings & awards';
                if (icon) icon.classList.add('rotate-180');
                loadSignals();
            } else {
                section.classList.add('hidden');
                section.style.display = 'none';
                btn.setAttribute('aria-expanded', 'false');
                if (btnText) btnText.textContent = 'Show ratings & awards';
                if (icon) icon.classList.remove('rotate-180');
            }
        }

        btn.addEventListener('click', event => {
            event.preventDefault();
            toggleSignals();
        });
        window.toggleRatings = toggleSignals;
    });
})();

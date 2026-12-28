(() => {
    'use strict';
    const get = name => document.getElementById('ca-' + name);
    const panel = get('panel');
    const input = get('input');
    const messages = get('messages');
    const scroll = get('scroll');
    const storageKey = 'cinematica.agent.v1';
    const unavailable = 'Assistant is unavailable right now';
    let busy = false;
    let editing = false;
    let state = { turns: [], draft: null };
    try {
        const saved = JSON.parse(sessionStorage.getItem(storageKey));
        if (Array.isArray(saved?.turns)) state = saved;
    } catch { /* Storage may be disabled in private browsing. */ }

    const account = get('account');
    const local = account.dataset.enabled === 'true';
    const notice = get('notice').textContent;
    let checking = false;
    let connected = false;
    let poll;
    // F4: Active title context comes strictly from server-rendered data attributes.
    const rawContextId = panel.dataset.contextImdbId || '';
    const rawContextType = panel.dataset.contextType === 'series' ? 'series' : (panel.dataset.contextType === 'movie' ? 'movie' : '');
    const rawContextTitle = panel.dataset.contextTitle || '';
    const rawContextPoster = panel.dataset.contextPoster || '';
    const allowedPosterHosts = new Set(['m.media-amazon.com', 'image.tmdb.org', 'static.tvmaze.com']);
    function safePosterUrl(raw) {
        if (!raw || typeof raw !== 'string') return '';
        try {
            const url = new URL(raw);
            return url.protocol === 'https:' && allowedPosterHosts.has(url.hostname) ? url.href : '';
        } catch { return ''; }
    }
    let contextDismissed = false;
    let activeContext = (/^tt\d{7,10}$/.test(rawContextId) && rawContextType)
        ? { imdb_id: rawContextId, type: rawContextType, title: rawContextTitle, poster: safePosterUrl(rawContextPoster) }
        : null;
    let stepTimer = null;
    let previewToken = 0;

    function extractMentionedTitle(message) {
        if (typeof message !== 'string') return '';
        const text = message.trim();
        if (!text) return '';
        const quoted = text.match(/["\u201c]([^"\u201d]{2,80})["\u201d]/);
        if (quoted) return quoted[1].trim();
        const patterns = [
            /\b(?:like|similar to|summarize|tell me about|what happens in|what is the plot of|what is the story of|about|analyze|review)\s+([^?.!,"]{2,60})/i,
            /\b(?:symbol|motif|ending|theme|themes)\s+(?:in|of|from)\s+([^?.!,"]{2,60})/i
        ];
        for (const re of patterns) {
            const m = text.match(re);
            if (!m) continue;
            const candidate = m[1].replace(/^(?:the (?:movie|film|show|series)|a|an)\s+/i, '').replace(/\s+\(\d{4}\)$/, '').trim();
            if (candidate && !/^(?:this|it|that|here|the (?:first|second|third|fourth|fifth|last) one|me|my|something|movies?|films?|shows?)$/i.test(candidate)) {
                return candidate;
            }
        }
        return '';
    }

    function thinkingSteps(message) {
        const s = String(message || '').toLowerCase();
        const steps = [];
        if (connected) steps.push('Prompting ChatGPT');
        else steps.push('Parsing your request');
        if (/\b(like|similar|recommend|suggest|watch|more like)\b/.test(s)) {
            steps.push('Checking local catalog', 'Running through recommendation agent', 'Matching story similarity', 'Finding comparable titles');
        } else if (/\b(symbol|motif|plot|summary|summarize|tell me about|happens|opening scene|theme|themes|what is)\b/.test(s)) {
            steps.push('Screening metadata & context', 'Running through knowledge agent', 'Verifying source passages');
        } else if (/\b(average|mean|trend|decade|win rate|oscar|director|runtime)\b/.test(s)) {
            steps.push('Running through analytics agent', 'Aggregating catalog records');
        } else {
            steps.push('Checking local catalog', 'Running through search agent', 'Screening candidate titles');
        }
        steps.push('Preparing your reply');
        return steps;
    }

    function stopWaitVisuals() {
        clearInterval(stepTimer);
        stepTimer = null;
        previewToken++;
        const posterEl = get('wait-poster');
        if (posterEl) { posterEl.hidden = true; posterEl.removeAttribute('src'); }
    }

    function setWaitMovie(title, poster) {
        const titleEl = get('wait-title');
        const posterEl = get('wait-poster');
        if (titleEl) titleEl.textContent = title ? 'Analyzing ' + title : 'Matinée is thinking';
        if (posterEl) {
            const safe = safePosterUrl(poster);
            if (safe) {
                posterEl.src = safe;
                posterEl.alt = title ? title + ' poster' : '';
                posterEl.hidden = false;
                posterEl.onerror = () => { posterEl.hidden = true; posterEl.removeAttribute('src'); };
            } else {
                posterEl.hidden = true;
                posterEl.removeAttribute('src');
            }
        }
    }

    function startWaitVisuals(path, data) {
        stopWaitVisuals();
        const stepEl = get('wait-step');
        if (path !== 'chat') {
            setWaitMovie('', '');
            if (stepEl) stepEl.textContent = path.startsWith('email/') ? 'Updating draft state' : 'Updating session';
            return;
        }
        const message = String(data?.message || '');
        const steps = thinkingSteps(message);
        let idx = 0;
        if (stepEl) stepEl.textContent = steps[0];
        stepTimer = setInterval(() => {
            idx = Math.min(idx + 1, steps.length - 1);
            if (stepEl) stepEl.textContent = steps[idx];
        }, 1400);

        const mentioned = extractMentionedTitle(message);
        const refersToActive = activeContext && !contextDismissed && /\b(this|it|here)\b/i.test(message);
        if (refersToActive) {
            setWaitMovie(activeContext.title || activeContext.imdb_id, activeContext.poster);
            return;
        }
        if (mentioned) {
            setWaitMovie(mentioned, '');
            const token = ++previewToken;
            fetch('/api/agent/preview', {
                method: 'POST', headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ message })
            })
                .then(r => r && r.ok ? r.json() : null)
                .then(preview => {
                    if (token !== previewToken || !busy || !preview) return;
                    if (preview.title || preview.poster) setWaitMovie(preview.title || mentioned, preview.poster);
                })
                .catch(() => {});
        } else {
            setWaitMovie('', '');
        }
    }
    const contextChip = get('context-chip');
    const contextLabel = get('context-label');
    const contextDismiss = get('context-dismiss');
    function renderContextChip() {
        if (!contextChip || !contextLabel) return;
        if (activeContext && !contextDismissed) {
            contextLabel.textContent = 'Asking about ' + (activeContext.title || activeContext.imdb_id);
            contextChip.hidden = false;
            const examples = get('examples');
            if (examples) {
                examples.replaceChildren(
                    button('Something like this', () => chat('Something like this')),
                    button('What themes stand out here (no spoilers)?', () => chat('What themes stand out here (no spoilers)?')),
                    button('90s thrillers to watch tonight', () => chat('90s thrillers to watch tonight'))
                );
            }
        } else {
            contextChip.hidden = true;
        }
    }
    if (contextDismiss) {
        contextDismiss.addEventListener('click', () => {
            contextDismissed = true;
            activeContext = null;
            renderContextChip();
            fetch('/api/agent/context/clear', {
                method: 'POST', headers: { 'Content-Type': 'application/json' }, body: '{}'
            }).catch(() => {});
        });
    }
    account.hidden = !local;
    const hasCatalog = local && account.dataset.catalog === 'true';

    function showMode() {
        account.dataset.live = String(connected);
        get('status').textContent = connected ? 'ChatGPT connected' : hasCatalog ? 'Local parser' : 'Offline';
        save();
    }

    function renderAccount(info) {
        connected = info.state === 'connected';
        const pending = info.state === 'pending';
        const restoring = info.state === 'restoring' || info.state === 'closing';
        const unavailable = info.state === 'unavailable';
        get('retry').hidden = !unavailable;
        get('persistence').hidden = get('login').hidden = connected || pending || restoring || unavailable;
        get('logout').hidden = !connected && !pending && !unavailable && !restoring;
        get('logout').textContent = pending ? 'Cancel' : 'Sign out';
        get('notice').hidden = connected;
        get('notice').textContent = notice;
        if (connected) {
            if (info.remembered === false) {
                get('notice').hidden = false;
                get('notice').textContent = 'Secure storage unavailable. Signed in for this session only.';
            }
            try {
                if (!localStorage.getItem('cineagent.welcomed')) {
                    window.alert('You’re using your ChatGPT plan. Eligible requests use your plan or credits.');
                    localStorage.setItem('cineagent.welcomed', '1');
                }
            } catch { /* Account controls also work with storage disabled. */ }
        } else if (restoring) {
            account.dataset.live = 'false';
            get('status').textContent = 'Reconnecting…';
            get('notice').textContent = 'Local rules are available while you wait.';
            poll = setTimeout(() => syncAccount('status'), 2200);
            return;
        } else if (unavailable) {
            get('notice').textContent = 'ChatGPT is unavailable. Your sign-in is saved. Reconnect when online.';
        } else if (info.state === 'expired') {
            get('notice').textContent = 'Your ChatGPT session expired. Sign in again to reconnect.';
        } else if (pending) {
            get('status').textContent = 'Signing in…';
            get('notice').textContent = 'Finish signing in in your default browser, then return here.';
            poll = setTimeout(() => syncAccount('status'), 4000);
            return;
        } else if (info.state === 'failed' || info.state === 'busy') {
            get('notice').textContent = info.state === 'busy' ? 'Another sign-in is in progress.' :
                'Sign-in failed. Check plan sharing and your connection, then retry.';
        }
        showMode();
    }

    async function syncAccount(action) {
        if (!local || checking) return;
        clearTimeout(poll);
        checking = true;
        if (action === 'status' && !connected) get('status').textContent = 'Checking connection…';
        const payload = { action };
        if (action === 'login') payload.remember = get('remember').checked;
        controls();
        try {
            const response = await fetch('/api/agent/account', {
                method: 'POST', headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify(payload)
            });
            if (!response.ok) throw new Error();
            renderAccount(await response.json());
            if (action === 'logout') get('remember').checked = false;
        } catch {
            if (!connected) showMode();
            get('notice').hidden = false;
            get('notice').textContent = 'Could not check your connection. Reopen chat to retry.';
        } finally {
            checking = false;
            controls();
        }
    }
    get('retry').addEventListener('click', () => syncAccount('retry'));
    window.addEventListener('online', () => {
        if (!get('retry').hidden) syncAccount('retry');
    });
    get('login').addEventListener('click', () => syncAccount('login'));
    get('logout').addEventListener('click', () => syncAccount('logout'));

    function save() {
        state.open = panel.open;
        try { sessionStorage.setItem(storageKey, JSON.stringify(state)); } catch { /* In-memory only. */ }
    }

    function element(tag, className, text) {
        const node = document.createElement(tag);
        node.className = className;
        if (text != null) node.textContent = text;
        return node;
    }

    function button(label, action, disabled = false) {
        const node = element('button', '', label);
        node.type = 'button';
        node.disabled = disabled;
        node.addEventListener('click', action);
        return node;
    }

    function card(item, index) {
        const linked = /^tt\d{7,10}$/.test(item.imdb_id);
        const node = element(linked ? 'a' : 'div', 'ca-card');
        if (linked) {
            node.href = '/search?title=' + encodeURIComponent(item.imdb_id);
            node.addEventListener('click', close);
        }
        const info = element('span', 'ca-info');
        info.append(element('strong', '', item.title),
            element('small', '', [item.year, item.director].filter(Boolean).join(' · ')));
        if (item.reason) info.append(element('small', '', item.reason));
        if (item.comps?.length) info.append(element('small', '', 'Like ' + item.comps.map(c => c.title).join(' and ')));
        node.append(element('span', 'ca-rank', String(index + 1).padStart(2, '0')), info);
        return node;
    }

    function renderTurn(turn) {
        const node = element('div', turn.user ? 'ca-user' : 'ca-answer');
        if (turn.user) node.textContent = turn.user;
        else {
            node.append(element('strong', 'ca-name', 'Matinée'));
            if (turn.catalog_added) {
                const count = turn.catalog_added;
                node.append(element('small', 'ca-cache', count + (count === 1 ? ' title' : ' titles') + ' saved for offline use'));
            }
            const rows = turn.results || [];
            const citations = turn.citations || [];
            // The CLI prints a numbered list. Keep any introductory prose above the cards.
            let reply = turn.reply || '';
            if (rows.length) reply = reply.split(/^1\. /m)[0].trim();
            for (const source of citations) reply = reply.replace('[' + source.chunk_id + ']', '').trim();
            if (reply) node.append(element('p', '', reply));
            rows.forEach((row, index) => node.append(card(row, index)));
            for (const source of citations) {
                const quote = element('blockquote', 'ca-quote', source.quote);
                quote.hidden = true;
                const chip = button(source.title + ' · ' + source.chunk_id, () => {
                    quote.hidden = !quote.hidden;
                    chip.setAttribute('aria-expanded', String(!quote.hidden));
                });
                chip.className = 'ca-source';
                chip.setAttribute('aria-expanded', 'false');
                node.append(chip, quote);
            }
        }
        messages.append(node);
    }

    function append(turn) {
        get('empty').hidden = true;
        state.turns.push(turn);
        renderTurn(turn);
        if (state.turns.length > 60) {
            state.turns.shift();
            messages.firstElementChild.remove();
        }
        save();
    }

    function controls() {
        account.inert = busy || checking;
        const details = get('account-details');
        details.inert = account.inert;
        details.hidden = !local || (get('persistence').hidden && get('notice').hidden);
        get('submit').disabled = busy || checking || editing || !input.value.trim();
        get('create').disabled = busy || checking;
        get('create').hidden = !!state.draft || !state.watchlist;
        get('wait').hidden = !busy;
        get('examples').querySelectorAll('button').forEach(b => { b.disabled = busy || checking; });
    }

    function renderDraft() {
        const box = get('draft');
        box.replaceChildren();
        const draft = state.draft;
        if (!draft) return;
        const label = editing ? 'Editing' : draft.approved ? 'Approved' : 'Awaiting approval';
        box.append(element('strong', '', 'Watchlist email · Revision ' + draft.revision),
            element('div', 'ca-name', label + ' · Mock delivery'));
        const actions = element('div', 'ca-actions');
        if (editing) {
            const editor = element('textarea', '');
            editor.setAttribute('aria-label', 'Draft body');
            editor.maxLength = 5000;
            editor.rows = 6;
            editor.value = draft.body;
            box.append(editor);
            actions.append(button('Cancel', () => { editing = false; renderDraft(); controls(); }),
                button('Save changes', () => {
                    if (editor.value.trim()) mail('edit', editor.value);
                }));
        } else {
            box.append(element('div', 'ca-body', draft.body));
            const edit = button('Edit', () => {
                editing = true;
                renderDraft();
                controls();
                box.querySelector('textarea').focus();
            });
            const approve = button('Approve', () => mail('approve'), draft.approved);
            const send = button('Send', () => mail('send'), !draft.approved);
            (draft.approved ? send : approve).className = 'ca-primary';
            actions.append(edit, approve, send);
        }
        box.append(actions);
    }

    async function request(path, data, accept) {
        if (busy) return;
        busy = true;
        get('error').textContent = '';
        get('draft').inert = true;
        startWaitVisuals(path, data);
        controls();
        scroll.scrollTop = scroll.scrollHeight;
        try {
            const response = await fetch('/api/agent/' + path, {
                method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(data)
            });
            const result = await response.json();
            if (!response.ok) {
                get('error').textContent = result.error?.message || unavailable;
                if (result.error?.code === 'PLAN_ERROR') syncAccount('status');
            }
            else accept(result);
        } catch {
            get('error').textContent = unavailable;
        } finally {
            stopWaitVisuals();
            busy = false;
            get('draft').inert = false;
            controls();
            save();
            scroll.scrollTop = scroll.scrollHeight;
            if (panel.open && !editing) input.focus();
        }
    }

    function mail(action, body) {
        const draft = state.draft;
        const data = draft ? { draft_id: draft.draft_id, revision: draft.revision } : {};
        if (body !== undefined) data.body = body;
        return request('email/' + action, data, result => {
            editing = false;
            state.draft = result.sent ? null : result;
            renderDraft();
            if (result.sent) append({ reply: 'Mock delivery recorded. No email was sent.' });
        });
    }

    function chat(text) {
        const message = text.trim();
        if (!message || busy || checking || editing) return;
        input.value = '';
        input.style.height = '';
        append({ user: message });
        const payload = local ? { message, chatgpt: connected } : { message };
        if (local) payload.live = hasCatalog;
        if (activeContext && !contextDismissed) {
            payload.page_context = { imdb_id: activeContext.imdb_id, type: activeContext.type };
        }
        request('chat', payload, result => {
            if (result.results?.length) state.watchlist = true;
            else if (result.reply === 'No titles match those filters.') state.watchlist = false;
            if (result.pending_draft) {
                state.draft = result.pending_draft;
                renderDraft();
                append({ reply: 'Your draft is ready for review.' });
            } else append(result);
        });
    }

    function open() {
        panel.showModal();
        syncAccount('status');
        get('open').setAttribute('aria-expanded', 'true');
        input.focus();
        scroll.scrollTop = scroll.scrollHeight;
        save();
    }

    const info = get('info');
    const about = get('about');
    function showAbout(visible) {
        about.hidden = !visible;
        info.setAttribute('aria-expanded', String(visible));
    }
    info.addEventListener('pointerenter', event => {
        if (event.pointerType === 'mouse') showAbout(true);
    });
    info.parentElement.addEventListener('pointerleave', event => {
        if (event.pointerType === 'mouse' && !info.matches(':focus-visible')) showAbout(false);
    });
    info.addEventListener('focus', () => {
        if (info.matches(':focus-visible')) showAbout(true);
    });
    info.addEventListener('blur', () => showAbout(false));
    info.addEventListener('click', event => showAbout(event.detail === 0 || about.hidden));
    panel.addEventListener('pointerdown', event => {
        if (!info.parentElement.contains(event.target)) showAbout(false);
    });

    function close() {
        showAbout(false);
        panel.close();
        get('open').setAttribute('aria-expanded', 'false');
        get('open').focus();
        save();
    }

    get('open').addEventListener('click', open);
    get('close').addEventListener('click', close);
    panel.addEventListener('cancel', event => { event.preventDefault(); close(); });
    panel.addEventListener('keydown', event => {
        if (event.key === 'Escape') {
            event.stopPropagation();
            event.preventDefault();
            if (!about.hidden) {
                showAbout(false);
                return;
            }
            close();
        }
        if (event.key !== 'Tab') return;
        const items = [...panel.querySelectorAll('button:enabled,textarea,a[href],select')]
            .filter(node => !node.closest('[hidden],[inert]'));
        const edge = event.shiftKey ? items[0] : items.at(-1);
        if (document.activeElement === edge) {
            event.preventDefault();
            (event.shiftKey ? items.at(-1) : items[0]).focus();
        }
    });
    get('compose').addEventListener('submit', event => { event.preventDefault(); chat(input.value); });
    input.addEventListener('input', () => {
        input.style.height = 'auto';
        input.style.height = input.scrollHeight + 'px';
        controls();
    });
    input.addEventListener('keydown', event => {
        if (event.key === 'Enter' && !event.shiftKey && !event.isComposing) {
            event.preventDefault();
            chat(input.value);
        }
    });
    get('examples').querySelectorAll('button').forEach(b => b.addEventListener('click', () => chat(b.textContent)));
    get('create').addEventListener('click', () => mail('draft'));
    state.turns.forEach(renderTurn);
    get('empty').hidden = !!state.turns.length;
    renderContextChip();
    renderDraft();
    controls();
    if (state.open) open();
    else if (local) queueMicrotask(() => {
        if (!panel.open) syncAccount('status');
    });
})();

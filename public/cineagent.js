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
            node.append(element('strong', 'ca-name', 'CineAgent'));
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
        get('submit').disabled = busy || editing || !input.value.trim();
        get('clear').disabled = busy;
        get('create').disabled = busy;
        get('create').hidden = !!state.draft || !state.watchlist;
        get('wait').hidden = !busy;
        get('examples').querySelectorAll('button').forEach(b => { b.disabled = busy; });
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
        controls();
        scroll.scrollTop = scroll.scrollHeight;
        try {
            const response = await fetch('/api/agent/' + path, {
                method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(data)
            });
            const result = await response.json();
            if (!response.ok) get('error').textContent = result.error?.message || unavailable;
            else accept(result);
        } catch {
            get('error').textContent = unavailable;
        } finally {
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
        if (!message || busy || editing) return;
        input.value = '';
        input.style.height = '';
        append({ user: message });
        request('chat', { message }, result => {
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
        get('open').setAttribute('aria-expanded', 'true');
        input.focus();
        scroll.scrollTop = scroll.scrollHeight;
        save();
    }

    function close() {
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
            close();
        }
        if (event.key !== 'Tab') return;
        const items = [...panel.querySelectorAll('button:enabled,textarea,a[href]')]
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
    get('clear').addEventListener('click', () => {
        if (busy) return;
        request('session/clear', {}, () => {
            state = { turns: [], draft: null };
            editing = false;
            input.value = '';
            input.style.height = '';
            messages.replaceChildren();
            renderDraft();
            get('empty').hidden = false;
        });
    });
    state.turns.forEach(renderTurn);
    get('empty').hidden = !!state.turns.length;
    renderDraft();
    controls();
    if (state.open) open();
})();

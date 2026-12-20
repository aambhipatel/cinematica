(() => {
    'use strict';

    function el(tag, className, text) {
        const node = document.createElement(tag);
        if (className) node.className = className;
        if (text !== undefined && text !== null) node.textContent = String(text);
        return node;
    }

    function safeProviderUrl(url) {
        try {
            const parsed = new URL(url);
            return parsed.protocol === 'https:' ? parsed.href : null;
        } catch {
            return null;
        }
    }

    function renderGroup(label, items) {
        if (!Array.isArray(items) || !items.length) return null;
        const row = el('div', 'flex flex-wrap items-center gap-2');
        row.append(el('span', 'text-xs font-medium text-slate-400 w-14 shrink-0', label));
        const list = el('ul', 'flex flex-wrap items-center gap-2');
        list.setAttribute('aria-label', label + ' providers');
        for (const item of items) {
            const li = el('li', 'inline-flex items-center gap-1.5 px-2.5 py-1 rounded-full bg-white/[0.04] border border-[var(--rule)] text-xs text-[var(--linen)]');
            const logo = safeProviderUrl(item.logo);
            if (logo) {
                const img = el('img', 'w-4 h-4 rounded object-cover shrink-0');
                img.src = logo;
                img.alt = '';
                img.width = 16;
                img.height = 16;
                img.loading = 'lazy';
                img.addEventListener('error', () => img.remove());
                li.append(img);
            }
            li.append(el('span', '', item.name));
            list.append(li);
        }
        row.append(list);
        return row;
    }

    function renderProviders(body, data) {
        const frag = document.createDocumentFragment();
        if (data.hasExactRegion === false && data.requestedRegion) {
            frag.append(el('p', 'text-xs text-slate-400', 'No listings for ' + data.requestedRegion + '. Showing ' + (data.region || 'US') + '.'));
        }
        const groups = [
            renderGroup('Stream', data.stream),
            renderGroup('Rent', data.rent),
            renderGroup('Buy', data.buy)
        ].filter(Boolean);
        if (!groups.length) {
            frag.append(el('p', 'text-xs text-slate-400', 'No streaming, rent, or buy listings found for ' + (data.region || 'this region') + '.'));
        } else {
            const stack = el('div', 'space-y-2.5');
            groups.forEach(g => stack.append(g));
            frag.append(stack);
        }
        const link = safeProviderUrl(data.link);
        if (link) {
            const a = el('a', 'inline-flex items-center gap-1 text-xs text-[var(--projector)] hover:underline mt-2', 'View regional listings on TMDB');
            a.href = link;
            a.target = '_blank';
            a.rel = 'noopener noreferrer';
            frag.append(a);
        }
        body.replaceChildren(frag);
    }

    document.addEventListener('DOMContentLoaded', () => {
        const section = document.getElementById('watchProvidersSection');
        const select = document.getElementById('watchRegionSelect');
        const body = document.getElementById('watchProvidersBody');
        const status = document.getElementById('watchProvidersStatus');
        if (!section || !select || !body) return;

        const imdbId = section.dataset.imdbId || '';
        select.addEventListener('change', async () => {
            const region = select.value.toUpperCase();
            if (!/^tt\d{7,10}$/.test(imdbId) || !/^[A-Z]{2}$/.test(region)) return;
            select.disabled = true;
            if (status) status.textContent = 'Loading availability for ' + region + '\u2026';
            try {
                const res = await fetch('/api/title/' + encodeURIComponent(imdbId) + '/providers?region=' + encodeURIComponent(region));
                if (!res.ok) throw new Error('Provider lookup failed');
                const data = await res.json();
                renderProviders(body, data);
                if (status) status.textContent = 'Showing availability for ' + (data.region || region) + '.';
            } catch {
                body.replaceChildren(el('p', 'text-xs text-slate-400', 'Could not load availability for ' + region + '.'));
                if (status) status.textContent = 'Could not load availability.';
            } finally {
                select.disabled = false;
            }
        });
    });
})();

(() => {
    'use strict';
    const ceremonySelect = document.getElementById('oscarCeremonySelect');
    const categorySelect = document.getElementById('oscarCategorySelect');
    const form = document.getElementById('oscarFilterForm');

    function buildUrl(ceremony) {
        const params = new URLSearchParams(window.location.search);
        const category = categorySelect ? categorySelect.value : '';
        if (category) params.set('category', category);
        else params.delete('category');
        const qs = params.toString();
        return '/oscars/' + encodeURIComponent(ceremony) + (qs ? '?' + qs : '');
    }

    if (ceremonySelect) {
        ceremonySelect.addEventListener('change', () => {
            window.location.assign(buildUrl(ceremonySelect.value));
        });
    }
    if (categorySelect && form) {
        categorySelect.addEventListener('change', () => {
            if (typeof form.requestSubmit === 'function') form.requestSubmit();
            else form.submit();
        });
    }
})();

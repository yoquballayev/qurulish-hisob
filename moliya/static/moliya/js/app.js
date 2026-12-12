/* Umumiy JS: modal oynalar va yorug'/qorong'i tema */
(function () {
    var root = document.documentElement;
    var media = window.matchMedia('(prefers-color-scheme: dark)');

    function storedTheme() {
        try { return localStorage.getItem('theme') || 'system'; } catch (e) { return 'system'; }
    }

    function applyTheme() {
        var t = storedTheme();
        root.classList.toggle('dark', t === 'dark' || (t === 'system' && media.matches));
        document.querySelectorAll('[data-theme-option]').forEach(function (el) {
            el.setAttribute('aria-selected', el.dataset.themeOption === t ? 'true' : 'false');
        });
    }

    window.setTheme = function (t) {
        try {
            if (t === 'system') localStorage.removeItem('theme');
            else localStorage.setItem('theme', t);
        } catch (e) {}
        applyTheme();
    };

    window.toggleTheme = function () {
        window.setTheme(root.classList.contains('dark') ? 'light' : 'dark');
    };

    media.addEventListener('change', applyTheme);
    applyTheme();

    function anyModalOpen() {
        return document.querySelector('.modal:not(.hidden)') !== null;
    }

    window.openModal = function (id) {
        var m = document.getElementById(id);
        if (!m) return;
        m.classList.remove('hidden');
        root.classList.add('overflow-hidden');
        if (window.matchMedia('(min-width: 640px)').matches) {
            var f = m.querySelector('input:not([type=hidden]):not([type=date]):not([type=checkbox]), textarea');
            if (f) setTimeout(function () { f.focus(); }, 60);
        }
    };

    window.closeModal = function (id) {
        var m = document.getElementById(id);
        if (m) m.classList.add('hidden');
        if (!anyModalOpen()) root.classList.remove('overflow-hidden');
    };

    document.addEventListener('keydown', function (e) {
        if (e.key === 'Escape') {
            document.querySelectorAll('.modal:not(.hidden)').forEach(function (m) { window.closeModal(m.id); });
        }
    });

    document.addEventListener('click', function (e) {
        if (e.target.classList && e.target.classList.contains('modal')) window.closeModal(e.target.id);
    });
})();

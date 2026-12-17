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

/* Summa maydonlari: 1000000 -> 1.000.000 (minglik nuqta, kasr vergul bilan: 2,5) */
(function () {
    function guruhla(butun) {
        return butun.replace(/^0+(?=\d)/, '').replace(/\B(?=(\d{3})+(?!\d))/g, '.');
    }

    // Foydalanuvchi yozgan matnni chiroyli ko'rinishga keltirish
    function formatla(matn) {
        var vergul = matn.indexOf(',');
        var butun = (vergul >= 0 ? matn.slice(0, vergul) : matn).replace(/\D/g, '');
        if (vergul < 0) return guruhla(butun);
        var kasr = matn.slice(vergul + 1).replace(/\D/g, '').slice(0, 2);
        return guruhla(butun || '0') + ',' + kasr;
    }

    // Kursorning o'rnini saqlash uchun: kursordan oldingi raqamlar soni
    function raqamlarSoni(matn) {
        return matn.replace(/[^\d,]/g, '').length;
    }

    document.addEventListener('input', function (e) {
        var el = e.target;
        if (!el.matches || !el.matches('input[data-son]')) return;
        var qiymat = el.value;
        var kursor = el.selectionStart == null ? qiymat.length : el.selectionStart;
        // Kasr uchun nuqta bosilsa, uni vergulga aylantiramiz (bir marta)
        if (e.data === '.' && qiymat.indexOf(',') < 0) {
            qiymat = qiymat.slice(0, kursor - 1) + ',' + qiymat.slice(kursor);
        }
        var oldin = raqamlarSoni(qiymat.slice(0, kursor));
        var yangi = formatla(qiymat);
        el.value = yangi;
        var pos = 0, sanoq = 0;
        while (pos < yangi.length && sanoq < oldin) {
            if (/[\d,]/.test(yangi[pos])) sanoq++;
            pos++;
        }
        try { el.setSelectionRange(pos, pos); } catch (err) {}
    });

    // Bazadagi qiymatni (masalan "6500000.00") maydonga chiroyli qo'yish
    window.sonQoy = function (el, qiymat) {
        if (!el) return;
        var s = String(qiymat == null ? '' : qiymat).trim();
        if (s === '') { el.value = ''; return; }
        var qism = s.split('.');
        var kasr = (qism[1] || '').replace(/0+$/, '');
        el.value = guruhla(qism[0].replace(/\D/g, '')) + (kasr ? ',' + kasr : '');
    };

    function hammasiniFormatla() {
        document.querySelectorAll('input[data-son]').forEach(function (el) {
            if (el.value) window.sonQoy(el, el.value.replace(/\./g, '').replace(',', '.'));
        });
    }
    if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', hammasiniFormatla);
    else hammasiniFormatla();
})();

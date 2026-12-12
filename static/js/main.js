/* EduTrack shared UI behaviour */
(function () {
    'use strict';

    const sidebar = document.getElementById('sidebar');
    const overlay = document.getElementById('sidebarOverlay');
    const toggle = document.getElementById('menuToggle');

    function setMenu(open) {
        if (!sidebar || !overlay) return;
        sidebar.classList.toggle('open', open);
        overlay.classList.toggle('show', open);
    }

    if (toggle) toggle.addEventListener('click', () => setMenu(!sidebar.classList.contains('open')));
    if (overlay) overlay.addEventListener('click', () => setMenu(false));

    // Highlight the current section in the sidebar.
    const path = window.location.pathname;
    let section = 'dashboard';
    if (path.startsWith('/assignments/add')) section = 'add';
    else if (path.startsWith('/assignments')) section = 'assignments';
    else if (path.startsWith('/calendar')) section = 'calendar';
    else if (path.startsWith('/reminders')) section = 'reminders';
    else if (path.startsWith('/profile')) section = 'profile';
    else if (path.startsWith('/logout')) section = 'logout';

    document.querySelectorAll('[data-nav]').forEach(function (link) {
        if (link.dataset.nav === section) link.classList.add('active');
    });

    // Footer year.
    const year = document.getElementById('year');
    if (year) year.textContent = new Date().getFullYear();

    // Dismiss toasts.
    document.querySelectorAll('.toast-close').forEach(function (button) {
        button.addEventListener('click', function () {
            const toast = button.closest('.app-toast');
            if (toast) toast.remove();
        });
    });
    window.setTimeout(function () {
        document.querySelectorAll('.app-toast').forEach(function (t) {
            t.style.opacity = '0';
            t.style.transition = 'opacity .4s';
            window.setTimeout(() => t.remove(), 400);
        });
    }, 5000);

    // Delete confirmation without putting user data inside inline JavaScript.
    document.querySelectorAll('form[data-confirm]').forEach(function (form) {
        form.addEventListener('submit', function (event) {
            if (!window.confirm(form.dataset.confirm || 'Are you sure?')) {
                event.preventDefault();
            }
        });
    });

    window.eduConfirm = function (message) {
        return window.confirm(message || 'Are you sure?');
    };
})();

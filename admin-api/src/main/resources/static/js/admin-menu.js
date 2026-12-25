(() => {
    const menu = document.querySelector('.admin-menu');
    function dismiss(event) {
        for (const group of menu.querySelectorAll('details[open]')) {
            if (!group.contains(event.target)) group.open = false;
        }
    }
    document.addEventListener('click', dismiss);
    document.addEventListener('focusin', dismiss);
    document.addEventListener('keydown', event => {
        if (event.key !== 'Escape') return;
        const group = menu.querySelector('details[open]');
        if (group) {
            group.open = false;
            group.querySelector('summary').focus();
        }
    });
})();

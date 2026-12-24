(() => {
    const current = document.querySelector('#fh-schedule');
    if (!current) return;
    let checking = false;
    async function check() {
        if (checking || document.hidden || !navigator.onLine) return;
        checking = true;
        try {
            const response = await fetch('/fieldhub/schedule', {cache: 'no-store', redirect: 'error'});
            if (!response.ok) return;
            const updated = new DOMParser().parseFromString(await response.text(), 'text/html').querySelector('#fh-schedule');
            if (updated && updated.dataset.version !== current.dataset.version) {
                current.querySelectorAll('button[type=submit]').forEach(button => { button.disabled = true; });
                document.querySelector('#fh-update').hidden = false;
            }
        } catch {
            // Keep the current view until the browser reconnects.
        } finally {
            checking = false;
        }
    }
    setInterval(check, 60000);
    window.addEventListener('online', check);
    document.addEventListener('visibilitychange', check);
})();

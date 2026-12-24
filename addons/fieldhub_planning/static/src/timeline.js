(() => {
    const board = document.querySelector('#fh-board');
    const form = document.querySelector('#fh-change');
    let dragged;
    board.addEventListener('dragstart', event => {
        dragged = event.target.closest('[draggable=true][data-shift]');
        if (dragged) event.dataTransfer.setData('text/plain', dragged.dataset.shift);
    });
    board.addEventListener('dragend', () => { dragged = null; });
    for (const lane of board.querySelectorAll('[data-worker]')) {
        lane.addEventListener('dragover', event => {
            if (dragged) event.preventDefault();
        });
        lane.addEventListener('drop', event => {
            if (!dragged) return;
            event.preventDefault();
            form.elements.namedItem('shift').value = dragged.dataset.shift;
            form.elements.namedItem('member').value = lane.dataset.worker;
            form.elements.namedItem('command').value = 'assign';
            form.requestSubmit();
        });
    }
})();

(() => {
    const form = document.querySelector('#fh-editor');
    const field = name => form.elements.namedItem(name);
    const status = document.querySelector('#fh-sync');
    const queue = new Map();
    let pending = false;
    field('draft').addEventListener('change', () => {
        const {dataset, value} = field('draft').selectedOptions[0];
        field('package').disabled = !!value;
        if (!value) return;
        const row = queue.get(value) || dataset;
        field('title').value = row.name;
        for (const key of ['role', 'package', 'start', 'hours']) field(key).value = row[key];
    });
    function render() {
        const list = document.querySelector('#fh-queue');
        list.replaceChildren();
        for (const [id, row] of queue) {
            const item = document.createElement('li');
            item.textContent = row.name + ' · ' + row.start + ' ';
            const remove = document.createElement('button');
            remove.type = 'button';
            remove.className = 'btn btn-sm btn-link';
            remove.textContent = 'Discard';
            remove.onclick = () => {
                if (!pending) {
                    queue.delete(id);
                    render();
                }
            };
            item.append(remove);
            list.append(item);
        }
        status.textContent = queue.size + ' pending';
    }
    async function sync() {
        if (pending || !queue.size || !navigator.onLine) return;
        pending = true;
        form.querySelector('button[type=submit]').disabled = true;
        try {
            const body = new URLSearchParams({
                csrf_token: document.querySelector('#fh-change [name=csrf_token]').value,
                payload: JSON.stringify([...queue.values()]),
            });
            const response = await fetch('/fieldhub/plan/save', {method:'POST', body});
            if (response.ok && (await response.json()).saved) {
                queue.clear();
                location.reload();
            } else {
                status.textContent = 'Sync rejected. Check permissions, dates and conflicting edits. No changes were applied.';
            }
        } catch {
            status.textContent = 'Connection interrupted. Keep this tab open and retry sync.';
        } finally {
            pending = false;
            form.querySelector('button[type=submit]').disabled = false;
        }
    }
    form.addEventListener('submit', event => {
        event.preventDefault();
        if (pending || queue.size >= 100) return;
        const id = field('draft').value;
        const key = crypto.randomUUID();
        queue.set(id || key, {id, key, version:field('draft').selectedOptions[0].dataset.version,
            package:field('package').value, role:field('role').value, name:field('title').value,
            start:field('start').value, hours:field('hours').value});
        render();
        sync();
    });
    window.addEventListener('online', sync);
    document.querySelector('#fh-retry').addEventListener('click', sync);
    window.addEventListener('beforeunload', event => {
        if (queue.size) {
            event.preventDefault();
            event.returnValue = true;
        }
    });
})();

(() => {
    const form = document.querySelector('#fh-change');
    let task;
    for (const bar of document.querySelectorAll('[data-task]')) {
        bar.addEventListener('dragstart', event => {
            task = bar.dataset.task;
            event.dataTransfer.setData('text/plain', task);
        });
        bar.addEventListener('dragend', () => { task = null; });
    }
    for (const day of document.querySelectorAll('#fh-board [data-day]')) {
        day.addEventListener('dragover', event => {
            if (task) event.preventDefault();
        });
        day.addEventListener('drop', event => {
            if (!task) return;
            event.preventDefault();
            form.elements.namedItem('shift').value = task;
            form.elements.namedItem('member').value = day.dataset.day;
            form.elements.namedItem('command').value = 'move_task';
            form.requestSubmit();
        });
    }
})();

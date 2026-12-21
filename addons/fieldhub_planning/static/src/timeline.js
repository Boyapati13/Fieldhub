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

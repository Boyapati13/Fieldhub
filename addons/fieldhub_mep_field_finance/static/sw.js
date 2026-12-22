self.addEventListener('install', e => e.waitUntil(caches.open('mep-1').then(c => c.add('/mep/site'))));
self.addEventListener('fetch', e => {
    const url = new URL(e.request.url);
    if (e.request.method !== 'GET' || !(url.pathname === '/mep/site' || url.pathname.endsWith('/pdf'))) return;
    e.respondWith(fetch(e.request).then(r => {
        if (r.ok && !r.redirected) { const copy = r.clone(); caches.open('mep-1').then(c => c.put(e.request, copy)); }
        return r;
    }).catch(() => caches.match(e.request)));
});

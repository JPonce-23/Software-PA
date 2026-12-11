/* Ruta de publicación del frontend; no cambia los endpoints del servidor. */
(() => {
    'use strict';
    const script = new URL(document.currentScript.src, location.href);
    const sufijo = '/js/utils/rutas.js';
    const base = script.origin === location.origin && script.pathname.endsWith(sufijo)
        ? script.pathname.slice(0, -sufijo.length) : '';
    function url(ruta) {
        if (typeof ruta !== 'string' || !ruta.startsWith('/') || ruta.startsWith('//')) return ruta;
        if (!base || ruta === base || ruta.startsWith(base + '/') || ruta.startsWith(base + '?')) return ruta;
        return base + ruta;
    }
    window.SSALFER_RUTAS = Object.freeze({ base, url });
})();

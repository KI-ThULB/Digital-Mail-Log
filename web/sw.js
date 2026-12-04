/**
 * Service Worker.
 *
 * Aufgabe: die App selbst muss ohne Netz starten. Erfasste Daten liegen in
 * IndexedDB, nicht hier.
 *
 * Bewusste Festlegungen:
 *
 * * Anfragen an ``/api/`` werden **nie** zwischengespeichert. Ein alter
 *   Postbuchstand, der wie ein aktueller aussieht, wäre schlimmer als eine
 *   sichtbare Fehlermeldung.
 * * Belegfotos werden ebenfalls nicht zwischengespeichert; sie können
 *   vertraulich sein und gehören nicht in einen Browsercache.
 * * Die Bestandteile der Texterkennung werden dauerhaft gehalten, weil sie groß
 *   sind und offline gebraucht werden.
 */

// Die Fassung kommt aus der Adresse, unter der die App den Service Worker
// registriert (``sw.js?v=0.3.0``), und diese aus /api/v1/session. Eine neue
// Fassung ist damit eine neue Adresse: der Browser installiert den Worker neu,
// und ``activate`` räumt die Zwischenspeicher der alten Fassung ab. Ohne
// Angabe (alte Registrierung) bleibt es beim bisherigen Namen.
const FASSUNG = new URL(self.location.href).searchParams.get('v') || '1';
const VERSION = `postbuch-v${FASSUNG}`;
const SHELL = `${VERSION}-shell`;
const VENDOR = `${VERSION}-vendor`;

const SHELL_FILES = [
  '.',
  'index.html',
  'app.css',
  'js/app.js',
  'js/api.js',
  'js/db.js',
  'js/ocr.js',
  'js/adressen.js',
  'js/plz.js',
  'js/porto.js',
  'js/datum.js',
  'js/sprache.js',
  // Die Postleitzahltabelle gehört zur App: die Prüfung soll auch ohne Netz
  // arbeiten – eine Poststelle im Keller hat oft keines.
  'daten/plz-orte.txt',
  'manifest.webmanifest',
  'icons/icon.svg',
];

// Die Texterkennung. Sie liegt je Fassung in einem eigenen Zwischenspeicher
// und wird beim Installieren gleich mitgeholt: sonst wäre sie nach einem
// Fassungswechsel erst nach der nächsten Erkennung mit Netz wieder offline da.
// Fehlt sie auf dem Server (hole-tesseract.sh nicht gelaufen), scheitert die
// Installation daran nicht.
const VENDOR_FILES = [
  'vendor/tesseract/FASSUNGEN.txt',
  'vendor/tesseract/tesseract.min.js',
  'vendor/tesseract/worker.min.js',
  'vendor/tesseract/core/tesseract-core-lstm.wasm.js',
  'vendor/tesseract/core/tesseract-core-simd-lstm.wasm.js',
  'vendor/tesseract/core/tesseract-core-relaxedsimd-lstm.wasm.js',
  'vendor/tesseract/lang/deu.traineddata.gz',
];

self.addEventListener('install', (event) => {
  event.waitUntil(
    Promise.all([
      caches.open(SHELL).then((cache) => cache.addAll(SHELL_FILES)),
      caches
        .open(VENDOR)
        .then((cache) => Promise.allSettled(VENDOR_FILES.map((file) => cache.add(file)))),
    ]).then(() => self.skipWaiting()),
  );
});

self.addEventListener('activate', (event) => {
  event.waitUntil(
    caches
      .keys()
      .then((names) =>
        Promise.all(names.filter((name) => name !== SHELL && name !== VENDOR).map((name) => caches.delete(name))),
      )
      .then(() => self.clients.claim()),
  );
});

self.addEventListener('fetch', (event) => {
  const request = event.request;
  if (request.method !== 'GET') return;

  const url = new URL(request.url);
  if (url.origin !== self.location.origin) return;
  if (url.pathname.includes('/api/')) return; // stets direkt zum Server

  // Bestandteile der Texterkennung: einmal holen, dauerhaft behalten.
  if (url.pathname.includes('/vendor/')) {
    event.respondWith(
      caches.open(VENDOR).then(async (cache) => {
        const hit = await cache.match(request);
        if (hit) return hit;
        const response = await fetch(request);
        if (response.ok) cache.put(request, response.clone());
        return response;
      }),
    );
    return;
  }

  // App-Rumpf: erst Netz, dann Zwischenspeicher. So sind Aktualisierungen sofort
  // wirksam, und ohne Netz startet die App trotzdem.
  event.respondWith(
    fetch(request)
      .then((response) => {
        if (response.ok) {
          const copy = response.clone();
          caches.open(SHELL).then((cache) => cache.put(request, copy));
        }
        return response;
      })
      .catch(async () => {
        const hit = await caches.match(request);
        if (hit) return hit;
        if (request.mode === 'navigate') {
          const shell = await caches.match('index.html');
          if (shell) return shell;
        }
        return new Response('Offline und nicht im Zwischenspeicher.', {
          status: 503,
          headers: { 'Content-Type': 'text/plain; charset=utf-8' },
        });
      }),
  );
});

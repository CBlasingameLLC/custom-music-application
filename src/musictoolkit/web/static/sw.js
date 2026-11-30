// The service worker of the installed app (Add to Home Screen on a phone, Add to Dock on a Mac).
//
// It does two things. Its being there is what lets a browser install the page as an app. And when the page cannot be loaded because the
// server cannot be reached (the phone is not on the tailnet, the Pi is off), it shows a page that says so, with a button to try again,
// instead of the browser's own error. That page says how it failed (no answer in time, or the browser gave up at once), tries again by
// itself every few seconds and loads the app as soon as the server answers, and says when this device last reached it.
//
// It keeps nothing: no cache, so no old copy of the app to get out of step with the server, and nothing of a signed-in page (or of an
// address with a token in it) stored in the browser. Only the page itself is looked at; scripts, the API, songs and covers go straight
// to the network, as they would without it. (The time of the last contact is written by the app's own page, not by this worker, and is
// no more than a time and a version number.)
//
// The page's request is the browser's own (navigation preload): one that the worker makes itself is taken for another by some browsers
// (WebKit bugs 226386, 233640: a SameSite cookie goes missing).
//
// The word below is replaced with the app's version when the server sends this file, so that a new version of the app is a new file
// and the browser installs it.
const VERSION = '__VERSION__';
const WAIT = 8000; // milliseconds a page waits for the server before this says it cannot be reached

class NoAnswer extends Error {} // (the wait ran out: told apart from a connection that failed at once, which the page says differently)

self.addEventListener('install', (event) => {
  self.skipWaiting();
  // A page that a worker with a fetch handler controls has every one of its requests offered to the worker first, and in Chromium a
  // request sent as the page closes (where an episode got to) is lost on the way. Where the browser can be told, everything but a page
  // load goes to the network without the worker being asked at all.
  if (typeof event.addRoutes === 'function') event.addRoutes({ condition: { not: { requestMode: 'navigate' } }, source: 'network' });
});
self.addEventListener('activate', (event) => event.waitUntil((async () => {
  try { await self.registration.navigationPreload?.enable(); } catch { /* not offered */ }
  await self.clients.claim();
})()));

// What the page says first, by how it failed.
const HOW = {
  timeout: `This device did not get an answer from it within ${WAIT / 1000} seconds. That is how a connection that is switched on but carries nothing looks.`,
  failed: 'This device could not even start a connection to it.',
};

// The page's own script: look at the server every few seconds (not while the page is hidden) and load the app when it answers. Any answer
// but a server error counts (a refusal and a sign-in page are the app too). If the app is loaded this way three times in a minute and the
// page still comes up, it stops and says so: no loop. It also says when this device last reached the server (the app's page keeps that in
// localStorage: a time and a version).
const SCRIPT = `
(function () {
  var auto = document.getElementById('auto');
  var last = document.getElementById('last');
  var tries = 0;
  try {
    var seen = JSON.parse(localStorage.getItem('mtk.lastContact') || 'null');
    if (seen && seen.at) {
      var minutes = Math.floor((Date.now() - seen.at) / 60000); // (a clock that was set back gives less than one: "a moment ago")
      var ago = minutes < 1 ? 'a moment ago' : minutes < 60 ? minutes + ' min ago' : minutes < 2880 ? Math.floor(minutes / 60) + ' h ago' : Math.floor(minutes / 1440) + ' days ago';
      last.textContent = 'This device last reached the server ' + ago + (seen.version ? ' (version ' + seen.version + ')' : '') + '.';
    }
  } catch (e) { /* storage is blocked: nothing to say */ }
  function later() {
    setTimeout(look, Math.min(4000 + tries * 2000, 20000));
    tries += 1;
  }
  function look() {
    if (document.hidden) { later(); return; }
    var stop = new AbortController();
    var timer = setTimeout(function () { stop.abort(); }, 6000);
    fetch('/healthz', { cache: 'no-store', credentials: 'omit', signal: stop.signal }).then(function (answer) {
      clearTimeout(timer);
      if (answer.status < 500) open(); else later();
    }, function () { clearTimeout(timer); later(); });
  }
  function open() {
    try {
      var times = JSON.parse(sessionStorage.getItem('mtk.autoReload') || '[]').filter(function (t) { return Date.now() - t < 60000; });
      if (times.length >= 3) { auto.textContent = 'The server answers, but this page still cannot load. Tap Try again.'; return; }
      times.push(Date.now());
      sessionStorage.setItem('mtk.autoReload', JSON.stringify(times));
    } catch (e) { /* no memory of earlier tries: go on */ }
    location.reload();
  }
  document.addEventListener('visibilitychange', function () { if (!document.hidden) tries = 0; });
  later();
})();`;

const offline = (kind) => `<!doctype html>
<html lang="en" data-kind="${kind}"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
<meta name="color-scheme" content="dark light"><title>Music Toolkit</title>
<style>
:root { color-scheme: dark light; }
body { margin: 0; min-height: 100vh; display: grid; place-items: center; font: 16px/1.5 system-ui, -apple-system, sans-serif; background: #0d0f14; color: #eceef4; }
@media (prefers-color-scheme: light) { body { background: #f5f6fb; color: #151826; } }
main { max-width: 26rem; padding: 2rem 1.25rem; }
h1 { margin: 0 0 .5rem; font-size: 1.5rem; }
p { margin: .6rem 0; opacity: .85; }
ol { margin: .6rem 0; padding-left: 1.25rem; opacity: .85; }
li { margin: .35rem 0; }
a.button { display: inline-block; margin-top: 1rem; padding: .7rem 1.4rem; border-radius: 999px; background: #6c57ff; color: #fff; font-weight: 600; text-decoration: none; }
p.small { font-size: .85rem; opacity: .6; }
</style></head>
<body><main>
<h1>Can't reach your music server</h1>
<p>${HOW[kind] || HOW.failed} If the server is at home, check that this device is on your tailnet (the Tailscale app says it is connected), and that the server is running.</p>
<ol>
<li>In the Tailscale app, switch it off and on again. On an iPhone, also in Settings, General, VPN &amp; Device Management, VPN: an app that says Connected can still be carrying nothing.</li>
<li>Check that the server has power and its network cable.</li>
<li>Restart this device.</li>
</ol>
<a class="button" href="/" onclick="location.reload(); return false">Try again</a>
<p class="small" id="auto" role="status">It also tries again by itself every few seconds.</p>
<p class="small" id="last"></p>
<p class="small">Music Toolkit ${VERSION} is the version of this screen, kept on this device. The server may be newer.</p>
</main>
<script>${SCRIPT}</script>
</body></html>`;

const unreachable = (kind) =>
  new Response(offline(kind), { status: 200, headers: { 'Content-Type': 'text/html; charset=utf-8', 'Cache-Control': 'no-store' } });

/** The page from the server, or the page that says it cannot be reached. A server that answers at all (a refusal, a sign-in page) is passed on as it is. */
function page(event) {
  const waiting = new Promise((_, giveUp) => setTimeout(() => giveUp(new NoAnswer('no answer')), WAIT));
  const answer = Promise.resolve(event.preloadResponse).then((started) => started || fetch(event.request));
  return Promise.race([answer, waiting]).catch((error) => unreachable(error instanceof NoAnswer ? 'timeout' : 'failed'));
}

self.addEventListener('fetch', (event) => {
  const { request } = event;
  if (request.mode === 'navigate' && request.method === 'GET') event.respondWith(page(event));
});

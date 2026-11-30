// What this device knows about reaching the server: when it last did (the page that the service worker shows when the server cannot be
// reached, sw.js, says so), and how it reaches it now (Settings, Diagnostics).

const KEY = 'mtk.lastContact';
const EVERY = 30_000; // milliseconds: the time is written at most this often
let written = 0;
let writtenVersion = '';

/** Note that the server answered: a time and the server's version, nothing else (no address, no name), at most every half minute (at once
 *  when the version becomes known: the first answer comes before the page has asked which version the server is). */
export function noteContact(version) {
  const now = Date.now();
  const known = String(version || '');
  if (now - written < EVERY && (!known || known === writtenVersion)) return;
  written = now;
  if (known) writtenVersion = known;
  try {
    localStorage.setItem(KEY, JSON.stringify({ at: now, version: writtenVersion }));
  } catch {
    /* storage is blocked or full: the page that says the server cannot be reached will just not say when it was last reached */
  }
}

/** How this page reached the server, in words, from the address it was opened at. Never the name itself: the report can be pasted into a message. */
export function wayIn(location) {
  const host = location.hostname;
  if (/^(localhost|127\.0\.0\.1|\[::1\]|::1)$/i.test(host)) return 'this computer itself';
  if (/\.ts\.net$/i.test(host)) return 'a Tailscale name';
  if (/^\d{1,3}(\.\d{1,3}){3}$/.test(host) || host.includes(':')) return 'an IP address';
  return 'a name on the local network or the internet';
}

/** One Diagnostics row: how this page reaches the server and how quickly the server answers (the page asks for /healthz, which takes no token). */
export async function connectionRow(where = location, get = (path) => fetch(path, { cache: 'no-store' }), now = () => performance.now()) {
  const way = wayIn(where);
  const secure = where.protocol === 'https:';
  let ms = null;
  let version = '';
  try {
    const started = now();
    const answer = await get('/healthz');
    if (answer.ok) {
      ms = Math.round(now() - started);
      version = (await answer.json()).version || '';
    }
  } catch {
    /* no answer: said below */
  }
  const notes = [`by ${way}, over ${secure ? 'https' : 'http'}`];
  if (ms === null) notes.push('the server did not answer just now');
  else notes.push(`answered in ${ms} ms`, ...(version ? [`server ${version}`] : []));
  if (!secure && way !== 'this computer itself') notes.push('an app on the Home Screen or in the Dock needs the https address');
  return { ok: ms === null ? false : ms < 2000 ? true : null, label: 'This device and the server', detail: notes.join(' · ') };
}

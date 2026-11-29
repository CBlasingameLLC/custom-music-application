// A Jam from the host's side: this phone plays the music, so it is the one that tells the server what is playing and what is next, and takes what the guests asked for into its queue.
//
// While a Jam runs, every few seconds this says what is playing (`PUT /api/jam/now`) and is told, in the same answer, who is in the Jam, what is waiting for a yes, and which songs the
// guests asked for that are not in the queue yet. Those go into the queue after the song that is playing and after the guests' songs that are already there, so that the guests' songs
// come in the order they were asked for and before the rest of what is waiting. A skip that the guests voted for is done here (it is not counted as the host's own skip).
import { createStore } from './lib.js';
import { isTrack, isVoice } from './items.js';
import { current, insertAfter, keepGuestSongs, next, player } from './player.js';
import { toast } from './state.js';

const EVERY = 3000; // ms between telling the server what is playing
const UPCOMING = 6; // how many of the next songs the guests are shown

/** `{ ok, status, data }`: an answer with its words, so that what to do about a refusal (`fix`, `url`) is not lost on the way. */
async function call(path, { method = 'GET', body } = {}) {
  try {
    const response = await fetch(`/api/jam${path}`, { method, headers: body !== undefined ? { 'Content-Type': 'application/json' } : {}, body: body !== undefined ? JSON.stringify(body) : undefined });
    const data = await response.json().catch(() => ({}));
    return { ok: response.ok, status: response.status, data };
  } catch (error) {
    return { ok: false, status: 0, data: { detail: 'The server did not answer', reason: 'offline' } };
  }
}

export const jam = createStore({
  available: null, // null: not asked yet; false: this is not a server that can run a Jam; true: it can
  view: null, // the Jam as the host sees it (null: none is running)
  busy: false,
  problem: null, // why a Jam could not be started: { message, reason, fix, url }
  tracks: {}, // the songs of the guests' requests, by id
});
let timer = 0;
let syncing = false;

/** What the server is told: the song that is playing and the ones after it (only songs: a guest cannot add to a podcast). */
export function nowPlaying(state = player.get()) {
  let at = state.pos;
  let item = current(state);
  // While the DJ speaks, the guests are shown the song that it is speaking of (it is about to start): "no song is playing" for those seconds would only confuse them.
  const following = state.items[state.order[at + 1]];
  const speaking = Boolean(item) && isVoice(item) && Boolean(following) && isTrack(following) && following.id === item.before;
  if (speaking) {
    at += 1;
    item = following;
  }
  const upcoming = state.order
    .slice(at + 1)
    .map((i) => state.items[i])
    .filter(isTrack)
    .slice(0, UPCOMING)
    .map((t) => ({ title: t.title, artist: t.artist, by: t.jam?.by || '' }));
  // The guests are shown songs only: an episode or a station that is playing on this phone is nobody's business, and no title of it is sent.
  if (!item || !isTrack(item)) return { track_id: null, title: '', artist: '', album: '', duration: 0, position: 0, playing: false, upcoming };
  return {
    track_id: item.id,
    title: item.title,
    artist: item.artist,
    album: item.album || '',
    duration: Math.max(0, (speaking ? 0 : state.duration) || item.duration || 0),
    position: speaking ? 0 : Math.max(0, state.position || 0),
    playing: Boolean(state.playing),
    upcoming,
  };
}

/** Put the guests' songs into the queue, after the song that is playing and after the guests' songs that are waiting there already. Returns the requests that are in the queue now (the
 *  server is told, so that it does not offer them again): one that went in before, and whose being told did not get to the server, is not put in a second time. */
export function takeIn(queue, tracks, code = '') {
  const known = queue.filter((q) => tracks[q.track_id]);
  if (!known.length) return [];
  const state = player.get();
  const have = new Set(state.items.map((item) => item?.jam && `${item.jam.code}:${item.jam.requestId}`).filter(Boolean));
  const fresh = known.filter((q) => !have.has(`${code}:${q.request_id}`));
  if (fresh.length) {
    let after = Math.max(state.pos, -1);
    state.order.forEach((index, at) => {
      if (at > state.pos && state.items[index]?.jam) after = at;
    });
    insertAfter(fresh.map((q) => ({ ...tracks[q.track_id], jam: { by: q.by, requestId: q.request_id, code } })), after);
  }
  return known.map((q) => q.request_id);
}

async function sync() {
  if (syncing || !jam.get().view) return;
  syncing = true;
  try {
    const sent = await call('/now', { method: 'PUT', body: nowPlaying() });
    if (!jam.get().view) return; // (ended while it was asking)
    if (sent.status === 404) {
      toast('The Jam has ended', 'info');
      return clear();
    }
    if (!sent.ok) return;
    const { tracks, ...view } = sent.data;
    jam.set({ view, tracks });
    const taken = takeIn(view.queue || [], tracks, view.code);
    if (taken.length) await call('/queued', { method: 'POST', body: { request_ids: taken } });
    const here = current();
    if (view.skip_due != null && here && isTrack(here) && here.id === view.skip_due) {
      await call('/skip/ack', { method: 'POST', body: { track_id: view.skip_due } });
      next({ quiet: true }); // (the guests voted for it: it says nothing of the host's own taste)
    }
  } finally {
    syncing = false;
  }
}

function clear() {
  clearInterval(timer);
  timer = 0;
  keepGuestSongs(null);
  jam.set({ view: null, tracks: {} });
}

function watch() {
  keepGuestSongs((item) => Boolean(item?.jam)); // (what a guest asked for waits for its turn, whatever else is played meanwhile)
  if (!timer) timer = setInterval(sync, EVERY);
  sync();
}

/** Ask whether this server can run a Jam and whether one is running (the page that shows it does this when it opens, and so does the app when it starts). */
export async function loadJam() {
  const answer = await call('');
  if (!answer.ok) return jam.set({ available: false });
  jam.set({ available: Boolean(answer.data.available), view: answer.data.jam });
  if (answer.data.jam) watch();
  return answer.data;
}

export async function startJam({ mode = 'auto', name = '' } = {}) {
  jam.set({ busy: true, problem: null });
  const answer = await call('', { method: 'POST', body: { mode, name } });
  jam.set({ busy: false });
  if (!answer.ok) {
    jam.set({ problem: { message: answer.data.detail || 'The Jam could not be started', reason: answer.data.reason || '', fix: answer.data.fix || '', url: answer.data.url || '' } });
    return false;
  }
  jam.set({ view: answer.data.jam });
  watch();
  return true;
}

export async function endJam() {
  jam.set({ busy: true });
  const answer = await call('', { method: 'DELETE' });
  jam.set({ busy: false });
  clear();
  const warning = answer.data?.warning;
  if (warning) toast(`The Jam has ended, but ${warning.message.toLowerCase()}. ${warning.fix}`, 'error');
  else toast('The Jam has ended', 'success');
  return answer.ok;
}

export async function decide(requestId, approve) {
  await call(`/requests/${requestId}`, { method: 'POST', body: { approve } });
  return sync();
}

export async function removeGuest(guestId) {
  await call(`/guests/${guestId}`, { method: 'DELETE' });
  return sync();
}

export async function setMode(mode) {
  await call('/mode', { method: 'PUT', body: { mode } });
  return sync();
}

export const jamStatus = () => call('/status');
export const jamTry = () => call('/try', { method: 'POST' });

// The DJ in the browser: an endless queue that adds songs when few are left, and the skips it is told of.
//
// The choosing is the server's (it knows the history). What this keeps is where the queue is: which songs are played, which are waiting, what kind the DJ said each of them was and which set it
// said it was in, so that the server can carry its shares and its programme on from one top-up to the next without keeping a sitting of its own.
import { api, createStore, viewerOffset } from './lib.js';
import { isTrack } from './items.js';
import { addToQueue, dropUpcoming, onQueueReplaced, onSongSkipped, player, playQueue } from './player.js';
import { toast } from './state.js';
import { announce } from './voice.js';

const STORAGE_KEY = 'mtk.dj.v1';
export const DJ_SOURCE = 'DJ';
export const MIXES = [
  { value: 0, label: 'Familiar', hint: 'Mostly songs you play a lot, a few you have not played in a while, and now and then something new' },
  { value: 0.5, label: 'Mixed', hint: 'Half songs you play a lot, a quarter you have not played in a while, a quarter you have never played' },
  { value: 1, label: 'New to you', hint: 'Mostly songs you have never played, with some old favorites among them' },
];

const AHEAD = 3; // songs left to play when the DJ adds more
const BATCH = 10; // songs it adds each time
const RETRY_AFTER = 15000; // ms to wait after a failed ask
const EMPTY_AFTER = 60000; // ms to wait after an ask that found nothing to add (a small library with all of it queued)
const KINDS_SENT = 20; // the kinds of this many of the last songs go back with each ask
const TAIL_SENT = 40; // and the sets of this many (the last eight sets are what the DJ looks back at)

const saved = (() => {
  try {
    return JSON.parse(localStorage.getItem(STORAGE_KEY) || '{}');
  } catch {
    return {};
  }
})();

const nearest = (mix) => MIXES.reduce((best, m) => (Math.abs(m.value - mix) < Math.abs(best.value - mix) ? m : best), MIXES[1]).value;

export const dj = createStore({ on: Boolean(saved.on), mix: nearest(Number.isFinite(saved.mix) ? saved.mix : 0.5), sets: saved.sets !== false, busy: false, error: '' });
let seed = Number(saved.seed) || 0;
let pending = false;
let retryAt = 0;

function remember() {
  try {
    localStorage.setItem(STORAGE_KEY, JSON.stringify({ on: dj.get().on, mix: dj.get().mix, sets: dj.get().sets, seed }));
  } catch {
    /* storage may be unavailable */
  }
}

/** What the server is told of the queue: the songs played (the last one is the song that is playing), the songs waiting, the kinds of the last songs the DJ added and the sets they were in. */
export function queueFor(state = player.get()) {
  const songs = state.order.map((i) => state.items[i]);
  const upto = Math.max(state.pos, -1) + 1;
  return {
    recent: songs.slice(0, upto).filter(isTrack).slice(-60).map((t) => t.id),
    queued: songs.slice(upto).filter(isTrack).map((t) => t.id),
    kinds: songs.map((t) => t.dj?.kind).filter(Boolean).slice(-KINDS_SENT),
    tail: songs.filter((t) => t.dj).map((t) => (t.dj.set ? { type: t.dj.set.type, key: t.dj.set.key } : { type: 'single', key: '' })).slice(-TAIL_SENT),
  };
}

function ask(count, extra = {}) {
  seed += 1;
  remember();
  return api('/dj/next', { method: 'POST', body: { count, mix: dj.get().mix, sets: dj.get().sets, seed, tz: viewerOffset(), ...queueFor(), ...extra } });
}

async function topUp() {
  if (pending) return;
  pending = true;
  dj.set({ busy: true });
  try {
    const { tracks } = await ask(BATCH);
    if (!dj.get().on) return; // (switched off while it was asking)
    if (tracks.length) {
      addToQueue(tracks);
      announce(tracks); // (the voice, if there is one and it is wanted: a few words before some of them)
    } else retryAt = Date.now() + EMPTY_AFTER;
    dj.set({ error: '' });
  } catch (error) {
    retryAt = Date.now() + RETRY_AFTER;
    dj.set({ error: error.message || String(error) });
  } finally {
    pending = false;
    dj.set({ busy: false });
  }
}

/** Add songs when the queue is nearly out of them and the DJ is on. Called whenever the player or the DJ changes, so it stays cheap. */
function check() {
  if (!dj.get().on || pending || Date.now() < retryAt) return;
  const s = player.get();
  if (s.pos < 0 || !s.order.length) return;
  if (!isTrack(s.items[s.order[s.order.length - 1]])) return; // a queue that ends with an episode or a station is not the DJ's to carry on
  const ahead = s.order.slice(s.pos + 1).filter((index) => isTrack(s.items[index])).length; // (the DJ's few words in the queue are not songs)
  if (ahead <= AHEAD) topUp();
}
player.subscribe(check);
dj.subscribe(check);

/** Start the DJ with a queue of its own, from a song (it plays first) or from what is played and liked. Returns whether it started. */
export async function startDj({ from = null } = {}) {
  if (pending) return false;
  pending = true;
  dj.set({ busy: true, error: '' });
  try {
    const { tracks } = await api('/dj/next', {
      method: 'POST',
      body: { count: BATCH, mix: dj.get().mix, sets: dj.get().sets, seed: ++seed, tz: viewerOffset(), recent: from ? [from.id] : [], queued: [], kinds: [], tail: [] },
    });
    if (!tracks.length && !from) {
      toast('There is nothing for the DJ to play yet: add music to the library first', 'info');
      return false;
    }
    dj.set({ on: true });
    remember();
    await playQueue(from ? [from, ...tracks] : tracks, 0, { shuffle: false, source: DJ_SOURCE, dj: true });
    announce(tracks);
    return true;
  } catch (error) {
    dj.set({ error: error.message || String(error) });
    toast(`The DJ could not start: ${error.message || error}`, 'error');
    return false;
  } finally {
    pending = false;
    dj.set({ busy: false });
  }
}

export function stopDj() {
  dj.set({ on: false });
  remember();
}

/** Switch the DJ on for the queue that is playing (it carries on from the last songs of it). */
export function carryOn() {
  retryAt = 0;
  dj.set({ on: true, error: '' });
  remember();
}

/** Play in sets, or one song at a time. If the DJ is on, what was waiting is taken away and chosen again, so that the change is heard at the next song and not ten songs later. */
export function setSets(value) {
  const sets = Boolean(value);
  if (sets === dj.get().sets) return;
  dj.set({ sets });
  remember();
  if (dj.get().on) {
    dropUpcoming();
    retryAt = 0;
    check();
  }
}

/** Move the slider. If the DJ is on, what was waiting is taken away and chosen again, so that the change is heard at the next song and not ten songs later. */
export function setMix(value) {
  const mix = nearest(value);
  if (mix === dj.get().mix) return;
  dj.set({ mix });
  remember();
  if (dj.get().on) {
    dropUpcoming();
    retryAt = 0;
    check();
  }
}

// A new queue that the DJ did not make (an album, a playlist, a mix) ends the DJ: it is no longer the queue it was carrying on.
onQueueReplaced(({ dj: made }) => {
  if (!made && dj.get().on) stopDj();
});

// A song left before it counted as a play: the server writes it down if it was left soon enough to say something.
onSongSkipped(({ id, ms }) => {
  api('/dj/skip', { method: 'POST', body: { track_id: id, ms_heard: ms } }).catch(() => {});
});

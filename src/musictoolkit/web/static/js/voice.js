// The DJ's voice, from the listener's side: a few words before some of the songs the DJ chooses, as a clip of their own in the queue.
//
// The server makes the clip (a program of its own, in the background: see musictoolkit/voice) from what the DJ counted about the song, and takes minutes at the most. A clip is asked for as the songs
// are added, long before its turn; when it is ready it is put in the queue right before its song, if that song has not begun, and if it is not ready in time it is not played: nothing waits for it.
import { api, createStore } from './lib.js';
import { isVoice, sameItem } from './items.js';
import { insertAfter, player } from './player.js';
import { toast } from './state.js';

const STORAGE_KEY = 'mtk.voice.v1';
const POLL = 2000; // ms between looking at whether a clip is ready
const WAIT = 4 * 60 * 1000; // ms after which a clip that is not ready is given up on

const saved = (() => {
  try {
    return JSON.parse(localStorage.getItem(STORAGE_KEY) || '{}');
  } catch {
    return {};
  }
})();

export const voice = createStore({
  available: null, // null: not asked yet; false: no voice is set up on this server; true: it is
  on: Boolean(saved.on), // whether this device wants the DJ to speak
  every: 4,
  model: false,
  checks: [],
});
let since = 0; // songs the DJ has added since the last clip was asked for
let toldOfFailure = false; // whether this page has said once that the voice could not make a clip

function remember() {
  try {
    localStorage.setItem(STORAGE_KEY, JSON.stringify({ on: voice.get().on }));
  } catch {
    /* storage may be unavailable */
  }
}

const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

/** Ask whether this server has a voice (and what is known of it). The app does this when it starts, and Settings when it opens. */
export async function loadVoice() {
  try {
    const answer = await api('/voice/status');
    voice.set({ available: Boolean(answer.configured), every: answer.every || 4, model: Boolean(answer.model), checks: answer.checks || [] });
    return answer;
  } catch {
    voice.set({ available: false });
    return { configured: false };
  }
}

export function setVoice(on) {
  voice.set({ on: Boolean(on) });
  remember();
}

/** Where in the queue a song is, counting from the song after the one that is playing (-1 if it is not there, or is the one playing or has been). */
function waitingAt(song, state = player.get()) {
  for (let at = state.pos + 1; at < state.order.length; at += 1) {
    const item = state.items[state.order[at]];
    if (sameItem(item, song) && item.dj === song.dj) return at; // (the same pick of the DJ: not the same song put in the queue some other way)
  }
  return -1;
}

let asking = Promise.resolve(); // the asks go to the server one after the other, in the order of the songs: the words of the song that comes first are made first

function ask(song) {
  const asked = asking.then(() => api('/voice/prepare', { method: 'POST', body: { track_id: song.id, why: song.dj?.reason || song.dj?.why || '' } }));
  asking = asked.catch(() => {});
  return asked;
}

async function sayBefore(song) {
  let clip = await ask(song);
  const until = Date.now() + WAIT;
  while (clip.state === 'pending' && Date.now() < until) {
    await sleep(POLL);
    if (waitingAt(song) < 0) return; // its turn has come, or it has been taken out of the queue
    clip = await api(`/voice/${clip.id}`);
  }
  if (clip.state === 'failed' && !toldOfFailure) { // (said once: the DJ goes on without it, and Settings has the test)
    toldOfFailure = true;
    toast(`The DJ's voice could not make a clip: ${clip.error || 'it did not say why'}. Settings, DJ voice, can try it.`, 'error', 9000);
  }
  if (clip.state !== 'ready') return;
  const at = waitingAt(song);
  if (at < 0) return;
  const state = player.get();
  const before = state.items[state.order[at - 1]];
  if (before && isVoice(before) && before.before === song.id) return; // (its words are there already)
  insertAfter([{ kind: 'voice', id: clip.id, text: clip.text || '', before: song.id }], at - 1); // (`before`: the song it is about, which has to be the one that follows it)
}

/** The songs the DJ has just added: ask for a few words before every so-many of them, if the DJ is to speak. Never waits, never throws. */
export function announce(songs) {
  const { available, on, every } = voice.get();
  if (!available || !on) return;
  for (const song of songs) {
    since += 1;
    if (since < every) continue;
    since = 0;
    sayBefore(song).catch(() => {});
  }
}

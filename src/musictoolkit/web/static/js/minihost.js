// The mini player, as the window that plays the music sees it: it tells a small window (the mini player, a page of its own: /static/mini.html) what is playing, and does what that window asks. The small
// window has no audio: this is the only page that plays. What crosses between them, and when, is in minirows.js.
import { current, cycleRepeat, next, player, previous, seek, setVolume, toggle, toggleMute, toggleShuffle } from './player.js';
import { artSrc, describe, isStation, isTrack, kindOf } from './items.js';
import { CHANNEL, POSITION_GAP_MS, SIZE, VERSION, accept, createFeed, snapshotOf } from './minirows.js';
import { setStationFavorite } from './radio.js';
import { notifyError, toast } from './state.js';
import { setFavorite } from './tracks.js';

let channel = null;
let popup = null;

/** What is playing now, as the small window is told of it. */
export function snapshot() {
  const state = player.get();
  const item = current(state);
  return snapshotOf({ state, item, shown: item ? describe(item, state.liveTitle) : null, art: item ? artSrc(item, 512) : null, kind: item ? kindOf(item) : 'track' });
}

/** What the small window can ask for: each does what the player bar's own button does. */
const DO = {
  toggle: () => toggle(),
  next: () => next(),
  previous: () => previous(),
  seek: (value) => seek(value),
  volume: (value) => setVolume(value),
  mute: () => toggleMute(),
  shuffle: () => toggleShuffle(),
  repeat: () => cycleRepeat(),
  favorite: () => {
    const item = current();
    if (!item) return undefined;
    if (isStation(item)) return setStationFavorite(item, !item.favorite);
    if (isTrack(item)) return setFavorite([item], !item.favorite);
    return undefined;
  },
};

/**
 * Start telling the small windows what is playing and listening to what they ask. Once, when the app starts. (Where a page cannot talk to another, as in a browser that has no BroadcastChannel,
 * the small window is not offered.)
 */
export function startMiniHost() {
  if (channel || typeof BroadcastChannel === 'undefined') return;
  channel = new BroadcastChannel(CHANNEL);
  const feed = createFeed({ send: (now) => channel.postMessage({ v: VERSION, type: 'state', now }), now: () => Date.now() });
  const offer = () => feed.offer(snapshot());
  player.subscribe(offer);
  setInterval(offer, POSITION_GAP_MS / 2); // (what the store does not say: a place chosen while paused is held for the gap and sent by this timer, so within the gap and one more tick of it; and the beat that says all is well)
  channel.onmessage = (event) => {
    const message = event.data;
    if (message && message.type === 'hello') return feed.hello(snapshot());
    const command = accept(message);
    if (!command) return undefined;
    try {
      Promise.resolve(DO[command.cmd](command.value)).catch(notifyError);
    } catch (error) {
      notifyError(error);
    }
    return undefined;
  };
  window.addEventListener('pagehide', () => channel.postMessage({ v: VERSION, type: 'bye' }));
}

/** Is there a way to open the small window from here? (A desktop window, or a browser that can open a pop-up and talk between windows.) */
export const miniAvailable = () => typeof BroadcastChannel !== 'undefined' && !window.matchMedia('(pointer: coarse)').matches;

/**
 * Open the mini player, or put it away if it is open. In the desktop app it is a window of the shell's (always on top if it was kept so); in a browser it is a small pop-up window.
 */
export async function toggleMini() {
  if (window.mtk && window.mtk.mini) {
    try {
      await window.mtk.mini.toggle();
    } catch (error) {
      notifyError(error);
    }
    return;
  }
  if (popup && !popup.closed) {
    popup.close();
    popup = null;
    return;
  }
  const left = Math.max(0, (window.screenX || 0) + (window.outerWidth || 0) - SIZE.start.width - 24);
  const top = Math.max(0, (window.screenY || 0) + (window.outerHeight || 0) - SIZE.start.height - 120);
  popup = window.open('/static/mini.html', 'mtk-mini', `popup=yes,width=${SIZE.start.width},height=${SIZE.start.height},left=${Math.round(left)},top=${Math.round(top)}`);
  if (!popup) toast('The browser did not open the mini player. Allow pop-up windows for this site and try again.', 'error');
  else popup.focus();
}

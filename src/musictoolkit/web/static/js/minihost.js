// The mini player, as the window that plays the music sees it: it tells a small window (the mini player: a page of its own, /static/mini.html, or a picture-in-picture window that this page draws it
// in) what is playing, and does what that window asks. The small window has no audio: this is the only page that plays. What crosses between them, and when, is in minirows.js.
import { current, cycleRepeat, next, player, previous, seek, setVolume, toggle, toggleMute, toggleShuffle } from './player.js';
import { artSrc, describe, isStation, isTrack, kindOf } from './items.js';
import { CHANNEL, POSITION_GAP_MS, SIZE, VERSION, accept, createFeed, snapshotOf } from './minirows.js';
import { mountMini } from './miniview.js';
import { setStationFavorite } from './radio.js';
import { notifyError, toast } from './state.js';
import { setFavorite } from './tracks.js';

let channel = null;
let popup = null;
let floating = null; // the picture-in-picture window, while it is open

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

const LOOK = ['data-theme', 'data-density', 'style']; // what the page says of how it looks, on <html>: the theme, the density, the accent colours

/** Draw the mini player in a picture-in-picture window that was just opened: the app's style sheets, the look of this page (and its changes while the window is open), and the player. */
function fill(win) {
  floating = win;
  const doc = win.document;
  const mirror = () => {
    for (const name of LOOK) {
      const value = document.documentElement.getAttribute(name);
      if (value === null) doc.documentElement.removeAttribute(name);
      else doc.documentElement.setAttribute(name, value);
    }
  };
  mirror();
  const watching = new MutationObserver(mirror);
  watching.observe(document.documentElement, { attributes: true, attributeFilter: LOOK });
  doc.documentElement.lang = document.documentElement.lang || 'en'; // (the player gives the window its title)
  for (const sheet of ['/static/css/app.css', '/static/css/mini.css']) {
    const link = doc.createElement('link');
    link.rel = 'stylesheet';
    link.href = sheet; // (the window's page reads an address against the address of this one)
    doc.head.append(link);
  }
  doc.body.className = 'mini-page';
  const root = doc.createElement('div');
  root.id = 'mini';
  doc.body.append(root);
  const unmount = mountMini(win, root, { pip: true });
  win.addEventListener('pagehide', () => {
    watching.disconnect();
    unmount();
    if (floating === win) floating = null;
  }, { once: true });
}

/**
 * Open the mini player, or put it away if it is open. In the desktop app it is a window of the shell's (always on top if it was kept so). In a browser that can, it is a picture-in-picture window:
 * always on top, with no address bar, only the browser's own thin strip (the way back to this tab, and close); in any other, a small pop-up window.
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
  if (floating) {
    floating.close();
    floating = null;
    return;
  }
  if (popup && !popup.closed) {
    popup.close();
    popup = null;
    return;
  }
  // A browser that can open a picture-in-picture window of a page: Chrome and Edge from 116, on a computer, at a secure address (https, or this computer's own). Looked at before anything is
  // awaited: another browser opens the pop-up below in answer to the click itself, as a blocker of pop-ups wants.
  if (window.documentPictureInPicture) {
    let opened = null;
    try {
      // (asked before anything is awaited: the browser opens one only in answer to a click or a key)
      opened = await window.documentPictureInPicture.requestWindow({ width: SIZE.start.width, height: SIZE.start.height });
    } catch {
      /* the browser would not open one (not in answer to a click, say): the pop-up below */
    }
    if (opened) {
      fill(opened);
      return;
    }
  }
  const left = Math.max(0, (window.screenX || 0) + (window.outerWidth || 0) - SIZE.start.width - 24);
  const top = Math.max(0, (window.screenY || 0) + (window.outerHeight || 0) - SIZE.start.height - 120);
  popup = window.open('/static/mini.html', 'mtk-mini', `popup=yes,width=${SIZE.start.width},height=${SIZE.start.height},left=${Math.round(left)},top=${Math.round(top)}`);
  if (!popup) toast('The browser did not open the mini player. Allow pop-up windows for this site and try again.', 'error');
  else popup.focus();
}

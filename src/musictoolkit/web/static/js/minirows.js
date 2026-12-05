// The mini player: what the window that plays the music tells the small one, what the small one asks of it, and the words and the shape of the small one. No imports, so that node can run it for the tests
// (tests/test_minirows.py).
//
// The two are pages of the same app, in two windows (or a window and a pop-up) of one browser: only the first has the audio. It sends a **snapshot** of what is playing, over a BroadcastChannel (a few
// times a second while a song plays, at once when anything else changes, and now and then when nothing does so that the other knows it is there), and the small one sends back **commands**: play
// or pause, next, a place to seek to. Everything that crosses is plain data; the small one never touches the audio.

export const CHANNEL = 'mtk-mini-v1';
export const VERSION = 1;
export const POSITION_GAP_MS = 500; // how often the place in a song is sent while it plays
export const HEARTBEAT_MS = 2000; // the player says it is there at least this often, however still everything is
export const STALE_MS = 6000; // the small window takes the player for gone when it has heard nothing for this long
export const SIZE = { min: { width: 240, height: 72 }, start: { width: 360, height: 132 } }; // of the small window (the desktop shell keeps its own copy: it cannot read this file)
export const COMMANDS = ['toggle', 'next', 'previous', 'seek', 'volume', 'mute', 'shuffle', 'repeat', 'favorite'];

const REPEATS = ['off', 'all', 'one'];
const KINDS = ['track', 'station', 'episode', 'voice'];
const round = (value, digits) => {
  const n = Number(value);
  if (!Number.isFinite(n)) return 0;
  const scale = 10 ** digits;
  return Math.round(n * scale) / scale;
};
const text = (value) => (typeof value === 'string' ? value : value == null ? '' : String(value));
const clamp = (value, low, high) => Math.min(Math.max(value, low), high);

/** What is playing when nothing is. */
export const EMPTY = Object.freeze({
  has: false, kind: 'track', title: '', subtitle: '', art: null, name: '', playing: false, loading: false, position: 0, duration: 0, volume: 0.8, muted: false, shuffle: false, repeat: 'off',
  favorite: false, canFavorite: false, canSeek: false, live: false,
});

/**
 * What the player tells the small window. `state` is the player's own (`playing`, `loading`, `position`, `duration`, `volume`, `muted`, `shuffle`, `repeat`), `item` what it is playing (null when
 * nothing), `shown` how that is described (`title`, `subtitle`, `name`), `art` the address of its picture (or null), `kind` what it is (a song, a station, an episode, the DJ's voice).
 */
export function snapshotOf({ state, item, shown, art, kind }) {
  const common = { volume: round(state.volume, 2), muted: Boolean(state.muted), shuffle: Boolean(state.shuffle), repeat: REPEATS.includes(state.repeat) ? state.repeat : 'off' };
  if (!item) return { ...EMPTY, ...common };
  const what = KINDS.includes(kind) ? kind : 'track';
  const live = what === 'station';
  return {
    has: true,
    kind: what,
    title: text(shown && shown.title),
    subtitle: text(shown && shown.subtitle),
    art: art ? text(art) : null,
    name: text(shown && shown.name),
    playing: Boolean(state.playing),
    loading: Boolean(state.loading),
    position: round(state.position, 1),
    duration: live ? 0 : round(state.duration || item.duration || 0, 1),
    ...common,
    favorite: Boolean(item.favorite),
    canFavorite: what === 'track' || what === 'station',
    canSeek: !live && what !== 'voice',
    live,
  };
}

/** A snapshot that came from another page, made safe to draw: every field is of the type it must be, whatever was sent. */
export function clean(raw) {
  const r = raw && typeof raw === 'object' ? raw : {};
  const kind = KINDS.includes(r.kind) ? r.kind : 'track';
  return {
    has: Boolean(r.has),
    kind,
    title: text(r.title),
    subtitle: text(r.subtitle),
    art: typeof r.art === 'string' && r.art.startsWith('/api/') ? r.art : null, // (only a picture of this app's own: a snapshot is not a way to ask for any address)
    name: text(r.name),
    playing: Boolean(r.playing),
    loading: Boolean(r.loading),
    position: Math.max(0, round(r.position, 1)),
    duration: Math.max(0, round(r.duration, 1)),
    volume: typeof r.volume === 'number' && Number.isFinite(r.volume) ? clamp(round(r.volume, 2), 0, 1) : EMPTY.volume,
    muted: Boolean(r.muted),
    shuffle: Boolean(r.shuffle),
    repeat: REPEATS.includes(r.repeat) ? r.repeat : 'off',
    favorite: Boolean(r.favorite),
    canFavorite: Boolean(r.canFavorite),
    canSeek: Boolean(r.canSeek),
    live: Boolean(r.live),
  };
}

const sameExceptPosition = (a, b) => Object.keys(a).every((key) => key === 'position' || a[key] === b[key]);

/**
 * What the player sends and when: at once when anything but the place in the song has changed, the place at most every `POSITION_GAP_MS`, and the same again when nothing was sent for
 * `HEARTBEAT_MS`. `send(snapshot)` does the sending; `now()` is the clock in milliseconds.
 */
export function createFeed({ send, now }) {
  let last = null;
  let sentAt = -Infinity;
  const out = (snap) => {
    last = snap;
    sentAt = now();
    send(snap);
  };
  return {
    /** The latest snapshot (the player calls this when it changes, and on a short timer). */
    offer(snap) {
      const t = now();
      const changed = !last || !sameExceptPosition(last, snap);
      const moved = last !== null && snap.position !== last.position && t - sentAt >= POSITION_GAP_MS;
      if (changed || moved) out(snap);
      else if (t - sentAt >= HEARTBEAT_MS) out(snap); // (the same but for the place, which is not worth a message of its own)
    },
    /** A small window has opened and asked: what there is, at once. */
    hello(snap) {
      out(snap);
    },
  };
}

/** The small window's picture of the player: what it was last told, when, and whether it has been told anything. */
export const BLANK = Object.freeze({ now: EMPTY, seenAt: null });

/** The small window takes in a message from the player. */
export function receive(view, message, at) {
  if (!message || typeof message !== 'object' || message.v !== VERSION) return view;
  if (message.type === 'state') return { now: clean(message.now), seenAt: at };
  if (message.type === 'bye') return BLANK;
  return view;
}

/** Has the player been silent for so long that it is gone (or has it never spoken)? */
export const isGone = (view, at) => view.seenAt === null || at - view.seenAt > STALE_MS;

/** Where the song is by now: what the player said, and how long ago, while it plays (it only says so a few times a second). */
export function positionAt(view, at) {
  const s = view.now;
  if (view.seenAt === null || !s.playing || s.loading || s.live || !s.has) return s.position;
  const gone = Math.max(0, (at - view.seenAt) / 1000);
  const place = s.position + gone;
  return round(s.duration ? Math.min(place, s.duration) : place, 1);
}

/** What the small window asks of the player: a message, or null for anything that is not one of the commands. */
export function commandMessage(cmd, value) {
  if (!COMMANDS.includes(cmd)) return null;
  if (cmd === 'seek' || cmd === 'volume') {
    const n = Number(value);
    if (value === null || value === '' || !Number.isFinite(n)) return null;
    return { v: VERSION, type: 'cmd', cmd, value: n };
  }
  return { v: VERSION, type: 'cmd', cmd };
}

/** What the player takes of a message that came from another page: a command it knows, with its value made fit, or null. */
export function accept(message) {
  if (!message || typeof message !== 'object' || message.v !== VERSION || message.type !== 'cmd' || !COMMANDS.includes(message.cmd)) return null;
  if (message.cmd === 'seek') return Number.isFinite(message.value) && message.value >= 0 ? { cmd: 'seek', value: message.value } : null;
  if (message.cmd === 'volume') return Number.isFinite(message.value) ? { cmd: 'volume', value: clamp(message.value, 0, 1) } : null;
  return { cmd: message.cmd };
}

// ------------------------------------------------------------ the shape of the small window

/**
 * How the small window lays itself out for the size it has: `micro` (a line, under 120 px high: the picture, the title and play and next), `bar` (the picture beside the title, the place in the song and the buttons),
 * `card` (the picture above all of that), and whether there is room for the volume.
 */
export function layoutFor(width, height) {
  const w = Math.round(Number(width) || 0);
  const h = Math.round(Number(height) || 0);
  if (h < 120) return { name: 'micro', volume: false }; // (a bar needs 98 px of room inside the window for its three rows)
  if (h < 230 || w >= h * 1.6) return { name: 'bar', volume: w >= 480 };
  return { name: 'card', volume: h >= 420 };
}

// ------------------------------------------------------------ words

const pad = (n) => String(n).padStart(2, '0');

/** A time as `m:ss` (`h:mm:ss` from an hour). */
export function timeLabel(seconds) {
  const total = Math.max(0, Math.floor(Number(seconds) || 0));
  const h = Math.floor(total / 3600);
  const m = Math.floor((total % 3600) / 60);
  const s = total % 60;
  return h ? `${h}:${pad(m)}:${pad(s)}` : `${m}:${pad(s)}`;
}

/** What the picture says to someone who cannot see it, and the title of the window. */
export function titleLine(now) {
  if (!now.has) return 'Nothing playing';
  return now.subtitle ? `${now.title} · ${now.subtitle}` : now.title;
}

/** The title of the window in the taskbar: what is playing (with a mark that says whether it plays), and the app. */
export function windowTitle(now) {
  if (!now.has) return 'Music Toolkit';
  return `${now.playing ? '▶' : '❚❚'} ${titleLine(now)} · Music Toolkit`;
}

export const playLabel = (now) => (now.playing ? 'Pause' : 'Play');
export const shuffleLabel = (now) => (now.shuffle ? 'Shuffle: on' : 'Shuffle: off');
export const repeatLabel = (now) => `Repeat: ${now.repeat}`;
export const favoriteLabel = (now) => (now.favorite ? 'Remove from favorites' : 'Add to favorites');
export const muteLabel = (now) => (now.muted ? 'Unmute' : 'Mute');
export const pinLabel = (pinned) => (pinned ? 'Stop keeping this window on top' : 'Keep this window on top');
export const volumeText = (now) => (now.muted ? 'Muted' : `${Math.round(now.volume * 100)} percent`);

/** How far into the song, for the slider's `aria-valuetext`. */
export const seekText = (position, duration) => `${timeLabel(position)} of ${timeLabel(duration)}`;

/** The share of the song that has played, as a number from 0 to 100 (0 for a station and for a song with no length). */
export function percent(position, duration) {
  const d = Number(duration);
  const at = Number(position);
  if (!(d > 0) || !Number.isFinite(at)) return 0;
  return clamp((at / d) * 100, 0, 100);
}

/** What the small window says when there is nothing to show: nothing playing, or no player to hear from. */
export function idleLine(gone) {
  return gone ? 'Waiting for Music Toolkit to answer…' : 'Nothing playing';
}

export const idleHelp = (gone) => (gone ? 'The window that plays the music is closed or not answering. Open Music Toolkit and play something.' : 'Play something in Music Toolkit and it shows here.');

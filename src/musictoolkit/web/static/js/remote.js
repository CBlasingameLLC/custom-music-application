// The remote. Every open copy of the app is a *speaker*: every few seconds it tells the server what it is playing
// (`PUT /api/remote/speakers/{id}`) and does what it is told in the answer (pause, next, play these songs...). Any copy
// can also be the *remote* of another: it lists the speakers and leaves commands for one of them.
//
// A speaker's id is kept per tab (two tabs of one browser are two speakers); its name and whether it takes orders from
// other devices are kept per browser, and set in Settings.
import { api, createStore } from './lib.js';
import { isTrack, kindOf } from './items.js';
import { current, cycleRepeat, next, pause, player, playQueue, previous, resume, seek, setVolume, toggle, toggleShuffle } from './player.js';
import { toast } from './state.js';

const ID_KEY = 'mtk.speaker.id';
const NAME_KEY = 'mtk.speaker.name';
const CONTROL_KEY = 'mtk.speaker.controllable';
const FIRST_EVERY = 5; // seconds, until the server says otherwise
const UPCOMING = 6;
const QUEUE_SENT = 500; // (the server takes no more)

const read = (storage, key) => { try { return storage.getItem(key); } catch { return null; } };
const write = (storage, key, value) => { try { storage.setItem(key, value); } catch { /* private mode: kept for this page only */ } };

/** What kind of device this is, from what the browser says of itself (only to choose an icon and a name). */
export function deviceKind(agent = navigator.userAgent, desktopApp = Boolean(window.mtk)) {
  if (desktopApp) return 'desktop-app';
  if (/iPad/.test(agent) || (/Macintosh/.test(agent) && navigator.maxTouchPoints > 1)) return 'tablet';
  if (/iPhone|iPod/.test(agent) || (/Android/.test(agent) && /Mobile/.test(agent))) return 'phone';
  if (/Android/.test(agent)) return 'tablet';
  if (/SMART-TV|SmartTV|Tizen|Web0S|AppleTV|CrKey/i.test(agent)) return 'tv';
  return 'computer';
}

/** A name to start with, until one is given in Settings: "iPhone", "Windows app", "Mac (Safari)". */
export function defaultName(agent = navigator.userAgent, desktopApp = Boolean(window.mtk)) {
  if (desktopApp) return 'Windows app';
  for (const [pattern, device] of [[/iPhone/, 'iPhone'], [/iPad/, 'iPad'], [/Android/, 'Android'], [/CrOS/, 'Chromebook'], [/Windows/, 'Windows'], [/Macintosh/, 'Mac'], [/Linux/, 'Linux']]) {
    if (!pattern.test(agent)) continue;
    if (device === 'iPhone' || device === 'iPad') return device;
    const browser = /Edg\//.test(agent) ? 'Edge' : /Firefox\//.test(agent) ? 'Firefox' : /Chrome\//.test(agent) ? 'Chrome' : /Safari\//.test(agent) ? 'Safari' : '';
    return browser ? `${device} (${browser})` : device;
  }
  return 'This device';
}

function speakerId() {
  let id = read(sessionStorage, ID_KEY);
  if (!id || !/^[A-Za-z0-9_-]{8,64}$/.test(id)) {
    const bytes = crypto.getRandomValues(new Uint8Array(12));
    id = Array.from(bytes, (b) => b.toString(16).padStart(2, '0')).join('');
    write(sessionStorage, ID_KEY, id);
  }
  return id;
}

export const speaker = createStore({
  id: '',
  name: read(localStorage, NAME_KEY) || defaultName(),
  controllable: read(localStorage, CONTROL_KEY) !== 'no',
  on: false, // reporting (the server answered)
  taken: [], // commands done since the last report
});

export function setSpeakerName(name) {
  const clean = String(name || '').trim().slice(0, 60);
  write(localStorage, NAME_KEY, clean);
  speaker.set({ name: clean || defaultName() });
  report();
}

export function setControllable(on) {
  write(localStorage, CONTROL_KEY, on ? 'yes' : 'no');
  speaker.set({ controllable: Boolean(on) });
  report();
}

const describe = (item) => (item ? {
  kind: kindOf(item),
  track_id: isTrack(item) ? item.id : null,
  title: String(item.title || item.name || '').slice(0, 200),
  artist: String(item.artist || item.podcast || '').slice(0, 200),
  album: String(item.album || '').slice(0, 200),
} : null);

/** What this speaker is playing, as the server keeps it. `queue`: the songs from the one playing on, in playing order, so that another device can take the music over. */
export function stateOf(s = player.get()) {
  const ahead = s.order.slice(Math.max(s.pos, 0)).map((index) => s.items[index]);
  return {
    item: describe(current(s)),
    playing: Boolean(s.playing),
    position: Math.max(0, Number(s.position) || 0),
    duration: Math.max(0, Number(s.duration) || 0),
    volume: Math.min(Math.max(Number(s.volume) || 0, 0), 1),
    muted: Boolean(s.muted),
    shuffle: Boolean(s.shuffle),
    repeat: s.repeat,
    source: String(s.source || '').slice(0, 200),
    upcoming: ahead.slice(1, UPCOMING + 1).map(describe),
    queue: ahead.filter((item) => isTrack(item)).slice(0, QUEUE_SENT).map((item) => item.id),
  };
}

/** Do what another device asked. Returns nothing; a command that cannot be done is let go (the remote sees what is playing, so it sees that nothing happened). */
export async function obey(command) {
  switch (command.action) {
    case 'play': return resume();
    case 'pause': case 'stop': return pause();
    case 'toggle': return toggle();
    case 'next': return next();
    case 'previous': return previous();
    case 'seek': return seek(command.position);
    case 'volume': return setVolume(command.volume);
    case 'shuffle': if (player.get().shuffle !== command.shuffle) toggleShuffle(); return undefined;
    case 'repeat': for (let guard = 0; guard < 3 && player.get().repeat !== command.repeat; guard += 1) cycleRepeat(); return undefined;
    case 'play_tracks': {
      const { items } = await api('/tracks/by-ids', { method: 'POST', body: { ids: command.track_ids } });
      const byId = new Map(items.map((t) => [t.id, t]));
      const ordered = command.track_ids.map((id) => byId.get(id)).filter(Boolean);
      const first = byId.get(command.track_ids[command.start]);
      if (!ordered.length) return undefined;
      await playQueue(ordered, first ? ordered.indexOf(first) : 0, { shuffle: false, source: command.source || 'From another device' });
      if (first && command.at > 0) seek(command.at);
      return undefined;
    }
    default: return undefined;
  }
}

let timer = 0;
let reporting = false;

/** Tell the server what is playing, and do what came back. */
export async function report() {
  const { id, name, controllable, taken } = speaker.get();
  if (!id || reporting) return;
  reporting = true;
  clearTimeout(timer);
  let every = FIRST_EVERY;
  try {
    const answer = await api(`/remote/speakers/${id}`, { method: 'PUT', body: { name, kind: deviceKind(), controllable, state: { ...stateOf(), taken } } });
    speaker.set({ on: true, taken: [] });
    every = answer.every || FIRST_EVERY;
    const done = [];
    for (const command of answer.commands || []) {
      try {
        await obey(command);
      } catch (error) {
        toast(`Another device asked for something that could not be done here: ${error.message}`, 'error');
      }
      done.push(command.id);
    }
    if (done.length) {
      speaker.set({ taken: done.slice(-50) });
      every = 0.3; // (say at once what that did, so the remote sees it)
    }
  } catch {
    speaker.set({ on: false });
  } finally {
    reporting = false;
    timer = setTimeout(report, every * 1000);
  }
}

/** Start being a speaker (the app does this when it opens). */
export function startSpeaker() {
  if (speaker.get().id) return;
  speaker.set({ id: speakerId() });
  window.addEventListener('pagehide', () => {
    try {
      fetch(`/api/remote/speakers/${speaker.get().id}`, { method: 'DELETE', keepalive: true });
    } catch { /* closing anyway */ }
  });
  report();
}

// ------------------------------------------------------------ being a remote

/** The other speakers (not this one), the most recently heard first. */
export async function otherSpeakers() {
  const { items } = await api('/remote/speakers');
  return items.filter((s) => s.id !== speaker.get().id);
}

export const send = (speakerId, command) => api(`/remote/speakers/${speakerId}/commands`, { method: 'POST', body: command });

/** Move what this device is playing to another speaker, from where it is, and pause here. */
export async function moveTo(target) {
  const s = player.get();
  const state = stateOf(s);
  if (!state.queue.length) throw new Error('Nothing that can be moved is playing here (only songs from the library can be)');
  const playingSong = isTrack(current(s));
  await send(target.id, { action: 'play_tracks', track_ids: state.queue, start: 0, at: playingSong ? state.position : 0, source: `From ${speaker.get().name}` });
  pause();
}

/** Bring what another speaker is playing here, from where it is, and pause it there. */
export async function bringHere(source) {
  const { queue, position, item } = source.state;
  if (!queue?.length) throw new Error(`Nothing that can be moved is playing on ${source.name} (only songs from the library can be)`);
  await obey({ action: 'play_tracks', track_ids: queue, start: 0, at: item?.track_id === queue[0] ? position : 0, source: `From ${source.name}` });
  await send(source.id, { action: 'pause' }).catch(() => {});
}

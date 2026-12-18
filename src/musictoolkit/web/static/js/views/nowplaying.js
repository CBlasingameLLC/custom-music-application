// Now Playing: big cover, synced lyrics, the queue, and the sound controls.
import { api, fmt, Fragment, html, prefersReducedMotion, revealWithin, scrollBehavior, useAsync, useEffect, useLayoutEffect, useMemo, useRef, useState, useStore } from '../lib.js';
import { Icon } from '../icons.js';
import { Button, Cover, Empty, IconButton, TabPanel, Tabs } from '../components.js';
import { confirmDialog, promptText } from '../dialogs.js';
import { clearQueue, current, EQ_BANDS, EQ_PRESETS, getAnalyser, jumpTo, MAX_CROSSFADE, moveInQueue, PLAIN, player, removeFromQueue, seek, setCrossfade, setEq, setGapless, setNormalize, setSleepTimer } from '../player.js';
import { describe, isEpisode, isStation, isTrack, isVoice, itemKey } from '../items.js';
import { enc, go, href, layout, loadPlaylists, notifyError, toast } from '../state.js';
import { Heart, Seek, Transport } from './transport.js';
import { DjSwitch, WhyLine } from './dj.js';
import { JamBy, JamChip } from './jam.js';

// ------------------------------------------------------------ queue

export function QueueList() {
  const { items, order, pos, playing, source, liveTitle } = useStore(player);
  const dragFrom = useRef(null);
  const [dropAt, setDropAt] = useState(null);
  const currentRow = useRef();
  const rowsBox = useRef();
  const keyboardAt = useRef(null); // where in the queue a song was just moved to with the keyboard: its button gets the keyboard back
  useEffect(() => revealWithin(currentRow.current?.closest('.np-page, .tab-body'), currentRow.current), [pos, items.length]);
  useLayoutEffect(() => { // the rows are redrawn when the order changes, and the one that had the keyboard is a new element: find the song again
    if (keyboardAt.current === null) return;
    rowsBox.current?.querySelectorAll('.qrow')[keyboardAt.current]?.querySelector('.qplay')?.focus();
    keyboardAt.current = null;
  }, [order]);

  // Alt+Up and Alt+Down on a song's controls move it up or down the queue: the keyboard's way of dragging.
  function moveWithKeys(event, orderIndex) {
    const to = orderIndex + (event.key === 'ArrowDown' ? 1 : -1);
    if (!event.altKey || (event.key !== 'ArrowDown' && event.key !== 'ArrowUp') || to < 0 || to >= order.length) return;
    event.preventDefault();
    keyboardAt.current = to;
    moveInQueue(orderIndex, to);
  }

  if (!order.length) {
    return html`<${Empty} icon="queue" title="The queue is empty">Play something, or add songs with “Add to queue”.<//>`;
  }

  // Only songs can be saved as a playlist: stations and episodes are left out. The DJ's few words are in the queue but are not counted: nobody queued them.
  const counted = order.filter((i) => !isVoice(items[i]));
  const songs = counted.map((i) => items[i]).filter(isTrack);
  const noun = songs.length === counted.length ? 'song' : 'item';

  async function saveAsPlaylist() {
    const name = await promptText({ title: 'Save queue as playlist', label: 'Name', value: source ? source.replace(/^[^:]+: /, '') : '', confirm: 'Save' });
    if (!name) return;
    try {
      const playlist = await api('/playlists', { method: 'POST', body: { name, track_ids: songs.map((t) => t.id) } });
      toast(`Saved ${fmt.plural(songs.length, 'song')} as "${playlist.name}"`, 'success');
      loadPlaylists();
      go(`/playlist/${playlist.id}`);
    } catch (error) { notifyError(error); }
  }

  const row = (orderIndex) => {
    const track = items[order[orderIndex]]; // a song, a station or an episode
    const shown = describe(track, orderIndex === pos ? liveTitle : '');
    const isCurrent = orderIndex === pos;
    return html`<div class="qrow ${isCurrent ? 'current' : ''} ${orderIndex < pos ? 'played' : ''} ${dropAt === orderIndex ? 'drop-before' : ''}" key=${orderIndex + ':' + itemKey(track)}
      ref=${isCurrent ? currentRow : null} draggable="true" onKeyDown=${(e) => moveWithKeys(e, orderIndex)}
      onDragStart=${(e) => { dragFrom.current = orderIndex; e.dataTransfer.effectAllowed = 'move'; e.dataTransfer.setData('text/plain', String(orderIndex)); }}
      onDragOver=${(e) => { e.preventDefault(); setDropAt(orderIndex); }}
      onDragEnd=${() => { dragFrom.current = null; setDropAt(null); }}
      onDrop=${(e) => { e.preventDefault(); const from = dragFrom.current; dragFrom.current = null; setDropAt(null); if (from !== null) moveInQueue(from, orderIndex); }}
      onDblClick=${() => jumpTo(orderIndex)}>
      <span class="qgrip"><${Icon} name="grip" size=${14} /></span>
      <button class="qplay" aria-label="Play ${shown.title}" onClick=${() => jumpTo(orderIndex)}>
        <${Cover} item=${track} name=${shown.name} size=40 />
        <span class="qplay-overlay">${isCurrent && playing ? html`<span class="eq-bars"><i></i><i></i><i></i></span>` : html`<${Icon} name="play" size=${15} />`}</span>
      </button>
      <div class="qtext"><span class="t1">${shown.title}</span><span class="t2">${shown.subtitle}</span>${track.dj?.why && orderIndex >= pos && html`<span class="t3">${track.dj.why}</span>`}${track.jam?.by && orderIndex >= pos && html`<span class="t3 t-jam">Added by ${track.jam.by}</span>`}${track.smart?.why && orderIndex >= pos && html`<span class="t3 t-smart">${track.smart.why}</span>`}</div>
      <span class="qtime">${shown.live ? 'LIVE' : track.duration ? fmt.time(track.duration) : ''}</span>
      <button class="icon-btn" aria-label="Remove from queue" onClick=${() => removeFromQueue(orderIndex)}><${Icon} name="x" size=${15} /></button>
    </div>`;
  };

  const upcoming = order.slice(pos + 1).filter((i) => !isVoice(items[i])).length;
  return html`<div class="queue">
    <div class="queue-head">
      <span class="subtle">${source ? `Playing from ${source}` : 'Queue'} · ${fmt.plural(counted.length, noun)}${upcoming > 0 ? `, ${upcoming} up next` : null}</span>
      <${DjSwitch} />
      <${JamChip} />
      <span class="spacer"></span>
      ${songs.length > 0 && html`<button class="chip-btn" onClick=${saveAsPlaylist}><${Icon} name="plus" size=${14} /> Save as playlist</button>`}
      <button class="chip-btn" onClick=${async () => (counted.length < 5 || (await confirmDialog({ title: 'Clear the queue', message: `Remove all ${fmt.plural(counted.length, noun)} from the queue?`, confirm: 'Clear', danger: true }))) && clearQueue()}><${Icon} name="trash" size=${14} /> Clear</button>
    </div>
    <div class="queue-rows" ref=${rowsBox}>${order.map((_, i) => row(i))}</div>
  </div>`;
}

// ------------------------------------------------------------ lyrics

function activeLine(lines, position) {
  let lo = 0;
  let hi = lines.length - 1;
  let found = -1;
  while (lo <= hi) {
    const mid = (lo + hi) >> 1;
    if (lines[mid].t <= position + 0.15) { found = mid; lo = mid + 1; } else hi = mid - 1;
  }
  return found;
}

function LyricsCredit() {
  return html`<p class="lyrics-credit subtle"><${Icon} name="info" size=${13} /> Lyrics from <a href="https://lrclib.net" target="_blank" rel="noopener noreferrer">LRCLIB</a>. They are kept inside the app, not in your music folder.</p>`;
}

/** Where in the box the sung line is kept: a little above the middle, where the eyes look for it. */
const SUNG_AT = 0.4;
/** How long after the last touch the lyrics take up the music again. */
const FOLLOW_AGAIN_AFTER = 4000;

/**
 * Timed lyrics. The line that is sung is kept at one place in the box as the music goes on; the box scrolls, never the page. A person who touches or scrolls the lyrics is not
 * fought: they stay where they were put, with a button to go back to the line that is sung, and they follow the music again by themselves a few seconds after the last touch.
 * It is drawn again only when the line changes (not at every tick of the music).
 */
function SyncedLyrics({ lines }) {
  const linesRef = useRef(lines);
  linesRef.current = lines;
  const active = useStore(player, (s) => activeLine(linesRef.current, s.position));
  const box = useRef();
  const [following, setFollowing] = useState(true);
  const ours = useRef(0); // until when a scroll of the box is the page's own (a smooth scroll takes a while to end)
  const again = useRef(0);
  const opened = useRef(true);

  function goTo(index, now) {
    const el = box.current;
    const line = el?.children[index];
    if (!el || !line) return;
    const top = Math.max(0, line.offsetTop - el.clientHeight * SUNG_AT + line.offsetHeight / 2);
    const far = Math.abs(top - el.scrollTop) > el.clientHeight * 2; // (a long way, or the first sight of the lyrics: no journey to watch)
    ours.current = Date.now() + 900;
    el.scrollTo({ top, behavior: now || far ? 'auto' : scrollBehavior() });
  }

  useEffect(() => {
    if (!following || active < 0) return;
    goTo(active, opened.current);
    opened.current = false;
  }, [active, following]);

  useEffect(() => () => clearTimeout(again.current), []);

  /** The person is at the lyrics: they are left alone until a few seconds after the last thing they did. */
  function touched() {
    setFollowing(false);
    clearTimeout(again.current);
    again.current = setTimeout(() => setFollowing(true), FOLLOW_AGAIN_AFTER);
  }

  return html`<div class="lyrics-wrap">
    <div class="lyrics synced" ref=${box} tabIndex="0" role="region" aria-label="Lyrics"
      onTouchStart=${touched} onTouchMove=${touched} onWheel=${touched} onKeyDown=${touched}
      onScroll=${() => { if (Date.now() > ours.current) touched(); }}>
      ${lines.map((line, i) => html`<p class="${i === active ? 'active' : i < active ? 'past' : ''}" onClick=${() => { seek(line.t); clearTimeout(again.current); setFollowing(true); }}>${line.text || '♪'}</p>`)}
    </div>
    ${!following && html`<button type="button" class="lyrics-follow" onClick=${() => { clearTimeout(again.current); setFollowing(true); }}><${Icon} name="mic" size=${14} /> Back to the current line</button>`}
  </div>`;
}

/** The lyrics tab. The file's own lyrics come first; failing those, lrclib.net if the person allows it (or presses Look up). */
function Lyrics({ track }) {
  const { data: loaded, loading } = useAsync(() => api(`/tracks/${track.id}/lyrics`), [track.id]);
  const [looked, setLooked] = useState(null); // the answer to pressing Look up, for this song
  const [looking, setLooking] = useState(false);
  const data = looked?.id === track.id ? looked.answer : loaded;
  const synced = data?.synced;

  async function lookUp() {
    setLooking(true);
    try {
      setLooked({ id: track.id, answer: await api(`/tracks/${track.id}/lyrics/lookup`, { method: 'POST' }) });
    } catch (error) {
      notifyError(error);
    } finally {
      setLooking(false);
    }
  }

  if (loading && !data) return html`<p class="subtle pad">Looking for lyrics…</p>`;
  const credit = data?.source === 'lrclib' ? html`<${LyricsCredit} />` : null;
  if (synced) return html`<${Fragment}><${SyncedLyrics} key=${track.id} lines=${synced} />${credit}<//>`;
  if (data?.plain) return html`<${Fragment}><div class="lyrics plain" tabIndex="0" role="region" aria-label="Lyrics"><pre>${data.plain}</pre></div>${credit}<//>`;
  if (data?.instrumental) {
    return html`<${Empty} icon="music" title="Instrumental"><p>LRCLIB lists this song as an instrumental, so there are no lyrics to show.</p><${LyricsCredit} /><//>`;
  }
  const lookButton = (label) => html`<${Button} icon="globe" disabled=${looking} onClick=${lookUp}>${looking ? 'Looking…' : label}<//>`;
  const fileHelp = html`<p>Lyrics are read from the file's tags, or from a <code>.lrc</code> file with the same name next to it (that is how timed, scrolling lyrics work).</p>`;
  if (data?.online === 'none') {
    return html`<${Empty} icon="mic" title="No lyrics for this song">${fileHelp}<p>LRCLIB does not have this one either.</p>${lookButton('Ask again')}<//>`;
  }
  if (data?.online === 'unreachable') {
    return html`<${Empty} icon="alert" title="Could not reach LRCLIB"><p>${data.message}</p>${lookButton('Try again')}<//>`;
  }
  return html`<${Empty} icon="mic" title="No lyrics for this song">${fileHelp}
    <p>You can look this song up on <a href="https://lrclib.net" target="_blank" rel="noopener noreferrer">lrclib.net</a> (it sends the artist, title, album and length), or turn on automatic lookups in <a href=${href('/settings')}>Settings</a>.</p>
    ${lookButton('Look up lyrics online')}
  <//>`;
}

// ------------------------------------------------------------ visualizer

function Visualizer() {
  const canvas = useRef();
  const playing = useStore(player, (s) => s.playing);
  const { phone } = useStore(layout);
  const still = prefersReducedMotion() || PLAIN || phone; // a picture that moves all the time is not for someone who asked for less motion (an iPhone has no graph to draw it from, and a phone has the room for the controls instead)
  useEffect(() => {
    const el = canvas.current;
    if (!el || still) return undefined;
    const ctx2d = el.getContext('2d');
    const analyser = getAnalyser();
    const data = new Uint8Array(analyser.frequencyBinCount);
    let frame;
    const bars = 56;
    const draw = () => {
      const dpr = window.devicePixelRatio || 1;
      const { clientWidth: w, clientHeight: h } = el;
      if (el.width !== w * dpr) { el.width = w * dpr; el.height = h * dpr; }
      ctx2d.setTransform(dpr, 0, 0, dpr, 0, 0);
      ctx2d.clearRect(0, 0, w, h);
      analyser.getByteFrequencyData(data);
      const gap = 3;
      const barWidth = (w - gap * (bars - 1)) / bars;
      if (barWidth < 1 || h < 1) { // not laid out yet, or squeezed to nothing: there is no room for bars (a negative radius would throw)
        frame = requestAnimationFrame(draw);
        return;
      }
      const style = getComputedStyle(document.documentElement);
      const gradient = ctx2d.createLinearGradient(0, h, 0, 0);
      gradient.addColorStop(0, style.getPropertyValue('--accent-strong').trim() || '#666dff');
      gradient.addColorStop(1, style.getPropertyValue('--accent-2').trim() || '#c07bff');
      ctx2d.fillStyle = gradient;
      for (let i = 0; i < bars; i++) {
        // log-spaced bins so bass doesn't hog the whole display
        const start = Math.floor(Math.pow(i / bars, 2.2) * data.length * 0.75);
        const end = Math.max(start + 1, Math.floor(Math.pow((i + 1) / bars, 2.2) * data.length * 0.75));
        let peak = 0;
        for (let j = start; j < end; j++) peak = Math.max(peak, data[j]);
        const barHeight = Math.max(3, (peak / 255) * h);
        const x = i * (barWidth + gap);
        const radius = Math.min(barWidth / 2, 4);
        ctx2d.beginPath();
        ctx2d.roundRect(x, h - barHeight, barWidth, barHeight, [radius, radius, 0, 0]);
        ctx2d.fill();
      }
      frame = requestAnimationFrame(draw);
    };
    draw();
    return () => cancelAnimationFrame(frame);
  }, [playing, still]);
  return still ? null : html`<canvas class="visualizer" ref=${canvas} aria-hidden="true"></canvas>`;
}

// ------------------------------------------------------------ sound controls

function SoundPanel() {
  // One value each: the whole player changes four times a second while a song plays, and none of this does.
  const eq = useStore(player, (s) => s.eq);
  const normalize = useStore(player, (s) => s.normalize);
  const sleepAt = useStore(player, (s) => s.sleepAt);
  const crossfade = useStore(player, (s) => s.crossfade);
  const gapless = useStore(player, (s) => s.gapless);
  const [remaining, setRemaining] = useState('');
  useEffect(() => {
    if (!sleepAt) return setRemaining('');
    const tick = () => setRemaining(fmt.time(Math.max(0, (sleepAt - Date.now()) / 1000)));
    tick();
    const id = setInterval(tick, 1000);
    return () => clearInterval(id);
  }, [sleepAt]);
  const labels = EQ_BANDS.map((f) => (f >= 1000 ? `${f / 1000}k` : f));
  const preset = Object.keys(EQ_PRESETS).find((name) => EQ_PRESETS[name].every((g, i) => g === eq.gains[i])) || 'Custom';

  return html`<div class="sound">
    ${PLAIN ? html`<${Fragment}>
      <h2>Sound</h2>
      <p class="subtle">On an iPhone or an iPad the volume is set with the device's own buttons. The equalizer, loudness levelling, gapless joins and crossfade are not offered there: they are what would stop the music when the screen locks.</p>
    <//>` : html`<${Fragment}>
      <h2>Equalizer</h2>
      <div class="sound-row">
        <label class="switch"><input type="checkbox" checked=${eq.enabled} onChange=${(e) => setEq({ enabled: e.target.checked })} /><span>On</span></label>
        <select value=${preset} aria-label="Equalizer preset" onChange=${(e) => EQ_PRESETS[e.target.value] && setEq({ preset: e.target.value, enabled: true })}>
          ${[...Object.keys(EQ_PRESETS), 'Custom'].map((name) => html`<option value=${name}>${name}</option>`)}
        </select>
      </div>
      <div class="eq ${eq.enabled ? '' : 'off'}">
        ${EQ_BANDS.map((f, i) => html`<label class="eq-band">
          <span class="db">${eq.gains[i] > 0 ? '+' : ''}${eq.gains[i]}</span>
          <input type="range" min="-12" max="12" step="1" value=${eq.gains[i]} aria-label="${labels[i]} Hz"
            onInput=${(e) => { const gains = eq.gains.slice(); gains[i] = Number(e.target.value); setEq({ gains, enabled: true, preset: 'Custom' }); }} />
          <span class="hz">${labels[i]}</span>
        </label>`)}
      </div>
      <h2>Volume</h2>
      <label class="switch"><input type="checkbox" checked=${normalize} onChange=${(e) => setNormalize(e.target.checked)} />
        <span>Even out loudness between songs (ReplayGain)</span></label>
      <p class="subtle">Uses the loudness tags stored in your files. Songs without them play unchanged.</p>
      <h2>Between songs</h2>
      <label class="switch"><input type="checkbox" checked=${gapless || crossfade > 0} disabled=${crossfade > 0} onChange=${(e) => setGapless(e.target.checked)} />
        <span>Gapless playback</span></label>
      <p class="subtle">Starts the next song just as the last one ends, with no silence between them: live albums, mixes and classical music run on unbroken.</p>
      <label class="slider-row"><span>Crossfade</span>
        <input type="range" min="0" max=${MAX_CROSSFADE} step="1" value=${crossfade} aria-label="Crossfade length in seconds" aria-valuetext=${crossfade ? `${crossfade} seconds` : 'Off'}
          onInput=${(e) => setCrossfade(Number(e.target.value))} />
        <output>${crossfade ? `${crossfade} s` : 'Off'}</output></label>
      <p class="subtle">Fades the end of a song into the start of the next. Short songs get a shorter blend, and skipping with Next or a click is always instant.</p>
    <//>`}
    <h2>Sleep timer</h2>
    <div class="sound-row">
      <select value=${sleepAt ? 'on' : 'off'} aria-label="Sleep timer" onChange=${(e) => setSleepTimer(e.target.value === 'off' ? 0 : Number(e.target.value))}>
        <option value="off">${sleepAt ? `Stopping in ${remaining}` : 'Off'}</option>
        ${[15, 30, 45, 60, 90].map((m) => html`<option value=${m}>Stop after ${m} minutes</option>`)}
      </select>
      ${sleepAt && html`<${Button} small onClick=${() => setSleepTimer(0)}>Cancel<//>`}
    </div>
  </div>`;
}

// ------------------------------------------------------------ the view

const TAB_LYRICS = { id: 'lyrics', label: 'Lyrics', icon: 'mic' };
const TAB_ABOUT = { id: 'about', label: 'About', icon: 'info' };
const TAB_QUEUE = { id: 'queue', label: 'Up next', icon: 'queue' };
const TAB_SOUND = { id: 'sound', label: 'Sound', icon: 'sliders' };

/** What the feed says about the episode that is playing. */
function EpisodeNotes({ episode }) {
  const facts = [fmt.date(episode.published_at), fmt.length(episode.duration)].filter(Boolean).join(' · ');
  return html`<div class="notes" tabIndex="0" role="region" aria-label="About this episode">
    ${facts ? html`<p class="subtle">${facts}</p>` : null}
    <p class="plain-notes">${episode.description || 'The podcast gave no notes for this episode.'}</p>
    <p><a href=${href(`/podcast/${episode.podcast_id}`)}>More from ${episode.podcast_title}</a></p>
  </div>`;
}

/** On a phone the player's own page has the seek bar and the buttons, because the small player is not shown there (see main.js). */
function PhoneControls({ track }) {
  const s = useStore(player);
  return html`<div class="np-controls"><${Seek} track=${track} /><${Transport} s=${s} track=${track} big /></div>`;
}

/** The same seek bar and buttons, smaller, under the lyrics and the notes: the music stays in the hand while they are read. */
function CompactControls({ track }) {
  const s = useStore(player);
  return html`<div class="np-controls compact"><${Seek} track=${track} /><${Transport} s=${s} track=${track} /></div>`;
}

/** The words about what is playing: the same on the page of a computer and on the player's page of a phone. */
/** A song that Smart Shuffle mixed into a playlist: why it is there, and a button that adds it to the playlist. */
function SmartLine({ track }) {
  const [added, setAdded] = useState(null); // (the song that was added: another song starts with the button again)
  if (!isTrack(track) || !track.smart?.why) return null;
  async function add() {
    try {
      await api(`/playlists/${track.smart.playlist}/tracks`, { method: 'POST', body: { ids: [track.id] } });
      setAdded(track.id);
      toast(`Added “${track.title}” to ${track.smart.name}`, 'success');
    } catch (error) {
      notifyError(error);
    }
  }
  return html`<p class="np-why np-smart"><${Icon} name="sparkles" size=${14} /><span>${track.smart.why}</span>
    ${added === track.id ? html`<span class="subtle">Added</span>` : html`<${Button} small icon="plus" onClick=${add}>Add to playlist<//>`}</p>`;
}

function NowPlayingMeta({ track, shown, liveTitle, phone }) {
  return html`<div class="np-meta">
    <div class="np-title-row"><h1>${shown.title}</h1>${phone && html`<${Heart} item=${track} />`}</div>
    ${isTrack(track)
      ? html`<p><a href=${href(`/artist/${enc(track.album_artist || track.artist)}`)}>${track.artist}</a> · <a href=${href(`/album/${track.album_key}`)}>${track.album}</a></p>`
      : isStation(track)
        ? html`<p><span class="live-badge">LIVE</span> <a href=${href('/radio')}>${liveTitle ? track.name : 'Live radio'}</a>${liveTitle || !track.country ? null : ` · ${track.country}`}</p>`
        : isVoice(track)
          ? html`<p class="np-said">${track.text}</p>`
          : html`<p><a href=${href(`/podcast/${track.podcast_id}`)}>${track.podcast_title}</a>${track.published_at ? ` · ${fmt.date(track.published_at)}` : ''}</p>`}
    <${WhyLine} track=${track} />
    <${SmartLine} track=${track} />
    <${JamBy} track=${track} />
  </div>`;
}

/** A small picture and the name of what is playing, at the top of the pages that are not the player's. */
function NowPlayingHead({ track, shown }) {
  return html`<div class="np-head">
    <span class="np-head-art"><${Cover} item=${track} name=${shown.name} size=96 /></span>
    <span class="np-head-text"><span class="t1">${shown.title}</span><span class="t2">${shown.subtitle}</span></span>
  </div>`;
}

const PAGE_PLAYER = { id: 'player', label: 'Player', icon: 'music' };

function PhonePage({ id, track, shown, liveTitle }) {
  if (id === 'player') {
    return html`<${Fragment}>
      ${isTrack(track)
        ? html`<${Cover} albumKey=${track.album_key} name=${track.album} size=480 class="np-art" />`
        : html`<${Cover} item=${track} name=${shown.name} size=480 class="np-art" />`}
      <${NowPlayingMeta} track=${track} shown=${shown} liveTitle=${liveTitle} phone />
      <${PhoneControls} track=${track} />
    <//>`;
  }
  if (id === 'lyrics') return html`<${Fragment}><${NowPlayingHead} track=${track} shown=${shown} /><div class="np-body"><${Lyrics} track=${track} /></div><${CompactControls} track=${track} /><//>`;
  if (id === 'about') return html`<${Fragment}><${NowPlayingHead} track=${track} shown=${shown} /><div class="np-body"><${EpisodeNotes} episode=${track} /></div><${CompactControls} track=${track} /><//>`;
  if (id === 'queue') return html`<${QueueList} />`;
  return html`<${SoundPanel} />`;
}

/**
 * Now Playing on a phone is not one long page to scroll but a row of pages that snap, one screen each: the player (the cover and the controls), the lyrics (or the notes of an
 * episode), what is next, and the sound. A swipe, or a tap on a tab, goes from one to the next and stops on it; each page scrolls up and down by itself where it has to, and the
 * page of the app never moves.
 */
function PhoneNowPlaying({ track, shown, liveTitle, tabs }) {
  const pages = [PAGE_PLAYER, ...tabs];
  const pager = useRef();
  const [wanted, setWanted] = useState('player');
  const [seen, setSeen] = useState(() => new Set(['player']));
  const heading = useRef(''); // the page that a tap is taking the pager to, until it has got there
  const timer = useRef(0);
  const frame = useRef(0);
  const selected = pages.some((p) => p.id === wanted) ? wanted : 'player';
  const at = pages.findIndex((p) => p.id === selected);
  const where = useRef(at);
  const ids = useRef([]);
  where.current = at;
  ids.current = pages.map((p) => p.id);

  function goTo(id) {
    const el = pager.current;
    const i = ids.current.indexOf(id);
    if (!el || i < 0) return;
    heading.current = id;
    clearTimeout(timer.current);
    timer.current = setTimeout(() => { heading.current = ''; }, 1000);
    setWanted(id);
    el.scrollTo({ left: i * el.clientWidth, behavior: scrollBehavior() });
  }

  function onScroll() {
    cancelAnimationFrame(frame.current);
    frame.current = requestAnimationFrame(() => {
      const el = pager.current;
      const id = el?.clientWidth ? ids.current[Math.round(el.scrollLeft / el.clientWidth)] : '';
      if (!id) return;
      if (heading.current) {
        if (id !== heading.current) return; // (on the way there: the tab of the page that was asked for stays lit)
        heading.current = '';
      }
      setWanted(id);
    });
  }

  useEffect(() => setSeen((s) => (s.has(selected) ? s : new Set(s).add(selected))), [selected]);
  useEffect(() => { // a page that has gone (a station has no lyrics) or a phone that was turned: the row keeps to the page that is selected
    const el = pager.current;
    if (!el) return undefined;
    const keep = () => el.scrollTo({ left: where.current * el.clientWidth, behavior: 'auto' });
    keep();
    const watch = new ResizeObserver(keep);
    watch.observe(el);
    return () => watch.disconnect();
  }, [pages.length]);
  useEffect(() => () => { clearTimeout(timer.current); cancelAnimationFrame(frame.current); }, []);

  return html`<div class="nowplaying np-phone">
    <${Tabs} id="np" label="Now playing" tabs=${pages} value=${selected} onChange=${goTo} />
    <div class="np-pager" id="np-panel" role="tabpanel" aria-labelledby=${`np-tab-${selected}`} ref=${pager} onScroll=${onScroll}>
      ${pages.map((p) => html`<div class="np-page np-page-${p.id}" key=${p.id} inert=${p.id !== selected}>
        ${(p.id === 'player' || p.id === 'lyrics' || seen.has(p.id)) && html`<${PhonePage} id=${p.id} track=${track} shown=${shown} liveTitle=${liveTitle} />`}
      </div>`)}
    </div>
  </div>`;
}

export function NowPlayingView() {
  const track = useStore(player, (s) => current(s)); // a song, a station or an episode
  const liveTitle = useStore(player, (s) => s.liveTitle);
  const { phone } = useStore(layout);
  const [tab, setTab] = useState('lyrics');
  if (!track) {
    return html`<${Empty} icon="music" title="Nothing is playing" level=${1}>Pick a song, a radio station or a podcast episode to start. Lyrics, the queue and the equalizer live here.<//>`;
  }
  const tabs = isTrack(track) ? [TAB_LYRICS, TAB_QUEUE, TAB_SOUND] : isEpisode(track) ? [TAB_ABOUT, TAB_QUEUE, TAB_SOUND] : [TAB_QUEUE, TAB_SOUND];
  const shown = describe(track, liveTitle);
  if (phone) return html`<${PhoneNowPlaying} track=${track} shown=${shown} liveTitle=${liveTitle} tabs=${tabs} />`;
  const selected = tabs.some((t) => t.id === tab) ? tab : tabs[0].id;
  return html`<div class="nowplaying">
    <div class="np-left">
      ${isTrack(track)
        ? html`<${Cover} albumKey=${track.album_key} name=${track.album} size=480 class="np-art" />`
        : html`<${Cover} item=${track} name=${shown.name} size=480 class="np-art" />`}
      <${NowPlayingMeta} track=${track} shown=${shown} liveTitle=${liveTitle} phone=${false} />
      <${Visualizer} />
    </div>
    <div class="np-right">
      <${Tabs} id="np" label="Now playing" tabs=${tabs} value=${selected} onChange=${setTab} />
      <${TabPanel} id="np" value=${selected} class="tab-body">
        ${selected === 'lyrics' && html`<${Lyrics} track=${track} />`}
        ${selected === 'about' && html`<${EpisodeNotes} episode=${track} />`}
        ${selected === 'queue' && html`<${QueueList} />`}
        ${selected === 'sound' && html`<${SoundPanel} />`}
      <//>
    </div>
  </div>`;
}

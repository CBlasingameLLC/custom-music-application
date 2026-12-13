// The frame around every view: sidebar, top bar, task tray, and the bottom player bar.
import { api, fmt, html, useEffect, useLayoutEffect, useRef, useState, useStore, useSwipe } from '../lib.js';
import { Icon } from '../icons.js';
import { Cover, IconButton } from '../components.js';
import { current, next, PLAIN, player, previous, setSpeed, setVolume, toggle, toggleMute } from '../player.js';
import { describe, isEpisode, isStation, isTrack, nextSpeed, pageOf, speedLabel } from '../items.js';
import { QueueList } from './nowplaying.js';
import { Heart, Seek, Transport } from './transport.js';
import { startRadio } from '../tracks.js';
import { jam } from '../jam.js';
import { miniAvailable, toggleMini } from '../minihost.js';
import { desktop, enc, go, href, jobs, layout, library, loadPlaylists, notifyError, route, setTheme, ui, updates } from '../state.js';
import { taskLine } from '../trashrows.js';
import { taskLine as unplayableLine } from '../unplayablerows.js';
import { taskLine as tracklistsLine } from '../tracklistrows.js';
import { taskLine as mixesLine } from '../mixrows.js';

// ------------------------------------------------------------ sidebar

const starts = (prefix) => (path) => path === prefix || path.startsWith(prefix + '/');
const startsWithAny = (...prefixes) => (path) => prefixes.some((prefix) => starts(prefix)(path));

// Where the app goes: the sidebar lists all of it, and on a phone the row of tabs has the first four and the More sheet has the rest.
const NAV_MAIN = [
  { to: '/', icon: 'home', label: 'Home' },
  { to: '/songs', icon: 'music', label: 'Songs', match: starts('/songs') },
  { to: '/albums', icon: 'disc', label: 'Albums', match: startsWithAny('/albums', '/album') },
  { to: '/artists', icon: 'user', label: 'Artists', match: startsWithAny('/artists', '/artist') },
  { to: '/playlists', icon: 'list', label: 'Playlists', match: startsWithAny('/playlists', '/playlist') },
  { to: '/favorites', icon: 'heart', label: 'Favorites' },
];
const NAV_LISTEN = [
  { to: '/recent', icon: 'clock', label: 'Recently played' },
  { to: '/radio', icon: 'radio', label: 'Radio' },
  { to: '/podcasts', icon: 'mic', label: 'Podcasts', match: startsWithAny('/podcasts', '/podcast') },
  { to: '/jam', icon: 'users', label: 'Jam', match: starts('/jam') }, // (only where this server can run one: see `listed`)
  { to: '/remote', icon: 'speaker', label: 'Remote', match: starts('/remote') },
  { to: '/discover', icon: 'compass', label: 'Discover' },
  { to: '/stats', icon: 'chart', label: 'Stats' },
  { to: '/history', icon: 'calendar', label: 'Listening history', match: starts('/history') },
];
const NAV_MANAGE = [
  { to: '/tools', icon: 'wrench', label: 'Library tools', match: starts('/tools') },
  { to: '/discs', icon: 'cd', label: 'Discs', match: starts('/discs') },
  { to: '/devices', icon: 'drive', label: 'Devices', match: starts('/devices') },
  { to: '/settings', icon: 'sliders', label: 'Settings' },
];
const TABS = [NAV_MAIN[0], NAV_MAIN[1], NAV_MAIN[2], NAV_MAIN[4]]; // Home, Songs, Albums, Playlists
const MORE = { library: [NAV_MAIN[3], NAV_MAIN[5]], listen: NAV_LISTEN, manage: NAV_MANAGE }; // what the tabs leave out

const isActive = (item, path) => (item.match ? item.match(path) : path === item.to);

/** A list of places to go, without the Jam where this app cannot run one (the desktop app has no Tailscale to publish a page with). */
const listed = (items, jamOn) => items.filter((item) => item.to !== '/jam' || jamOn);

function NavItem({ to, icon, label, match }) {
  const { path } = useStore(route);
  const active = match ? match(path) : path === to;
  return html`<a class="nav-item ${active ? 'active' : ''}" href=${href(to)} aria-current=${active ? 'page' : undefined}>
    <${Icon} name=${icon} size=${18} /><span>${label}</span></a>`;
}

export function Sidebar() {
  const playlists = useStore(library, (s) => s.playlists);
  const about = useStore(library, (s) => s.about);
  const update = useStore(updates, (s) => s.status);
  const jamOn = useStore(jam, (s) => s.available === true);
  useEffect(() => { loadPlaylists().catch(() => {}); }, []);
  return html`<nav class="sidebar" aria-label="Main">
    <a class="brand" href=${href('/')}>
      <span class="logo"><${Icon} name="music" size=${18} /></span><span>Music Toolkit</span>
    </a>
    <div class="nav-group">
      ${NAV_MAIN.map((item) => html`<${NavItem} key=${item.to} ...${item} />`)}
    </div>
    <div class="nav-group" role="group" aria-labelledby="nav-listen">
      <div class="nav-label" id="nav-listen">Listen</div>
      ${listed(NAV_LISTEN, jamOn).map((item) => html`<${NavItem} key=${item.to} ...${item} />`)}
    </div>
    <div class="nav-group" role="group" aria-labelledby="nav-manage">
      <div class="nav-label" id="nav-manage">Manage</div>
      ${NAV_MANAGE.map((item) => html`<${NavItem} key=${item.to} ...${item} />`)}
    </div>
    ${playlists.length > 0 && html`<div class="nav-group playlists-nav" role="group" aria-labelledby="nav-playlists">
      <div class="nav-label" id="nav-playlists">Playlists</div>
      <div class="nav-scroll">${playlists.slice(0, 40).map((p) => html`<a class="nav-item small" href=${href(`/playlist/${p.id}`)} key=${p.id} title=${p.name}>
        <${Icon} name=${p.kind === 'smart' ? 'sparkles' : 'list'} size=${15} /><span>${p.name}</span></a>`)}</div>
    </div>`}
    <div class="sidebar-foot">${about ? `v${about.version} · ${fmt.plural(about.tracks, 'song')}` : ''}
      ${update?.state === 'ready' && html`<button class="update-pill" onClick=${() => desktop.update.install()} title="Close the app and install the update now">Update ready · restart</button>`}</div>
  </nav>`;
}

// ------------------------------------------------------------ top bar

function TasksPill() {
  const { items } = useStore(jobs);
  const { jobsOpen } = useStore(ui);
  const ref = useRef();
  const pill = useRef();
  const active = items.filter((j) => j.status === 'queued' || j.status === 'running');
  useLayoutEffect(() => {
    if (!jobsOpen) return undefined;
    const close = (e) => !ref.current?.contains(e.target) && ui.set({ jobsOpen: false });
    const onKey = (e) => {
      if (e.key !== 'Escape') return;
      ui.set({ jobsOpen: false });
      pill.current?.focus();
    };
    window.addEventListener('mousedown', close);
    window.addEventListener('keydown', onKey);
    return () => {
      window.removeEventListener('mousedown', close);
      window.removeEventListener('keydown', onKey);
    };
  }, [jobsOpen]);
  const lead = active[0];
  const pct = lead && lead.total ? Math.round((lead.done / lead.total) * 100) : null;
  return html`<div class="tasks" ref=${ref}>
    <button class="tasks-pill ${active.length ? 'busy' : ''}" ref=${pill} aria-label="Background tasks" aria-expanded=${jobsOpen} onClick=${() => ui.set({ jobsOpen: !jobsOpen })}>
      ${active.length ? html`<span class="spinner small"></span><span>${lead.title}${pct !== null ? ` · ${pct}%` : ''}</span>` : html`<${Icon} name="check" size=${15} /><span>No tasks running</span>`}
    </button>
    ${jobsOpen && html`<div class="tasks-popover" role="dialog" aria-label="Background tasks">
      ${items.length === 0 && html`<p class="subtle pad">Nothing has run yet. Scans, tag lookups, and device syncs show up here.</p>`}
      ${items.slice(0, 8).map((job) => html`<div class="task ${job.status}" key=${job.id}>
        <div class="task-head">
          <${Icon} name=${job.status === 'done' ? 'check' : job.status === 'error' ? 'alert' : job.status === 'cancelled' ? 'x' : 'refresh'} size=${15} />
          <strong>${job.title}</strong><span class="spacer"></span>
          ${(job.status === 'running' || job.status === 'queued') && html`<button class="chip-btn" onClick=${() => api(`/jobs/${job.id}/cancel`, { method: 'POST' }).catch(notifyError)}>Cancel</button>`}
        </div>
        ${job.status === 'running' && html`<div class="progress"><div style=${{ width: (job.total ? (job.done / job.total) * 100 : 8) + '%' }}></div></div>`}
        <div class="subtle">${job.status === 'error' ? job.error : job.status === 'running' || job.status === 'queued' ? job.message || (job.status === 'queued' ? 'Waiting…' : '') : job.status === 'cancelled' ? 'Cancelled' : summarize(job)}</div>
      </div>`)}
    </div>`}
  </div>`;
}

function summarize(job) {
  const r = job.result || {};
  if (job.kind === 'scan') return `${r.added || 0} added · ${r.updated || 0} changed · ${r.unchanged || 0} unchanged${r.missing ? ` · ${r.missing} missing` : ''}${r.offline_roots?.length ? ` · ${r.offline_roots.length} folder(s) not found` : ''}`;
  if (job.kind === 'tags') return `${r.edited || 0} updated${r.unchanged ? ` · ${r.unchanged} already matched` : ''}${r.errors?.length ? ` · ${r.errors.length} failed` : ''}`;
  if (job.kind === 'add-music') return `${fmt.plural((r.unpacked || []).length, 'zip')} unpacked · ${fmt.plural(r.files || 0, 'file')}${(r.problems || []).length ? ` · ${r.problems.length} left alone` : ''}`;
  if (job.kind === 'trash') return taskLine(r, fmt.bytes);
  if (job.kind === 'unplayable-trash') return unplayableLine(r, fmt.bytes);
  if (job.kind === 'tracklists') return tracklistsLine(r);
  if (job.kind === 'mix-facts') return mixesLine(r);
  if (job.kind === 'names-scan') return `${fmt.plural(r.edited_songs || 0, 'song')} to fill in · ${fmt.plural(r.fixes || 0, 'folder')}`;
  if (job.kind === 'albums-scan') return `${r.fixes || 0} ${r.fixes === 1 ? 'album' : 'albums'} to fix \u00b7 ${r.edited_songs || 0} ${r.edited_songs === 1 ? 'song' : 'songs'} to write to`;
  if (job.kind === 'organize-preview') return `${r.moves || 0} to move · ${r.unchanged || 0} already in place${r.collisions ? ` · ${r.collisions} names taken` : ''}`;
  if (job.kind === 'organize') return `${r.moved || 0} moved${r.skipped ? ` · ${r.skipped} left alone` : ''}${r.tidied_folders ? ` · ${r.tidied_folders} empty folders removed` : ''}`;
  if (job.kind === 'organize-undo') return `${r.moved || 0} put back${r.skipped ? ` · ${r.skipped} could not be restored` : ''}`;
  if (job.kind === 'dedupe-scan') return `${r.groups || 0} songs found more than once · ${r.copies || 0} extra copies`;
  if (job.kind === 'dedupe') return `${r.moved || 0} moved to the review folder${r.skipped ? ` · ${r.skipped} left alone` : ''}`;
  if (job.kind === 'dedupe-restore') return `${r.moved || 0} restored${r.skipped ? ` · ${r.skipped} could not be restored` : ''}`;
  if (job.kind === 'dedupe-purge') return `${r.moved || 0} moved to the Recycle Bin${r.skipped ? ` · ${r.skipped} left alone` : ''}`;
  if (job.kind === 'radar') return `${r.new || 0} new ${r.new === 1 ? 'release' : 'releases'}${r.owned ? ` · ${r.owned} already in your library` : ''}${r.source ? ` · from ${r.source === 'listenbrainz' ? 'ListenBrainz' : 'MusicBrainz'}` : ''}`;
  if (job.kind === 'podcasts') return `${r.new || 0} new ${r.new === 1 ? 'episode' : 'episodes'} · ${fmt.plural(r.checked || 0, 'podcast')} checked${r.errors ? ` · ${r.errors} could not be read` : ''}`;
  if (job.kind === 'rip') return `${r.ripped || 0} ${r.ripped === 1 ? 'song' : 'songs'} ripped${r.failed ? ` · ${r.failed} could not be read` : ''}${r.ejected ? ' · disc ejected' : ''}`;
  if (job.kind === 'rip-undo') return `${r.trashed || 0} moved to the Recycle Bin${r.changed?.length ? ` · ${r.changed.length} changed since, left alone` : ''}${r.failed?.length ? ` · ${r.failed.length} could not be moved` : ''}`;
  if (job.kind === 'disc-lookup') return `${(r.candidates || []).length} ${(r.candidates || []).length === 1 ? 'album' : 'albums'} found`;
  if (job.kind === 'enrich') return `${r.found || 0} matches · ${r.no_match || 0} without a match${r.errors ? ` · ${r.errors} errors` : ''}`;
  if (job.kind === 'sync-preview') return `${r.to_copy || 0} to copy · ${r.unchanged || 0} already there${r.to_prune ? ` · ${r.to_prune} no longer chosen` : ''}`;
  if (job.kind === 'sync') return `${r.copied || 0} copied${r.pruned ? ` · ${r.pruned} removed` : ''}${r.errors_total ? ` · ${r.errors_total} failed` : ''}${r.aborted ? ` · stopped early` : ''}`;
  return job.message || 'Finished';
}

export function TopBar() {
  const { path, parts } = useStore(route);
  const { phone } = useStore(layout);
  const [term, setTerm] = useState(parts[0] === 'search' ? parts[1] || '' : '');
  const input = useRef();
  const { theme } = useStore(ui);

  // The box mirrors the results page; leaving it (e.g. clicking an artist in the results) clears it.
  useEffect(() => { setTerm(parts[0] === 'search' ? parts[1] || '' : ''); }, [path]);
  useEffect(() => {
    const focus = (e) => {
      if (e.key === '/' && !e.target.closest('input, textarea, select')) { e.preventDefault(); input.current?.focus(); input.current?.select(); }
    };
    window.addEventListener('keydown', focus);
    return () => window.removeEventListener('keydown', focus);
  }, []);

  const search = (value) => {
    setTerm(value);
    if (value.trim()) go(`/search/${enc(value)}`);
    else if (parts[0] === 'search') go('/');
  };

  // A phone has no browser around the page when it is installed: a way back is on the page itself (its edge swipe is there too), the
  // forward arrow and the shortcut's hint are not, and the theme is chosen in the settings.
  return html`<header class="topbar">
    ${phone
      ? path !== '/' && html`<${IconButton} icon="chevron-left" title="Back" onClick=${() => history.back()} />`
      : html`<div class="nav-arrows">
          <${IconButton} icon="chevron-left" title="Back" onClick=${() => history.back()} />
          <${IconButton} icon="chevron-right" title="Forward" onClick=${() => history.forward()} />
        </div>`}
    <label class="search-box top">
      <${Icon} name="search" size=${16} />
      <input ref=${input} type="search" value=${term} placeholder=${phone ? 'Search your library' : 'Search your library   ( / )'} aria-label="Search your library"
        enterkeyhint="search" autocapitalize="off" autocorrect="off" spellcheck="false"
        onInput=${(e) => search(e.target.value)} onKeyDown=${(e) => e.key === 'Escape' && (setTerm(''), e.target.blur())} />
    </label>
    <span class="spacer"></span>
    <${TasksPill} />
    ${!phone && html`<${IconButton} icon=${theme === 'dark' ? 'sun' : 'moon'} title=${theme === 'dark' ? 'Switch to light theme' : 'Switch to dark theme'} onClick=${() => setTheme(theme === 'dark' ? 'light' : 'dark')} />`}
  </header>`;
}

// ------------------------------------------------------------ player bar

export function PlayerBar() {
  const s = useStore(player);
  const track = current(s); // what is playing: a song, a station or an episode
  const { queueOpen } = useStore(ui);
  const volumeIcon = s.muted || s.volume === 0 ? 'volume-mute' : s.volume < 0.4 ? 'volume-low' : 'volume';
  const shown = track ? describe(track, s.liveTitle) : null;
  const song = !track || isTrack(track);
  const episode = Boolean(track) && isEpisode(track);

  return html`<section class="playerbar" aria-label="Player">
    <div class="pb-track">
      ${track
        ? html`<a class="pb-art" href=${href('/now')} aria-label="Open Now Playing"><${Cover} item=${track} name=${shown.name} size=56 /></a>
            <div class="pb-text">
              <a class="t1" href=${href(song ? '/now' : pageOf(track))} title=${shown.title}>${shown.title}</a>
              ${song
                ? html`<a class="t2" href=${href(`/artist/${enc(track.album_artist || track.artist)}`)}>${track.artist}</a>`
                : html`<a class="t2" href=${href(pageOf(track))}>${shown.subtitle}</a>`}
            </div>
            <${Heart} item=${track} />`
        : html`<div class="pb-idle subtle">Nothing playing</div>`}
    </div>

    <div class="pb-center">
      <${Transport} s=${s} track=${track} />
      <${Seek} track=${track} />
    </div>

    <div class="pb-right">
      ${track && isTrack(track) && html`<${IconButton} icon="radio" title="Start radio from this song" onClick=${() => startRadio(track)} />`}
      ${episode && html`<button class="speed-btn" title="Playback speed" aria-label=${`Playback speed ${speedLabel(s.speed)}. Press to change it`} onClick=${() => setSpeed(nextSpeed(s.speed))}>${speedLabel(s.speed)}</button>`}
      <${IconButton} icon="mic" title=${song ? 'Now Playing and lyrics' : 'Now Playing'} onClick=${() => go('/now')} />
      <${IconButton} icon="queue" title="Queue" active=${queueOpen} onClick=${() => ui.set({ queueOpen: !queueOpen })} />
      ${miniAvailable() && html`<${IconButton} icon="pip" title="Mini player" onClick=${toggleMini} />`}
      ${!PLAIN && html`<${IconButton} icon=${volumeIcon} title=${s.muted ? 'Unmute' : 'Mute'} onClick=${toggleMute} />
        <input class="slider volume" type="range" min="0" max="1" step="0.01" value=${s.muted ? 0 : s.volume} aria-label="Volume"
          aria-valuetext=${s.muted ? 'Muted' : `${Math.round(s.volume * 100)} percent`}
          style=${{ '--pct': (s.muted ? 0 : s.volume) * 100 + '%' }} onInput=${(e) => setVolume(Number(e.target.value))} />`}
    </div>
  </section>`;
}

// ------------------------------------------------------------ a phone's player and tabs

/** The small player over the tabs: what is playing, play and pause, next, and a thin line for how far it has got. It opens Now Playing. */
export function MiniPlayer() {
  // One value each: the whole player changes four times a second while a song plays (the line below watches the position by itself).
  const track = useStore(player, (s) => current(s));
  const liveTitle = useStore(player, (s) => s.liveTitle);
  const playing = useStore(player, (s) => s.playing);
  const loading = useStore(player, (s) => s.loading);
  const swipe = useSwipe({ onLeft: next, onRight: previous }); // (the small player is moved aside like a card: to the left for the next song, to the right for the one before)
  if (!track) return null;
  const shown = describe(track, liveTitle);
  const song = isTrack(track);
  return html`<section class="miniplayer" aria-label="Player">
    <a class="mini-main" href=${href('/now')} aria-label=${`Now Playing: ${shown.title}, ${shown.subtitle}`} ...${swipe}>
      <span class="mini-art"><${Cover} item=${track} name=${shown.name} size=48 /></span>
      <span class="mini-text"><span class="t1">${shown.title}</span><span class="t2">${song ? track.artist : shown.subtitle}</span></span>
    </a>
    <button class="mini-btn play" aria-label=${playing ? 'Pause' : 'Play'} onClick=${toggle}>
      ${loading && (playing || isStation(track)) ? html`<span class="spinner small"></span>` : html`<${Icon} name=${playing ? 'pause' : 'play'} size=${24} />`}
    </button>
    <button class="mini-btn" aria-label="Next" onClick=${next}><${Icon} name="next" size=${22} /></button>
    <${MiniProgress} track=${track} />
  </section>`;
}

function MiniProgress({ track }) {
  const position = useStore(player, (s) => s.position);
  const duration = useStore(player, (s) => s.duration || track?.duration || 0);
  const live = isStation(track);
  const pct = !live && duration ? Math.min(100, (position / duration) * 100) : 0;
  return html`<span class="mini-progress ${live ? 'live' : ''}" style=${{ '--pct': pct + '%' }} aria-hidden="true"></span>`;
}

export function TabBar() {
  const { path } = useStore(route);
  const { moreOpen } = useStore(ui);
  const inMore = [...MORE.library, ...MORE.listen, ...MORE.manage].some((item) => isActive(item, path));
  return html`<nav class="tabbar" aria-label="Tabs">
    ${TABS.map((tab) => {
      const active = isActive(tab, path);
      return html`<a class="tabbar-item ${active ? 'active' : ''}" key=${tab.to} href=${href(tab.to)} aria-current=${active ? 'page' : undefined}>
        <${Icon} name=${tab.icon} size=${22} /><span>${tab.label}</span></a>`;
    })}
    <button class="tabbar-item ${moreOpen || inMore ? 'active' : ''}" aria-haspopup="dialog" aria-expanded=${moreOpen} onClick=${() => ui.set({ moreOpen: !moreOpen })}>
      <${Icon} name="grid" size=${22} /><span>More</span></button>
  </nav>`;
}

/** Every page the tabs leave out, as a sheet that comes up from the bottom. */
export function MoreSheet() {
  const { moreOpen } = useStore(ui);
  const { path } = useStore(route);
  const about = useStore(library, (s) => s.about);
  const jamOn = useStore(jam, (s) => s.available === true);
  const box = useRef();
  useEffect(() => { ui.set({ moreOpen: false }); }, [path]); // going to a page puts the sheet away
  useLayoutEffect(() => {
    if (!moreOpen) return undefined;
    const onKey = (e) => e.key === 'Escape' && ui.set({ moreOpen: false });
    window.addEventListener('keydown', onKey);
    box.current?.querySelector('a')?.focus({ preventScroll: true });
    return () => window.removeEventListener('keydown', onKey);
  }, [moreOpen]);
  if (!moreOpen) return null;
  const item = (n) => html`<a class="more-item ${isActive(n, path) ? 'active' : ''}" key=${n.to} href=${href(n.to)} aria-current=${isActive(n, path) ? 'page' : undefined}>
    <${Icon} name=${n.icon} size=${22} /><span>${n.label}</span></a>`;
  return html`<div class="sheet-backdrop" onClick=${(e) => e.target === e.currentTarget && ui.set({ moreOpen: false })}>
    <div class="sheet" role="dialog" aria-modal="true" aria-label="More" ref=${box}>
      <div class="sheet-head"><h2>More</h2><${IconButton} icon="x" title="Close" onClick=${() => ui.set({ moreOpen: false })} /></div>
      <div class="more-grid">${MORE.library.map(item)}</div>
      <h3 class="more-label">Listen</h3>
      <div class="more-grid">${listed(MORE.listen, jamOn).map(item)}</div>
      <h3 class="more-label">Manage</h3>
      <div class="more-grid">${MORE.manage.map(item)}</div>
      ${about && html`<p class="more-foot subtle">Music Toolkit v${about.version} · ${fmt.plural(about.tracks, 'song')}</p>`}
    </div>
  </div>`;
}

export function QueueDrawer() {
  const { queueOpen } = useStore(ui);
  if (!queueOpen) return null;
  return html`<aside class="queue-drawer" aria-label="Queue">
    <div class="drawer-head"><h2>Queue</h2><${IconButton} icon="x" title="Close queue" onClick=${() => ui.set({ queueOpen: false })} /></div>
    <${QueueList} />
  </aside>`;
}

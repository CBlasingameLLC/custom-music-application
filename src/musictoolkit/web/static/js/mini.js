// The mini player: a small window with what is playing, the buttons that drive it and the place in the song. It is a page of its own (mini.html) and plays nothing: the window that plays the music
// (js/minihost.js) tells it what is playing, a few times a second, and does what it asks (js/minirows.js says what crosses and when). In the desktop app it is a window of the shell's that can be kept
// on top of the others; in a browser it is a small pop-up window.
import { hashHue, html, render, useEffect, useRef, useState } from './lib.js';
import { Icon } from './icons.js';
import {
  BLANK, CHANNEL, HEARTBEAT_MS, VERSION, commandMessage, favoriteLabel, idleHelp, idleLine, isGone, layoutFor, muteLabel, percent, pinLabel, playLabel, positionAt, receive, repeatLabel, seekText,
  shuffleLabel, timeLabel, titleLine, volumeText, windowTitle,
} from './minirows.js';

const THUMBS = [64, 128, 256, 512, 1024];
const shell = () => (window.mtk && window.mtk.mini ? window.mtk.mini : null); // (set by the desktop app's window)

/** The picture, as small as will do for the room it has (a song's picture comes in several sizes). */
function Art({ now, size }) {
  const [failed, setFailed] = useState(false);
  const wanted = THUMBS.find((t) => t >= size * (window.devicePixelRatio || 1)) || 1024;
  const src = now.art ? now.art.replace(/size=\d+/, `size=${wanted}`) : null;
  useEffect(() => setFailed(false), [src]);
  return html`<div class="cover" style=${{ '--hue': hashHue(now.name || now.title || 'x') }}>
    ${src && !failed
      ? html`<img src=${src} decoding="async" alt="" draggable="false" onError=${() => setFailed(true)} />`
      : html`<span class="cover-fallback"><${Icon} name=${now.kind === 'station' ? 'radio' : now.kind === 'episode' ? 'mic' : 'music'} size=${Math.max(16, Math.round(size / 3.2))} /></span>`}
  </div>`;
}

function Button({ icon, label, onClick, active, size = 18, class: className = '', disabled = false }) {
  return html`<button class="mw-ctl ${active ? 'on' : ''} ${className}" title=${label} aria-label=${label} aria-pressed=${active === undefined ? undefined : Boolean(active)} disabled=${disabled} onClick=${onClick}>
    <${Icon} name=${icon} size=${size} /></button>`;
}

function Mini() {
  const [view, setView] = useState(BLANK);
  const [clock, setClock] = useState(Date.now());
  const [size, setSize] = useState({ w: window.innerWidth, h: window.innerHeight });
  const [dragging, setDragging] = useState(null);
  const [pinned, setPinned] = useState(false);
  const channel = useRef(null);
  const hold = useRef(null);

  useEffect(() => {
    if (typeof BroadcastChannel === 'undefined') return undefined;
    const link = new BroadcastChannel(CHANNEL);
    channel.current = link;
    link.onmessage = (event) => setView((seen) => receive(seen, event.data, Date.now()));
    const hello = () => link.postMessage({ v: VERSION, type: 'hello' });
    hello();
    const timer = setInterval(hello, HEARTBEAT_MS); // (the player answers at once, so a player that is still there is heard from whatever it is doing)
    return () => {
      clearInterval(timer);
      link.close();
    };
  }, []);
  useEffect(() => {
    const timer = setInterval(() => setClock(Date.now()), 250);
    return () => clearInterval(timer);
  }, []);
  useEffect(() => {
    const onResize = () => setSize((was) => (was.w === window.innerWidth && was.h === window.innerHeight ? was : { w: window.innerWidth, h: window.innerHeight }));
    window.addEventListener('resize', onResize);
    onResize(); // (the window may have been made another size between the first drawing and now: the size was read for that)
    return () => window.removeEventListener('resize', onResize);
  }, []);
  useEffect(() => {
    if (shell()) shell().state().then((found) => setPinned(Boolean(found && found.pinned))).catch(() => {});
  }, []);

  const now = view.now;
  const gone = isGone(view, clock);
  useEffect(() => {
    document.title = gone ? 'Music Toolkit' : windowTitle(now);
  }, [gone, now.has, now.playing, now.title, now.subtitle]);

  const send = (cmd, value) => {
    const message = commandMessage(cmd, value);
    if (message && channel.current) channel.current.postMessage(message);
  };
  useEffect(() => {
    const onKey = (event) => {
      if (event.key === ' ' && !event.target.closest('button, input, a')) {
        event.preventDefault();
        send('toggle');
      }
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, []);

  const layout = layoutFor(size.w, size.h);
  const showing = now.has && !gone;
  const place = dragging !== null ? dragging : hold.current && hold.current.until > clock ? hold.current.value : positionAt(view, clock);
  const artSize = layout.name === 'card' ? Math.min(size.w, size.h) : size.h;

  const pin = async () => {
    try {
      const on = await shell().setPinned(!pinned);
      setPinned(Boolean(on));
    } catch {
      /* the shell would not: the button stays as it was */
    }
  };
  const openApp = () => {
    if (shell()) shell().showApp();
    else if (window.opener && !window.opener.closed) window.opener.focus();
    else window.open('/', '_blank');
  };

  return html`<main class="mw ${layout.name}" data-layout=${layout.name} data-volume=${String(layout.volume)} data-state=${showing ? 'playing' : gone ? 'gone' : 'idle'} aria-label="Mini player">
    <h1 class="sr-only">Music Toolkit mini player</h1>
    <div class="mw-top">
      ${shell() && html`<${Button} icon="pin" label=${pinLabel(pinned)} active=${pinned} size=${14} class="small" onClick=${pin} />`}
      <${Button} icon="external" label="Open Music Toolkit" size=${14} class="small" onClick=${openApp} />
      <${Button} icon="x" label="Close the mini player" size=${14} class="small" onClick=${() => window.close()} />
    </div>
    ${showing
      ? html`
        <div class="mw-artbox"><div class="mw-art"><${Art} now=${now} size=${artSize} /></div></div>
        <div class="mw-body">
          <div class="mw-line">
            <div class="mw-text">
              <div class="mw-title" title=${titleLine(now)}>${now.title}</div>
              <div class="mw-sub">${now.subtitle}</div>
            </div>
            ${now.canFavorite && html`<${Button} icon="heart" label=${favoriteLabel(now)} active=${now.favorite} class="heart ${now.favorite ? 'on' : ''}" onClick=${() => send('favorite')} />`}
          </div>
          ${now.live
            ? html`<div class="mw-seek live"><span class="live-badge">LIVE</span></div>`
            : html`<div class="mw-seek">
                <span class="time">${timeLabel(place)}</span>
                <input class="slider" type="range" min="0" max=${now.duration || 0} step="0.1" value=${place} disabled=${!now.canSeek || !now.duration} aria-label="Seek"
                  aria-valuetext=${seekText(place, now.duration)} style=${{ '--pct': percent(place, now.duration) + '%' }}
                  onInput=${(event) => setDragging(Number(event.target.value))}
                  onChange=${(event) => {
                    const value = Number(event.target.value);
                    hold.current = { value, until: Date.now() + 800 };
                    setDragging(null);
                    send('seek', value);
                  }} />
                <span class="time">${timeLabel(now.duration)}</span>
              </div>`}
          <div class="mw-controls">
            <${Button} icon="shuffle" label=${shuffleLabel(now)} active=${now.shuffle} class="optional" onClick=${() => send('shuffle')} />
            <${Button} icon="prev" label="Previous" size=${20} onClick=${() => send('previous')} />
            <button class="play-btn mw-play" aria-label=${playLabel(now)} title=${playLabel(now)} onClick=${() => send('toggle')}>
              ${now.loading && now.playing ? html`<span class="spinner small"></span>` : html`<${Icon} name=${now.playing ? 'pause' : 'play'} size=${22} />`}
            </button>
            <${Button} icon="next" label="Next" size=${20} onClick=${() => send('next')} />
            <${Button} icon=${now.repeat === 'one' ? 'repeat-one' : 'repeat'} label=${repeatLabel(now)} active=${now.repeat !== 'off'} class="optional" onClick=${() => send('repeat')} />
          </div>
          ${layout.volume && html`<div class="mw-volume">
            <${Button} icon=${now.muted || now.volume === 0 ? 'volume-mute' : now.volume < 0.4 ? 'volume-low' : 'volume'} label=${muteLabel(now)} onClick=${() => send('mute')} />
            <input class="slider volume" type="range" min="0" max="1" step="0.01" value=${now.muted ? 0 : now.volume} aria-label="Volume" aria-valuetext=${volumeText(now)}
              style=${{ '--pct': (now.muted ? 0 : now.volume) * 100 + '%' }} onInput=${(event) => send('volume', Number(event.target.value))} />
          </div>`}
        </div>
        ${!now.live && html`<span class="mw-progress" style=${{ '--pct': percent(place, now.duration) + '%' }} aria-hidden="true"></span>`}`
      : html`<div class="mw-idle"><strong>${idleLine(gone)}</strong><span>${idleHelp(gone)}</span></div>`}
  </main>`;
}

// The page follows the look chosen in the app (the theme and the accent colour), also when it is changed while this window is open.
function follow() {
  try {
    const saved = JSON.parse(localStorage.getItem('mtk.ui.v1') || '{}');
    const root = document.documentElement;
    if (saved.theme === 'light' || saved.theme === 'dark') root.setAttribute('data-theme', saved.theme);
    const vars = saved.vars || {};
    for (const name of Object.keys(vars)) {
      const value = String(vars[name]);
      if (/^--(accent[a-z0-9-]*|on-accent)$/.test(name) && /^(#[0-9a-f]{3,8}|rgba?\([0-9., ]+\))$/i.test(value)) root.style.setProperty(name, value);
    }
  } catch {
    /* storage may be unavailable: the look stays as it is */
  }
}
window.addEventListener('storage', (event) => event.key === 'mtk.ui.v1' && follow());

// The page starts with a "Loading" line (shown until this script runs); the player replaces it.
const root = document.getElementById('mini');
root.replaceChildren();
render(html`<${Mini} />`, root);

// The mini player itself: what is playing, the buttons that drive it and the place in the song, drawn in the window it is given. That is its own page (mini.html, js/mini.js: a pop-up window of a
// browser, or the desktop app's window), or a picture-in-picture window that the page that plays opens and draws it in (js/minihost.js). It plays nothing: the window that plays the music tells it
// what is playing, a few times a second, and does what it asks (js/minirows.js says what crosses and when).
import { hashHue, html, render, useEffect, useRef, useState } from './lib.js';
import { Icon } from './icons.js';
import {
  BLANK, CHANNEL, HEARTBEAT_MS, VERSION, commandMessage, favoriteLabel, idleHelp, idleLine, isGone, layoutFor, muteLabel, percent, pinLabel, playLabel, positionAt, receive, repeatLabel, seekText,
  shuffleLabel, timeLabel, titleLine, volumeText, windowTitle,
} from './minirows.js';

const THUMBS = [64, 128, 256, 512, 1024];
const shell = () => (window.mtk && window.mtk.mini ? window.mtk.mini : null); // (set by the desktop app's window)

/** The picture, as small as will do for the room it has (a song's picture comes in several sizes). */
function Art({ now, size, win }) {
  const [failed, setFailed] = useState(false);
  const wanted = THUMBS.find((t) => t >= size * (win.devicePixelRatio || 1)) || 1024;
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

/** The mini player, drawn in `win`: its own page (a pop-up, or the desktop app's window), or a picture-in-picture window (`pip`), whose own strip at the top has the ways back and out. */
function Mini({ win, pip }) {
  const [view, setView] = useState(BLANK);
  const [clock, setClock] = useState(Date.now());
  const [size, setSize] = useState({ w: win.innerWidth, h: win.innerHeight });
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
    const onResize = () => setSize((was) => (was.w === win.innerWidth && was.h === win.innerHeight ? was : { w: win.innerWidth, h: win.innerHeight }));
    win.addEventListener('resize', onResize);
    onResize(); // (the window may have been made another size between the first drawing and now: the size was read for that)
    return () => win.removeEventListener('resize', onResize);
  }, []);
  useEffect(() => {
    if (shell()) shell().state().then((found) => setPinned(Boolean(found && found.pinned))).catch(() => {});
  }, []);

  const now = view.now;
  const gone = isGone(view, clock);
  useEffect(() => {
    win.document.title = gone ? 'Music Toolkit' : windowTitle(now);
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
    win.addEventListener('keydown', onKey);
    return () => win.removeEventListener('keydown', onKey);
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

  return html`<main class="mw ${layout.name}${pip ? ' pip' : ''}" data-layout=${layout.name} data-volume=${String(layout.volume)} data-state=${showing ? 'playing' : gone ? 'gone' : 'idle'} aria-label="Mini player">
    <h1 class="sr-only">Music Toolkit mini player</h1>
    ${!pip && html`<div class="mw-top">
      ${shell() && html`<${Button} icon="pin" label=${pinLabel(pinned)} active=${pinned} size=${14} class="small" onClick=${pin} />`}
      <${Button} icon="external" label="Open Music Toolkit" size=${14} class="small" onClick=${openApp} />
      <${Button} icon="x" label="Close the mini player" size=${14} class="small" onClick=${() => win.close()} />
    </div>`}
    ${showing
      ? html`
        <div class="mw-artbox"><div class="mw-art"><${Art} now=${now} size=${artSize} win=${win} /></div></div>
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

/** Draw the mini player in `root`, a part of the page of `win` (the window whose size it takes, whose keys it hears and that its close button closes). Gives back what takes it away again. */
export function mountMini(win, root, { pip = false } = {}) {
  root.replaceChildren();
  render(html`<${Mini} win=${win} pip=${pip} />`, root);
  return () => render(null, root);
}

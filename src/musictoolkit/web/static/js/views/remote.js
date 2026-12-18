// Remote: the other open copies of the app (each a *speaker*), what each is playing, and its buttons. Pressing one
// leaves a command on the server, which the speaker picks up within a second while this page is open.
import { fmt, html, useEffect, useState, useStore } from '../lib.js';
import { Icon } from '../icons.js';
import { Button, Cover, Empty, IconButton, PageHeader, Spinner } from '../components.js';
import { player } from '../player.js';
import { bringHere, moveTo, otherSpeakers, send, speaker } from '../remote.js';
import { href, notifyError, toast } from '../state.js';

const LOOK_EVERY = 1000; // ms between asking what the speakers are doing, while this page is open
const KIND_ICONS = { phone: 'phone', tablet: 'phone', computer: 'speaker', 'desktop-app': 'speaker', tv: 'speaker', other: 'speaker' };
const REPEAT_NEXT = { off: 'all', all: 'one', one: 'off' };
const REPEAT_WORDS = { off: 'Repeat is off', all: 'Repeating the queue', one: 'Repeating this song' };

/** Where a speaker's song is now: what it said, moved on by the time since it said it while it plays. */
export function positionNow(state, age, since = 0) {
  if (!state) return 0;
  const moved = state.playing ? age + since : 0;
  const at = (state.position || 0) + moved;
  return state.duration ? Math.min(at, state.duration) : at;
}

/** The speaker to show: the one in the address if it is on, else the first that is playing, else the first. */
export function chosen(speakers, id) {
  return speakers.find((s) => s.id === id) || speakers.find((s) => s.state?.playing) || speakers[0] || null;
}

export function RemoteView({ id }) {
  const [speakers, setSpeakers] = useState(null);
  const [error, setError] = useState(null);
  const [asked, setAsked] = useState(Date.now());
  const [tick, setTick] = useState(0);
  const me = useStore(speaker);

  useEffect(() => {
    let stop = false;
    let timer = 0;
    const look = async () => {
      try {
        const found = await otherSpeakers();
        if (stop) return;
        setSpeakers(found);
        setAsked(Date.now());
        setError(null);
      } catch (e) {
        if (!stop) setError(e);
      }
      if (!stop) timer = setTimeout(look, LOOK_EVERY);
    };
    look();
    const clock = setInterval(() => setTick((n) => n + 1), 500); // (the progress bar moves between answers)
    return () => { stop = true; clearTimeout(timer); clearInterval(clock); };
  }, []);

  const header = html`<${PageHeader} title="Remote" subtitle=${`Control the music on your other screens. This one is "${me.name}".`} />`;
  if (error && !speakers) return html`${header}<${Empty} icon="alert" title="The speakers could not be listed"><p>${error.message}</p><//>`;
  if (!speakers) return html`${header}<${Spinner} />`;
  if (!speakers.length) {
    return html`${header}<${Empty} icon="speaker" title="No other screens are on">
      <p>Open this app on another device, signed in to this same server (a computer, a TV's browser, another phone), and it shows up here within a few seconds.</p>
      <p class="subtle">Each one is named in its Settings, under <em>Remote</em>.</p>
      <a class="btn" href=${href('/settings')}>Name this screen</a>
    <//>`;
  }
  const shown = chosen(speakers, id);
  return html`${header}
    <div class="remote">
      <nav class="remote-speakers" aria-label="Screens">
        ${speakers.map((s) => html`<a key=${s.id} href=${href(`/remote/${s.id}`)} class="remote-speaker ${s === shown ? 'on' : ''}" aria-current=${s === shown ? 'true' : undefined}>
          <${Icon} name=${KIND_ICONS[s.kind] || 'speaker'} size=${18} />
          <span class="remote-speaker-text"><strong>${s.name}</strong>
            <span class="subtle">${s.state?.item ? `${s.state.playing ? 'Playing' : 'Paused'}: ${s.state.item.title}` : 'Nothing playing'}</span></span>
        </a>`)}
      </nav>
      <${Panel} key=${shown.id} target=${shown} since=${(Date.now() - asked) / 1000} tick=${tick} />
    </div>`;
}

function Panel({ target, since }) {
  const state = target.state || {};
  const item = state.item;
  const here = useStore(player);
  const [seeking, setSeeking] = useState(null);
  const [volume, setVolumeShown] = useState(null);
  const at = seeking ?? positionNow(state, target.age, since);
  const can = target.controllable;

  const order = (command, done) => send(target.id, command).then(done, notifyError);

  const moveHere = async () => {
    try {
      await bringHere(target);
      toast(`Playing here what was on ${target.name}`, 'success');
    } catch (e) {
      notifyError(e);
    }
  };
  const moveThere = async () => {
    try {
      await moveTo(target);
      toast(`Moved to ${target.name}`, 'success');
    } catch (e) {
      notifyError(e);
    }
  };

  return html`<section class="remote-panel" aria-label=${target.name}>
    <div class="remote-now">
      <${Cover} trackId=${item?.track_id} name=${item?.title || target.name} size=${200} class="remote-cover" />
      <div class="remote-text">
        <p class="eyebrow">${target.name}${state.source ? html` · <span>${state.source}</span>` : ''}</p>
        <h2 class="remote-title">${item ? item.title : 'Nothing playing'}</h2>
        ${item?.artist && html`<p class="subtle">${item.artist}${item.album ? ` · ${item.album}` : ''}</p>`}
      </div>
    </div>
    ${!can && html`<p class="hint-card"><${Icon} name="info" size=${16} /> ${target.name} does not take orders from other devices. That can be changed in its Settings, under Remote.</p>`}
    ${item && html`<div class="remote-seek">
      <span class="subtle">${fmt.time(at)}</span>
      <input type="range" min="0" max=${Math.max(state.duration || 0, 1)} step="1" value=${at} disabled=${!can || !state.duration} aria-label="Where in the song"
        onInput=${(e) => setSeeking(Number(e.target.value))}
        onChange=${(e) => order({ action: 'seek', position: Number(e.target.value) }, () => setTimeout(() => setSeeking(null), 1500))} />
      <span class="subtle">${fmt.time(state.duration || 0)}</span>
    </div>`}
    <div class="remote-controls">
      <${IconButton} icon="shuffle" title=${state.shuffle ? 'Shuffle is on' : 'Shuffle is off'} active=${state.shuffle} onClick=${() => can && order({ action: 'shuffle', shuffle: !state.shuffle })} />
      <${IconButton} icon="prev" title="Previous" onClick=${() => can && order({ action: 'previous' })} />
      <button type="button" class="play-btn remote-play" disabled=${!can || !item} aria-label=${state.playing ? 'Pause' : 'Play'} onClick=${() => order({ action: state.playing ? 'pause' : 'play' })}>
        <${Icon} name=${state.playing ? 'pause' : 'play'} size=${26} />
      </button>
      <${IconButton} icon="next" title="Next" onClick=${() => can && order({ action: 'next' })} />
      <${IconButton} icon="repeat" title=${REPEAT_WORDS[state.repeat] || REPEAT_WORDS.off} active=${state.repeat && state.repeat !== 'off'} onClick=${() => can && order({ action: 'repeat', repeat: REPEAT_NEXT[state.repeat] || 'all' })} />
    </div>
    <label class="remote-volume"><${Icon} name="volume" size=${18} /><span class="sr-only">Volume of ${target.name}</span>
      <input type="range" min="0" max="100" step="1" value=${Math.round((volume ?? (state.muted ? 0 : state.volume ?? 1)) * 100)} disabled=${!can}
        onInput=${(e) => setVolumeShown(Number(e.target.value) / 100)}
        onChange=${(e) => order({ action: 'volume', volume: Number(e.target.value) / 100 }, () => setTimeout(() => setVolumeShown(null), 1500))} />
    </label>
    <div class="hero-actions remote-moves">
      <${Button} icon="download" disabled=${!state.queue?.length} onClick=${moveHere}>Play it on this device<//>
      <${Button} icon="upload" disabled=${!can || !here.items.length} onClick=${moveThere}>Move this device's music there<//>
    </div>
    ${state.upcoming?.length > 0 && html`<div class="remote-next">
      <h3 class="section-title">Up next on ${target.name}</h3>
      <ol class="review-list">${state.upcoming.map((u, i) => html`<li key=${i}><span>${u.title}</span>${u.artist && html`<span class="subtle">${u.artist}</span>`}</li>`)}</ol>
    </div>`}
  </section>`;
}

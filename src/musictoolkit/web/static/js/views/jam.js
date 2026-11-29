// Jam: passengers add songs to the music from their own phones. The page of the host (start, scan, who is in, say yes, end), the strip on Home, and the Settings card that checks the server beforehand.
import { fmt, html, useEffect, useState, useStore } from '../lib.js';
import { Icon } from '../icons.js';
import { Button, Empty, PageHeader, Spinner } from '../components.js';
import { confirmDialog } from '../dialogs.js';
import { decide, endJam, jam, jamStatus, jamTry, loadJam, removeGuest, setMode, startJam } from '../jam.js';
import { isTrack } from '../items.js';
import { go, href, toast } from '../state.js';

const GROUPS = (code) => `${code.slice(0, 4)} ${code.slice(4)}`;

/** "Added by Mia", under the song that a guest asked for (Now Playing). */
export function JamBy({ track }) {
  if (!isTrack(track) || !track.jam?.by) return null;
  return html`<p class="np-why np-jam"><${Icon} name="users" size=${14} /><span>Added by ${track.jam.by}</span></p>`;
}

/** Above the queue while a Jam runs: who is in, and a way to its page. */
export function JamChip() {
  const view = useStore(jam, (s) => s.view);
  if (!view) return null;
  return html`<a class="chip-btn" href=${href('/jam')} title="Open the Jam: ${view.name}"><${Icon} name="users" size=${14} /> Jam · ${fmt.plural(view.guests.length, 'guest')}</a>`;
}

async function copy(text, what) {
  try {
    await navigator.clipboard.writeText(text);
    toast(`Copied ${what}`, 'success');
  } catch {
    toast('Could not copy it here: select it and copy it by hand', 'info');
  }
}

async function share(view) {
  if (navigator.share) {
    try {
      await navigator.share({ title: view.name, text: `Add songs to the music in the car: code ${GROUPS(view.code)}`, url: view.url });
    } catch {
      /* the person closed the sheet */
    }
  } else {
    copy(view.url, 'the link');
  }
}

/** A refusal with what to do about it: the words, the one command to run (to copy), and where to go. */
export function Problem({ problem }) {
  if (!problem) return null;
  return html`<div class="jam-problem" role="alert">
    <p><${Icon} name="alert" size=${16} /> <strong>${problem.message}</strong></p>
    ${problem.fix && html`<p>${problem.fix}</p>`}
    <div class="row-actions">
      ${problem.fix?.includes('sudo ') && html`<${Button} icon="copy" onClick=${() => copy(problem.fix.slice(problem.fix.indexOf('sudo ')), 'the command')}>Copy the command<//>`}
      ${problem.url && html`<a class="btn" href=${problem.url} target="_blank" rel="noopener noreferrer">Open ${new URL(problem.url).hostname}<${Icon} name="external" size=${14} /></a>`}
    </div>
  </div>`;
}

function Starter() {
  const { busy, problem } = useStore(jam);
  const [mode, setModeChoice] = useState('auto');
  return html`<section class="card-panel jam-start" aria-labelledby="jam-start-h">
    <h2 id="jam-start-h"><${Icon} name="users" size=${18} /> Start a Jam</h2>
    <p>Passengers scan a code with their phone's camera and add songs to the music in this car. The music stays on this phone; they only see titles and artists, and nothing of yours is opened to them but a small page that is there only until you end the Jam.</p>
    <div class="chip-row" role="group" aria-label="What happens to the songs they add">
      ${[['auto', 'Add their songs straight away'], ['ask', 'Ask me first']].map(([id, text]) => html`<button type="button" key=${id} class="chip ${mode === id ? 'on' : ''}" aria-pressed=${mode === id} onClick=${() => setModeChoice(id)}>${text}</button>`)}
    </div>
    <div class="row-actions">
      <${Button} kind="primary" icon="play" disabled=${busy} onClick=${() => startJam({ mode })}>${busy ? 'Starting…' : 'Start the Jam'}<//>
      <${Button} icon="wrench" onClick=${() => go('/settings')}>Check this server first<//>
    </div>
    <${Problem} problem=${problem} />
  </section>`;
}

function Running({ view }) {
  const { busy } = useStore(jam);
  const left = Math.max(0, Math.round((view.expires * 1000 - Date.now()) / 3600000));
  async function end() {
    if (await confirmDialog({ title: 'End the Jam?', message: 'Every guest is let go and the guests\' page is closed.', confirm: 'End the Jam', danger: true })) endJam();
  }
  return html`<div class="jam-running">
    <section class="card-panel jam-scan" aria-labelledby="jam-scan-h">
      <h2 id="jam-scan-h"><${Icon} name="users" size=${18} /> ${view.name} is running</h2>
      <div class="jam-code-row">
        <img class="jam-qr" src="/api/jam/qr.svg?code=${view.code}" width="220" height="220" alt="A code to scan with a phone's camera to join this Jam" />
        <div>
          <p class="jam-code">${GROUPS(view.code)}</p>
          <p class="subtle">That is the code. Point a phone's camera at the picture, or send the link:</p>
          <input class="jam-link" readonly value=${view.url} aria-label="The link to join" onFocus=${(e) => e.target.select()} />
          <div class="row-actions">
            <${Button} icon="copy" onClick=${() => copy(view.url, 'the link')}>Copy the link<//>
            <${Button} icon="external" onClick=${() => share(view)}>Share…<//>
          </div>
        </div>
      </div>
      <p class="subtle">${left < 1 ? 'Open for less than an hour more.' : `Open for about ${fmt.plural(left, 'more hour')}.`} ${view.waiting ? `${fmt.plural(view.waiting, 'song')} waiting.` : 'No songs asked for yet.'}</p>
    </section>

    ${view.pending.length > 0 && html`<section class="card-panel" aria-labelledby="jam-ask-h">
      <h2 id="jam-ask-h">Waiting for your yes</h2>
      <ul class="jam-list">${view.pending.map((r) => html`<li key=${r.id}>
        <span class="what"><b>${r.title}</b><span class="subtle">${r.artist} · ${r.by}</span></span>
        <span class="row-actions"><${Button} small kind="primary" icon="check" onClick=${() => decide(r.id, true)}>Add<//><${Button} small icon="x" onClick=${() => decide(r.id, false)}>No<//></span>
      </li>`)}</ul>
    </section>`}

    <section class="card-panel" aria-labelledby="jam-who-h">
      <h2 id="jam-who-h">Who is in</h2>
      ${view.guests.length === 0
        ? html`<p class="subtle">Nobody yet. Show them the code.</p>`
        : html`<ul class="jam-list">${view.guests.map((g) => html`<li key=${g.id}>
            <span class="what"><b>${g.name}</b><span class="subtle">${g.here ? 'here' : 'not seen lately'}${g.waiting ? ` · ${fmt.plural(g.waiting, 'song')} waiting` : ''}</span></span>
            <${Button} small icon="x" onClick=${() => removeGuest(g.id)}>Take out<//>
          </li>`)}</ul>`}
      <div class="chip-row" role="group" aria-label="What happens to the songs they add">
        ${[['auto', 'Add their songs straight away'], ['ask', 'Ask me first']].map(([id, text]) => html`<button type="button" key=${id} class="chip ${view.mode === id ? 'on' : ''}" aria-pressed=${view.mode === id} onClick=${() => setMode(id)}>${text}</button>`)}
      </div>
      ${view.votes.count > 0 && html`<p class="subtle">${view.votes.count} of ${view.votes.needed} guests voted to skip this song.</p>`}
      ${!view.now_fresh && html`<p class="subtle">This phone has not told the Jam what is playing in the last few seconds.</p>`}
    </section>

    <div class="row-actions">
      <${Button} icon="queue" onClick=${() => go('/now')}>See the queue<//>
      <${Button} kind="danger" icon="stop" disabled=${busy} onClick=${end}>End the Jam<//>
    </div>
  </div>`;
}

export function JamView() {
  const { available, view } = useStore(jam);
  useEffect(() => { loadJam(); }, []);
  if (available === null) return html`<${Spinner} />`;
  if (!available) {
    return html`<${PageHeader} title="Jam" subtitle="Passengers add songs from their own phones." />
      <${Empty} icon="users" title="A Jam needs the server">
        <p>A Jam runs on the server that holds your music (a Raspberry Pi or another computer running <code>mtk serve</code>), because that is where Tailscale makes the page that guests open. This app cannot start one.</p>
      <//>`;
  }
  return html`<${PageHeader} title="Jam" subtitle="Passengers add songs from their own phones." />
    ${view ? html`<${Running} view=${view} />` : html`<${Starter} />`}`;
}

/** On Home, in the row of things to start: a Jam is one tap away, and while one runs the tile says so. */
export function JamStrip() {
  const { available, view } = useStore(jam);
  useEffect(() => { if (available === null) loadJam(); }, []);
  if (!available) return null;
  const guests = view ? view.guests.length : 0;
  const running = view && `Running · ${guests ? fmt.plural(guests, 'guest') : 'no guests yet'}${view.waiting ? ` · ${fmt.plural(view.waiting, 'song')} waiting` : ''}`;
  return html`<section class="launch jam-strip ${view ? 'on' : ''}" aria-labelledby="jam-strip-title">
    <span class="launch-icon" aria-hidden="true"><${Icon} name="users" size=${20} /></span>
    <div class="launch-text">
      <h2 class="launch-title" id="jam-strip-title">Jam</h2>
      <p class="launch-sub" id="jam-strip-sub">${view ? html`<span class="live" aria-hidden="true"></span>${running}` : 'Passengers add songs'}</p>
    </div>
    <a class="launch-go" href=${href('/jam')} aria-label=${view ? 'Open the Jam' : 'Start a Jam'} aria-describedby="jam-strip-sub" title=${view ? 'Open the Jam' : 'Start a Jam: let the passengers add songs from their own phones'}><${Icon} name="chevron-right" size=${18} /></a>
  </section>`;
}

const CHECK_ICON = { true: 'check', false: 'alert', null: 'info' };

/** Settings: what is known about whether this server can run a Jam, and a button that tries it whole (on, then off) before anybody is waiting. */
export function JamSettings() {
  const [status, setStatus] = useState(null);
  const [trying, setTrying] = useState(false);
  const [tried, setTried] = useState(null);
  const load = async () => setStatus(await jamStatus());
  useEffect(() => { load(); }, []);
  async function tryIt() {
    setTrying(true);
    setTried(null);
    const answer = await jamTry();
    setTrying(false);
    setTried(answer);
    load();
  }
  if (!status) return null;
  if (!status.ok || status.data.available === false) {
    return html`<p class="note"><${Icon} name="info" size=${14} /><span>${status.data?.reason || 'A Jam can be started from a server only.'}</span></p>`;
  }
  const result = tried?.data;
  return html`<div>
    <ul class="diag-list" aria-label="What is known about whether a Jam can start">${status.data.checks.map((c) => html`<li class="diag ${c.ok === true ? 'ok' : c.ok === false ? 'bad' : ''}" key=${c.id}>
      <${Icon} name=${CHECK_ICON[c.ok]} size=${15} /><strong>${c.label}</strong><span>${c.detail}${c.fix ? ` — ${c.fix}` : ''}${c.url ? html` <a href=${c.url} target="_blank" rel="noopener noreferrer">open</a>` : ''}</span></li>`)}</ul>
    <div class="row-actions">
      <${Button} icon="play" disabled=${trying || status.data.running} onClick=${tryIt}>${trying ? 'Trying…' : 'Try it now'}<//>
      <${Button} icon="users" onClick=${() => go('/jam')}>Open Jam<//>
    </div>
    ${result && (result.ok
      ? html`<p class="test-result ok" role="status"><${Icon} name="check" size=${14} /><span>It works: the guests' page came up, Funnel published it and took it down again. A Jam can be started.</span></p>`
      : html`<${Problem} problem=${result.error || { message: result.detail || 'It did not work', fix: result.warning?.fix || '' }} />`)}
  </div>`;
}

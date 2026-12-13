// Settings: music folders, accounts, folder layouts, appearance, data.
import { api, fmt, Fragment, html, useAsync, useEffect, useState, useStore } from '../lib.js';
import { connectionRow } from '../connection.js';
import { computerRows, driveRows, tailscaleRows } from '../hostrows.js';
import { Icon } from '../icons.js';
import { Button, PageHeader, Spinner, Switch } from '../components.js';
import { addMusicFolder, confirmDialog } from '../dialogs.js';
import { bumpLibrary, desktop, go, href, library, loadAbout, loadSettings, notifyError, openModal, saveSettings, setAccent, setDensity, setStreamKbps, setTheme, toast, trackJob, ui, updates } from '../state.js';
import { STREAM_QUALITIES } from '../items.js';
import { ACCENTS, accentHex, readableOn } from '../appearance.js';
import { checkForNewEpisodes } from '../podcasts.js';
import { dj, setSets } from '../dj.js';
import { lockScreenReport } from '../player.js';
import { installAdvice, openedAsApp, signInAdvice } from '../install.js';
import { savedKey, signOutHere } from '../remember.js';
import { jam } from '../jam.js';
import { JamSettings } from './jam.js';
import { setControllable, setSpeakerName, speaker } from '../remote.js';
import { voice } from '../voice.js';
import { VoiceSettings } from './voice.js';
import { ServerUpdate, useServerUpdate } from './serverupdate.js';

function Card({ icon, title, children, hint }) {
  return html`<section class="card-panel">
    <h2><${Icon} name=${icon} size=${18} /> ${title}</h2>
    ${hint && html`<p class="subtle">${hint}</p>`}
    ${children}
  </section>`;
}

async function save(patch, message = 'Saved') {
  try {
    const settings = await saveSettings(patch);
    toast(message, 'success', 2200);
    return settings;
  } catch (error) {
    notifyError(error);
    return null;
  }
}

function LibraryCard({ settings, about }) {
  async function remove(path) {
    const ok = await confirmDialog({
      title: 'Remove music folder',
      message: `Stop showing the music in "${path}"? Your files are not touched or deleted. You can add the folder back at any time.`,
      confirm: 'Remove', danger: true,
    });
    if (!ok) return;
    try {
      const result = await api('/library/roots/remove', { method: 'POST', body: { path } });
      toast(`Removed. ${fmt.plural(result.hidden_tracks, 'song')} hidden from the library.`);
      await loadSettings(); bumpLibrary(); loadAbout();
    } catch (error) { notifyError(error); }
  }
  async function rescan() {
    try { const { job } = await api('/library/scan', { method: 'POST' }); trackJob(job); toast('Looking for new and changed music…'); } catch (error) { notifyError(error); }
  }
  const roots = settings.library.roots;
  return html`<${Card} icon="folder" title="Music library" hint="Music Toolkit reads the tags of the files in these folders. It never changes your files unless you use a tool that says so.">
    ${roots.length === 0 && html`<p class="subtle">No folders yet.</p>`}
    <ul class="root-list">${roots.map((path) => html`<li key=${path}>
      <${Icon} name="folder" size=${16} /><span class="path">${path}</span>
      <button class="icon-btn" aria-label="Remove ${path}" onClick=${() => remove(path)}><${Icon} name="trash" size=${16} /></button></li>`)}</ul>
    <div class="row-actions">
      <${Button} kind="primary" icon="plus" onClick=${addMusicFolder}>Add music folder<//>
      <${Button} icon="refresh" disabled=${!roots.length} onClick=${rescan}>Scan for new music<//>
      <span class="subtle">${about ? fmt.plural(about.tracks, 'song') + ' in the library' : ''}</span>
    </div>
    <${Switch} checked=${settings.app.rescan_on_launch} onChange=${(v) => save({ app: { rescan_on_launch: v } })}>Look for new music every time the app starts<//>
  <//>`;
}

// When Better mixes asks MusicBrainz by itself. As it came, only once the person has asked it themselves: an online lookup is never started before they started one.
const MIX_FACT_CHOICES = [
  ['after_asking', 'After the first time I ask, on Better mixes'],
  ['on', 'Always'],
  ['off', 'Never: only when I ask'],
];

function OnlineCard({ settings }) {
  return html`<${Card} icon="globe" title="Online lookups" hint="Off until you turn them on. Each one sends only what it needs to find an answer, and the answers are kept inside the app: nothing is ever written into your music folders.">
    <${Switch} checked=${settings.app.lyrics_lrclib} onChange=${(v) => save({ app: { lyrics_lrclib: v } })}>Look up lyrics on lrclib.net when a song has none<//>
    <p class="note"><${Icon} name="info" size=${14} /><span>Sends the artist, title, album and length of the song that is showing its lyrics. Lyrics in the file or in a <code>.lrc</code> file beside it always come first. You can also look up one song at a time from its lyrics page, with this switched off.</span></p>
    <${Switch} checked=${settings.app.release_radar} onChange=${(v) => save({ app: { release_radar: v } })}>Look for new releases by artists I play, about once a day<//>
    <p class="note"><${Icon} name="info" size=${14} /><span>With a ListenBrainz username (Accounts above) it asks ListenBrainz, which knows your listens. Otherwise it asks MusicBrainz about the artists you play most, one request each, and needs a contact there. The results appear on Discover, New releases, where you can also check by hand with this switched off. Nothing is downloaded.</span></p>
    <label class="field narrow"><span>Ask MusicBrainz by itself about new artists and songs, for the mixes</span>
      <select value=${settings.app.better_mixes_auto} onChange=${(e) => save({ app: { better_mixes_auto: e.target.value } })}>
        ${MIX_FACT_CHOICES.map(([value, label]) => html`<option value=${value} key=${value}>${label}</option>`)}
      </select></label>
    <p class="note"><${Icon} name="info" size=${14} /><span>When music comes in that no mix of a kind of music or of a decade can place, it asks MusicBrainz the kind of music of its artist and the year each song first came out, in the background, one question a second. It sends the name of the artist, or the artist and the title of the song, and needs a contact there. What it found is on the <a href=${href('/tools/mixes')}>Better mixes</a> page.</span></p>
  <//>`;
}

function ListenCard({ settings }) {
  return html`<${Card} icon="radio" title="Radio and podcasts" hint="Radio stations come from the Radio Browser directory and podcasts from Apple's podcast directory. Each is asked only when you look for something there, and sends only your search words.">
    <${Switch} checked=${settings.app.podcast_refresh} onChange=${(v) => save({ app: { podcast_refresh: v } })}>Check my podcasts for new episodes every few hours while the app is open<//>
    <p class="note"><${Icon} name="info" size=${14} /><span>It asks the feed of each show you follow (not Apple) whether anything has come out, at most about every six hours, and only while you follow a show. You can always check by hand on the Podcasts screen with this switched off.</span></p>
    <div class="row-actions">
      <${Button} icon="refresh" onClick=${() => checkForNewEpisodes()}>Check for new episodes now<//>
      <${Button} icon="mic" onClick=${() => go('/podcasts')}>Open Podcasts<//>
      <${Button} icon="radio" onClick=${() => go('/radio')}>Open Radio<//>
    </div>
    <p class="note"><${Icon} name="info" size=${14} /><span>Listening to a station or a show is not part of your music history, statistics or mixes. Only where you stopped in an episode, and your favorite stations, are kept (inside the app, never in your music folders).</span></p>
  <//>`;
}

/** What the DJ draws on and how it chooses, in the words the code uses (the numbers are the ones it runs with). */
function DjCard() {
  const [tick, setTick] = useState(0);
  const { sets } = useStore(dj);
  const { data } = useAsync(() => api('/dj/status'), [tick]);
  async function forget() {
    if (!(await confirmDialog({ title: 'Forget the skips', message: 'The DJ will forget which songs you skipped. What you played is not touched.', confirm: 'Forget', danger: true }))) return;
    try {
      const done = await api('/dj/skips', { method: 'DELETE' });
      toast(`Forgot ${fmt.plural(done.removed, 'skip')}`, 'success');
      setTick((n) => n + 1);
    } catch (error) { notifyError(error); }
  }
  const rows = data && [
    ['Songs it can choose from', fmt.number(data.songs)],
    ['Played lately', `${fmt.number(data.kinds.familiar)} (in the last 180 days)`],
    ['To rediscover', `${fmt.number(data.kinds.rediscover)} (played, but not for 180 days or more)`],
    ['Never played', fmt.number(data.kinds.new)],
    ['Albums it can play in order', `${fmt.number(data.albums)} (albums with four songs or more)`],
    ['Skips noted', `${fmt.number(data.skips)} (${fmt.number(data.skips_30d)} in the last 30 days)`],
  ];
  return html`<${Card} icon="sparkles" title="DJ" hint="An endless queue chosen from your listening history, with the reason for each song. It works inside the app, where your library is, from what you have played: no account, no model, nothing sent anywhere. Start it from Home.">
    ${rows && html`<ul class="diag-list" aria-label="What the DJ has to draw on">${rows.map(([label, detail]) => html`<li class="diag" key=${label}><${Icon} name="info" size=${15} /><strong>${label}</strong><span>${detail}</span></li>`)}</ul>`}
    <${Switch} checked=${sets} onChange=${setSets}>Play in sets: a run of an album in its own order, more of one artist, a genre or a decade, instead of one song at a time<//>
    <details class="how">
      <summary>How the DJ chooses</summary>
      <ul>
        <li><strong>Sets.</strong> The queue is a programme of short sets of three to five songs, each with an idea that is named under the song: a run of an album in its own order (from the first song while you have played fewer than a third of its songs, from the song that ranks best once you know it), more of one artist from more than one album, songs of one genre or one decade by different artists, what you played within 20 minutes of the song that is playing, songs you played most in one year and have not played since, and songs added in the last 30 days that you have not played. A set is never of the type of the one before it, and a theme (this album, this artist, this genre) does not come back inside eight sets. What you played lately rests: a song played just now ranks lower, and so does its artist, by an amount that halves with every three days since. Switch sets off for the DJ to choose one song at a time.</li>
        <li><strong>What goes with what is playing.</strong> The last three songs steer the next ones: songs you played within 20 minutes of them, songs of the same genre and the same years, and what you play a lot (the song, and the artist).</li>
        <li><strong>Familiar, Mixed, New to you.</strong> Songs are of three kinds: played lately, not played for 180 days or more (to rediscover) and never played. The slider is the share of each: 75, 20 and 5 percent at Familiar; 50, 25 and 25 at Mixed; 15, 25 and 60 at New to you. Moving it changes what is waiting in the queue.</li>
        <li><strong>Time of day.</strong> A song you mostly play around this hour of the day weighs more.</li>
        <li><strong>Skips.</strong> A song you leave inside ten seconds is not offered for three days and weighs less for weeks after; its artist weighs a little less for the next three hours. A song you leave between ten and thirty seconds counts half.</li>
        <li><strong>Never</strong> the same artist twice in a row, no more than a third of any thirty songs from one artist, and no song twice inside sixty (a library too small for that repeats sooner).</li>
      </ul>
      <p class="subtle">How much each of these weighs is a judgment, not a measurement. Each reason shown under a song is a number counted from your history.</p>
    </details>
    <div class="row-actions">
      <${Button} icon="trash" disabled=${!data?.skips} onClick=${forget}>Forget the skips<//>
    </div>
  <//>`;
}

/** The DJ's voice: shown where the DJ is (anywhere), and says in it whether this server has one. */
function VoiceCard() {
  const asked = useStore(voice, (s) => s.available != null);
  if (!asked) return null;
  return html`<${Card} icon="mic" title="DJ voice" hint="A few words before some of the songs the DJ chooses, said by a program on this server (nothing is sent anywhere). The sentence is built from what the DJ counted, such as the number of times you played the song; a small model on this server, if there is one, may put it in other words, and anything it adds that was not counted is thrown away and not said.">
    <${VoiceSettings} />
  <//>`;
}

/** Whether this server can run a Jam, checked beforehand, and a button that tries one whole before anybody is waiting. Not shown where a Jam cannot be run (the desktop app). */
function JamCard() {
  const available = useStore(jam, (s) => s.available === true);
  if (!available) return null;
  return html`<${Card} icon="users" title="Jam" hint="Passengers add songs to the music from their own phones: they scan a code, and a small page opens on the internet through Tailscale Funnel for as long as the Jam runs. Nothing else of yours is opened. Check here that this server is ready, so that starting one on the road is one tap.">
    <${JamSettings} />
  <//>`;
}

/** Tries the saved key or token against its service. `before` saves anything typed but not yet saved. */
function TestButton({ service, before }) {
  const [result, setResult] = useState(null); // null | 'working' | { ok, message }
  async function run() {
    setResult('working');
    if (before && !(await before())) return setResult(null);
    try {
      setResult(await api(`/settings/test/${service}`, { method: 'POST' }));
    } catch (error) {
      setResult({ ok: false, message: error.message });
    }
  }
  return html`<${Button} icon="link" disabled=${result === 'working'} onClick=${run}>${result === 'working' ? 'Testing…' : 'Test connection'}<//>
    ${result && result !== 'working' && html`<span class="test-result ${result.ok ? 'ok' : 'bad'}" role="status"><${Icon} name=${result.ok ? 'check' : 'alert'} size=${14} /><span>${result.message}</span></span>`}`;
}

/** Whether plays are reaching ListenBrainz: up to date, how many are waiting, or what went wrong. */
function ScrobbleStatus() {
  const [status, setStatus] = useState(null);
  const load = () => api('/scrobbler').then(setStatus).catch(() => {});
  useEffect(() => {
    load();
    const id = setInterval(load, 5000);
    return () => clearInterval(id);
  }, []);
  async function retry() {
    try {
      setStatus(await api('/scrobbler/retry', { method: 'POST' }));
    } catch (error) {
      notifyError(error);
    }
  }
  if (!status || !status.has_token) return null;
  const wait = status.next_attempt_at ? Math.max(0, Math.round(status.next_attempt_at - Date.now() / 1000)) : 0;
  const line = !status.active
    ? 'Not sending: ListenBrainz or recording plays is switched off above.'
    : status.state === 'rejected'
      ? status.last_error
      : status.state === 'waiting'
        ? `${status.last_error} Trying again in ${wait < 90 ? fmt.plural(wait, 'second') : fmt.plural(Math.round(wait / 60), 'minute')}.`
        : status.pending
          ? `${fmt.plural(status.pending, 'play')} waiting to be sent.`
          : `Up to date.${status.sent ? ` ${fmt.plural(status.sent, 'play')} sent since the app started.` : ''}`;
  const refused = status.refused
    ? ` ${fmt.plural(status.refused, 'play')} that ListenBrainz refused ${status.refused === 1 ? 'was' : 'were'} skipped${status.last_refused ? ` (latest: “${status.last_refused}”)` : ''}.`
    : '';
  return html`<p class="status-line ${status.active ? status.state : 'off'}" role="status" aria-label="Scrobbling status">${line}${refused}
    ${status.active && (status.state === 'rejected' || status.state === 'waiting') && html` <button class="link" onClick=${retry}>Try again</button>`}</p>`;
}

function AccountsCard({ settings }) {
  const [mb, setMb] = useState(settings.musicbrainz.contact);
  const [lbUser, setLbUser] = useState(settings.listenbrainz.username);
  const [lbToken, setLbToken] = useState('');
  const [lfKey, setLfKey] = useState('');
  const [lfSecret, setLfSecret] = useState('');
  const lb = settings.listenbrainz;
  const lf = settings.lastfm;

  const saveMusicBrainz = async () => mb === settings.musicbrainz.contact || Boolean(await save({ musicbrainz: { contact: mb } }));
  const saveListenBrainz = async () => {
    const patch = {};
    if (lbUser !== lb.username) patch.username = lbUser;
    if (lbToken) patch.user_token = lbToken;
    if (!Object.keys(patch).length) return true;
    const saved = await save({ listenbrainz: patch });
    if (saved) setLbToken('');
    return Boolean(saved);
  };
  const saveLastFm = async () => {
    const patch = {};
    if (lfKey) patch.api_key = lfKey;
    if (lfSecret) patch.api_secret = lfSecret;
    if (!Object.keys(patch).length) return true;
    const saved = await save({ lastfm: patch });
    if (saved) { setLfKey(''); setLfSecret(''); }
    return Boolean(saved);
  };

  return html`<${Card} icon="globe" title="Accounts and services" hint="All optional and free. Nothing is sent anywhere until you turn it on. “Test connection” saves what you typed and tries it.">
    <div class="service">
      <h3>MusicBrainz <span class="badge">tag lookups</span></h3>
      <p class="subtle">MusicBrainz asks apps to identify themselves with a contact address. Used when filling in missing song tags, and to look for new releases when you do not use ListenBrainz.</p>
      <div class="inline-form"><input type="email" aria-label="MusicBrainz contact email" placeholder="you@example.com" value=${mb} onInput=${(e) => setMb(e.target.value)} />
        <${Button} onClick=${() => save({ musicbrainz: { contact: mb } })}>Save<//></div>
      <div class="row-actions"><${TestButton} service="musicbrainz" before=${saveMusicBrainz} /></div>
    </div>
    <div class="service">
      <h3>ListenBrainz <span class="badge">recommendations, new releases and listening history</span></h3>
      <p class="subtle">A free, non-profit home for your listening history. Create an account at listenbrainz.org, then copy your user token from its profile page.</p>
      <${Switch} checked=${lb.enabled} onChange=${(v) => save({ listenbrainz: { enabled: v } })}>Use ListenBrainz<//>
      <div class="form-grid">
        <label class="field"><span>Username</span><input type="text" value=${lbUser} placeholder="your ListenBrainz username" onInput=${(e) => setLbUser(e.target.value)} /></label>
        <label class="field"><span>User token ${lb.has_token ? html`<em class="ok">saved</em>` : ''}</span>
          <input type="password" value=${lbToken} placeholder=${lb.has_token ? 'Enter a new token to replace it' : 'Paste your token'} autocomplete="off" onInput=${(e) => setLbToken(e.target.value)} /></label>
      </div>
      <${Switch} checked=${lb.scrobble} onChange=${(v) => save({ listenbrainz: { scrobble: v } })}>Record what I play in this app to ListenBrainz<//>
      <${Switch} checked=${lb.now_playing} onChange=${(v) => save({ listenbrainz: { now_playing: v } })}>Also show what I'm playing right now (shown for a few minutes, never kept as a listen)<//>
      <${ScrobbleStatus} />
      <div class="row-actions">
        <${Button} onClick=${saveListenBrainz}>Save ListenBrainz<//>
        <${TestButton} service="listenbrainz" before=${saveListenBrainz} />
        ${lb.has_token && html`<${Button} kind="danger-ghost" onClick=${() => save({ listenbrainz: { user_token: '' } }, 'Token removed')}>Remove token<//>`}
      </div>
    </div>
    <div class="service">
      <h3>Last.fm <span class="badge">more recommendations</span></h3>
      <p class="subtle">Optional extra source of similar-artist suggestions. Create a free API account at last.fm/api.</p>
      <${Switch} checked=${lf.enabled} onChange=${(v) => save({ lastfm: { enabled: v } })}>Use Last.fm<//>
      <div class="form-grid">
        <label class="field"><span>API key ${lf.has_key ? html`<em class="ok">saved</em>` : ''}</span><input type="password" value=${lfKey} placeholder=${lf.has_key ? 'Enter a new key to replace it' : 'API key'} autocomplete="off" onInput=${(e) => setLfKey(e.target.value)} /></label>
        <label class="field"><span>Shared secret ${lf.has_secret ? html`<em class="ok">saved</em>` : ''}</span><input type="password" value=${lfSecret} placeholder=${lf.has_secret ? 'Enter a new secret to replace it' : 'Shared secret'} autocomplete="off" onInput=${(e) => setLfSecret(e.target.value)} /></label>
      </div>
      <div class="row-actions">
        <${Button} onClick=${saveLastFm}>Save Last.fm<//>
        <${TestButton} service="lastfm" before=${saveLastFm} />
      </div>
    </div>
  <//>`;
}

function LayoutsCard({ settings }) {
  const [organize, setOrganize] = useState(settings.library.canonical_scheme);
  const [device, setDevice] = useState(settings.sync.device_scheme);
  return html`<${Card} icon="layers" title="Folder layouts" hint="How files are named when you tidy the library or copy music to a player. Fields: {album_artist} {artist} {album} {title} {track:02d} {disc} {year} {ext}. Use Library tools, Organize files to preview and apply it.">
    <label class="field"><span>Tidy up the library as</span><input type="text" value=${organize} onInput=${(e) => setOrganize(e.target.value)} /></label>
    <label class="field"><span>Copy to players as</span><input type="text" value=${device} onInput=${(e) => setDevice(e.target.value)} /></label>
    <${Button} onClick=${() => save({ library: { canonical_scheme: organize }, sync: { device_scheme: device } })}>Save layouts<//>
  <//>`;
}

const RIP_QUALITIES = [['320', '320 kbps: the best'], ['256', '256 kbps'], ['192', '192 kbps'], ['128', '128 kbps: smallest']];

function DiscsCard({ settings }) {
  const d = settings.disc;
  const roots = settings.library.roots;
  const [scheme, setScheme] = useState(d.rip_scheme);
  const set = (patch) => save({ disc: patch });
  return html`<${Card} icon="cd" title="Discs" hint="How audio CDs are ripped into the library, and what burning starts from. Each disc can be done differently on the Discs screen; these are what it starts from.">
    <label class="field narrow"><span>Format</span>
      <select value=${d.rip_format} onChange=${(e) => set({ rip_format: e.target.value })}>
        <option value="flac">FLAC: exactly the disc, about half the size</option><option value="mp3">MP3: small files that play anywhere</option>
      </select></label>
    <label class="field narrow"><span>MP3 quality</span>
      <select value=${d.rip_mp3_quality} onChange=${(e) => set({ rip_mp3_quality: e.target.value })}>
        ${RIP_QUALITIES.map(([value, label]) => html`<option value=${value} key=${value}>${label}</option>`)}
      </select></label>
    <label class="field narrow"><span>Accuracy</span>
      <select value=${d.rip_accuracy} onChange=${(e) => set({ rip_accuracy: e.target.value })}>
        <option value="verified">Verified: read twice and compare</option><option value="fast">Fast: read once</option>
      </select></label>
    <label class="field"><span>Rip into</span>
      <select value=${roots.includes(d.rip_root) ? d.rip_root : ''} onChange=${(e) => set({ rip_root: e.target.value })}>
        <option value="">${roots.length ? 'The first music folder' : 'Add a music folder first'}</option>
        ${roots.map((path) => html`<option value=${path} key=${path}>${path}</option>`)}
      </select></label>
    <label class="field"><span>Folder and file names (empty: the same layout as “Tidy up the library as”)</span>
      <input type="text" class="mono" spellcheck="false" value=${scheme} onInput=${(e) => setScheme(e.target.value)} /></label>
    <${Button} onClick=${() => set({ rip_scheme: scheme.trim() })}>Save the layout<//>
    <${Switch} checked=${d.rip_cover} onChange=${(v) => set({ rip_cover: v })}>Put the album's cover picture in the songs and in their folder<//>
    <${Switch} checked=${d.eject_after_rip} onChange=${(v) => set({ eject_after_rip: v })}>Eject the disc when it is done, unless a part of it could not be read perfectly<//>
    <${Switch} checked=${d.eject_after_burn} onChange=${(v) => set({ eject_after_burn: v })}>Eject a burned disc when it is done<//>
    <${Switch} checked=${d.burn_verify} onChange=${(v) => set({ burn_verify: v })}>After burning a data disc, read every file back and compare it<//>
    <${Switch} checked=${d.burn_gapless} onChange=${(v) => set({ burn_gapless: v })}>Burn music CDs without gaps between the songs, where the recorder can<//>
    <p class="note"><${Icon} name="info" size=${14} /><span>Finding the album sends the disc's table of contents (how long each song is) to musicbrainz.org, once the contact email under Accounts and services is set, and fetches the cover from the Cover Art Archive. Nothing else leaves this computer.</span></p>
    <div class="row-actions"><${Button} icon="cd" onClick=${() => go('/discs')}>Open Discs<//></div>
  <//>`;
}

function UpdatesCard({ settings }) {
  const { status } = useStore(updates);
  if (!desktop?.update || !status) return null;
  const busy = ['checking', 'downloading', 'ready'].includes(status.state);
  const line = {
    idle: 'Not checked yet.',
    checking: 'Checking for a newer version…',
    'up-to-date': `You have the latest version (${status.current}).${status.checkedAt ? ` Checked ${fmt.ago(status.checkedAt / 1000)}.` : ''}`,
    downloading: `Downloading version ${status.version}… ${status.percent}%`,
    ready: `Version ${status.version} is ready. It installs when you close the app, or now if you restart.`,
    error: status.error || 'The last check did not work.',
    disabled: 'Updates only work in the installed app.',
  }[status.state] || '';
  return html`<${Card} icon="download" title="Updates" hint="New versions come from this project's page on GitHub. They download in the background and install when you close the app. Nothing is sent but the request for the version file.">
    <p class="status-line ${status.state}" role="status">${line}</p>
    ${status.state === 'downloading' && html`<div class="progress"><div style=${{ width: status.percent + '%' }}></div></div>`}
    <${Switch} checked=${settings.app.auto_update} onChange=${async (on) => { if (await save({ app: { auto_update: on } })) desktop.update.setAuto(on); }}>Look for updates automatically<//>
    <div class="row-actions">
      <${Button} icon="refresh" disabled=${busy || status.state === 'disabled'} onClick=${() => desktop.update.check()}>Check for updates<//>
      ${status.state === 'ready' && html`<${Button} kind="primary" icon="check" onClick=${() => desktop.update.install()}>Restart and install ${status.version}<//>`}
    </div>
  <//>`;
}

function ServerUpdateCard() {
  const update = useServerUpdate();
  if (desktop || !update.card.show) return null;  // (the desktop app updates itself, above; a server on another system than Linux has no updater)
  return html`<${Card} icon="download" title="Update this server" hint="Installs a newer version of Music Toolkit on the computer that runs it, from this project's page on GitHub, and starts it again. Everything that needs the network is done while the music plays; the music stops for about a minute while the new version is put in. The database is copied first, and if the new version does not start, the old one and the database are put back.">
    <${ServerUpdate} update=${update} />
  <//>`;
}

// ------------------------------------------------------------ window and tray (desktop app only)

function WindowCard({ settings }) {
  const [shell, setShell] = useState(null);
  useEffect(() => { desktop.desktopInfo?.().then(setShell).catch(() => {}); }, []);
  async function choose(value) {
    if (await save({ app: { close_action: value } })) desktop.setCloseAction(value);
  }
  return html`<${Card} icon="sliders" title="Window and tray" hint="The tray icon sits by the clock. Its menu has Play/Pause, Next, Previous and Quit, and clicking it shows or hides the window.">
    <label class="field narrow"><span>When I close the window</span>
      <select value=${settings.app.close_action} onChange=${(e) => choose(e.target.value)}>
        ${CLOSE_CHOICES.map(([value, label]) => html`<option value=${value} key=${value}>${label}</option>`)}
      </select></label>
    ${shell && !shell.tray && html`<p class="note"><${Icon} name="info" size=${14} /><span>This computer shows no tray icon, so closing the window always quits the app.</span></p>`}
    <div class="row-actions"><${Button} icon="x" onClick=${() => desktop.quit()}>Quit Music Toolkit<//></div>
  <//>`;
}

// ------------------------------------------------------------ on a phone or a Mac

function InstallCard() {
  const address = location.origin;
  const { installed, note } = installAdvice({ protocol: location.protocol, hostname: location.hostname, standalone: openedAsApp() });
  function copy() {
    navigator.clipboard?.writeText(address).then(() => toast('Address copied', 'success', 1800), () => toast('Select the address and copy it', 'info'));
  }
  return html`<${Card} icon="phone" title="Use it on your phone or Mac" hint=${installed ? 'This is the installed app: it opens from its icon, with no browser around it.' : 'Open this app from an icon on a Home Screen or in a Dock, like any other app.'}>
    <label class="field"><span>This server's address</span>
      <span class="inline-form">
        <input type="text" readonly value=${address} onFocus=${(e) => e.target.select()} aria-label="This server's address" />
        <${Button} icon="copy" onClick=${copy}>Copy<//>
      </span></label>
    ${note === 'local' && html`<p class="note warn"><${Icon} name="alert" size=${14} /><span>This address works only on the computer that runs the app. To use the app from a phone, the server has to be reached by a name or address the phone can open (the server guide, <code>packaging/linux/README.md</code>, shows how to do that with Tailscale).</span></p>`}
    ${note === 'http' && html`<p class="note warn"><${Icon} name="alert" size=${14} /><span>This address is <code>http</code>, not <code>https</code>. A phone can still put it on its Home Screen, but it opens like a bookmark, and the page that says the server cannot be reached is not available. <code>tailscale serve</code> gives the server an <code>https</code> address.</span></p>`}
    ${!installed && html`<${Fragment}>
      <h3 class="install-h">iPhone or iPad</h3>
      <ol class="steps">
        <li>Put the Tailscale app on the phone and sign in to the account the server is on.</li>
        <li>Open this address in Safari. If the page asks for the token, sign in with the sign-in link or paste the token (a server that signs in your Tailscale account does not ask: see below).</li>
        <li>Press Share, then <strong>Add to Home Screen</strong>.</li>
        <li>Open <strong>Music Kit</strong> from the Home Screen. It stays signed in. If it says it cannot reach the server, open the Tailscale app and check that it is connected.</li>
      </ol>
      <h3 class="install-h">Mac</h3>
      <ol class="steps">
        <li>Safari (macOS Sonoma or later): <strong>File, Add to Dock</strong>. Chrome and Edge: the menu, then <strong>Install</strong>.</li>
        <li>Open it from the Dock. It opens in its own window, and the media keys work.</li>
      </ol>
    <//>`}
    <p class="subtle">On an iPhone the volume is the phone's own buttons, and the equalizer, the loudness levelling and the crossfade are not offered: they are what would stop the music when the screen locks.</p>
  <//>`;
}

// ------------------------------------------------------------ how much of a song this device streams

function StreamingCard() {
  const { streamKbps } = useStore(ui);
  const about = useStore(library, (s) => s.about);
  const converting = about?.transcoding;
  function choose(value) {
    setStreamKbps(value);
    toast(Number(value) > 0 ? `From the next song, songs are streamed at ${value} kbps or less.` : 'From the next song, songs are streamed as they are stored.', 'success', 3500);
  }
  return html`<${Card} icon="phone" title="Streaming quality" hint="How much of a song this device asks the server for. Away from home on mobile data, a lower quality uses a lot less of it.">
    <label class="field narrow"><span>Quality on this device</span>
      <select value=${streamKbps} onChange=${(e) => choose(e.target.value)}>
        ${STREAM_QUALITIES.map((q) => html`<option key=${q.kbps} value=${q.kbps}>${q.label}</option>`)}
      </select></label>
    ${converting && (converting.available
      ? html`<p class="subtle">The server can convert songs (ffmpeg ${converting.ffmpeg || ''}). A song that is bigger than the quality chosen is converted to MP3 on the way and kept on the server: the second time it plays at once, and the first time it can take a few seconds to start.</p>`
      : html`<p class="note warn"><${Icon} name="alert" size=${14} /><span>This server cannot convert songs (${converting.reason}), so every song is sent as it is stored, whatever is chosen here.</span></p>`)}
  <//>`;
}

// ------------------------------------------------------------ the remote

function RemoteCard({ settings }) {
  const me = useStore(speaker);
  const [name, setName] = useState(me.name);
  const keep = () => {
    if (name.trim() === me.name) return;
    setSpeakerName(name);
    toast('Saved', 'success', 2200);
  };
  return html`<${Card} icon="speaker" title="Remote" hint="Every screen with this app open, signed in to this server, can control the music on the others: open Remote on your phone and choose this one. Its name and whether it may be controlled are kept on this device.">
    <label class="field narrow"><span>Name of this screen</span>
      <input type="text" maxlength="60" value=${name} onInput=${(e) => setName(e.target.value)} onBlur=${keep} onKeyDown=${(e) => e.key === 'Enter' && keep()} /></label>
    <${Switch} checked=${me.controllable} onChange=${(on) => { setControllable(on); toast(on ? 'Other devices can control this one' : 'Other devices can see what plays here but not control it', 'success', 2800); }}>Let other devices control the music here<//>
    <p class="subtle">${me.on ? 'Other devices can see this screen now.' : 'This screen has not reached the server yet.'} <a href=${href('/remote')}>Open Remote</a></p>
    <${JoinServer} settings=${settings} />
  <//>`;
}

/** Also be a speaker on another server. For the Windows app, whose own server is on this computer only: joined to the Pi, a phone that uses the Pi can control it. */
function JoinServer({ settings }) {
  const remote = settings?.remote || { server: '', has_token: false };
  const [server, setServer] = useState(remote.server);
  const [token, setToken] = useState('');
  const [result, setResult] = useState(null);
  const [busy, setBusy] = useState(false);
  const { data: status, reload } = useAsync(() => api('/remote/upstream'), [remote.server, remote.has_token]);
  const changed = server.trim() !== remote.server || token !== '';

  async function saveAndTest() {
    setBusy(true);
    try {
      const patch = { server: server.trim() };
      if (token) patch.token = token;
      const saved = await saveSettings({ remote: patch });
      setServer(saved.remote.server);
      setToken('');
      setResult(saved.remote.server ? await api('/remote/upstream/test', { method: 'POST' }) : null);
      reload();
    } catch (error) {
      notifyError(error);
    } finally {
      setBusy(false);
    }
  }
  async function leave() {
    setBusy(true);
    try {
      await saveSettings({ remote: { server: '', token: '' } });
      setServer('');
      setToken('');
      setResult(null);
      toast('This app no longer shows up on the other server', 'success', 2800);
      reload();
    } catch (error) {
      notifyError(error);
    } finally {
      setBusy(false);
    }
  }
  const STATES = { ok: 'Connected: a phone that uses that server can control this app.', waiting: 'Not tried yet.', off: '' };
  const said = result || (status && status.on && { ok: status.state === 'ok', message: status.message || STATES[status.state] || '' });

  return html`<details class="join-server" open=${Boolean(remote.server)}>
    <summary>Also be a speaker on another server</summary>
    <p class="subtle">For the Windows app: its own server is on this computer only, so a phone cannot reach it. Give the address of the server your phone uses (your Pi) and that server's token (the one its sign-in link carries), and this app shows up there too.</p>
    <label class="field"><span>Server address</span>
      <input type="url" inputmode="url" placeholder="https://pi.example.ts.net" value=${server} autocomplete="off" onInput=${(e) => setServer(e.target.value)} /></label>
    <label class="field"><span>Its token ${remote.has_token ? html`<em class="ok">saved</em>` : ''}</span>
      <input type="password" value=${token} placeholder=${remote.has_token ? 'Enter a new token to replace it' : 'Paste the token'} autocomplete="off" onInput=${(e) => setToken(e.target.value)} /></label>
    <div class="row-actions">
      <${Button} kind="primary" icon="check" disabled=${busy || !(changed || remote.server)} onClick=${saveAndTest}>${changed ? 'Save and test' : 'Test again'}<//>
      ${remote.server && html`<${Button} icon="x" disabled=${busy} onClick=${leave}>Stop<//>`}
    </div>
    ${said && said.message && html`<p class=${`note ${said.ok ? 'ok' : 'warn'}`} role="status"><${Icon} name=${said.ok ? 'check' : 'alert'} size=${14} /><span>${said.message}</span></p>`}
  </details>`;
}

// ------------------------------------------------------------ how this device signs in

/** What the app does so that a device stays signed in, and the way out: the cookie lasts `days` days, and the key kept in this browser signs the device in again if the browser has lost the cookie. */
function KeptSignedIn({ days }) {
  const saved = savedKey();
  const until = saved ? new Date(saved.expires * 1000).toLocaleDateString(undefined, { dateStyle: 'medium' }) : null;
  async function signOut() {
    try {
      await signOutHere();
    } catch (error) {
      notifyError(error);
    }
  }
  return html`<${Fragment}>
    <p>It stays signed in for ${days} days. ${until ? html`This browser also keeps a key that signs the device in again if the browser loses the cookie; the key is good until <strong>${until}</strong> and is renewed each time the app is opened.` : 'This browser does not keep the key that would sign the device in again if it lost the cookie (its storage is blocked).'}</p>
    <div class="row-actions"><${Button} icon="x" onClick=${signOut}>Sign out of this device<//></div>
  <//>`;
}

function SignInCard() {
  const { data } = useAsync(() => api('/session'), []);
  const advice = signInAdvice(data); // (nothing yet, or an app that has no token: nothing to say)
  if (advice.state === 'open') return null;
  const copy = (text, what) => navigator.clipboard?.writeText(text).then(() => toast(`${what} copied`, 'success', 1800), () => toast('Select the text and copy it', 'info'));
  const who = html`<strong>${advice.login}</strong>`;
  const inToken = 'This device is signed in with the token.';
  return html`<${Card} icon="user" title="How this device signs in">
    ${advice.state === 'tailscale' && html`<${Fragment}>
      <p>Tailscale signs this device in as ${who}. No token is needed, and this device stays signed in for as long as that account is on the server's list.</p>
      <p class="subtle">To stop signing an account in, take it off <code>tailscale_logins</code> in the <code>[server]</code> section of config.toml on the server and restart it: its devices are signed out at once.</p>
    <//>`}
    ${advice.state === 'unlisted' && html`<${Fragment}>
      <p>${inToken} Tailscale says it belongs to ${who}, which this server does not sign in. To sign that account in without a token, add it to <code>tailscale_logins</code> in the <code>[server]</code> section of config.toml on the server, and restart it.</p>
      <pre class="line">${advice.entry}</pre>
      <div class="row-actions"><${Button} icon="copy" onClick=${() => copy(advice.entry, 'Login')}>Copy the login<//></div>
    <//>`}
    ${advice.state === 'offer' && html`<${Fragment}>
      <p>${inToken} Tailscale says it belongs to ${who}. The server can sign that account in without a token, on every device of yours. Add this line to the <code>[server]</code> section of config.toml on the server, then restart it:</p>
      <pre class="line">${advice.line}</pre>
      <div class="row-actions"><${Button} icon="copy" onClick=${() => copy(advice.line, 'Line')}>Copy the line<//></div>
    <//>`}
    ${advice.state === 'remembered' && html`<p>Tailscale signed this device in, and it stays signed in for as long as that account is on the server's list. This visit did not come through <code>tailscale serve</code>, so Tailscale named no one now.</p>`}
    ${advice.state === 'token' && html`<p>${inToken} Tailscale did not say who it is, so the server cannot sign it in by itself. Open the server at its <code>tailscale serve</code> address (<code>https://</code> and the name ending in <code>.ts.net</code>), not at its local name or its IP address, and the server learns which account this is.</p>`}
    ${data?.by === 'token' && data.remember_days > 0 && html`<${KeptSignedIn} days=${data.remember_days} />`}
  <//>`;
}

// ------------------------------------------------------------ diagnostics

const KEY_NAMES = { playpause: 'Play/Pause', next: 'Next', previous: 'Previous', stop: 'Stop' };
const CLOSE_CHOICES = [
  ['tray_if_playing', 'Keep playing in the tray if music is playing, otherwise quit'],
  ['tray', 'Always keep running in the tray'],
  ['quit', 'Quit'],
];
const failed = (part) => part && part.error;

/** The report as rows: { ok: true | false | null, label, detail }. null means "just so you know". */
function diagnosticRows(report, keys, update, shell, lock, connection) {
  const rows = connection ? [connection] : [];
  const { database: db, library, drives, devices, phones, discs, services, jobs, host, storage, tailscale } = report;
  if (failed(db)) rows.push({ ok: false, label: 'Library database', detail: db.error });
  else {
    rows.push({ ok: true, label: 'Library database', detail: `${fmt.bytes(db.size)} · ${fmt.plural(db.songs, 'song')} · ${fmt.plural(db.plays, 'play')} recorded · ${fmt.plural(db.playlists, 'playlist')}` });
    if (db.missing) rows.push({ ok: false, label: 'Songs that cannot be found', detail: `${fmt.number(db.missing)} (usually an unplugged drive). See Library tools, Missing files.` });
  }
  if (failed(library)) rows.push({ ok: false, label: 'Music folders', detail: library.error });
  else if (!library.length) rows.push({ ok: null, label: 'Music folders', detail: 'None added yet.' });
  else for (const f of library) rows.push({ ok: f.available, label: 'Music folder', detail: f.available ? `${f.path}${f.free != null ? ` · ${fmt.bytes(f.free)} free of ${fmt.bytes(f.total)}` : ''}` : `${f.path} · not found. Is the drive connected?` });
  if (failed(drives)) rows.push({ ok: false, label: 'Drives', detail: drives.error });
  else rows.push({ ok: null, label: 'Drives', detail: drives.length ? drives.map((d) => `${d.mount_path} (${[d.fs, d.removable ? 'removable' : null].filter(Boolean).join(', ')})`).join(' · ') : 'None found.' });
  if (failed(host)) rows.push({ ok: false, label: 'This computer', detail: host.error });
  else if (host) rows.push(...computerRows(host, fmt));
  if (failed(storage)) rows.push({ ok: false, label: 'Drive of a music folder', detail: storage.error });
  else if (storage) rows.push(...driveRows(storage, fmt));
  if (tailscale) rows.push(...tailscaleRows(tailscale)); // (nothing where Tailscale is not installed; a part that failed says so in the same shape)
  if (failed(devices)) rows.push({ ok: false, label: 'Devices', detail: devices.error });
  else for (const d of devices) rows.push({ ok: d.connected, label: `${d.kind === 'mtp' ? 'Phone or player' : 'Device'} “${d.label}”`, detail: `${d.connected ? 'connected' : d.kind === 'mtp' ? 'not connected (plug it in, unlock it and choose File transfer)' : 'not connected'} · ${fmt.plural(d.synced, 'song')} copied${d.last_synced_at ? ` · last synced ${fmt.date(d.last_synced_at)}` : ''}` });
  if (failed(phones)) rows.push({ ok: false, label: 'Phones and players', detail: phones.error });
  else if (phones?.supported) rows.push({ ok: phones.available, label: 'Phones and players without a drive letter', detail: phones.available ? 'the helper that talks to them is installed' : phones.reason });
  if (failed(discs)) rows.push({ ok: false, label: 'CD and DVD drives', detail: discs.error });
  else if (discs?.supported || discs?.available) {
    const words = { none: 'no disc', loading: 'reading', audio: 'audio CD', mixed: 'audio CD', data: 'data disc', unknown: 'disc not recognised' };
    rows.push({
      ok: discs.available && !discs.error,
      label: 'CD and DVD drives',
      detail: !discs.available ? discs.reason : discs.error ? discs.error
        : discs.drives.length ? discs.drives.map((d) => `${d.id} ${d.name || ''} (${words[d.media] || d.media}${d.writer ? `, writes ${(d.writes || []).join(', ') || 'discs'}` : ''})`).join(' · ') : 'the helper that reads discs is installed; no drive was found',
    });
  }
  if (!failed(services)) {
    const lb = services.listenbrainz;
    const sc = lb.scrobbler;
    rows.push({
      ok: !lb.has_token ? null : sc?.state === 'rejected' || sc?.state === 'waiting' ? false : true,
      label: 'ListenBrainz',
      detail: !lb.has_token ? 'No token saved.' : `token saved · recording plays ${lb.scrobble && lb.enabled ? 'on' : 'off'}${sc && sc.active ? ` · ${sc.state}${sc.pending ? `, ${fmt.plural(sc.pending, 'play')} waiting` : ''}${sc.last_error ? `: ${sc.last_error}` : ''}` : ''}`,
    });
    rows.push({ ok: null, label: 'Last.fm and MusicBrainz', detail: `Last.fm key ${services.lastfm.has_key ? 'saved' : 'not set'} · MusicBrainz contact ${services.musicbrainz.has_contact ? 'set' : 'not set'}` });
  }
  if (update) rows.push({ ok: update.state === 'error' ? false : null, label: 'Updates', detail: update.state === 'error' ? update.error : `${update.state}${update.version ? ` (${update.version})` : ''} · this is ${update.current}` });
  if (shell) {
    const word = (CLOSE_CHOICES.find(([value]) => value === shell.closeAction) || [])[1];
    rows.push({ ok: shell.tray ? true : null, label: 'Tray icon', detail: shell.tray ? `shown · closing the window: ${word ? word.toLowerCase() : shell.closeAction}` : 'This computer shows no tray icon, so closing the window always quits the app.' });
  }
  if (keys) {
    const lost = Object.entries(keys).filter(([, held]) => !held).map(([key]) => KEY_NAMES[key] || key);
    rows.push({ ok: lost.length === 0, label: 'Keyboard media keys', detail: lost.length === 0 ? 'Play/Pause, Next, Previous and Stop are claimed by this app.' : `Another program is holding: ${lost.join(', ')}. Close other media players or restart the computer.` });
  }
  if (lock && !desktop) {
    const kinds = { track: 'a song', episode: 'an episode', station: 'a radio station', nothing: 'nothing playing yet' };
    rows.push({
      ok: null,
      label: 'Lock screen and headphone buttons',
      detail: lock.actions.length
        ? `last given for ${kinds[lock.kind] || lock.kind}: ${lock.actions.join(', ')}. A phone shows one pair of buttons, skipping by seconds (an episode) or the song before and after (a song), never both.`
        : 'This browser has no media controls to give them to.',
    });
  }
  if (!failed(jobs) && jobs.recent_failures.length) for (const j of jobs.recent_failures) rows.push({ ok: false, label: 'A task failed', detail: `${j.title}: ${j.error}` });
  return rows;
}

function reportText(report, rows) {
  const home = report.paths.home;
  const hide = (text) => (home ? String(text).split(home).join('~') : String(text));
  const lines = [
    `Music Toolkit ${report.app.version} on ${report.app.platform} (Python ${report.app.python}, ${report.app.installed ? 'installed app' : 'from source'})`,
    `Report made ${report.generated_at}`,
    `Data folder: ${report.paths.data_dir}`,
    '',
    ...rows.map((r) => `${r.ok === true ? '[ok]  ' : r.ok === false ? '[!!]  ' : '[..]  '}${r.label}: ${r.detail}`),
  ];
  return hide(lines.join('\n'));
}

function DiagnosticsCard() {
  const { status: update } = useStore(updates);
  const [result, setResult] = useState(null); // { report, keys }
  const [busy, setBusy] = useState(false);

  async function run() {
    setBusy(true);
    try {
      const [report, keys, shell, connection] = await Promise.all([api('/system/diagnostics'), desktop?.mediaKeys ? desktop.mediaKeys() : null, desktop?.desktopInfo ? desktop.desktopInfo() : null, connectionRow()]);
      setResult({ report, keys, shell, lock: lockScreenReport(), connection });
    } catch (error) {
      notifyError(error);
    }
    setBusy(false);
  }
  const rows = result ? diagnosticRows(result.report, result.keys, desktop?.update ? update : null, result.shell, result.lock, result.connection) : [];
  return html`<${Card} icon="wrench" title="Diagnostics" hint="Checks the library, folders, drives, accounts and keyboard keys, and writes a report you can copy when something does not work. It never includes passwords, tokens or keys.">
    <div class="row-actions">
      <${Button} icon="search" disabled=${busy} onClick=${run}>${busy ? 'Checking…' : result ? 'Check again' : 'Run diagnostics'}<//>
      ${result && html`<${Button} icon="copy" onClick=${() => navigator.clipboard?.writeText(reportText(result.report, rows)).then(() => toast('Report copied', 'success', 2200), () => toast('Could not copy. Select the text instead.', 'error'))}>Copy report<//>`}
      ${result && desktop?.openPath && html`<${Button} icon="folder" onClick=${() => desktop.openPath(result.report.paths.logs)}>Open the logs folder<//>`}
    </div>
    ${result && html`<ul class="diag-list" aria-label="Diagnostics results">${rows.map((r, i) => html`<li class="diag ${r.ok === true ? 'ok' : r.ok === false ? 'bad' : ''}" key=${i}>
      <${Icon} name=${r.ok === true ? 'check' : r.ok === false ? 'alert' : 'info'} size=${15} /><strong>${r.label}</strong><span>${r.detail}</span></li>`)}</ul>`}
  <//>`;
}

function LogViewer() {
  const [data, setData] = useState(null);
  useEffect(() => { api('/system/logs', { params: { tail: 400 } }).then(setData).catch(notifyError); }, []);
  if (!data) return html`<${Spinner} />`;
  return html`<p class="subtle path">${data.path}</p><pre class="log">${data.lines.join('\n') || 'The log is empty.'}</pre>`;
}

function AppearanceCard() {
  const { theme, accent, density } = useStore(ui);
  const isPreset = ACCENTS.some((a) => a.id === accent);
  const current = accentHex(accent);
  return html`<${Card} icon="sliders" title="Appearance" hint="How the app looks on this computer. Whatever colour you choose, text on it and in it stays easy to read.">
    <label class="field narrow"><span>Theme</span>
      <select value=${theme} onChange=${(e) => setTheme(e.target.value)}><option value="dark">Dark</option><option value="light">Light</option></select></label>
    <div class="field">
      <span id="accent-label">Accent colour</span>
      <div class="swatch-row" role="group" aria-labelledby="accent-label">
        ${ACCENTS.map((a) => html`<button type="button" key=${a.id} class="swatch ${accent === a.id ? 'on' : ''}" style=${{ '--swatch': a.hex, '--on-swatch': readableOn(a.hex) }}
          aria-label=${a.name} aria-pressed=${accent === a.id} title=${a.name} onClick=${() => setAccent(a.id)}>${accent === a.id && html`<${Icon} name="check" size=${15} />`}</button>`)}
        <label class="swatch custom ${isPreset ? '' : 'on'}" style=${{ '--swatch': current, '--on-swatch': readableOn(current) }} title="Any colour">
          <input type="color" value=${current} aria-label="Custom accent colour" onInput=${(e) => setAccent(e.target.value)} />
          ${isPreset ? html`<${Icon} name="edit" size=${14} />` : html`<${Icon} name="check" size=${15} />`}
        </label>
      </div>
    </div>
    <label class="field narrow"><span>Density</span>
      <select value=${density} onChange=${(e) => setDensity(e.target.value)}><option value="comfortable">Comfortable</option><option value="compact">Compact: more on screen</option></select></label>
  <//>`;
}

/** What the list of copies says, one row each as [ok, label, detail]: how often, what each folder holds, whether they are late, and what went wrong last time. */
function backupRows(status) {
  const when = (iso) => { const ms = Date.parse(iso); return Number.isFinite(ms) ? fmt.ago(ms / 1000) : 'a while ago'; };
  const rows = [[null, 'Schedule', status.hours > 0
    ? `${status.hours === 1 ? 'Every hour' : `Every ${status.hours} hours`}. The newest ${status.keep} are kept in each folder.`
    : `Off: a copy is made only when you press the button. The newest ${status.keep} are kept in each folder.`]];
  status.folders.forEach((folder, index) => {
    const label = index === 0 ? "App's folder" : 'Another folder';
    if (folder.copies) rows.push([true, label, `${folder.folder}: ${fmt.plural(folder.copies, 'copy', 'copies')}, ${fmt.bytes(folder.size)}. The newest was made ${when(folder.newest)}.`]);
    else if (index > 0 && !folder.there) rows.push([false, label, `${folder.folder}: the folder is not there. Is the drive connected?`]);
    else rows.push([null, label, `${folder.folder}: no copy yet.`]);
  });
  if (status.overdue) rows.push([false, 'Late', 'At least one folder has no copy newer than three times the time between copies. Press the button; if that does not help, the activity log says why.']);
  const missing = new Set(status.folders.filter((folder, index) => index > 0 && !folder.there).map((folder) => folder.folder));  // (said by the folder's own row)
  (status.last?.problems || []).filter((p) => !missing.has(p.folder)).forEach((p) => rows.push([false, 'Last copy', `${p.folder}: ${p.problem}`]));
  return rows;
}

function DataCard({ about }) {
  const { data: copies, reload } = useAsync(() => api('/system/backups'), []);
  async function backup() {
    try {
      const result = await api('/system/backup', { method: 'POST' });
      toast(result.copies.length > 1 ? `Backup saved in ${result.copies.length} places. The first: ${result.path}` : `Backup saved: ${result.path}`, 'success', 9000);
      result.problems.forEach((p) => toast(`Not saved in ${p.folder}: ${p.problem}`, 'error', 12000));
    } catch (error) { notifyError(error); }
    reload();
  }
  return html`<${Card} icon="drive" title="Data">
    ${about && html`<dl class="info-grid">
      <dt>Version</dt><dd>${about.version}</dd>
      <dt>Data folder</dt><dd class="path">${about.data_dir}${desktop?.openPath ? html` <button class="icon-btn" aria-label="Open data folder" onClick=${() => desktop.openPath(about.data_dir)}><${Icon} name="external" size=${14} /></button>` : ''}</dd>
      <dt>Library database</dt><dd class="path">${about.db_path} (${fmt.bytes(about.db_size)})</dd>
    </dl>`}
    <p class="subtle">Your play history, playlists, ratings and favorites live only in the library database. Your music files are separate.</p>
    ${copies && html`<ul class="diag-list" aria-label="Copies of the database">${backupRows(copies).map(([ok, label, detail], i) => html`<li class="diag ${ok === true ? 'ok' : ok === false ? 'bad' : ''}" key=${i}>
      <${Icon} name=${ok === true ? 'check' : ok === false ? 'alert' : 'info'} size=${15} /><strong>${label}</strong><span>${detail}</span></li>`)}</ul>`}
    <div class="row-actions">
      <${Button} icon="download" onClick=${backup}>Back up the database now<//>
      <${Button} icon="list" onClick=${() => openModal({ title: 'Activity log', width: 820, render: () => html`<${LogViewer} />` })}>View the activity log<//>
    </div>
  <//>`;
}

export function SettingsView() {
  const settings = useStore(library, (s) => s.settings);
  const about = useStore(library, (s) => s.about);
  useEffect(() => { loadSettings().catch(notifyError); loadAbout().catch(() => {}); }, []);
  if (!settings) return html`<${Spinner} />`;
  return html`<${PageHeader} title="Settings" />
    <div class="settings">
      <${LibraryCard} settings=${settings} about=${about} />
      <${AccountsCard} settings=${settings} />
      <${OnlineCard} settings=${settings} />
      <${ListenCard} settings=${settings} />
      <${DjCard} />
      <${VoiceCard} />
      <${JamCard} />
      <${LayoutsCard} settings=${settings} />
      <${DiscsCard} settings=${settings} />
      <${UpdatesCard} settings=${settings} />
      <${ServerUpdateCard} />
      ${desktop?.setCloseAction && html`<${WindowCard} settings=${settings} />`}
      ${!desktop && html`<${InstallCard} />`}
      ${!desktop && html`<${StreamingCard} />`}
      <${RemoteCard} settings=${settings} />
      ${!desktop && html`<${SignInCard} />`}
      <${AppearanceCard} />
      <${DiagnosticsCard} />
      <${DataCard} about=${about} />
    </div>`;
}

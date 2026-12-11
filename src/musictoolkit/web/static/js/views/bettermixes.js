// Better mixes: how much of the library a mix of a kind of music or of a decade can use, and asking MusicBrainz for what it cannot.
import { api, fmt, html, useEffect, useRef, useState, useStore } from '../lib.js';
import { Icon } from '../icons.js';
import { Button, JobBanner, PageHeader, Spinner, Switch } from '../components.js';
import { href, jobs, library, notifyError, onJobFinished, saveSettings, toast, trackJob } from '../state.js';
import { askLine, autoLine, doneLine, introLine, sourcesLine, startLabel, yearsLine } from '../mixrows.js';

const WATCHED = ['mix-facts'];
const moment = (iso) => new Date(iso).toLocaleString([], { month: 'short', day: 'numeric', hour: 'numeric', minute: '2-digit' });

export function BetterMixesView() {
  const rev = useStore(library, (s) => s.rev);
  const { items: jobItems } = useStore(jobs);
  const [{ info, error }, setRead] = useState({ info: null, error: null });
  const reads = useRef(0);
  // Reads what the page shows; only the last read asked for is shown. It can be waited for, so that the switch shows what was saved as soon as the save is answered.
  async function load() {
    const mine = ++reads.current;
    try {
      const fresh = await api('/tools/mixes/info');
      if (mine === reads.current) setRead({ info: fresh, error: null });
    } catch (failed) {
      if (mine === reads.current) setRead({ info: null, error: failed });
    }
  }
  useEffect(() => { load(); return () => { reads.current += 1; }; }, [rev]); // (a read still on its way when the page goes, or reads again, is not shown)
  const busy = jobItems.some((job) => WATCHED.includes(job.kind) && (job.status === 'running' || job.status === 'queued'));

  useEffect(() => onJobFinished((job) => {
    if (job.kind !== 'mix-facts') return;
    if (job.status === 'done' && job.result) toast(doneLine(job.result), job.result.stopped ? 'info' : 'success', 12000);
    else if (job.status === 'cancelled') toast('Stopped. What was answered is kept.', 'info', 9000);
  }), []); // (what was found, and what the last time it was asked came to, are read again with every page when a job ends: state.js)

  if (error) return html`<${PageHeader} title="Better mixes" /><p class="subtle">${error.message}</p>`;
  if (!info) return html`<${PageHeader} title="Better mixes" /><${Spinner} />`;

  async function ask() {
    try {
      const { job } = await api('/tools/mixes/ask', { method: 'POST' });
      trackJob(job);
    } catch (error) {
      notifyError(error);
    }
  }

  async function turn(on) {
    try {
      await saveSettings({ app: { better_mixes_auto: on ? 'on' : 'off' } });
      await load();
    } catch (error) {
      notifyError(error);
    }
  }

  const left = info.artists.to_ask + info.songs.to_ask;
  return html`
    <${PageHeader} title="Better mixes" subtitle="A mix of one kind of music or one decade holds only songs that are known to be of it. MusicBrainz knows the kind of music of an artist and the year a song first came out, which the tags of a song often do not say." />
    <div class="stat-row">
      <div class="stat"><strong>${fmt.number(info.coverage.family)}</strong><span>${info.coverage.family === 1 ? 'song has' : 'songs have'} a kind of music</span></div>
      <div class="stat"><strong>${fmt.number(info.coverage.decade)}</strong><span>${info.coverage.decade === 1 ? 'song has' : 'songs have'} a decade</span></div>
      <div class="stat"><strong>${fmt.number(info.artists.to_ask)}</strong><span>${info.artists.to_ask === 1 ? 'artist' : 'artists'} to ask about</span></div>
      <div class="stat"><strong>${fmt.number(info.songs.to_ask)}</strong><span>${info.songs.to_ask === 1 ? 'song' : 'songs'} to ask about</span></div>
    </div>
    <${JobBanner} kinds=${WATCHED} />
    <p class="fix-look">${introLine(info)}</p>
    <p class="subtle">${sourcesLine(info)}</p>
    <p class="subtle">${yearsLine(info)}</p>
    <p class="fix-look">${askLine(info)}</p>
    ${!info.contact_set && html`<p class="hint-card"><${Icon} name="info" size=${14} /><span>MusicBrainz asks every app to send a contact email with its requests. <a href=${href('/settings')}>Add yours in Settings</a> first.</span></p>`}
    <div class="row-actions">
      <${Button} kind="primary" icon="search" disabled=${busy || !info.contact_set || !left} onClick=${ask}>${startLabel(info)}<//>
      <a class="btn" href=${href('/mixes')}>See the mixes</a>
    </div>
    ${info.contact_set && html`<${Switch} checked=${info.auto.on} onChange=${turn}>Ask by itself whenever new music comes in<//>
      <p class="subtle auto-line">${autoLine(info, moment)}</p>`}
    <p class="hint-card subtle"><${Icon} name="info" size=${14} /><span>Nothing in your files is changed: what MusicBrainz says is kept in the library's own database, and a song that it knows nothing of is asked about again after a month. A kind of music from the tags of the song itself always comes before what MusicBrainz says of the artist.</span></p>`;
}

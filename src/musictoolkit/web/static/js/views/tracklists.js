// Complete albums: ask MusicBrainz what each album should hold, and list the albums that the library has only in part (their page shows the songs that are not there, greyed out).
import { api, fmt, html, useAsync, useEffect, useState, useStore } from '../lib.js';
import { Icon } from '../icons.js';
import { Button, Cover, Empty, JobBanner, PageHeader, Spinner } from '../components.js';
import { href, jobs, library, notifyError, onJobFinished, toast, trackJob } from '../state.js';
import { albumLine, doneLine, introLine, shortLine, startLabel } from '../tracklistrows.js';

const WATCHED = ['tracklists'];
const PAGE = 50;

function Short({ item }) {
  return html`<a class="short-album" href=${href(`/album/${item.key}`)}>
    <${Cover} albumKey=${item.key} name=${item.album} size=56 />
    <span class="short-text">
      <strong>${item.album}</strong>
      <span class="subtle">${[item.year, item.artist].filter(Boolean).join(' · ')}</span>
      <span class="meter" role="img" aria-label=${albumLine(item)}><i style=${{ width: `${Math.round((100 * item.have) / item.total)}%` }}></i></span>
      <span class="subtle">${albumLine(item)}</span>
    </span>
  </a>`;
}

export function TracklistsView() {
  const rev = useStore(library, (s) => s.rev);
  const { items: jobItems } = useStore(jobs);
  const [version, setVersion] = useState(0);
  const [later, setLater] = useState([]); // the pages after the first one
  const [loading, setLoading] = useState(false);
  const { data: info, error } = useAsync(() => api('/tools/tracklists/info'), [rev, version]);
  const { data: first } = useAsync(() => api('/tools/tracklists/albums', { params: { offset: 0, limit: PAGE } }), [rev, version]);
  const busy = jobItems.some((job) => WATCHED.includes(job.kind) && (job.status === 'running' || job.status === 'queued'));

  useEffect(() => setLater([]), [first]);

  useEffect(() => onJobFinished((job) => {
    if (job.kind !== 'tracklists') return;
    setVersion((v) => v + 1);
    if (job.status === 'done' && job.result) toast(doneLine(job.result), job.result.stopped ? 'info' : 'success', 12000);
    else if (job.status === 'cancelled') toast('Stopped. What was found is kept.', 'info', 9000);
  }), []);

  if (error) return html`<${PageHeader} title="Complete albums" /><p class="subtle">${error.message}</p>`;
  if (!info || !first) return html`<${PageHeader} title="Complete albums" /><${Spinner} />`;

  const shown = [...first.items, ...later];

  async function start(force) {
    try {
      const { job } = await api('/tools/tracklists/start', { method: 'POST', body: { force } });
      trackJob(job);
    } catch (error) {
      notifyError(error);
    }
  }

  async function showMore() {
    setLoading(true);
    try {
      const page = await api('/tools/tracklists/albums', { params: { offset: shown.length, limit: PAGE } });
      setLater((prev) => [...prev, ...page.items]);
    } catch (error) {
      notifyError(error);
    } finally {
      setLoading(false);
    }
  }

  const asked = info.found + info.none;
  return html`
    <${PageHeader} title="Complete albums" subtitle="MusicBrainz knows what each album holds. For an album you have only some of, its page lists every song, the ones you do not have greyed out, and your songs are put in the order the artist chose." />
    <div class="stat-row">
      <div class="stat"><strong>${fmt.number(info.albums)}</strong><span>${info.albums === 1 ? 'album' : 'albums'} to look up</span></div>
      <div class="stat"><strong>${fmt.number(asked)}</strong><span>looked up</span></div>
      <div class="stat"><strong>${fmt.number(info.incomplete.albums)}</strong><span>${info.incomplete.albums === 1 ? 'album' : 'albums'} in part</span></div>
      <div class="stat"><strong>${fmt.number(info.incomplete.songs)}</strong><span>${info.incomplete.songs === 1 ? 'song' : 'songs'} missing</span></div>
    </div>
    <${JobBanner} kinds=${WATCHED} />
    <p class="fix-look">${introLine(info)}</p>
    ${!info.contact_set && html`<p class="hint-card"><${Icon} name="info" size=${14} /><span>MusicBrainz asks every app to send a contact email with its requests. <a href=${href('/settings')}>Add yours in Settings</a> first.</span></p>`}
    <div class="row-actions">
      ${info.due > 0
        ? html`<${Button} kind="primary" icon="search" disabled=${busy || !info.contact_set} onClick=${() => start(false)}>${startLabel(info)}<//>`
        : html`<${Button} icon="search" disabled=${busy || !info.contact_set || !info.albums} onClick=${() => start(true)}>${startLabel(info)}<//>`}
      ${info.due > 0 && asked > 0 && html`<${Button} icon="refresh" disabled=${busy || !info.contact_set} onClick=${() => start(true)}>Ask about every album again<//>`}
    </div>
    ${shown.length === 0
      ? asked > 0
        ? html`<${Empty} icon="check" title="Every album that was found is whole"><p>${shortLine(info) || 'The albums you have hold every song that MusicBrainz lists.'}</p><//>`
        : null
      : html`
        <h2 class="section-title">Albums you have in part</h2>
        <p class="subtle">${shortLine(info)}</p>
        <div class="short-list">${shown.map((item) => html`<${Short} key=${item.key} item=${item} />`)}</div>
        ${first.total > shown.length && html`<p class="more-row"><${Button} disabled=${loading} onClick=${showMore}>Show more (${fmt.number(first.total - shown.length)} left)<//></p>`}`}
    <p class="hint-card subtle"><${Icon} name="info" size=${14} /><span>Only an album that the library has two songs or more of is looked up, and only one whose tracklist holds four in five of your songs is used (a song that is called something else on the album keeps it from being so). Nothing in your files is changed: the order and the missing songs are kept in the library's own database.</span></p>`;
}

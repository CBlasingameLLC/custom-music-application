// Fix albums: find albums that the library holds in pieces, show what would be written to the files, and write what is ticked as one batch that can be undone.
import { api, fmt, html, useAsync, useEffect, useRef, useState, useStore } from '../lib.js';
import { Icon } from '../icons.js';
import { Button, Empty, JobBanner, PageHeader, Spinner } from '../components.js';
import { addMusicFolder, confirmDialog } from '../dialogs.js';
import { href, jobs, library, notifyError, onJobFinished, toast, trackJob } from '../state.js';
import { undoTagEdit } from '../tagtools.js';
import { KINDS, askLabel, askLine, askedLine, batchLine, by, chosenLine, confirmText, foundAskedLine, foundLabel, foundLine, foundSoFarLine, historyLine, howMany, kindHelp, kindTitle, leftLine, lookLine, moreSongs, nowLabel, replaced, rowChanges, rowNotes, songsWritten, staleLine, startsTickedItem, suggestionLabel, unwritableLine, written } from '../albumrows.js';

const WATCHED = ['albums-scan', 'tags', 'years', 'song-albums'];
const PAGE = 20;

const when = (iso) => {
  const date = new Date(iso);
  return Number.isNaN(date.getTime()) ? '' : fmt.ago(date.getTime() / 1000);
};

function Song({ row }) {
  const changes = rowChanges(row);
  const notes = rowNotes(row);
  return html`<li class="fix-row">
    <span class="fix-song"><strong>${row.title}</strong><span class="subtle" title=${row.file}>${row.file}</span></span>
    <span class="fix-changes">
      ${changes.map((change) => html`<span class="fix-change" key=${change.label}>
        <em>${change.label}</em>${change.from && html`<s>${change.from}</s>`}<b>${change.to}</b>
      </span>`)}
    </span>
    ${notes.length > 0 && html`<span class="fix-notes subtle">${notes.join(' ')}</span>`}
  </li>`;
}

function Card({ fix, ticked, onTick }) {
  const owner = by(fix);
  const suggestion = suggestionLabel(fix);
  return html`<section class="fix-card ${ticked ? '' : 'off'}">
    <header class="fix-head">
      <input type="checkbox" checked=${ticked} onChange=${(event) => onTick(event.target.checked)} aria-label=${`Write to ${fix.album}`} />
      <span class="fix-title"><strong>${fix.album}</strong>${owner && html`<span class="subtle"> · ${owner}</span>`}</span>
      <span class="chip ${fix.kind === 'names' ? 'ok' : 'good'}">${kindTitle(fix.kind)}</span>
      ${suggestion && html`<span class="chip ok">${suggestion}</span>`}
      <span class="spacer"></span>
      <span class="subtle">${howMany(fix)} written to</span>
    </header>
    <ul class="fix-says">${written(fix).map((line) => html`<li key=${line}>${line}</li>`)}</ul>
    ${fix.sources.length > 0 && html`<p class="fix-from subtle">${nowLabel(fix)}: ${replaced(fix)}</p>`}
    <ul class="fix-rows" aria-label=${`Songs of ${fix.album}`}>${fix.rows.map((row) => html`<${Song} key=${row.id} row=${row} />`)}</ul>
    ${moreSongs(fix, fix.rows.length) && html`<p class="fix-more subtle">${moreSongs(fix, fix.rows.length)}</p>`}
  </section>`;
}

function Look({ info, busy, refresh }) {
  const [scan, setScan] = useState(null); // { jobId, result, index, items, total }
  const [pending, setPending] = useState(null);
  const [kind, setKind] = useState('');
  const [ticked, setTicked] = useState(() => new Set());
  const [loading, setLoading] = useState(false);
  const [left, setLeft] = useState(null);
  const pendingRef = useRef(null);
  pendingRef.current = pending;
  // Which look the page is on: it moves on each time a look is asked for, so that what the look before it was still being asked (its list, a kind of it, more of it, what it left alone) is thrown away when
  // the answer comes, and so is the error the server gives for it ("That list is out of date": the server keeps only the last look, and that is the one the page has moved on to).
  const latest = useRef(0);

  async function open(jobId, result) {
    const mine = latest.current;
    try {
      const { items: index } = await api(`/tools/albums/index/${jobId}`);
      const page = await api(`/tools/albums/fixes/${jobId}`, { params: { offset: 0, limit: PAGE } });
      if (latest.current !== mine) return;
      setTicked(new Set(index.filter(startsTickedItem).map((one) => one.id)));
      setKind('');
      setLeft(null);
      setScan({ jobId, result, index, items: page.items, total: page.total });
    } catch (error) {
      if (latest.current === mine) notifyError(error);
    }
  }

  async function look() {
    latest.current += 1;
    setScan(null);
    try {
      const { job } = await api('/tools/albums/scan', { method: 'POST' });
      pendingRef.current = job.id; // before the job can finish, not after the next render
      setPending(job.id);
      trackJob(job);
    } catch (error) {
      notifyError(error);
    }
  }

  useEffect(() => {
    if (info.scan) open(info.scan.job_id, info.scan); // pick up where the last visit left off
  }, []);

  useEffect(() => onJobFinished((job) => {
    if (job.kind === 'albums-scan' && job.id === pendingRef.current) {
      setPending(null);
      if (job.status === 'done') open(job.id, job.result);
    } else if (job.kind === 'years') {
      if (job.status === 'done' && job.result) {
        toast(askedLine(job.result), job.result.stopped ? 'info' : 'success', 12000);
        if (job.result.asked) look(); // what MusicBrainz said is in the next look
      } else if (job.status === 'cancelled') {
        toast('Stopped. What MusicBrainz has said is kept.', 'info', 9000);
      }
    } else if (job.kind === 'song-albums') {
      if (job.status === 'done' && job.result) {
        toast(foundAskedLine(job.result), job.result.stopped ? 'info' : 'success', 12000);
        if (job.result.asked) look(); // what MusicBrainz said is in the next look
      } else if (job.status === 'cancelled') {
        toast('Stopped. What MusicBrainz has said is kept.', 'info', 9000);
      }
    } else if (job.kind === 'tags' && job.status === 'done' && job.result) {
      refresh();
      if ('albums' in job.result || job.result.undo) {
        const line = staleLine(job.result);
        if (line) toast(line, 'info', 12000);
        look(); // what is left, now that the files say something else
      }
    }
  }), []);

  async function showKind(next) {
    const mine = latest.current;
    setKind(next);
    try {
      const page = await api(`/tools/albums/fixes/${scan.jobId}`, { params: { kind: next, offset: 0, limit: PAGE } });
      if (latest.current === mine) setScan((prev) => prev && { ...prev, items: page.items, total: page.total });
    } catch (error) {
      if (latest.current === mine) notifyError(error);
    }
  }

  async function showMore() {
    const mine = latest.current;
    setLoading(true);
    try {
      const page = await api(`/tools/albums/fixes/${scan.jobId}`, { params: { kind, offset: scan.items.length, limit: PAGE } });
      if (latest.current === mine) setScan((prev) => prev && { ...prev, items: [...prev.items, ...page.items], total: page.total });
    } catch (error) {
      if (latest.current === mine) notifyError(error);
    } finally {
      setLoading(false);
    }
  }

  async function showLeft(event) {
    if (!event.target.open || left || !scan) return;
    const mine = latest.current;
    try {
      const answer = await api(`/tools/albums/left/${scan.jobId}`);
      if (latest.current === mine) setLeft(answer);
    } catch (error) {
      if (latest.current === mine) notifyError(error);
    }
  }

  const index = scan?.index || [];
  const ofKind = (one) => !kind || one.kind === kind;
  const chosen = index.filter((one) => ticked.has(one.id));
  const songs = songsWritten(chosen);
  const artists = chosen.filter((one) => one.kind === 'artists').length;
  const years = chosen.filter((one) => one.kind === 'years').length;
  const titles = chosen.filter((one) => one.kind === 'titles').length;
  const tick = (ids, on) => setTicked((prev) => { const next = new Set(prev); ids.forEach((id) => (on ? next.add(id) : next.delete(id))); return next; });

  async function write() {
    const ok = await confirmDialog(confirmText(chosen.length - artists - years - titles, songs, artists, years, titles));
    if (!ok) return;
    try {
      const { job } = await api('/tools/albums/apply', { method: 'POST', body: { job_id: scan.jobId, ids: chosen.map((one) => one.id) } });
      trackJob(job);
    } catch (error) {
      notifyError(error);
    }
  }

  async function ask() {
    try {
      const { job } = await api('/tools/albums/years/ask', { method: 'POST', body: { job_id: scan.jobId } });
      trackJob(job);
    } catch (error) {
      notifyError(error);
    }
  }

  async function askSongs() {
    try {
      const { job } = await api('/tools/albums/found/ask', { method: 'POST', body: { job_id: scan.jobId } });
      trackJob(job);
    } catch (error) {
      notifyError(error);
    }
  }

  const result = scan?.result;
  return html`
    <div class="row-actions">
      <${Button} kind="primary" icon="search" disabled=${busy || !info.has_folders} onClick=${look}>${scan || pending ? 'Look again' : 'Look for albums to fix'}<//>
    </div>
    ${!info.has_folders && html`<${Empty} icon="folder" title="No music folder yet"><p>Add the folder your music lives in first.</p><${Button} kind="primary" icon="plus" onClick=${addMusicFolder}>Add music folder<//><//>`}
    ${result && html`
      <p class="fix-look">${lookLine(result)}</p>
      ${result.unwritable > 0 && html`<p class="subtle">${unwritableLine(result.unwritable)}</p>`}
      ${result.fixes === 0 && html`<${Empty} icon="check" title=${result.left ? 'Nothing could be fixed' : 'Every album is whole'}><p>${lookLine(result)}</p><//>`}`}
    ${result && result.found_to_ask > 0 && html`<div class="hint-card fix-ask">
      <${Icon} name="info" size=${14} /><span>${foundLine(result.found_to_ask, info.contact_set)}</span>
      <${Button} small icon="search" disabled=${busy || !info.contact_set} onClick=${askSongs}>${foundLabel(result.found_to_ask)}<//>
    </div>`}
    ${result && result.years_to_ask > 0 && html`<div class="hint-card fix-ask">
      <${Icon} name="info" size=${14} /><span>${askLine(result.years_to_ask, info.contact_set, result.found_to_ask > 0)}</span>
      <${Button} small icon="search" disabled=${busy || !info.contact_set} onClick=${ask}>${askLabel(result.years_to_ask)}<//>
    </div>`}
    ${scan && index.length > 0 && html`
      <div class="chip-row" role="group" aria-label="Which albums">
        <button type="button" class="chip ${kind === '' ? 'on' : ''}" aria-pressed=${kind === ''} onClick=${() => showKind('')}>All ${fmt.number(index.length)}</button>
        ${KINDS.filter((one) => result.kinds[one] > 0).map((one) => html`<button type="button" key=${one} class="chip ${kind === one ? 'on' : ''}" aria-pressed=${kind === one} onClick=${() => showKind(one)}>${kindTitle(one)} ${fmt.number(result.kinds[one])}</button>`)}
      </div>
      ${kind && html`<p class="subtle dup-help">${kindHelp(kind)}</p>`}
      <div class="fix-ticks">
        <${Button} small disabled=${busy} onClick=${() => tick(index.filter(ofKind).map((one) => one.id), true)}>Tick all${kind ? ' of this kind' : ''}<//>
        <${Button} small disabled=${busy} onClick=${() => tick(index.filter(ofKind).map((one) => one.id), false)}>Untick all${kind ? ' of this kind' : ''}<//>
      </div>
      <div class="enrich-bar fix-bar">
        <span class="fix-chosen">${chosenLine(chosen.length - artists - years - titles, artists, years, titles)}</span>
        <span class="spacer"></span>
        <${Button} kind="primary" icon="check" disabled=${busy || !chosen.length} onClick=${write}>Write to ${fmt.plural(songs, 'song')}<//>
      </div>
      ${scan.items.map((fix) => html`<${Card} key=${fix.id} fix=${fix} ticked=${ticked.has(fix.id)} onTick=${(on) => tick([fix.id], on)} />`)}
      ${scan.total > scan.items.length && html`<p class="more-row"><${Button} disabled=${loading} onClick=${showMore}>Show more (${fmt.number(scan.total - scan.items.length)} left)<//></p>`}`}
    ${result && result.left > 0 && html`<details class="fix-left" onToggle=${showLeft}>
      <summary>Left alone (${fmt.number(result.left)})</summary>
      ${!left ? html`<${Spinner} />` : html`<ul class="fix-left-list">
        ${left.items.map((item, number) => html`<li key=${number}><strong>${item.album}</strong> <span class="subtle">${leftLine(item)}</span></li>`)}
        ${left.total > left.items.length && html`<li class="subtle">and ${fmt.plural(left.total - left.items.length, 'more album')}</li>`}
      </ul>`}
    </details>`}`;
}

export function FixAlbumsView() {
  const rev = useStore(library, (s) => s.rev);
  const { items: jobItems } = useStore(jobs);
  const [version, setVersion] = useState(0);
  const refresh = () => setVersion((v) => v + 1);
  const { data: info, error } = useAsync(() => api('/tools/albums/info'), [rev, version]);
  const busy = jobItems.some((job) => WATCHED.includes(job.kind) && (job.status === 'running' || job.status === 'queued'));

  if (error) return html`<${PageHeader} title="Fix albums" /><p class="subtle">${error.message}</p>`;
  if (!info) return html`<${PageHeader} title="Fix albums" /><${Spinner} />`;
  const history = info.history;
  return html`
    <${PageHeader} title="Fix albums" subtitle="Find albums that your library holds in pieces, such as songs of one album filed under different artists, and make each one album. Titles that start with the number of the song, such as “01 - Intro”, are written without it. You see every change first, the files are written to, and it can be undone." />
    <div class="stat-row">
      <div class="stat"><strong>${fmt.number(info.albums)}</strong><span>${info.albums === 1 ? 'album' : 'albums'} in your library</span></div>
      <div class="stat"><strong>${fmt.number(info.one_song)}</strong><span>${info.one_song === 1 ? 'album has' : 'albums have'} one song</span></div>
    </div>
    <${JobBanner} kinds=${WATCHED} />
    <${Look} info=${info} busy=${busy} refresh=${refresh} />
    ${info.batches.length > 0 && html`<h2 class="section-title">Recent changes</h2>
      <div class="batch-list">
        ${info.batches.map((batch) => html`<div class="batch-row" key=${batch.batch_id}>
          <span class="batch-when">${when(batch.edited_at)}</span>
          <span>${batchLine(batch)}</span>
          <span class="spacer"></span>
          <${Button} small icon="undo" disabled=${busy} onClick=${() => undoTagEdit(batch.batch_id)}>Undo<//>
        </div>`)}
      </div>`}
    <p class="hint-card subtle"><${Icon} name="info" size=${14} /><span>${historyLine(history)}${!history.plays && html` <a href=${href('/history/import')}>Import your history</a>`} ${foundSoFarLine(info.found)}</span></p>`;
}

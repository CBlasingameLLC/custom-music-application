// Fill in from file names: songs that have no title, track number, artist or album get them from the names of their files and folders. Every change is shown first; what is ticked is
// written as one batch that can be undone.
import { api, fmt, html, useAsync, useEffect, useRef, useState, useStore } from '../lib.js';
import { Icon } from '../icons.js';
import { Button, Empty, JobBanner, PageHeader, Spinner } from '../components.js';
import { addMusicFolder, confirmDialog } from '../dialogs.js';
import { jobs, library, notifyError, onJobFinished, toast, trackJob } from '../state.js';
import { undoTagEdit } from '../tagtools.js';
import { KINDS, batchLine, chosenLine, confirmText, howMany, kindHelp, kindTitle, layoutLine, leftLine, lookLine, moreSongs, rowChanges, staleLine, startsTicked, unwritableLine, written } from '../namerows.js';

const WATCHED = ['names-scan', 'tags'];
const PAGE = 20;

const when = (iso) => {
  const date = new Date(iso);
  return Number.isNaN(date.getTime()) ? '' : fmt.ago(date.getTime() / 1000);
};

function Song({ row }) {
  return html`<li class="fix-row">
    <span class="fix-song"><strong>${row.file}</strong></span>
    <span class="fix-changes">
      ${rowChanges(row).map((change) => html`<span class="fix-change" key=${change.label}><em>${change.label}</em><b>${change.to}</b></span>`)}
    </span>
  </li>`;
}

function Card({ fix, ticked, onTick }) {
  return html`<section class="fix-card ${ticked ? '' : 'off'}">
    <header class="fix-head">
      <input type="checkbox" checked=${ticked} onChange=${(event) => onTick(event.target.checked)} aria-label=${`Write to ${fix.folder}`} />
      <span class="fix-title"><strong>${fix.folder}</strong></span>
      <span class="chip ${fix.kind === 'guesses' ? 'ok' : 'good'}">${kindTitle(fix.kind)}</span>
      <span class="spacer"></span>
      <span class="subtle">${howMany(fix)} written to</span>
    </header>
    <ul class="fix-says">${written(fix).map((line) => html`<li key=${line}>${line}</li>`)}</ul>
    <p class="fix-from subtle" title=${fix.path}>${fix.path}</p>
    <ul class="fix-rows" aria-label=${`Songs of ${fix.folder}`}>${fix.rows.map((row) => html`<${Song} key=${row.id} row=${row} />`)}</ul>
    ${moreSongs(fix, fix.rows.length) && html`<p class="fix-more subtle">${moreSongs(fix, fix.rows.length)}</p>`}
  </section>`;
}

function Look({ info, busy }) {
  const [scan, setScan] = useState(null); // { jobId, result, index, items, total }
  const [pending, setPending] = useState(null);
  const [kind, setKind] = useState('');
  const [ticked, setTicked] = useState(() => new Set());
  const [loading, setLoading] = useState(false);
  const [left, setLeft] = useState(null);
  const [leftOpen, setLeftOpen] = useState(false);
  const pendingRef = useRef(null);
  pendingRef.current = pending;
  // Which look the page is on: it moves on each time a look is asked for, so that what the look before it was still being asked (its list, a kind of it, more of it, what it left alone) is thrown away when
  // the answer comes, and so is the error the server gives for it ("That list is out of date": the server keeps only the last look, and that is the one the page has moved on to).
  const latest = useRef(0);

  async function open(jobId, result) {
    const mine = latest.current;
    try {
      const { items: index } = await api(`/tools/names/index/${jobId}`);
      if (latest.current !== mine) return; // (a newer look began meanwhile: the server keeps only that one, and would refuse the rest of this one)
      const page = await api(`/tools/names/fixes/${jobId}`, { params: { offset: 0, limit: PAGE } });
      if (latest.current !== mine) return;
      setTicked(new Set(index.filter((one) => startsTicked(one.kind)).map((one) => one.id)));
      setKind('');
      setLeft(null);
      setLeftOpen(false);
      setScan({ jobId, result, index, items: page.items, total: page.total });
    } catch (error) {
      if (latest.current === mine) notifyError(error);
    }
  }

  async function look() {
    latest.current += 1;
    setScan(null);
    try {
      const { job } = await api('/tools/names/scan', { method: 'POST' });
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
    if (job.kind === 'names-scan' && job.id === pendingRef.current) {
      setPending(null);
      if (job.status === 'done') open(job.id, job.result);
    } else if (job.kind === 'tags' && job.status === 'done' && job.result) {
      if ('folders' in job.result || job.result.undo) {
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
      const page = await api(`/tools/names/fixes/${scan.jobId}`, { params: { kind: next, offset: 0, limit: PAGE } });
      if (latest.current === mine) setScan((prev) => prev && { ...prev, items: page.items, total: page.total });
    } catch (error) {
      if (latest.current === mine) notifyError(error);
    }
  }

  async function showMore() {
    const mine = latest.current;
    setLoading(true);
    try {
      const page = await api(`/tools/names/fixes/${scan.jobId}`, { params: { kind, offset: scan.items.length, limit: PAGE } });
      if (latest.current === mine) setScan((prev) => prev && { ...prev, items: [...prev.items, ...page.items], total: page.total });
    } catch (error) {
      if (latest.current === mine) notifyError(error);
    } finally {
      setLoading(false);
    }
  }

  async function showLeft(event) {
    setLeftOpen(event.target.open);
    if (!event.target.open || left || !scan) return;
    const mine = latest.current;
    try {
      const answer = await api(`/tools/names/left/${scan.jobId}`);
      if (latest.current === mine) setLeft(answer);
    } catch (error) {
      if (latest.current === mine) notifyError(error);
    }
  }

  const index = scan?.index || [];
  const ofKind = (one) => !kind || one.kind === kind;
  const chosen = index.filter((one) => ticked.has(one.id));
  // (a song that is in the fix of its certainties and in the one of its guesses is written to once, when both are ticked)
  const songs = chosen.reduce((n, one) => n + one.changed - (one.with && ticked.has(one.with) ? one.shared : 0), 0);
  const tick = (ids, on) => setTicked((prev) => { const next = new Set(prev); ids.forEach((id) => (on ? next.add(id) : next.delete(id))); return next; });

  async function write() {
    const ok = await confirmDialog(confirmText(chosen.length, songs));
    if (!ok) return;
    try {
      const { job } = await api('/tools/names/apply', { method: 'POST', body: { job_id: scan.jobId, ids: chosen.map((one) => one.id) } });
      trackJob(job);
    } catch (error) {
      notifyError(error);
    }
  }

  const result = scan?.result;
  return html`
    <div class="row-actions">
      <${Button} kind="primary" icon="search" disabled=${busy || !info.has_folders} onClick=${look}>${scan || pending ? 'Look again' : 'Read the file names'}<//>
    </div>
    ${!info.has_folders && html`<${Empty} icon="folder" title="No music folder yet"><p>Add the folder your music lives in first.</p><${Button} kind="primary" icon="plus" onClick=${addMusicFolder}>Add music folder<//><//>`}
    ${result && html`
      <p class="fix-look">${lookLine(result)}</p>
      ${result.unwritable > 0 && html`<p class="subtle">${unwritableLine(result.unwritable)}</p>`}
      ${result.fixes === 0 && html`<${Empty} icon="check" title=${result.left ? 'Nothing could be filled in' : 'Nothing is blank that the names can fill in'}><p>${lookLine(result)}</p><//>`}`}
    ${scan && index.length > 0 && html`
      <div class="chip-row" role="group" aria-label="Which folders">
        <button type="button" class="chip ${kind === '' ? 'on' : ''}" aria-pressed=${kind === ''} onClick=${() => showKind('')}>All ${fmt.number(index.length)}</button>
        ${KINDS.filter((one) => result.kinds[one] > 0).map((one) => html`<button type="button" key=${one} class="chip ${kind === one ? 'on' : ''}" aria-pressed=${kind === one} onClick=${() => showKind(one)}>${kindTitle(one)} ${fmt.number(result.kinds[one])}</button>`)}
      </div>
      ${kind && html`<p class="subtle dup-help">${kindHelp(kind)}</p>`}
      <div class="fix-ticks">
        <${Button} small disabled=${busy} onClick=${() => tick(index.filter(ofKind).map((one) => one.id), true)}>Tick all${kind ? ' of this kind' : ''}<//>
        <${Button} small disabled=${busy} onClick=${() => tick(index.filter(ofKind).map((one) => one.id), false)}>Untick all${kind ? ' of this kind' : ''}<//>
      </div>
      <div class="enrich-bar fix-bar">
        <span class="fix-chosen">${chosenLine(chosen.length)}</span>
        <span class="spacer"></span>
        <${Button} kind="primary" icon="check" disabled=${busy || !chosen.length} onClick=${write}>Write to ${fmt.plural(songs, 'song')}<//>
      </div>
      ${scan.items.map((fix) => html`<${Card} key=${fix.id} fix=${fix} ticked=${ticked.has(fix.id)} onTick=${(on) => tick([fix.id], on)} />`)}
      ${scan.total > scan.items.length && html`<p class="more-row"><${Button} disabled=${loading} onClick=${showMore}>Show more (${fmt.number(scan.total - scan.items.length)} left)<//></p>`}`}
    ${result && result.left > 0 && html`<details class="fix-left" onToggle=${showLeft}>
      <summary>Left alone (${fmt.number(result.left)})</summary>
      ${!left ? (leftOpen ? html`<${Spinner} />` : null) : html`<ul class="fix-left-list">
        ${left.items.map((item, number) => html`<li key=${number}><strong>${item.folder}</strong> <span class="subtle">${leftLine(item)}</span></li>`)}
        ${left.total > left.items.length && html`<li class="subtle">and ${fmt.plural(left.total - left.items.length, 'more folder')}</li>`}
      </ul>`}
    </details>`}
    ${result && html`<p class="hint-card subtle"><${Icon} name="info" size=${14} /><span>${layoutLine(result.layout)}</span></p>`}`;
}

export function FillNamesView() {
  const rev = useStore(library, (s) => s.rev);
  const { items: jobItems } = useStore(jobs);
  const { data: info, error } = useAsync(() => api('/tools/names/info'), [rev]); // (a job that finishes bumps `rev`: the counts and the recent changes are asked for again)
  const busy = jobItems.some((job) => WATCHED.includes(job.kind) && (job.status === 'running' || job.status === 'queued'));

  if (error) return html`<${PageHeader} title="Fill in from file names" /><p class="subtle">${error.message}</p>`;
  if (!info) return html`<${PageHeader} title="Fill in from file names" /><${Spinner} />`;
  const blanks = info.blanks;
  return html`
    <${PageHeader} title="Fill in from file names" subtitle="Songs with no title, track number, artist or album get them from the names of their files and folders (02 - The Thin Ice.mp3 is the song The Thin Ice, track 2). Only blanks are filled. You see every change first, the files are written to, and it can be undone." />
    <div class="stat-row">
      <div class="stat"><strong>${fmt.number(blanks.titles)}</strong><span>${blanks.titles === 1 ? 'song has' : 'songs have'} no title</span></div>
      <div class="stat"><strong>${fmt.number(blanks.numbers)}</strong><span>${blanks.numbers === 1 ? 'song has' : 'songs have'} no track number</span></div>
      <div class="stat"><strong>${fmt.number(blanks.artists)}</strong><span>${blanks.artists === 1 ? 'song has' : 'songs have'} no artist</span></div>
      <div class="stat"><strong>${fmt.number(blanks.albums)}</strong><span>${blanks.albums === 1 ? 'song has' : 'songs have'} no album</span></div>
    </div>
    <${JobBanner} kinds=${WATCHED} />
    <${Look} info=${info} busy=${busy} />
    ${info.batches.length > 0 && html`<h2 class="section-title">Recent changes</h2>
      <div class="batch-list">
        ${info.batches.map((batch) => html`<div class="batch-row" key=${batch.batch_id}>
          <span class="batch-when">${when(batch.edited_at)}</span>
          <span>${batchLine(batch)}</span>
          <span class="spacer"></span>
          <${Button} small icon="undo" disabled=${busy} onClick=${() => undoTagEdit(batch.batch_id)}>Undo<//>
        </div>`)}
      </div>`}`;
}

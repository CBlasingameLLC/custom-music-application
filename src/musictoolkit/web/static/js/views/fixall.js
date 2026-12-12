// Fix everything: one look at what each fix of the library tools would do, then the steps that are ticked, one after another, as one job; and what each step did, with an undo for each.
import { api, fmt, html, useAsync, useEffect, useState, useStore } from '../lib.js';
import { Icon } from '../icons.js';
import { Button, Empty, JobBanner, PageHeader, Spinner } from '../components.js';
import { addMusicFolder, confirmDialog } from '../dialogs.js';
import { enc, href, jobs, library, notifyError, onJobFinished, toast, trackJob } from '../state.js';
import { undoTagEdit } from '../tagtools.js';
import {
  NOT_HERE, chosenLine, confirmText, finishedLine, lookLine, notHereLine, piecesArtistLine, piecesLine, piecesMoreLine, resultLine, runTitle, startsTicked, statusClass, statusLabel, stepHelp, stepLine, timeLine,
} from '../fixallrows.js';

const WATCHED = ['fixall-plan', 'fixall'];
const BUSY = [...WATCHED, 'tags', 'organize', 'organize-undo', 'dedupe', 'dedupe-restore', 'dedupe-purge', 'enrich', 'years', 'tracklists', 'song-albums'];

const when = (iso) => {
  const date = new Date(iso);
  return Number.isNaN(date.getTime()) ? '' : fmt.ago(date.getTime() / 1000);
};

function Step({ step, ticked, onTick }) {
  const why = timeLine(step);
  return html`<section class="fix-card ${ticked ? '' : 'off'}">
    <header class="fix-head">
      <input type="checkbox" checked=${ticked} disabled=${!step.available} onChange=${(event) => onTick(event.target.checked)} aria-label=${`Run ${step.title}`} />
      <span class="fix-title"><strong>${step.title}</strong></span>
      ${step.network && html`<span class="chip">Asks MusicBrainz</span>`}
      ${step.suggested && html`<span class="chip ok">A suggestion</span>`}
      <span class="spacer"></span>
      ${why && html`<span class="subtle">${why}</span>`}
    </header>
    <p class="fixall-line">${stepLine(step)}</p>
    <p class="fixall-help subtle">${stepHelp(step.key)}</p>
  </section>`;
}

/** The albums cut into pieces: what the look found, with the way to each artist in Mark and fix by hand. Nothing to tick: Fix everything never writes it. */
function Pieces({ pieces }) {
  if (!pieces?.artists) return null;
  const more = piecesMoreLine(pieces);
  return html`<section class="pieces-card" aria-labelledby="pieces-title">
    <header class="fix-head">
      <span class="fix-title"><strong id="pieces-title">Albums cut into pieces</strong></span>
      <span class="chip ok">Looked at by hand</span>
    </header>
    <p class="fixall-line">${piecesLine(pieces)}</p>
    <ul class="pieces-list">
      ${pieces.top.map((item) => html`<li key=${item.artist}><span>${piecesArtistLine(item)}</span>
        <a class="btn small" href=${href(`/tools/marks?artist=${enc(item.artist)}`)} aria-label=${`Look at ${item.artist} in Mark and fix by hand`}>Look</a></li>`)}
    </ul>
    ${more && html`<p class="subtle"><a href=${href('/tools/marks')}>${more} in Mark and fix by hand</a></p>`}
  </section>`;
}

function LastRun({ last, busy, running }) {
  async function undo(step) {
    for (const batch of [...step.batches].reverse()) await undoTagEdit(batch.batch_id); // (the last written is the first taken back: a song written to in two of them gets its first tags back)
  }
  return html`<h2 class="section-title">${runTitle(last, running)}${last.finished_at && html` <span class="subtle">· ${when(last.finished_at)}</span>`}</h2>
    <ul class="fixall-run" aria-label="What each step did">
      ${last.steps.map((step) => html`<li class="fixall-done" key=${step.key}>
        <span class="fix-title"><strong>${step.title}</strong></span>
        <span class="chip ${statusClass(step.status)}">${statusLabel(step.status)}</span>
        <span class="spacer"></span>
        ${step.batches.length > 0 && html`<${Button} small icon="undo" disabled=${busy} onClick=${() => undo(step)} title=${`Undo ${step.title}`}>Undo<//>`}
        <p class="fixall-result subtle">${resultLine(step)}</p>
      </li>`)}
    </ul>`;
}

function Plan({ info, busy }) {
  const plan = info.plan;
  // What the person ticked belongs to the look it was ticked on; a new look starts with the steps that can be run and have something to do (worked out as the look arrives, so that the first tick is
  // never undone by a render that comes after it).
  const [choice, setChoice] = useState({ jobId: null, keys: new Set() });
  const ticked = plan && choice.jobId === plan.job_id ? choice.keys : new Set(plan ? plan.steps.filter(startsTicked).map((step) => step.key) : []);

  async function start() {
    const chosen = plan.steps.filter((step) => ticked.has(step.key)).map((step) => step.key);
    const ok = await confirmDialog(confirmText(plan.steps, chosen));
    if (!ok) return;
    try {
      const { job } = await api('/tools/fixall/start', { method: 'POST', body: { job_id: plan.job_id, steps: chosen } });
      trackJob(job);
    } catch (error) {
      notifyError(error);
    }
  }

  async function look() {
    try {
      const { job } = await api('/tools/fixall/plan', { method: 'POST' });
      trackJob(job);
    } catch (error) {
      notifyError(error);
    }
  }

  const chosen = plan ? plan.steps.filter((step) => ticked.has(step.key)).map((step) => step.key) : [];
  const tick = (key, on) => {
    const keys = new Set(ticked);
    if (on) keys.add(key); else keys.delete(key);
    setChoice({ jobId: plan.job_id, keys });
  };
  return html`
    <div class="row-actions">
      <${Button} kind="primary" icon="search" disabled=${busy || !info.has_folders} onClick=${look}>${plan ? 'Look again' : 'Look at the library'}<//>
    </div>
    ${!info.has_folders && html`<${Empty} icon="folder" title="No music folder yet"><p>Add the folder your music lives in first.</p><${Button} kind="primary" icon="plus" onClick=${addMusicFolder}>Add music folder<//><//>`}
    ${plan && html`
      <p class="fix-look">${lookLine(plan)}</p>
      <div class="enrich-bar fix-bar one-row">
        <span class="fix-chosen">${chosenLine(plan.steps, chosen)}</span>
        <span class="spacer"></span>
        <${Button} kind="primary" icon="sparkles" disabled=${busy || !chosen.length} onClick=${start}>Fix everything<//>
      </div>
      ${plan.steps.map((step) => html`<${Step} key=${step.key} step=${step} ticked=${ticked.has(step.key)} onTick=${(on) => tick(step.key, on)} />`)}
      <${Pieces} pieces=${plan.pieces} />`}`;
}

export function FixAllView() {
  const rev = useStore(library, (s) => s.rev);
  const { items: jobItems } = useStore(jobs);
  const { data: info, error } = useAsync(() => api('/tools/fixall/info'), [rev]); // (a job that is done bumps the revision of the library: the look, the last run and what was undone are read again)
  const busy = jobItems.some((job) => BUSY.includes(job.kind) && (job.status === 'running' || job.status === 'queued'));
  const running = jobItems.some((job) => job.kind === 'fixall' && (job.status === 'running' || job.status === 'queued'));

  useEffect(() => onJobFinished((job) => {
    if (job.kind === 'fixall' && job.status === 'done' && job.result) toast(finishedLine(job.result), job.result.cancelled ? 'info' : job.result.steps.every((step) => step.status === 'done') ? 'success' : 'info', 12000);
  }), []);

  if (error) return html`<${PageHeader} title="Fix everything" /><p class="subtle">${error.message}</p>`;
  if (!info) return html`<${PageHeader} title="Fix everything" /><${Spinner} />`;
  return html`
    <${PageHeader} title="Fix everything" subtitle="Run the fixes of the library tools one after another, in the order in which each helps the next. You see what each step would do first, the files are written to, every step is one batch, and each can be undone." />
    <${JobBanner} kinds=${WATCHED} />
    <${Plan} info=${info} busy=${busy} />
    ${info.last && info.last.steps.length > 0 && html`<${LastRun} last=${info.last} busy=${busy} running=${running} />`}
    <p class="hint-card subtle"><${Icon} name="info" size=${14} /><span>${notHereLine()} ${NOT_HERE.map((tool, number) => html`${number > 0 && ' · '}<a key=${tool.path} href=${href(tool.path)}>${tool.title}</a>`)}</span></p>`;
}

// Add music: new music (the zips a music store sends, folders of songs) is put in one folder inside the library, opened here, and the songs are found.
import { api, fmt, html, useAsync, useEffect, useState, useStore } from '../lib.js';
import { Icon } from '../icons.js';
import { Button, Empty, JobBanner, PageHeader, Spinner } from '../components.js';
import { addMusicFolder, confirmDialog, typedConfirm } from '../dialogs.js';
import { href, jobs, library, notifyError, onJobFinished, toast, trackJob } from '../state.js';
import { confirmText, doneLine, problemLine, trashLine, worthTelling } from '../trashrows.js';

const AFTER = [
  { id: 'trash', label: 'Move it to the trash', note: 'You can get it back from the trash. The room it uses is not given back until the trash is emptied.' },
  { id: 'delete', label: 'Delete it', note: 'The room is given back at once. A zip you bought can be downloaded again.' },
  { id: 'keep', label: 'Keep it in _unpacked', note: 'The zips stay, and so does the room they use.' },
];
const ZIP_WAS = { trashed: 'moved to the trash', deleted: 'deleted', kept: 'kept in _unpacked', stuck: 'still where it was' };
const FINISHED = ['done', 'error', 'cancelled'];
const SHOWN = 100; // zips listed, and unpacked albums listed in the result
const KEY = 'mtk.addMusic.after';

function savedChoice() {
  try {
    const saved = localStorage.getItem(KEY);
    return AFTER.some((a) => a.id === saved) ? saved : 'trash';
  } catch {
    return 'trash';
  }
}

/** What the last unpacking did: what was opened, what was left alone and why, and what is next. */
function Outcome({ job, onDismiss }) {
  const r = job.result || {};
  const unpacked = r.unpacked || [];
  const problems = r.problems || [];
  const stuck = unpacked.filter((u) => u.zip_was === 'stuck');
  const when = fmt.ago(job.finished_at);
  if (job.status !== 'done') {
    return html`<div class="callout ${job.status === 'error' ? 'warn' : ''}" role="status" aria-label="What the last unpacking did">
      <p><${Icon} name=${job.status === 'error' ? 'alert' : 'info'} size=${16} /><span>${job.status === 'error'
        ? `Unpacking failed: ${job.error}`
        : 'Stopped. The zips that were already unpacked are in your library folder, and the one that was being unpacked was taken away again.'}</span></p>
      <p><button class="link" onClick=${onDismiss}>Dismiss</button></p>
    </div>`;
  }
  return html`<div class="callout ${problems.length || stuck.length ? 'warn' : ''}" role="status" aria-label="What the last unpacking did">
    <p><${Icon} name=${problems.length || stuck.length ? 'alert' : 'check'} size=${16} /><span>
      ${unpacked.length
        ? html`Unpacked <strong>${fmt.plural(unpacked.length, 'zip')}</strong>: ${fmt.plural(r.files || 0, 'file')}, ${fmt.bytes(r.bytes || 0)}. ${r.scan ? 'The new songs are being found.' : ''}`
        : html`<strong>Nothing was unpacked.</strong>`}
      ${when ? html` <span class="subtle">${when}</span>` : ''}</span></p>
    ${(r.cleaned || []).length > 0 && html`<p><${Icon} name="info" size=${16} /><span>An earlier unpacking was cut short (the power went, or the server was stopped). What it left was taken away, and its zip was never touched: <code>${r.cleaned.join(', ')}</code>.</span></p>`}
    ${unpacked.length > 0 && html`<ul class="problem-list" aria-label="Unpacked">${unpacked.slice(0, SHOWN).map((u) => html`<li key=${u.zip}>
      <code>${u.folder}</code> <span class="subtle">${fmt.plural(u.files, 'file')}${u.skipped ? `, ${u.skipped} not music or pictures left out` : ''} · zip ${ZIP_WAS[u.zip_was] || u.zip_was}</span>
      ${u.note && html`<div class="subtle">${u.note}</div>`}
    </li>`)}</ul>`}
    ${problems.length > 0 && html`<p><${Icon} name="alert" size=${16} /><span>${fmt.plural(problems.length, 'zip')} could not be unpacked. ${problems.length === 1 ? 'It was' : 'They were'} left where ${problems.length === 1 ? 'it is' : 'they are'}, with nothing written for ${problems.length === 1 ? 'it' : 'them'}:</span></p>
      <ul class="problem-list" aria-label="Left alone">${problems.slice(0, SHOWN).map((p) => html`<li key=${p.zip}><code>${p.zip}</code> <span class="subtle">${p.reason}</span></li>`)}</ul>`}
    ${unpacked.length > 0 && html`<p><${Icon} name="info" size=${16} /><span>Next: <a href=${href('/tools/organize')}>Organize files</a> puts the new songs in Artist / Album folders. You see every move first, and can undo it.</span></p>`}
    <p><button class="link" onClick=${onDismiss}>Dismiss</button></p>
  </div>`;
}

/** What the trash of the drive holds (a zip that was unpacked is put there and keeps its room), and the button that empties it. */
function TrashLine({ root, busy }) {
  const rev = useStore(library, (s) => s.rev);
  const { items: jobItems } = useStore(jobs);
  const [version, setVersion] = useState(0);
  const { data } = useAsync(() => api('/tools/add-music/trash', { params: root ? { root } : {} }).catch(() => null), [root, version, busy, rev]);
  const emptying = jobItems.some((j) => j.kind === 'trash' && (j.status === 'running' || j.status === 'queued'));
  useEffect(() => onJobFinished((job) => {
    if (job.kind !== 'trash') return;
    setVersion((v) => v + 1);
    if (job.status !== 'done' || !job.result) return;
    toast(doneLine(job.result, fmt.bytes), job.result.problems_total ? 'info' : 'success', 10000);
    if (job.result.problems_total) toast(job.result.problems.slice(0, 2).map(problemLine).join(' · ') + (job.result.problems_total > 2 ? ' …' : ''), 'error', 14000);
  }), []);
  const trash = data?.trash;
  if (!worthTelling(trash)) return null;

  async function empty() {
    const ok = await typedConfirm(confirmText(trash, fmt.bytes));
    if (!ok) return;
    try {
      const { job } = await api('/tools/add-music/trash/empty', { method: 'POST', body: { root, confirm: 'DELETE' } });
      trackJob(job);
    } catch (err) {
      notifyError(err);
      setVersion((v) => v + 1);
    }
  }

  return html`<div class="callout" role="status" aria-label="The trash of this drive">
    <p><${Icon} name="trash" size=${16} /><span>${trashLine(trash, fmt.bytes)}</span></p>
    <p><${Button} icon="trash" kind="danger-ghost" disabled=${busy || emptying} onClick=${empty}>Empty the trash…<//></p>
  </div>`;
}

export function AddMusicView() {
  const rev = useStore(library, (s) => s.rev);
  const { items: jobItems } = useStore(jobs);
  const [version, setVersion] = useState(0);
  const [root, setRoot] = useState('');
  const [after, setAfter] = useState(savedChoice);
  const [refresh, setRefresh] = useState(true);
  const [dismissed, setDismissed] = useState(() => new Set());
  const { data, error } = useAsync(() => api('/tools/add-music/info', { params: root ? { root } : {} }), [rev, version, root]);
  const [info, setInfo] = useState(null); // the last answer: a look that fails (the server restarting, a hiccup of the network) is not allowed to blank a page that is looked at every few seconds
  useEffect(() => { if (data) setInfo(data); }, [data]);
  const again = () => setVersion((v) => v + 1);
  const busy = jobItems.some((j) => j.kind === 'add-music' && (j.status === 'running' || j.status === 'queued'));
  const last = jobItems.find((j) => j.kind === 'add-music' && FINISHED.includes(j.status) && !dismissed.has(j.id));

  useEffect(() => onJobFinished((job) => job.kind === 'add-music' && again()), []);
  useEffect(() => {
    // Zips are copied in from another computer while this is open: look again every few seconds, so a zip that has finished copying turns up by itself.
    const id = setInterval(() => { if (!document.hidden) again(); }, 5000);
    return () => clearInterval(id);
  }, []);

  const where = root || info?.root || '';

  async function makeFolder() {
    try {
      await api('/tools/add-music/folder', { method: 'POST', body: { root: where } });
      toast('The folder for new music is ready.', 'success');
      again();
    } catch (err) {
      notifyError(err);
    }
  }

  async function unpack() {
    const count = info.folder.zips.length;
    if (after === 'delete') {
      const ok = await confirmDialog({
        title: `Unpack ${fmt.plural(count, 'zip')} and delete ${count === 1 ? 'it' : 'them'}?`,
        message: 'Each zip is deleted only after everything in it has been unpacked and checked. A file in a zip that is not music, a picture, lyrics or text is not unpacked, and is gone with the zip.',
        confirm: 'Unpack and delete',
        danger: true,
      });
      if (!ok) return;
    }
    try {
      const { job } = await api('/tools/add-music/unpack', { method: 'POST', body: { root: where, after, refresh } });
      trackJob(job);
    } catch (err) {
      notifyError(err);
      again();
    }
  }

  async function findSongs() {
    try {
      const { job } = await api('/library/scan', { method: 'POST' });
      trackJob(job);
    } catch (err) {
      notifyError(err);
    }
  }

  function choose(value) {
    setAfter(value);
    try { localStorage.setItem(KEY, value); } catch { /* the choice is kept for this visit only */ }
  }

  if (!info && error) return html`<${PageHeader} title="Add music" /><p class="subtle">${error.message}</p>`;
  if (!info) return html`<${PageHeader} title="Add music" /><${Spinner} />`;

  const folder = info.folder;
  const zips = folder?.zips || [];
  const size = zips.reduce((sum, z) => sum + z.size, 0);
  const picked = info.roots.find((r) => r.path === info.root);
  const why = AFTER.find((a) => a.id === after);

  return html`
    <${PageHeader} title="Add music" subtitle="Albums from a music store come as zips. Put them in one folder: they are opened safely, nothing is written over, and the songs are found." />
    ${!info.roots.length
      ? html`<${Empty} icon="folder" title="No music folder yet">
          <p>Add the folder your music lives in. New music goes in a folder inside it.</p>
          <${Button} kind="primary" icon="plus" onClick=${addMusicFolder}>Add music folder<//>
        <//>`
      : html`
      ${info.roots.length > 1 && html`<label class="field narrow">
        <span>Library folder</span>
        <select aria-label="Library folder" value=${where} disabled=${busy} onChange=${(e) => setRoot(e.target.value)}>
          ${info.roots.map((r) => html`<option value=${r.path} key=${r.path}>${r.path}${r.available ? '' : ' (not connected)'}</option>`)}
        </select>
      </label>`}
      ${picked && !picked.available && html`<div class="callout warn"><p><${Icon} name="alert" size=${16} /><span>That folder is not connected right now. Connect its drive, then come back.</span></p></div>`}
      ${folder && !folder.exists && html`<${Empty} icon="folder" title="There is no folder for new music yet">
          <p>It is made inside your library folder, as <code>${info.name}</code>, and open to the people and programs that copy music over.</p>
          <${Button} kind="primary" icon="plus" onClick=${makeFolder}>Make the folder<//>
        <//>`}
      ${folder?.exists && html`
        <div class="example-box">
          <span class="subtle">Put new music in this folder</span>
          <code>${folder.folder}</code>
        </div>
        <p class="subtle">Copy or download the zips into it, from this computer or over your network. Folders of songs can go in it too: they are found as they are. Nothing is touched until you press Unpack.</p>
        <${JobBanner} kinds=${['add-music', 'scan', 'trash']} />
        ${last && html`<${Outcome} job=${last} onDismiss=${() => setDismissed((s) => new Set([...s, last.id]))} />`}
        <${TrashLine} root=${where} busy=${busy} />
        <div class="stat-row">
          <div class="stat"><strong>${fmt.number(zips.length)}</strong><span>${zips.length === 1 ? 'zip is' : 'zips are'} waiting</span></div>
          <div class="stat"><strong>${fmt.bytes(size)}</strong><span>to unpack: about that much room again</span></div>
          <div class="stat"><strong>${folder.free === null ? '?' : fmt.bytes(folder.free)}</strong><span>free on the drive</span></div>
          ${folder.folders.length > 0 && html`<div class="stat"><strong>${fmt.number(folder.folders.length)}</strong><span>${folder.folders.length === 1 ? 'folder' : 'folders'} already unpacked</span></div>`}
        </div>
        ${folder.unfinished > 0 && html`<div class="callout"><p><${Icon} name="info" size=${16} /><span>${fmt.plural(folder.unfinished, 'file')} ${folder.unfinished === 1 ? 'is' : 'are'} still being copied or downloaded. ${folder.unfinished === 1 ? 'It is' : 'They are'} left alone until ${folder.unfinished === 1 ? 'it has' : 'they have'} finished.</span></p></div>`}
        ${zips.length > 0
          ? html`
            <div class="addmusic-options">
              <label class="field">
                <span>When a zip has been unpacked</span>
                <select aria-label="When a zip has been unpacked" value=${after} disabled=${busy} onChange=${(e) => choose(e.target.value)}>
                  ${AFTER.map((a) => html`<option value=${a.id} key=${a.id}>${a.label}</option>`)}
                </select>
              </label>
              <${Button} kind="primary" icon="download" disabled=${busy || !picked?.available} onClick=${unpack}>Unpack ${fmt.plural(zips.length, 'zip')}<//>
            </div>
            <p class="note"><${Icon} name="info" size=${14} /><span>${why.note}</span></p>
            <label class="check addmusic-refresh"><input type="checkbox" checked=${refresh} disabled=${busy} onChange=${(e) => setRefresh(e.target.checked)} /> Find the new songs when it is done</label>
            <h2 class="section-title">Waiting to be unpacked</h2>
            <div class="batch-list" role="list" aria-label="Zips waiting to be unpacked">
              ${zips.slice(0, SHOWN).map((z) => html`<div class="batch-row" role="listitem" key=${z.name}>
                <span class="name" title=${z.name}>${z.name}</span><span class="spacer"></span><span class="subtle">${fmt.bytes(z.size)}</span>
              </div>`)}
            </div>
            ${zips.length > SHOWN && html`<p class="subtle">and ${fmt.number(zips.length - SHOWN)} more</p>`}`
          : html`<${Empty} icon="download" title=${folder.folders.length || folder.files ? 'No zips waiting' : 'Nothing waiting'}>
              <p>Copy zips into the folder above: this page notices them within a few seconds.</p>
              ${(folder.folders.length > 0 || folder.files > 0) && html`<p>Songs that are already in it are found with a look through the library.</p>
                <${Button} icon="search" disabled=${busy} onClick=${findSongs}>Look for new songs<//>`}
            <//>`}
        <p class="hint-card subtle"><${Icon} name="info" size=${14} /> A zip that is damaged, needs a password, holds anything but music, pictures, lyrics and text, or would not fit on the drive is left where it is, with the reason. A folder or file that is already there is never written over.</p>`}`}`;
}

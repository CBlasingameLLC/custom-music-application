// Files that cannot be played: the albums that have songs whose file is only tags (no audio in it), and a way to move those files to the trash so that the music can be added again.
import { api, fmt, html, useAsync, useEffect, useState, useStore } from '../lib.js';
import { Icon } from '../icons.js';
import { Button, Empty, JobBanner, PageHeader, Spinner } from '../components.js';
import { confirmDialog } from '../dialogs.js';
import { href, jobs, library, notifyError, onJobFinished, toast, trackJob } from '../state.js';
import { albumLine, chosenLine, confirmText, doneLine, howMany, introLine, moreFiles, problemLine } from '../unplayablerows.js';

const WATCHED = ['unplayable-trash', 'scan'];
const PAGE = 100; // (what the server gives at most: the page asks again until it has them all)

const keyOf = (album) => `${album.artist}\u0000${album.album}`;

function File({ row }) {
  return html`<li class="fix-row">
    <span class="fix-song"><strong>${row.file}</strong></span>
    <span class="fix-changes"><span class="fix-change"><em>Size</em><b>${fmt.bytes(row.bytes)}</b></span></span>
  </li>`;
}

function Card({ album, ticked, onTick }) {
  return html`<section class="fix-card ${ticked ? '' : 'off'}">
    <header class="fix-head">
      <input type="checkbox" checked=${ticked} onChange=${(event) => onTick(event.target.checked)} aria-label=${`Move the files of ${album.album} to the trash`} />
      <span class="fix-title"><strong>${album.album}</strong><span class="subtle"> · ${album.artist}</span></span>
      <span class="chip ${album.whole ? 'good' : 'ok'}">${album.whole ? 'Whole album' : 'Part of an album'}</span>
      <span class="spacer"></span>
      <span class="subtle">${howMany(album, fmt.bytes)}</span>
    </header>
    <p class="fix-says-one">${albumLine(album)}</p>
    <ul class="fix-rows" aria-label=${`Files of ${album.album}`}>${album.rows.map((row) => html`<${File} key=${row.id} row=${row} />`)}</ul>
    ${moreFiles(album, album.rows.length) && html`<p class="fix-more subtle">${moreFiles(album, album.rows.length)}</p>`}
  </section>`;
}

async function allAlbums() {
  const items = [];
  for (;;) {
    const page = await api('/tools/unplayable/albums', { params: { offset: items.length, limit: PAGE } });
    items.push(...page.items);
    if (!page.items.length || items.length >= page.total) return items;
  }
}

export function UnplayableView() {
  const rev = useStore(library, (s) => s.rev);
  const { items: jobItems } = useStore(jobs);
  const [version, setVersion] = useState(0);
  const [ticked, setTicked] = useState(() => new Set());
  const [problems, setProblems] = useState(null);
  const { data: info, error } = useAsync(() => api('/tools/unplayable/info'), [rev, version]);
  const { data: found } = useAsync(() => allAlbums(), [rev, version]);
  const busy = jobItems.some((job) => WATCHED.includes(job.kind) && (job.status === 'running' || job.status === 'queued'));

  useEffect(() => onJobFinished((job) => {
    if (job.kind !== 'unplayable-trash') return;
    setVersion((v) => v + 1);
    setTicked(new Set());
    const result = job.result;
    if (job.status === 'done' && result) {
      toast(doneLine(result, fmt.bytes), result.skipped ? 'info' : 'success', 12000);
      setProblems(result.errors_total ? { items: result.errors, total: result.errors_total } : null);
    } else if (job.status === 'cancelled') {
      toast('Stopped. Files that were already moved are in the trash.', 'info', 9000);
    }
  }), []);

  if (error) return html`<${PageHeader} title="Files that cannot be played" /><p class="subtle">${error.message}</p>`;
  if (!info || !found) return html`<${PageHeader} title="Files that cannot be played" /><${Spinner} />`;

  const chosen = found.filter((album) => ticked.has(keyOf(album)));
  const files = chosen.reduce((n, album) => n + album.songs, 0);
  const tick = (albums, on) => setTicked((prev) => { const next = new Set(prev); albums.forEach((album) => (on ? next.add(keyOf(album)) : next.delete(keyOf(album)))); return next; });

  async function move() {
    const ok = await confirmDialog(confirmText(chosen.length, files));
    if (!ok) return;
    try {
      const { job } = await api('/tools/unplayable/trash', { method: 'POST', body: { ids: chosen.flatMap((album) => album.ids), confirm: true } });
      trackJob(job);
    } catch (error) {
      notifyError(error);
    }
  }

  return html`
    <${PageHeader} title="Files that cannot be played" subtitle="A file that is only tags (an MP3 that is just an ID3 tag, or an empty file) is in your library and has nothing to play. Move it to the trash and add the music again." />
    <div class="stat-row">
      <div class="stat"><strong>${fmt.number(info.files)}</strong><span>${info.files === 1 ? 'file has' : 'files have'} no audio</span></div>
      <div class="stat"><strong>${fmt.number(info.albums)}</strong><span>${info.albums === 1 ? 'album' : 'albums'}</span></div>
      <div class="stat"><strong>${fmt.bytes(info.bytes)}</strong><span>${info.files === 1 ? 'is' : 'are'} taken by ${info.files === 1 ? 'it' : 'them'}</span></div>
    </div>
    <${JobBanner} kinds=${WATCHED} />
    ${info.files === 0
      ? html`<${Empty} icon="check" title="Every file has audio in it"><p>${introLine(info, fmt.bytes)}</p><//>`
      : html`
        <p class="fix-look">${introLine(info, fmt.bytes)}</p>
        <div class="fix-ticks">
          <${Button} small disabled=${busy} onClick=${() => tick(found, true)}>Tick all<//>
          <${Button} small disabled=${busy} onClick=${() => tick(found, false)}>Untick all<//>
        </div>
        <div class="enrich-bar fix-bar one-row">
          <span class="fix-chosen">${chosenLine(chosen.length)}</span>
          <span class="spacer"></span>
          <${Button} kind="primary" icon="trash" disabled=${busy || !chosen.length} onClick=${move}>Move ${fmt.plural(files, 'file')} to the trash<//>
        </div>
        ${found.map((album) => html`<${Card} key=${keyOf(album)} album=${album} ticked=${ticked.has(keyOf(album))} onTick=${(on) => tick([album], on)} />`)}`}
    ${problems && html`<details class="fix-left" open>
      <summary>Left where they were (${fmt.number(problems.total)})</summary>
      <ul class="fix-left-list">
        ${problems.items.map((item, number) => html`<li key=${number}>${problemLine(item)}</li>`)}
        ${problems.total > problems.items.length && html`<li class="subtle">and ${fmt.plural(problems.total - problems.items.length, 'more file')}</li>`}
      </ul>
    </details>`}
    <p class="hint-card subtle"><${Icon} name="info" size=${14} /><span>A file that has audio in it and still does not play is not found here. Songs you move to the trash can be put back from it until it is emptied; on a server, <a href=${href('/tools/add-music')}>Add music</a> says what its trash holds and empties it.</span></p>`;
}

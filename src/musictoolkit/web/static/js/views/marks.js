// Mark and fix by hand: say what you know that the files do not (this artist is rock, this album came out in 1998, this song is of no decade), and put the songs of one work into one album.
import { api, fmt, html, useAsync, useDebounced, useEffect, useRef, useState, useStore } from '../lib.js';
import { Icon } from '../icons.js';
import { Button, JobBanner, PageHeader, Spinner } from '../components.js';
import { confirmDialog } from '../dialogs.js';
import { jobs, library, notifyError, onJobFinished, toast, trackJob } from '../state.js';
import { undoTagEdit } from '../tagtools.js';
import { KINDS, albumLine, batchLine, bodiesFor, chosenLine, confirmText, howMany, inOrderLine, kindLabel, lookLine, markLabel, markedLine, marksLine, moreSongs, namedFrom, pieceLine, piecesIntro, removeLabel, rowChanges, rowName, saysLine, songsWritten, staleLine, subjectLine, subjectsOf, written, yearProblem } from '../markrows.js';

const WATCHED = ['tags'];
const PAGE = 20;
const EMPTY_FORM = { family: '', year: '', noDecade: false };

const when = (iso) => {
  const date = new Date(iso);
  return Number.isNaN(date.getTime()) ? '' : fmt.ago(date.getTime() / 1000);
};

/** Finds an artist, an album or a song by what is typed, and tells what was chosen (`onPick(subject)`). */
function Picker({ kinds, label, onPick }) {
  const [term, setTerm] = useState('');
  const debounced = useDebounced(term, 200);
  const typed = term.trim() ? debounced.trim() : '';
  const { data, loading } = useAsync(() => (typed ? api('/search', { params: { q: typed, limit: 8 } }) : null), [typed]);
  const found = data ? subjectsOf(data, kinds, 6) : [];
  return html`<div class="mark-picker">
    <label class="field"><span>${label}</span>
      <input type="text" value=${term} autocomplete="off" spellcheck="false" onInput=${(event) => setTerm(event.target.value)} /></label>
    ${typed && html`<ul class="mark-found" aria-label=${`Found for ${typed}`}>
      ${found.map((one) => html`<li key=${one.key}>
        <button type="button" class="mark-pick" onClick=${() => { setTerm(''); onPick(one.subject); }}>
          <span class="chip">${kindLabel(one.kind)}</span><strong>${one.title}</strong><span class="subtle">${one.sub}</span>
        </button>
      </li>`)}
      ${!found.length && html`<li class="mark-none subtle">${loading || !data ? 'Looking…' : `Nothing found for “${typed}”.`}</li>`}
    </ul>`}
  </div>`;
}

function Song({ album, row }) {
  return html`<li class="fix-row">
    <span class="fix-song"><strong>${rowName(row)}</strong>${row.part && html`<span class="subtle" title=${row.title}>${row.title}</span>`}</span>
    <span class="fix-changes">
      ${rowChanges(album, row).map((change) => html`<span class="fix-change" key=${change.label}>
        <em>${change.label}</em>${change.from && html`<s>${change.from}</s>`}<b>${change.to}</b>
      </span>`)}
    </span>
  </li>`;
}

function Card({ album, ticked, onTick }) {
  return html`<section class="fix-card ${ticked ? '' : 'off'}">
    <header class="fix-head">
      <input type="checkbox" checked=${ticked} onChange=${(event) => onTick(event.target.checked)} aria-label=${`Write ${album.album}`} />
      <span class="fix-title"><strong>${album.album}</strong>${album.performer && html`<span class="subtle"> · ${album.performer}</span>`}</span>
      <span class="chip ${album.named_from === 'album' ? 'ok' : 'good'}">${namedFrom(album)}</span>
      <span class="spacer"></span>
      <span class="subtle">${howMany(album)} written to</span>
    </header>
    <p class="fix-says-one">${albumLine(album)}.</p>
    <ul class="fix-says">${written(album).map((line) => html`<li key=${line}>${line}</li>`)}</ul>
    <ul class="fix-rows" aria-label=${`Songs of ${album.album}`}>${album.rows.map((row) => html`<${Song} key=${row.id} album=${album} row=${row} />`)}</ul>
    ${moreSongs(album) && html`<p class="fix-more subtle">${moreSongs(album)}</p>`}
  </section>`;
}

/** The artists whose albums were cut into pieces, a look at one of them, and writing what is ticked. */
function Pieces({ info, busy, start }) {
  const [look, setLook] = useState(null);
  const [ticked, setTicked] = useState(() => new Set());
  const [names, setNames] = useState(true);
  const [shown, setShown] = useState(PAGE);
  const [looking, setLooking] = useState(false);
  const latest = useRef(0); // the look the page is on: an answer to an older one is thrown away
  const lookRef = useRef(null);
  lookRef.current = look;
  const namesRef = useRef(true);
  namesRef.current = names;

  async function lookAt(artist, useNames = namesRef.current) {
    latest.current += 1;
    const mine = latest.current;
    setLooking(true);
    try {
      const answer = await api('/tools/marks/pieces/look', { method: 'POST', body: { artist, use_names: useNames } });
      if (latest.current !== mine) return;
      setLook(answer);
      setTicked(new Set(answer.albums.map((album) => album.id))); // (the albums that are in order are not listed, so what is ticked of them is never written)
      setShown(PAGE);
    } catch (error) {
      if (latest.current === mine) {
        setLook(null);
        notifyError(error);
      }
    } finally {
      if (latest.current === mine) setLooking(false);
    }
  }

  useEffect(() => {
    if (start) lookAt(start);
  }, [start]);

  useEffect(() => onJobFinished((job) => {
    if (job.kind !== 'tags' || job.status !== 'done' || !job.result) return;
    if ('albums' in job.result || job.result.undo) {
      const line = staleLine(job.result);
      if (line) toast(line, 'info', 12000);
      if (lookRef.current) lookAt(lookRef.current.artist); // what is left, now that the files say something else
    }
  }), []);

  const todo = look ? look.albums.filter((album) => album.changed > 0) : [];
  const chosen = todo.filter((album) => ticked.has(album.id));
  const songs = songsWritten(chosen);
  const tick = (ids, on) => setTicked((prev) => { const next = new Set(prev); ids.forEach((id) => (on ? next.add(id) : next.delete(id))); return next; });

  async function write() {
    const ok = await confirmDialog(confirmText(chosen.length, songs, look.artist));
    if (!ok) return;
    try {
      const { job } = await api('/tools/marks/pieces/apply', { method: 'POST', body: { token: look.token, ids: chosen.map((album) => album.id) } });
      trackJob(job);
    } catch (error) {
      notifyError(error);
    }
  }

  return html`<section class="mark-section">
    <h2 class="section-title">Albums cut into pieces</h2>
    <p class="fix-look">${piecesIntro(info.pieces)}</p>
    ${info.pieces.length > 0 && html`<ul class="mark-list" aria-label="Artists with albums in pieces">
      ${info.pieces.map((piece) => html`<li key=${piece.artist}>
        <span class="mark-what"><strong>${piece.artist}</strong><span class="subtle">${pieceLine(piece)}</span></span>
        <${Button} small icon="search" disabled=${busy || looking} onClick=${() => lookAt(piece.artist)}>Look at ${piece.artist}<//>
      </li>`)}
    </ul>`}
    <${Picker} kinds=${['artist']} label="Look at any other artist" onPick=${(subject) => lookAt(subject.artist)} />
    ${looking && html`<${Spinner} />`}
    ${look && html`
      <p class="fix-look mark-look">${lookLine(look)}</p>
      ${inOrderLine(look) && html`<p class="subtle">${inOrderLine(look)}</p>`}
      <label class="check-row"><input type="checkbox" checked=${names} disabled=${looking} onChange=${(event) => { setNames(event.target.checked); lookAt(look.artist, event.target.checked); }} />
        <span>Name an album after the album that its songs already have, when they all agree on one (else after the work)</span></label>
      ${todo.length > 0 && html`
        <div class="fix-ticks">
          <${Button} small disabled=${busy} onClick=${() => tick(todo.map((album) => album.id), true)}>Tick all<//>
          <${Button} small disabled=${busy} onClick=${() => tick(todo.map((album) => album.id), false)}>Untick all<//>
        </div>
        <div class="enrich-bar fix-bar">
          <span class="fix-chosen">${chosenLine(chosen.length)}</span>
          <span class="spacer"></span>
          <${Button} kind="primary" icon="check" disabled=${busy || !chosen.length} onClick=${write}>Write to ${fmt.plural(songs, 'song')}<//>
        </div>
        ${todo.slice(0, shown).map((album) => html`<${Card} key=${album.id} album=${album} ticked=${ticked.has(album.id)} onTick=${(on) => tick([album.id], on)} />`)}
        ${todo.length > shown && html`<p class="more-row"><${Button} onClick=${() => setShown(shown + PAGE)}>Show more (${fmt.number(todo.length - shown)} left)<//></p>`}`}`}
  </section>`;
}

/** Saying what is right about an artist, an album or a song, and the marks that were said. */
function Marks({ info, refresh, start }) {
  const [subject, setSubject] = useState(start);
  const [form, setForm] = useState(EMPTY_FORM);
  const [saving, setSaving] = useState(false);
  const [typed, setTyped] = useState(false); // the year has been left once: what is wrong with it is said then, not while it is being typed
  const bodies = bodiesFor(subject, form);
  const problem = typed ? yearProblem(form.year) : '';
  const set = (change) => setForm((prev) => ({ ...prev, ...change }));

  async function save(event) {
    event.preventDefault();
    if (!bodies.length || saving) return;
    setSaving(true);
    try {
      for (const body of bodies) await api('/tools/marks', { method: 'POST', body });
      toast(markedLine(bodies.length), 'success', 9000);
      setSubject(null);
      setForm(EMPTY_FORM);
      setTyped(false);
    } catch (error) {
      notifyError(error);
    } finally {
      setSaving(false);
      refresh();
    }
  }

  async function unmark(mark) {
    try {
      await api(`/tools/marks/${mark.id}`, { method: 'DELETE' });
    } catch (error) {
      notifyError(error);
    } finally {
      refresh();
    }
  }

  return html`<section class="mark-section">
    <h2 class="section-title">Mark what is wrong</h2>
    <p class="fix-look">Say what is right about an artist, an album or a song. The mixes use it over what the tags and MusicBrainz say, and the most particular mark wins: a song's over its album's, an album's over its artist's. Nothing is written to any file, and a mark can be taken back.</p>
    ${!subject
      ? html`<${Picker} kinds=${KINDS} label="Find an artist, an album or a song" onPick=${setSubject} />`
      : html`<form class="mark-form" onSubmit=${save}>
        <p class="mark-subject"><strong>${subjectLine(subject)}</strong><${Button} small type="button" onClick=${() => { setSubject(null); setForm(EMPTY_FORM); setTyped(false); }}>Choose another<//></p>
        <label class="field"><span>Kind of music</span>
          <select value=${form.family} onChange=${(event) => set({ family: event.target.value })}>
            <option value="">Leave as it is</option>
            ${info.families.map((family) => html`<option key=${family.key} value=${family.key}>${family.label}</option>`)}
            <option value="none">None of these: keep it out of the mixes of a kind of music</option>
          </select></label>
        <label class="field"><span>Year</span>
          <input type="text" inputmode="numeric" maxlength="4" value=${form.year} disabled=${form.noDecade} placeholder="Leave as it is" autocomplete="off"
            aria-invalid=${problem ? 'true' : undefined} aria-describedby=${problem ? 'mark-year-problem' : undefined} onInput=${(event) => set({ year: event.target.value })} onBlur=${() => setTyped(true)} /></label>
        ${problem && html`<p class="mark-problem" id="mark-year-problem">${problem}</p>`}
        <label class="check-row"><input type="checkbox" checked=${form.noDecade} onChange=${(event) => set({ noDecade: event.target.checked })} /><span>No decade: keep it out of the mixes of a decade</span></label>
        <div class="row-actions"><${Button} kind="primary" type="submit" icon="check" disabled=${!bodies.length || saving}>${markLabel(subject, form)}<//></div>
      </form>`}
    <h3 class="section-title small">Marks</h3>
    <p class="subtle">${marksLine(info.summary)}</p>
    ${info.marks.length > 0 && html`<ul class="mark-list" aria-label="Marks">
      ${info.marks.map((mark) => html`<li key=${mark.id}>
        <span class="mark-what"><span><span class="chip">${kindLabel(mark.kind)}</span> <strong>${mark.label}</strong></span><span class="subtle">${saysLine(mark, info.families)}</span></span>
        <${Button} small icon="x" ariaLabel=${removeLabel(mark)} onClick=${() => unmark(mark)}>Remove<//>
      </li>`)}
    </ul>`}
  </section>`;
}

/** The songs dealt with one at a time (from a song's menu: Remove from library, Move to another album): show a hidden song again, or let the fixes change a placed one again. */
function ByHand({ rev }) {
  const [version, setVersion] = useState(0);
  const { data } = useAsync(() => api('/byhand'), [rev, version]);
  if (!data || (!data.hidden.length && !data.placed.length)) return null;
  async function act(path, done) {
    try {
      await path();
      toast(done, 'success');
      setVersion((v) => v + 1);
    } catch (error) {
      notifyError(error);
    }
  }
  return html`<section class="byhand">
    <h2 class="section-title">Songs by hand</h2>
    ${data.hidden.length > 0 && html`<h3 class="section-title small">Hidden from the library</h3>
      <ul class="mark-list" aria-label="Hidden songs">
        ${data.hidden.map((song) => html`<li key=${song.path}>
          <span class="mark-what"><strong>${song.label}</strong><span class="subtle">${song.there ? 'Its file is where it was.' : 'Its file is not there any more.'}</span></span>
          <${Button} small icon="undo" ariaLabel=${`Show ${song.label} again`} onClick=${() => act(() => api('/byhand/show', { method: 'POST', body: { path: song.path } }), 'Shown again')}>Show again<//>
        </li>`)}
      </ul>`}
    ${data.placed.length > 0 && html`<h3 class="section-title small">Placed in an album by hand</h3>
      <ul class="mark-list" aria-label="Placed songs">
        ${data.placed.map((song) => html`<li key=${song.track_id}>
          <span class="mark-what"><strong>${song.label}</strong><span class="subtle">In ${song.album}${song.album_artist ? ` (${song.album_artist})` : ''}: the fixes of albums leave it there.</span></span>
          <${Button} small icon="x" ariaLabel=${`Let the fixes change ${song.label} again`} onClick=${() => act(() => api(`/byhand/placed/${song.track_id}`, { method: 'DELETE' }), 'The fixes may change it again')}>Let the fixes change it<//>
        </li>`)}
      </ul>`}
  </section>`;
}

export function MarksView({ artist = '', album = '' }) {
  const rev = useStore(library, (s) => s.rev);
  const { items: jobItems } = useStore(jobs);
  const [version, setVersion] = useState(0);
  const refresh = () => setVersion((v) => v + 1);
  const { data: info, error } = useAsync(() => api('/tools/marks/info'), [rev, version]);
  const busy = jobItems.some((job) => WATCHED.includes(job.kind) && (job.status === 'running' || job.status === 'queued'));

  if (error) return html`<${PageHeader} title="Mark and fix by hand" /><p class="subtle">${error.message}</p>`;
  if (!info) return html`<${PageHeader} title="Mark and fix by hand" /><${Spinner} />`;
  const start = album && artist ? { kind: 'album', artist, album } : artist ? { kind: 'artist', artist } : null;
  return html`
    <${PageHeader} title="Mark and fix by hand" subtitle="Say what you know that the files do not: an artist, an album or a song is of one kind of music or one year, or of none. And where an album was cut into a piece for every part of a work, make it one album for each work. A mark changes only the mixes; the albums are written to the files after you have seen them, and that can be undone." />
    <div class="stat-row">
      <div class="stat"><strong>${fmt.number(info.summary.marks)}</strong><span>${info.summary.marks === 1 ? 'mark' : 'marks'}</span></div>
      <div class="stat"><strong>${fmt.number(info.pieces.length)}</strong><span>${info.pieces.length === 1 ? 'artist has' : 'artists have'} albums in pieces</span></div>
    </div>
    <${JobBanner} kinds=${WATCHED} />
    <${Pieces} info=${info} busy=${busy} start=${artist} />
    <${Marks} info=${info} refresh=${refresh} start=${start} />
    <${ByHand} rev=${rev} />
    ${info.batches.length > 0 && html`<h2 class="section-title">Recent changes</h2>
      <div class="batch-list">
        ${info.batches.map((batch) => html`<div class="batch-row" key=${batch.batch_id}>
          <span class="batch-when">${when(batch.edited_at)}</span>
          <span>${batchLine(batch)}</span>
          <span class="spacer"></span>
          <${Button} small icon="undo" disabled=${busy} onClick=${() => undoTagEdit(batch.batch_id)}>Undo<//>
        </div>`)}
      </div>`}
    <p class="hint-card subtle"><${Icon} name="info" size=${14} /><span>A mark changes what the mixes know, and nothing else: no file is touched, and a mark is taken back with Remove. Putting the songs of a work into one album does write to the files (the album name and the number of each song), so it shows you every album first, and it is one batch that Undo takes back. The mixes use a mark as soon as they are opened again.</span></p>`;
}

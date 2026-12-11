// Library tools: the hub, and the screen that fixes missing tags with MusicBrainz.
import { api, fmt, html, useAsync, useEffect, useState, useStore } from '../lib.js';
import { Icon } from '../icons.js';
import { Button, Empty, JobBanner, PageHeader, Spinner } from '../components.js';
import { href, jobs, library, loadSettings, notifyError, onJobFinished, toast, trackJob } from '../state.js';
import { cardStatus as namesStatus } from '../namerows.js';
import { cardStatus as unplayableStatus } from '../unplayablerows.js';
import { cardStatus as tracklistsStatus } from '../tracklistrows.js';
import { cardStatus as mixesStatus } from '../mixrows.js';
import { cardStatus as marksStatus } from '../markrows.js';
import { cardStatus as spreadsheetStatus } from '../spreadsheetrows.js';

// ------------------------------------------------------------ hub

const TOOLS = [
  {
    path: '/tools/fixall',
    icon: 'sparkles',
    title: 'Fix everything',
    wide: true,
    blurb: 'Run the fixes below one after another, in the order in which each helps the next: names from file names, missing tags, albums and artists, years, and what each album holds. You see what each step would do first, and every step is one batch that can be undone.',
    status: (d) => (d.fixall?.last?.finished_at ? `Last run ${fmt.ago(Date.parse(d.fixall.last.finished_at) / 1000)}` : ''),
  },
  {
    path: '/tools/add-music',
    icon: 'download',
    title: 'Add music',
    blurb: 'Albums from a music store come as zips. Put them in one folder and they are opened safely, nothing is written over, and the songs are found, ready to be put in folders.',
    status: (d) => (d.addMusic?.folder?.zips?.length ? `${fmt.plural(d.addMusic.folder.zips.length, 'zip')} waiting` : ''),
  },
  {
    path: '/tools/enrich',
    icon: 'tag',
    title: 'Fix missing tags',
    blurb: 'Songs with no title, artist or album are looked up on MusicBrainz. You approve each match before anything is written.',
    status: (d) => (d.enrich ? (d.enrich.pending ? `${fmt.plural(d.enrich.pending, 'match', 'matches')} to review` : d.enrich.to_look_up ? `${fmt.plural(d.enrich.to_look_up, 'song')} to look up` : 'Nothing needs fixing') : ''),
  },
  {
    path: '/tools/names',
    icon: 'edit',
    title: 'Fill in from file names',
    blurb: 'Songs with no title, track number, artist or album get them from the names of their files and folders, such as 02 - The Thin Ice.mp3. Only blanks are filled. You see every change first, and a whole batch can be undone.',
    status: (d) => namesStatus(d.names),
  },
  {
    path: '/tools/albums',
    icon: 'disc',
    title: 'Fix albums',
    blurb: 'Songs of one album that are filed under different artists or with a remaster in its name, an artist written two ways, a compilation that is an album for every song, discs in the name, singles with no album, songs with the year 1970. They become one album. Titles that start with the number of the song, such as 01 - Intro on track 1, are written without it. You see every change first, and a whole batch can be undone.',
    status: (d) => (d.albums ? (d.albums.scan ? (d.albums.scan.fixes ? `${fmt.plural(d.albums.scan.fixes, 'album')} to fix` : 'Nothing to fix') : `${fmt.plural(d.albums.one_song, 'album')} with one song`) : ''),
  },
  {
    path: '/tools/organize',
    icon: 'folder',
    title: 'Organize files',
    blurb: 'Rename and move songs into folders like Artist / Album / 01 - Title. You see every move first, lyrics and covers follow, and a whole batch can be undone.',
    status: (d) => (d.organize?.batches?.length ? `Last change ${fmt.ago(Date.parse(d.organize.batches[0].moved_at) / 1000)}` : ''),
  },
  {
    path: '/tools/convert',
    icon: 'refresh',
    title: 'Convert songs',
    blurb: 'Make copies of songs in another format: MP3, Ogg Vorbis, Opus, FLAC or WAV. Tags and covers come along, your library is not touched, and a whole batch can be undone.',
    status: (d) => (d.convert?.batches?.length ? `Last conversion ${fmt.ago(Date.parse(d.convert.batches[0].started_at) / 1000)}` : ''),
  },
  {
    path: '/tools/duplicates',
    icon: 'copy',
    title: 'Find duplicates',
    blurb: 'Find songs you have twice, keep the best copy of each, and move the rest to a review folder. Plays and playlists carry over, and it can all be undone.',
    status: (d) => (d.duplicates?.review?.count ? `${fmt.plural(d.duplicates.review.count, 'copy', 'copies')} in the review folder` : ''),
  },
  {
    path: '/tools/missing',
    icon: 'alert',
    title: 'Missing files',
    blurb: 'See the songs whose files cannot be found, usually an unplugged drive, and forget the ones that are gone for good.',
    status: (d) => (d.missing ? (d.missing.total ? `${fmt.plural(d.missing.total, 'song')} cannot be found` : 'Nothing is missing') : ''),
  },
  {
    path: '/tools/unplayable',
    icon: 'volume-mute',
    title: 'Files that cannot be played',
    blurb: 'Songs whose file is only tags, with no audio in it, are in your library and cannot be played. See which albums have them, and move their files to the trash so the music can be added again.',
    status: (d) => unplayableStatus(d.unplayable),
  },
  {
    path: '/tools/spreadsheet',
    icon: 'grid',
    title: 'Library spreadsheet',
    blurb: 'Every album, song and artist you have, as an Excel workbook or CSV files, to keep track of what you own. Nothing in the library is changed.',
    status: (d) => spreadsheetStatus(d.spreadsheet),
  },
  {
    path: '/tools/tracklists',
    icon: 'list',
    title: 'Complete albums',
    blurb: 'Ask MusicBrainz what each album holds. An album you have only some of lists every song, the ones you do not have greyed out, and its songs come in the order the artist chose.',
    status: (d) => tracklistsStatus(d.tracklists),
  },
  {
    path: '/tools/mixes',
    icon: 'sparkles',
    title: 'Better mixes',
    blurb: 'A mix of one kind of music or one decade holds only songs that are known to be of it. Ask MusicBrainz the kind of music of the artists whose songs have no genre, and the year each song first came out, so that more songs are in the right mixes. Nothing in your files is changed.',
    status: (d) => mixesStatus(d.mixes),
  },
  {
    path: '/tools/marks',
    icon: 'edit',
    title: 'Mark and fix by hand',
    blurb: 'Say what you know that the files do not. An artist, an album or a song is of one kind of music or one year, or of none, and the mixes use it over everything else. Where an album was cut into a piece for every part of a work (sixty-five albums for sixty-six songs), make it one album for each work: you see every album first, and it can be undone.',
    status: (d) => marksStatus(d.marks),
  },
];

export function ToolsView() {
  const rev = useStore(library, (s) => s.rev);
  const { data: enrich } = useAsync(() => api('/tools/enrich/summary'), [rev]);
  const { data: albums } = useAsync(() => api('/tools/albums/info').catch(() => null), [rev]);
  const { data: names } = useAsync(() => api('/tools/names/info').catch(() => null), [rev]);
  const { data: organize } = useAsync(() => api('/tools/organize/batches'), [rev]);
  const { data: convert } = useAsync(() => api('/tools/convert/batches'), [rev]);
  const { data: duplicates } = useAsync(() => api('/tools/duplicates/info'), [rev]);
  const { data: missing } = useAsync(() => api('/tools/missing/summary'), [rev]);
  const { data: addMusic } = useAsync(() => api('/tools/add-music/info').catch(() => null), [rev]);
  const { data: unplayable } = useAsync(() => api('/tools/unplayable/info').catch(() => null), [rev]);
  const { data: spreadsheet } = useAsync(() => api('/tools/spreadsheet/info').catch(() => null), [rev]);
  const { data: tracklists } = useAsync(() => api('/tools/tracklists/info').catch(() => null), [rev]);
  const { data: fixall } = useAsync(() => api('/tools/fixall/info').catch(() => null), [rev]);
  const { data: mixes } = useAsync(() => api('/tools/mixes/info').catch(() => null), [rev]);
  const { data: marks } = useAsync(() => api('/tools/marks/info').catch(() => null), [rev]);
  const data = { addMusic, enrich, names, albums, organize, convert, duplicates, missing, unplayable, spreadsheet, tracklists, fixall, mixes, marks };
  return html`
    <${PageHeader} title="Library tools" subtitle="Keep your collection tidy. Every tool shows a preview first and can be undone." />
    <div class="tool-grid">
      ${TOOLS.map((tool) => html`<a class="tool-card ${tool.wide ? 'tool-wide' : ''}" href=${href(tool.path)} key=${tool.path}>
        <span class="tool-icon"><${Icon} name=${tool.icon} size=${22} /></span>
        <h2>${tool.title}</h2>
        <p>${tool.blurb}</p>
        <span class="tool-status">${tool.status(data) || ' '}</span>
      </a>`)}
    </div>`;
}

// ------------------------------------------------------------ fix missing tags

const FIELDS = [['title', 'Title'], ['artist', 'Artist'], ['album', 'Album']];
const PAGE = 50;

function confidenceClass(value) {
  return value >= 0.9 ? 'good' : value >= 0.75 ? 'ok' : 'low';
}

function ContactForm({ onSaved }) {
  const [email, setEmail] = useState('');
  async function save(event) {
    event.preventDefault();
    try {
      await api('/settings', { method: 'PUT', body: { musicbrainz: { contact: email.trim() } } });
      await loadSettings();
      onSaved();
    } catch (error) {
      notifyError(error);
    }
  }
  return html`<form class="callout warn" onSubmit=${save}>
    <p><${Icon} name="info" size=${16} /> MusicBrainz asks every app to send a contact email with its requests, so they can reach you if it misbehaves. It is not used for anything else.</p>
    <div class="inline-form">
      <input type="email" required placeholder="you@example.com" aria-label="Contact email" value=${email} onInput=${(e) => setEmail(e.target.value)} />
      <${Button} kind="primary" type="submit" disabled=${!email.includes('@')}>Save<//>
    </div>
  </form>`;
}

export function EnrichView() {
  const rev = useStore(library, (s) => s.rev);
  const { items: jobItems } = useStore(jobs);
  const [version, setVersion] = useState(0);
  const [overwrite, setOverwrite] = useState(false);
  const [minConfidence, setMinConfidence] = useState(0);
  const [limit, setLimit] = useState(PAGE);
  const [selected, setSelected] = useState(() => new Set());
  const refresh = () => setVersion((v) => v + 1);

  const { data: summary } = useAsync(() => api('/tools/enrich/summary'), [rev, version]);
  const { data: list } = useAsync(
    () => api('/tools/enrich/proposals', { params: { limit, min_confidence: minConfidence, overwrite } }),
    [rev, version, limit, minConfidence, overwrite],
  );
  const { data: strong } = useAsync(() => api('/tools/enrich/proposals', { params: { limit: 1, min_confidence: 0.9 } }), [rev, version]);
  const lookingUp = jobItems.some((j) => j.kind === 'enrich' && (j.status === 'running' || j.status === 'queued'));

  useEffect(() => onJobFinished((job) => job.kind === 'enrich' && refresh()), []);
  useEffect(() => setSelected(new Set()), [minConfidence, rev]);

  async function lookUp() {
    try {
      const { job } = await api('/tools/enrich/start', { method: 'POST', body: {} });
      trackJob(job);
    } catch (error) {
      notifyError(error);
    }
  }
  async function apply(body, label) {
    try {
      const { job } = await api('/tools/enrich/apply', { method: 'POST', body: { ...body, overwrite } });
      trackJob(job);
      setSelected(new Set());
      toast(`Writing tags to ${label}…`);
    } catch (error) {
      notifyError(error);
    }
  }
  async function dismiss() {
    try {
      const { dismissed } = await api('/tools/enrich/dismiss', { method: 'POST', body: { track_ids: [...selected] } });
      toast(`Dismissed ${fmt.plural(dismissed, 'match', 'matches')}. Those songs keep their tags.`);
      setSelected(new Set());
      refresh();
    } catch (error) {
      notifyError(error);
    }
  }
  async function retry() {
    try {
      const { reset } = await api('/tools/enrich/retry', { method: 'POST' });
      toast(`${fmt.plural(reset, 'song')} will be looked up again.`);
      refresh();
    } catch (error) {
      notifyError(error);
    }
  }

  const toggle = (id) => setSelected((s) => { const next = new Set(s); next.has(id) ? next.delete(id) : next.add(id); return next; });
  const items = list?.items || [];
  const allShown = items.length > 0 && items.every((i) => selected.has(i.track_id));

  return html`
    <${PageHeader} title="Fix missing tags" subtitle="Songs missing a title, artist or album are looked up on MusicBrainz. Nothing is written until you approve it.">
      <${Button} kind="primary" icon="search" disabled=${lookingUp || !summary?.contact_set || !summary?.to_look_up} onClick=${lookUp}>
        ${summary?.to_look_up ? `Look up ${fmt.plural(summary.to_look_up, 'song')}` : 'Look up songs'}<//>
    <//>
    ${!summary ? html`<${Spinner} />` : html`
      <div class="stat-row">
        <div class="stat"><strong>${fmt.number(summary.to_look_up)}</strong><span>to look up</span></div>
        <div class="stat"><strong>${fmt.number(summary.pending)}</strong><span>matches to review</span></div>
        <div class="stat"><strong>${fmt.number(summary.applied)}</strong><span>fixed</span></div>
        <div class="stat"><strong>${fmt.number(summary.no_match)}</strong><span>no match found</span></div>
      </div>
      ${!summary.contact_set && html`<${ContactForm} onSaved=${refresh} />`}`}
    <${JobBanner} kinds=${['enrich']} />

    ${summary && list && summary.pending === 0 && !lookingUp && html`<${Empty} icon="tag" title=${summary.to_look_up ? 'Ready to look up' : 'All caught up'}>
      <p>${summary.to_look_up
        ? `${fmt.plural(summary.to_look_up, 'song')} ${summary.to_look_up === 1 ? 'is' : 'are'} missing a title, artist or album. Press “Look up” to find matches, about a second per song.`
        : 'Every song in your library has a title, artist and album.'}</p>
      ${(summary.no_match > 0 || summary.dismissed > 0) && html`<p><button class="link" onClick=${retry}>Try again for the ${fmt.number(summary.no_match + summary.dismissed)} songs with no match or a dismissed one</button></p>`}
    <//>`}

    ${list && summary?.pending > 0 && html`
      <div class="enrich-bar">
        <label class="check"><input type="checkbox" checked=${allShown} onChange=${() => setSelected(allShown ? new Set() : new Set(items.map((i) => i.track_id)))} /> ${selected.size ? `${fmt.plural(selected.size, 'match', 'matches')} selected` : `Select shown`}</label>
        <label class="sort-select"><span>Show</span><select value=${minConfidence} onChange=${(e) => setMinConfidence(Number(e.target.value))}>
          <option value="0">All matches</option><option value="0.75">75% and up</option><option value="0.9">90% and up</option></select></label>
        <label class="check" title="Off: only empty tags are filled in. On: MusicBrainz's spelling replaces what is there."><input type="checkbox" checked=${overwrite} onChange=${(e) => setOverwrite(e.target.checked)} /> Replace existing tags too</label>
        <span class="spacer"></span>
        <${Button} small icon="x" disabled=${!selected.size} onClick=${dismiss}>Dismiss<//>
        <${Button} small icon="check" disabled=${!selected.size} onClick=${() => apply({ track_ids: [...selected] }, fmt.plural(selected.size, 'song'))}>Apply selected<//>
        <${Button} small kind="primary" icon="check" disabled=${!strong?.total} onClick=${() => apply({ min_confidence: 0.9 }, fmt.plural(strong.total, 'song'))}>Apply all 90%+ (${fmt.number(strong?.total || 0)})<//>
      </div>
      <div class="enrich-table" role="table" aria-label="Matches to review">
        <div class="enrich-head" role="row"><span></span><span>File</span>${FIELDS.map(([, label]) => html`<span>${label}</span>`)}<span>Match</span></div>
        ${items.map((item) => html`<label class="enrich-row ${selected.has(item.track_id) ? 'selected' : ''}" role="row" key=${item.track_id}>
          <input type="checkbox" checked=${selected.has(item.track_id)} onChange=${() => toggle(item.track_id)} aria-label=${`Select ${item.file}`} />
          <span class="file" title=${item.path}>${item.file}</span>
          ${FIELDS.map(([key]) => html`<span class="cell" key=${key}>
            ${item.will_write[key]
              ? html`<strong class="new">${item.will_write[key]}</strong>${item.current[key] ? html`<s class="subtle">${item.current[key]}</s>` : ''}`
              : html`<span class="subtle">${item.current[key] || '—'}</span>`}
          </span>`)}
          <span class="chip ${confidenceClass(item.confidence)}">${Math.round(item.confidence * 100)}%</span>
        </label>`)}
      </div>
      ${list.total > items.length && html`<p class="more-row"><${Button} onClick=${() => setLimit(limit + PAGE)}>Show more (${fmt.number(list.total - items.length)} left)<//></p>`}
      ${list.total === 0 && html`<p class="subtle">No matches at this confidence.</p>`}`}
    <p class="hint-card subtle"><${Icon} name="info" size=${14} /> Applying writes into the music files and can be undone from the “Updated tags” message right afterwards. Dismissed songs are not looked up again unless you ask.</p>`;
}

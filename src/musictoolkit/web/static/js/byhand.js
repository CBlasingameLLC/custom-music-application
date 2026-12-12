// One song at a time, by hand: take songs out of the library (hidden: their files stay; or their files to the trash) and move songs to the album they belong to (their tags
// written as one undoable edit; the fixes of albums leave them there). The routes are /api/byhand (routers/byhand.py).
import { api, fmt, html, useEffect, useRef, useState } from './lib.js';
import { Button } from './components.js';
import { bumpLibrary, notifyError, onJobFinished, openModal, toast, trackJob } from './state.js';

const what = (tracks) => (tracks.length === 1 ? `"${tracks[0].title || 'this song'}"` : fmt.plural(tracks.length, 'song'));

/** The words of the choice of how to take songs out, for the dialog and the tests. */
export function removeChoices(count) {
  const them = count === 1 ? 'it' : 'them';
  const its = count === 1 ? 'Its file stays' : 'Their files stay';
  return [
    { how: 'hide', label: 'Hide from the library', help: `${its} where ${count === 1 ? 'it is' : 'they are'}, and scans leave ${them} out. Show ${them} again from Library tools, Mark and fix by hand.` },
    { how: 'trash', label: 'Move to the trash', help: `${count === 1 ? 'The file goes' : 'The files go'} to the trash of this computer (or of the drive, on a server), which is the way back. For a song that is broken or does not belong.` },
  ];
}

function RemoveBody({ tracks, close }) {
  const [how, setHow] = useState('hide');
  const [busy, setBusy] = useState(false);
  async function go() {
    setBusy(true);
    try {
      const answer = await api('/byhand/remove', { method: 'POST', body: { ids: tracks.map((t) => t.id), how, confirm: true } });
      if (answer.job) trackJob(answer.job);
      else {
        toast(`Hidden: ${fmt.plural(answer.hidden, 'song')}. Show ${answer.hidden === 1 ? 'it' : 'them'} again from Mark and fix by hand.`, 'success', 9000);
        bumpLibrary();
      }
      close();
    } catch (error) {
      notifyError(error);
      setBusy(false);
    }
  }
  return html`<div class="byhand-remove">
    <p class="modal-text">Take ${what(tracks)} out of the library.</p>
    <div role="radiogroup" aria-label="How" class="choice-list">
      ${removeChoices(tracks.length).map((choice) => html`<label class="choice" key=${choice.how}>
        <input type="radio" name="how" value=${choice.how} checked=${how === choice.how} onChange=${() => setHow(choice.how)} />
        <span><strong>${choice.label}</strong><small class="subtle">${choice.help}</small></span>
      </label>`)}
    </div>
    <div class="modal-actions">
      <${Button} onClick=${close}>Cancel<//>
      <${Button} kind="danger" disabled=${busy} onClick=${go}>${how === 'trash' ? 'Move to the trash' : 'Hide'}<//>
    </div>
  </div>`;
}

/** Ask how to take these songs out of the library, and do it. */
export function openRemoveSongs(tracks) {
  if (!tracks.length) return;
  openModal({ title: tracks.length === 1 ? 'Remove from library' : `Remove ${tracks.length} songs from library`, width: 520, render: (close) => html`<${RemoveBody} tracks=${tracks} close=${close} />` });
}

function MoveBody({ tracks, close }) {
  const first = tracks[0];
  const [album, setAlbum] = useState(first.album || '');
  const [albumArtist, setAlbumArtist] = useState(first.album_artist || first.artist || '');
  const [known, setKnown] = useState([]);
  const [busy, setBusy] = useState(false);
  const input = useRef();
  useEffect(() => {
    input.current?.select();
    const artist = first.album_artist || first.artist;
    if (!artist) return;
    api('/albums', { params: { q: artist, limit: 200 } })
      .then(({ items }) => setKnown([...new Set(items.filter((a) => (a.artist || '').toLowerCase() === artist.toLowerCase()).map((a) => a.album))]))
      .catch(() => {});
  }, []);
  async function go(event) {
    event.preventDefault();
    if (!album.trim()) return;
    setBusy(true);
    try {
      const { job } = await api('/byhand/move', { method: 'POST', body: { ids: tracks.map((t) => t.id), album: album.trim(), album_artist: albumArtist.trim() } });
      trackJob(job);
      close();
    } catch (error) {
      notifyError(error);
      setBusy(false);
    }
  }
  return html`<form onSubmit=${go}>
    <p class="modal-text">Put ${what(tracks)} in the album ${tracks.length === 1 ? 'it belongs' : 'they belong'} to. The tags are written to the files as one change that can be undone, and the fixes of albums leave ${tracks.length === 1 ? 'it' : 'them'} there from then on.</p>
    <label class="field"><span>Album</span>
      <input ref=${input} type="text" list="byhand-albums" value=${album} onInput=${(e) => setAlbum(e.target.value)} /></label>
    <datalist id="byhand-albums">${known.map((name) => html`<option value=${name} key=${name} />`)}</datalist>
    <label class="field"><span>Album artist</span>
      <input type="text" value=${albumArtist} onInput=${(e) => setAlbumArtist(e.target.value)} /></label>
    <div class="modal-actions">
      <${Button} onClick=${close}>Cancel<//>
      <${Button} kind="primary" type="submit" disabled=${busy || !album.trim()}>Move<//>
    </div>
  </form>`;
}

/** Ask which album these songs belong to, and move them there. */
export function openMoveToAlbum(tracks) {
  if (!tracks.length) return;
  openModal({ title: tracks.length === 1 ? 'Move to another album' : `Move ${tracks.length} songs to another album`, width: 520, render: (close) => html`<${MoveBody} tracks=${tracks} close=${close} />` });
}

onJobFinished((job) => {
  if (job.kind !== 'song-trash' || job.status !== 'done' || !job.result) return;
  const { moved = 0, left = [] } = job.result;
  const note = left.length ? ` ${fmt.plural(left.length, 'song')} left: ${left[0].why}.` : '';
  toast(`Moved ${fmt.plural(moved, 'song')} to the trash.${note}`, left.length ? 'info' : 'success', 10000);
});

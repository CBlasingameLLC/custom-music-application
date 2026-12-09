// What Mark and fix by hand says, in words: the marks and what each one says, the albums that were cut into pieces and what is written to put each work in one album, and what the picker that finds an
// artist, an album or a song offers. No imports, so that node can run it for the tests (tests/test_markrows.py).

const group = (n) => String(Number(n) || 0).replace(/\B(?=(\d{3})+(?!\d))/g, ',');
const plural = (n, one, many = `${one}s`) => `${group(n)} ${Number(n) === 1 ? one : many}`;
const quoted = (name) => `“${name}”`;
const listed = (parts) => (parts.length < 2 ? parts.join('') : `${parts.slice(0, -1).join(', ')} and ${parts[parts.length - 1]}`);

export const KINDS = ['artist', 'album', 'song'];
const KIND_LABELS = { artist: 'Artist', album: 'Album', song: 'Song' };
const FIELDS = { title: 'title', artist: 'artist', albumartist: 'album artist', album: 'album', genre: 'genre', date: 'year', tracknumber: 'track', discnumber: 'disc' };
const SHORTEST_YEAR = 1000;

export const kindLabel = (kind) => KIND_LABELS[kind] || kind;

// ------------------------------------------------------------ marks

/** What a mark says, as the list of marks has it: "Kind of music: Classical", "Year: 1998", and for what a person left out of the mixes, "none". `families` are what the server lists ({key, label}). */
export function saysLine(mark, families = []) {
  if (mark.field === 'family') {
    if (mark.value === 'none') return 'Kind of music: none (left out of the mixes of a kind of music)';
    const found = families.find((family) => family.key === mark.value);
    return `Kind of music: ${found ? found.label : mark.value}`;
  }
  return mark.value === 'none' ? 'Year: none (left out of the mixes of a decade)' : `Year: ${mark.value}`;
}

/** How many marks there are and on what: "3 marks (2 on artists, 1 on an album)". */
export function marksLine(summary) {
  const total = summary?.marks || 0;
  if (!total) return 'No marks yet.';
  const on = (kind, one, many) => {
    const n = (summary[`${kind}_family`] || 0) + (summary[`${kind}_year`] || 0);
    if (!n) return '';
    return n === 1 ? `1 on ${one}` : `${group(n)} on ${many}`;
  };
  return `${plural(total, 'mark')} (${listed([on('artist', 'an artist', 'artists'), on('album', 'an album', 'albums'), on('song', 'a song', 'songs')].filter(Boolean))}).`;
}

/** The label of the button that takes a mark back. */
export const removeLabel = (mark) => `Remove the mark on ${mark.label}`;

/** What the person is marking, in a line: "Artist: Chopin". */
export function subjectLine(subject) {
  if (!subject) return '';
  if (subject.kind === 'album') return `Album: ${subject.album} by ${subject.artist}`;
  if (subject.kind === 'song') return `Song: ${subject.label}`;
  return `Artist: ${subject.artist}`;
}

/** What the picker offers for what was typed: each artist, album and song that the search found (the kinds asked for), as {kind, key, title, sub, subject}, no more than `limit` of each kind. */
export function subjectsOf(found, kinds = KINDS, limit = 6) {
  const out = [];
  if (kinds.includes('artist')) {
    for (const one of (found?.artists || []).slice(0, limit)) out.push({ kind: 'artist', key: `artist:${one.name}`, title: one.name, sub: plural(one.tracks, 'song'), subject: { kind: 'artist', artist: one.name } });
  }
  if (kinds.includes('album')) {
    for (const one of (found?.albums || []).slice(0, limit)) {
      out.push({ kind: 'album', key: `album:${one.artist}|${one.album}`, title: one.album, sub: `${one.artist} · ${plural(one.tracks, 'song')}`, subject: { kind: 'album', artist: one.artist, album: one.album } });
    }
  }
  if (kinds.includes('song')) {
    for (const one of (found?.tracks || []).slice(0, limit)) {
      out.push({ kind: 'song', key: `song:${one.id}`, title: one.title, sub: [one.artist, one.album].filter(Boolean).join(' · '), subject: { kind: 'song', track_id: one.id, label: `${one.title} by ${one.artist}` } });
    }
  }
  return out;
}

/** What is wrong with a year as it was typed: nothing for no year at all (the field is left alone) or a year of four digits. */
export function yearProblem(text) {
  const typed = String(text ?? '').trim();
  if (!typed) return '';
  return /^\d{4}$/.test(typed) && Number(typed) >= SHORTEST_YEAR ? '' : 'Type the year with four digits, like 1998.';
}

/** The marks that the form says, each as the body to send for the subject: the kind of music (when one is chosen) and the year (typed, or “no decade”). `form` is {family, year, noDecade}. */
export function bodiesFor(subject, form) {
  if (!subject) return [];
  const base = subject.kind === 'song' ? { kind: 'song', track_id: subject.track_id } : subject.kind === 'album' ? { kind: 'album', artist: subject.artist, album: subject.album } : { kind: 'artist', artist: subject.artist };
  const bodies = [];
  if (form.family) bodies.push({ ...base, field: 'family', value: form.family });
  if (form.noDecade) bodies.push({ ...base, field: 'year', value: 'none' });
  else if (String(form.year ?? '').trim() && !yearProblem(form.year)) bodies.push({ ...base, field: 'year', value: String(form.year).trim() });
  return bodies;
}

/** What the button that marks says: how many things it says about the subject. */
export function markLabel(subject, form) {
  const n = bodiesFor(subject, form).length;
  return n > 1 ? `Save ${n} marks` : 'Save the mark';
}

/** What is said when marks were saved. */
export function markedLine(n) {
  return `${n === 1 ? 'Marked' : `${plural(n, 'mark')} saved`}. The mixes use ${n === 1 ? 'it' : 'them'} from now on, over what the tags and MusicBrainz say.`;
}

// ------------------------------------------------------------ albums cut into pieces

/** An artist whose albums were cut into pieces, as the list says it. */
export function pieceLine(piece) {
  return `${plural(piece.albums_now, 'album')} for ${plural(piece.songs, 'song')}; ${plural(piece.albums_after, 'album')} if each work were one album.`;
}

/** What the page says of the artists that it lists. */
export function piecesIntro(pieces) {
  if (!pieces?.length) return 'No artist in your library has an album for every part of its works. To look at one anyway, find it below.';
  return `${plural(pieces.length, 'artist')} ${pieces.length === 1 ? 'has' : 'have'} songs named “Work: Part” that are an album each, such as an album for every movement of a symphony.`;
}

/** What a look at an artist found: how many songs would be written to, in how many albums, and how many albums the artist would have. */
export function lookLine(look) {
  const artist = look?.artist || 'this artist';
  const albums = look?.albums || [];
  if (!albums.length) return `No work of ${artist} has two songs or more by one performer, so there is nothing to put in one album.`;
  const todo = albums.filter((album) => album.changed > 0);
  if (!todo.length) return `Every work of ${artist} that has two songs or more is already one album: nothing needs writing.`;
  const after = look.albums_after < look.albums_now ? `${artist} would have ${plural(look.albums_after, 'album')} instead of ${group(look.albums_now)}` : `${artist} would still have ${plural(look.albums_after, 'album')}`;
  const left = look.untouched ? ` ${plural(look.untouched, 'song')} ${look.untouched === 1 ? 'is not part of a work with another song and stays' : 'are not part of a work with another song and stay'} as ${look.untouched === 1 ? 'it is' : 'they are'}.` : '';
  return `${plural(songsWritten(albums), 'song')} of ${artist} would be written to, in ${plural(todo.length, 'album')}. ${after}.${left}`;
}

/** What is said of the albums of a look that are already as they should be (they are not listed). */
export function inOrderLine(look) {
  const n = (look?.albums || []).filter((album) => !album.changed).length;
  return n ? `${plural(n, 'album')} ${n === 1 ? 'is' : 'are'} already in order and ${n === 1 ? 'is' : 'are'} not listed.` : '';
}

/** An album of a look, in a line: how many songs, of how many works, and how many albums they are on now. */
export function albumLine(album) {
  const works = album.works.length > 1 ? `, ${plural(album.works.length, 'work')}` : '';
  return `${plural(album.songs, 'song')}${works}, on ${plural(album.was_albums, 'album')} now`;
}

/** How many of the songs of an album are written to. */
export function howMany(album) {
  return album.changed === album.songs ? `All ${plural(album.songs, 'song')}` : `${group(album.changed)} of ${plural(album.songs, 'song')}`;
}

/** Where the name of an album comes from. */
export function namedFrom(album) {
  return album.named_from === 'album' ? 'The album its songs already have' : 'The name of the work';
}

/** What is written to the songs of an album, one sentence for each thing that is. */
export function written(album) {
  const lines = [];
  if (album.album_set) lines.push(`The album name ${quoted(album.album)} is written to ${plural(album.album_set, 'song')}.`);
  if (album.track_set) lines.push(`The number of the song on the album, in the order of the parts, is written to ${plural(album.track_set, 'song')}.`);
  if (album.disc_set) lines.push(`The disc number 1 is written to ${plural(album.disc_set, 'song')}, so that the album is one disc.`);
  return lines;
}

/** What one song of an album is given, as a list of changes to show side by side: its album, and its number. */
export function rowChanges(album, row) {
  const changes = [];
  if (row.was !== album.album) changes.push({ label: 'Album', from: row.was || '(no album)', to: album.album });
  changes.push({ label: 'Track', from: '', to: String(row.track) });
  return changes;
}

/** The name of a song as its row shows it: the part of the work when there is one ("I. Allegro"), else its title. */
export const rowName = (row) => (row.part || row.title);

/** What is said of the songs of an album that are not listed. */
export function moreSongs(album) {
  const left = album.songs - album.rows.length;
  return left > 0 ? `and ${plural(left, 'more song')}` : '';
}

/** What the bar says of the choice: how many albums are ticked. */
export function chosenLine(n) {
  return n ? `${plural(n, 'album')} ticked` : 'No album is ticked';
}

/** How many songs are written to when these albums are ticked (every song is on one album). */
export function songsWritten(chosen) {
  return chosen.reduce((total, album) => total + album.changed, 0);
}

/** The question asked before writing. */
export function confirmText(albums, songs, artist) {
  return {
    title: `Write to ${plural(songs, 'song')}?`,
    message: `The album name and the number of each song on the album (and the disc number, where the songs of an album are on different discs) are written into the files themselves, for ${plural(albums, 'album')} of ${artist}, so every other program sees them too. You can undo this from the “Updated tags” message, or from Recent changes on this page.`,
    confirm: `Write to ${plural(songs, 'song')}`,
  };
}

/** What is said when what was written is told, for the albums that had changed since the look. */
export function staleLine(result) {
  const stale = (result && result.stale) || 0;
  return stale ? `${plural(stale, 'album')} changed since you looked and ${stale === 1 ? 'was' : 'were'} skipped. Look again to see ${stale === 1 ? 'it' : 'them'}.` : '';
}

/** A recent change of tags, in a line: how many songs, and which tags. */
export function batchLine(batch) {
  const fields = (batch.fields || []).map((field) => FIELDS[field] || field);
  return `${plural(batch.tracks, 'song')} · ${fields.join(', ')}`;
}

// ------------------------------------------------------------ the card on the tools page

/** What the card on the tools page says. */
export function cardStatus(info) {
  if (!info) return '';
  const parts = [];
  if (info.pieces?.length) parts.push(`${plural(info.pieces.length, 'artist')} with albums in pieces`);
  if (info.summary?.marks) parts.push(plural(info.summary.marks, 'mark'));
  return parts.join(' · ');
}

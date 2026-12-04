// What Fix albums says, in words: what is written to the songs of an album, what a song is given, and what the page says of the whole look. No imports, so that node can run it
// for the tests (tests/test_albumrows.py).

const group = (n) => String(Number(n) || 0).replace(/\B(?=(\d{3})+(?!\d))/g, ',');
const plural = (n, one, many = `${one}s`) => `${group(n)} ${Number(n) === 1 ? one : many}`;
const quoted = (name) => `“${name}”`;

export const KINDS = ['artists', 'join', 'compilation', 'years', 'names'];
export const KIND_TITLES = { artists: 'Artists written two ways', join: 'Albums in pieces', compilation: 'Compilations', years: 'Years that cannot be right', names: 'Named from your listening history' };
const KIND_HELP = {
  artists: 'One artist is written two ways in your files (“Metallica” and “Metallica” with a mark after it, “METALLICA”, “Beyonce” and “Beyoncé”), so your library has two artists, with a profile each. The spelling most of the songs use is written to the others.',
  join: 'The songs of one album are filed under different artists, or under different spellings of its name, or with an edition in it (“Dirt” and “Dirt (2022 Remaster)”). The Album artist and the name are written so that your library has them as one album.',
  compilation: 'Songs of one folder that share an album name and have no artist in common. “Various Artists” is written as their Album artist, so that they are one album.',
  years: 'Some songs of these albums have the year 1970 (what a program writes when it does not know the year), or another year that cannot be right, so your library lists the album as 1970. They are given the year that most of the other songs of the album have, or the year MusicBrainz gives for the album.',
  names: 'These songs have no album of their own: it is empty, or it only repeats the name of the song. Your listening history says which album you played them on. These are suggestions, so they start unticked.',
};
const FIELDS = { title: 'title', artist: 'artist', albumartist: 'album artist', album: 'album', genre: 'genre', date: 'year', tracknumber: 'track', discnumber: 'disc' };

export const kindTitle = (kind) => KIND_TITLES[kind] || kind;
export const kindHelp = (kind) => KIND_HELP[kind] || '';

/** Does a fix start ticked? The names that the history suggests do not: they are suggestions. */
export const startsTicked = (kind) => kind !== 'names';

/** Who an album is by, as its card says it: the Album artist that is written, "Various Artists" for a compilation, nothing when only an album is written. */
export const by = (fix) => (fix.kind === 'compilation' ? 'Various Artists' : fix.kind === 'artists' ? '' : fix.artist || '');

/** How many of the songs of an album are written to. */
export function howMany(fix) {
  return fix.changed === fix.songs ? `All ${plural(fix.songs, 'song')}` : `${group(fix.changed)} of ${plural(fix.songs, 'song')}`;
}

/** What is written to the songs of an album, one sentence for each thing. */
export function written(fix) {
  const lines = [];
  if (fix.artist_set) {
    lines.push(fix.kind === 'compilation'
      ? `${quoted('Various Artists')} is written as the Album artist of ${plural(fix.artist_set, 'song')}.`
      : fix.kind === 'artists'
        ? `The artist is written as ${quoted(fix.artist)} in ${plural(fix.artist_set, 'song')}.`
        : `The Album artist ${quoted(fix.artist)} is written to ${plural(fix.artist_set, 'song')}.`);
  }
  if (fix.album_set) lines.push(`The album name ${quoted(fix.album)} is written to ${plural(fix.album_set, 'song')}.`);
  if (fix.disc_set) lines.push(`The disc number is written to ${plural(fix.disc_set, 'song')}.`);
  if (fix.year_set) lines.push(`The year ${fix.year} is written to ${plural(fix.year_set, 'song')}: ${fix.source === 'musicbrainz' ? 'the year MusicBrainz gives for this album' : 'the year that the other songs of this album have'}.`);
  if (fix.named) lines.push(`${plural(fix.named, 'song')} ${fix.named === 1 ? 'is' : 'are'} given the album ${quoted(fix.album)} from your listening history.`);
  if (fix.copies) lines.push(`${plural(fix.copies, 'song')} ${fix.copies === 1 ? 'is' : 'are'} a copy of another song of this album (the same disc, number and title). ${fix.copies === 1 ? 'It is' : 'They are'} joined with the album too; Find duplicates can move the extra ${fix.copies === 1 ? 'copy' : 'copies'} away.`);
  return lines;
}

/** What a card says the songs have now: where they are filed, or for a year what it is. */
export const nowLabel = (fix) => (fix.kind === 'years' ? 'The year now' : 'Filed under now');

/** What the songs had that is replaced: "Kanye West feat. Jamie Foxx (1), Kanye West, Adam Levine (1)" (for the years "1970 (3)"). */
export function replaced(fix) {
  return (fix.sources || []).map((source) => `${source.credit} (${group(source.songs)})`).join(', ');
}

/** What one song is given, as a list of changes to show side by side: what it is filed under, its album, its disc. */
export function rowChanges(row) {
  const changes = [];
  if (row.artist_to !== row.artist_from) changes.push({ label: 'Filed under', from: row.artist_from || '(no artist)', to: row.artist_to });
  if (row.album_to !== row.album_from) changes.push({ label: 'Album', from: row.album_from || '(no album)', to: row.album_to });
  if (row.disc_to) changes.push({ label: 'Disc', from: '', to: String(row.disc_to) });
  if (row.year_to !== row.year_from) changes.push({ label: 'Year', from: row.year_from ? String(row.year_from) : '(no year)', to: String(row.year_to) });
  return changes;
}

/** What the history says of a song that is given its album by it. */
export function rowNotes(row) {
  if (!row.plays) return [];
  const notes = [`Played ${plural(row.plays, 'time')} on this album in your history.`];
  if ((row.also || []).length) notes.push(`Also played on ${row.also.map((other) => `${other.album} (${group(other.plays)})`).join(', ')}.`);
  return notes;
}

/** Part of a list of albums that is not shown: "and 6 more songs". */
export function moreSongs(fix, shown) {
  const left = fix.changed - shown;
  return left > 0 ? `and ${plural(left, 'more song')}` : '';
}

/** Things in a list: "a", "a and b", "a, b and c". */
const listed = (parts) => (parts.length < 2 ? parts.join('') : `${parts.slice(0, -1).join(', ')} and ${parts[parts.length - 1]}`);

/** What a look found, for the line under the figures. */
export function lookLine(look) {
  if (!look.fixes) return look.left ? `Nothing could be fixed safely. ${plural(look.left, 'album')} ${look.left === 1 ? 'is' : 'are'} left alone, with the reason for each below.` : 'Every album in your library is already one album.';
  const after = `That makes ${plural(look.albums_before, 'album')} into ${group(look.albums_after)}, and the albums with one song from ${group(look.one_song_before)} to ${group(look.one_song_after)}.`;
  const artists = (look.kinds && look.kinds.artists) || 0;
  const years = (look.kinds && look.kinds.years) || 0;
  const albums = look.fixes - artists - years;
  const where = listed([albums && plural(albums, 'album'), artists && plural(artists, 'artist'), years && plural(years, 'album year')].filter(Boolean));
  return `${plural(look.edited_songs, 'song')} would be written to, in ${where}. ${after}`;
}

/** What the page says of the albums that MusicBrainz could be asked the year of (n of them), and what it needs first. */
export function askLine(n, contactSet) {
  if (!n) return '';
  const need = contactSet ? '' : ' MusicBrainz asks every app to send a contact email with its requests: add yours in Settings first.';
  return `${plural(n, 'album')} ${n === 1 ? 'has' : 'have'} songs with the year 1970 (or another that cannot be right) and nothing in the songs says what year ${n === 1 ? 'it is' : 'they are'}. MusicBrainz may know.${need}`;
}

/** What the button that asks MusicBrainz says. */
export const askLabel = (n) => `Ask MusicBrainz about ${plural(n, 'album')}`;

/** What is said when MusicBrainz has been asked. */
export function askedLine(result) {
  const asked = (result && result.asked) || 0;
  const found = (result && result.found) || 0;
  if (result && result.stopped) return `${result.stopped} ${found ? `It gave the year of ${plural(found, 'album')}.` : ''}`.trim();
  if (!asked) return 'MusicBrainz was not asked about any album.';
  return found === asked ? `MusicBrainz gave the year of ${found === 1 ? 'the album' : `all ${plural(found, 'album')}`}.` : `MusicBrainz gave the year of ${found} of the ${plural(asked, 'album')} it was asked about; it has nothing for ${asked - found === 1 ? 'the other' : `the other ${asked - found}`}.`;
}

/** What the page says of the listening history that names songs. */
export function historyLine(history) {
  if (!history || !history.plays) return 'Your Spotify listening history is not imported on this server, so songs that have no album of their own cannot be named. Import it from History.';
  if (!history.with_album) return `Your listening history has ${plural(history.plays, 'play')}, but none of them says an album, so no song can be named from it.`;
  return `Songs that have no album of their own are named from your listening history (${plural(history.plays, 'play')}).`;
}

export function unwritableLine(n) {
  return `${plural(n, 'song')} ${n === 1 ? 'is' : 'are'} in a format whose tags cannot be written, so ${n === 1 ? 'it stays' : 'they stay'} as ${n === 1 ? 'it is' : 'they are'}.`;
}

/** What is said of an album that was left alone. */
export function leftLine(item) {
  return `${plural(item.songs, 'song')}: ${item.why}.`;
}

/** What is said when what was written is told, for the albums that had changed since the look. */
export function staleLine(result) {
  const stale = (result && result.stale) || 0;
  return stale ? `${plural(stale, 'album')} changed since you looked and ${stale === 1 ? 'was' : 'were'} skipped. Look again to see ${stale === 1 ? 'it' : 'them'}.` : '';
}

/** How many songs are written to when these are ticked (each is {song_ids: [...]}): a song that two of them write to, its artist and its album, is one song. */
export function songsWritten(chosen) {
  return new Set(chosen.flatMap((one) => one.song_ids || [])).size;
}

/** What the bar says of the choice: how many albums, artists and years are ticked (the button beside it says how many songs are written to). */
export function chosenLine(albums, artists = 0, years = 0) {
  if (!albums && !artists && !years) return 'No album is ticked';
  return `${listed([albums && plural(albums, 'album'), artists && plural(artists, 'artist'), years && plural(years, 'album year')].filter(Boolean))} ticked`;
}

/** The question asked before writing. */
export function confirmText(albums, songs, artists = 0, years = 0) {
  const what = listed([albums && plural(albums, 'album'), artists && plural(artists, 'artist'), years && plural(years, 'album year')].filter(Boolean));
  return {
    title: `Write to ${plural(songs, 'song')}?`,
    message: `The artist, the Album artist, the album name, the disc number and the year shown for ${what} are written into the files themselves, so every other program sees them too. You can undo this from the “Updated tags” message, or from Recent changes on this page.`,
    confirm: `Write to ${plural(songs, 'song')}`,
  };
}

/** A recent change of tags, in a line: how many songs, and which tags. */
export function batchLine(batch) {
  const fields = (batch.fields || []).map((field) => FIELDS[field] || field);
  return `${plural(batch.tracks, 'song')} · ${fields.join(', ')}`;
}

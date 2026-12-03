// What Fill in from file names says, in words: what is written to the songs of a folder, what a song is given, and what the page says of the whole look. No imports, so that node can run it
// for the tests (tests/test_namerows.py).

const group = (n) => String(Number(n) || 0).replace(/\B(?=(\d{3})+(?!\d))/g, ',');
const plural = (n, one, many = `${one}s`) => `${group(n)} ${Number(n) === 1 ? one : many}`;

export const KINDS = ['titles', 'details', 'guesses'];
export const KIND_TITLES = { titles: 'Titles', details: 'Numbers, albums and artists', guesses: 'Guesses' };
const KIND_HELP = {
  titles: 'These songs have no title. It is taken from the name of the file, without the track number the name starts with. The track number, the disc, and the artist and album that the names make sure of are written with it.',
  details: 'These songs have a title already, but no track number, album or artist that the names of their files and folders say. Track numbers also put the songs of an album in the order the artist gave them.',
  guesses: 'An artist or an album that only the name of a folder or of a file suggests, and that nothing in your library confirms. These are guesses, so they start unticked.',
};
const FIELD_LABELS = { title: 'Title', track_number: 'Track', disc_number: 'Disc', artist: 'Artist', album: 'Album' };
const FIELDS = { title: 'title', artist: 'artist', albumartist: 'album artist', album: 'album', genre: 'genre', date: 'year', tracknumber: 'track', discnumber: 'disc' };

export const kindTitle = (kind) => KIND_TITLES[kind] || kind;
export const kindHelp = (kind) => KIND_HELP[kind] || '';

/** Does a fix start ticked? The guesses do not. */
export const startsTicked = (kind) => kind !== 'guesses';

/** How many of the songs of a folder are written to. */
export function howMany(fix) {
  return fix.changed === fix.songs ? `All ${plural(fix.songs, 'song')}` : `${group(fix.changed)} of ${plural(fix.songs, 'song')}`;
}

/** What is written to the songs of a folder, one sentence for each thing. */
export function written(fix) {
  const counts = fix.counts || {};
  const guess = fix.kind === 'guesses';
  const lines = [];
  if (counts.title) lines.push(`A title from the name of the file is written to ${plural(counts.title, 'song')}.`);
  if (counts.track_number) lines.push(`A track number from the name of the file is written to ${plural(counts.track_number, 'song')}.`);
  if (counts.disc_number) lines.push(`A disc number from the name of the file or folder is written to ${plural(counts.disc_number, 'song')}.`);
  if (counts.artist) lines.push(`${guess ? 'A guess at the artist' : 'The artist'} from the name of the ${guess ? 'folder or file' : 'files'} is written to ${plural(counts.artist, 'song')}.`);
  if (counts.album) lines.push(`${guess ? 'A guess at the album' : 'The album'} from the name of the folder is written to ${plural(counts.album, 'song')}.`);
  return lines;
}

/** What one song is given, as a list to show: its title, its track and disc, its artist and its album. */
export function rowChanges(row) {
  return ['title', 'track_number', 'disc_number', 'artist', 'album'].filter((field) => row[field] !== undefined && row[field] !== '').map((field) => ({ label: FIELD_LABELS[field], to: String(row[field]) }));
}

/** Part of a list of songs that is not shown: "and 6 more songs". */
export function moreSongs(fix, shown) {
  const left = fix.changed - shown;
  return left > 0 ? `and ${plural(left, 'more song')}` : '';
}

/** What a look found, for the line under the figures. */
export function lookLine(look) {
  if (!look.fixes) {
    return look.left
      ? `Nothing could be filled in from the names. ${plural(look.left, 'folder')} ${look.left === 1 ? 'has' : 'have'} songs left alone, with the reason for each below.`
      : 'Nothing is blank that the names of your files and folders can fill in.';
  }
  const totals = look.totals || {};
  const parts = [['title', 'title'], ['track_number', 'track number'], ['disc_number', 'disc number'], ['artist', 'artist'], ['album', 'album']]
    .filter(([field]) => totals[field])
    .map(([field, name]) => plural(totals[field], name));
  return `${plural(look.edited_songs, 'song')} would be written to, in ${plural(look.fixes, 'folder')}${parts.length ? `: ${parts.join(', ')}` : ''}.`;
}

/** What the page says of how the folders are used as albums. */
export function layoutLine(layout) {
  if (!layout || layout.albums < (layout.minimum || 1) || !layout.albums) {
    return 'Your library has too few songs with an album to tell whether its folders are named after the albums, so an album that a folder name suggests is a guess.';
  }
  const share = `${group(layout.album_hits)} of ${plural(layout.albums, 'song')} that have an album`;
  return layout.album_sure
    ? `Your library is filed by album (${share} are in a folder of that name), so the name of a folder is taken as the album.`
    : `Only ${share} are in a folder of that name, so an album that a folder name suggests is a guess.`;
}

export function unwritableLine(n) {
  return `${plural(n, 'song')} ${n === 1 ? 'is' : 'are'} in a format whose tags cannot be written, so ${n === 1 ? 'it stays' : 'they stay'} as ${n === 1 ? 'it is' : 'they are'}.`;
}

/** What is said of a folder that was left alone. */
export function leftLine(item) {
  return `${plural(item.songs, 'song')}: ${item.why}.`;
}

/** What is said when what was written is told, for the folders that had changed since the look. */
export function staleLine(result) {
  const stale = (result && result.stale) || 0;
  return stale ? `${plural(stale, 'folder')} changed since you looked and ${stale === 1 ? 'was' : 'were'} skipped. Look again to see ${stale === 1 ? 'it' : 'them'}.` : '';
}

/** What the bar says of the choice: how many folders are ticked (the button beside it says how many songs are written to). */
export function chosenLine(folders) {
  return folders ? `${plural(folders, 'folder')} ticked` : 'No folder is ticked';
}

/** The question asked before writing. */
export function confirmText(folders, songs) {
  return {
    title: `Write to ${plural(songs, 'song')}?`,
    message: `The titles, numbers, artists and albums shown for ${plural(folders, 'folder')} are written into the files themselves, so every other program sees them too. Only tags that are blank are filled. You can undo this from the “Updated tags” message, or from Recent changes on this page.`,
    confirm: `Write to ${plural(songs, 'song')}`,
  };
}

/** A recent change of tags, in a line: how many songs, and which tags. */
export function batchLine(batch) {
  const fields = (batch.fields || []).map((field) => FIELDS[field] || field);
  return `${plural(batch.tracks, 'song')} · ${fields.join(', ')}`;
}

/** What the tools page says under the card. */
export function cardStatus(info) {
  if (!info) return '';
  if (info.scan) return info.scan.fixes ? `${plural(info.scan.fixes, 'folder')} to fill in` : 'Nothing to fill in';
  const blanks = info.blanks || {};
  return blanks.titles ? `${plural(blanks.titles, 'song')} with no title` : blanks.numbers ? `${plural(blanks.numbers, 'song')} with no track number` : '';
}

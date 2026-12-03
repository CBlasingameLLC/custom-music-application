// What Files that cannot be played says, in words: what an album of them is, what is asked before they go to the trash, and what is said when they have. No imports, so that node can run it
// for the tests (tests/test_unplayablerows.py); `bytes` is the page's way of writing a size.

const group = (n) => String(Number(n) || 0).replace(/\B(?=(\d{3})+(?!\d))/g, ',');
const plural = (n, one, many = `${one}s`) => `${group(n)} ${Number(n) === 1 ? one : many}`;

/** What the page says of how many there are. */
export function introLine(info, bytes) {
  if (!info || !info.files) return 'Every file in your library has audio in it.';
  return `${plural(info.files, 'file')} in ${plural(info.albums, 'album')}, ${bytes(info.bytes)} in all. ${info.files === 1 ? 'It has' : 'They have'} tags but no audio, so ${info.files === 1 ? 'it' : 'they'} cannot be played.`;
}

/** What an album's card says of its songs: none of them play, or some of them do. */
export function albumLine(album) {
  if (album.whole) return album.songs === 1 ? 'The only song of this album cannot be played.' : `None of the ${plural(album.songs, 'song')} of this album can be played.`;
  return `${plural(album.songs, 'song')} of the ${group(album.total)} of this album cannot be played; the other ${group(album.playable)} can.`;
}

/** How many files an album's card moves, and how much room they take. */
export function howMany(album, bytes) {
  return `${plural(album.songs, 'file')} · ${bytes(album.bytes)}`;
}

/** Part of an album's files that is not listed: "and 4 more files". */
export function moreFiles(album, shown) {
  const left = album.songs - shown;
  return left > 0 ? `and ${plural(left, 'more file')}` : '';
}

/** What the bar says of the choice: how many albums are ticked. */
export function chosenLine(albums) {
  return albums ? `${plural(albums, 'album')} ticked` : 'No album is ticked';
}

/** The question asked before they go. */
export function confirmText(albums, files) {
  const one = files === 1;
  return {
    title: `Move ${plural(files, 'file')} to the trash?`,
    message: `${plural(files, 'file')} of ${plural(albums, 'album')} ${one ? 'is' : 'are'} moved to the trash (the Recycle Bin of a computer, the trash of the drive on a server), and the ${one ? 'song is' : 'songs are'} taken out of your library. `
      + `${one ? 'It has' : 'They have'} tags and no audio: there is no music in ${one ? 'it' : 'them'} to lose. Until the trash is emptied you can still get ${one ? 'it' : 'them'} back from it. `
      + 'Then add the music again with Add music, or copy it into your music folder.',
    confirm: `Move ${plural(files, 'file')}`,
    danger: true,
  };
}

/** What is said when they have gone. */
export function doneLine(result, bytes) {
  const moved = (result && result.moved) || 0;
  const skipped = (result && result.skipped) || 0;
  const left = skipped ? ` ${plural(skipped, 'file')} could not be moved and ${skipped === 1 ? 'was' : 'were'} left where ${skipped === 1 ? 'it was' : 'they were'}.` : '';
  if (!moved) return skipped ? `Nothing was moved.${left}` : 'Nothing was moved.';
  return `Moved ${plural(moved, 'file')} to the trash (${bytes((result && result.freed) || 0)}).${left}`;
}

/** What is said of a file that could not be moved. */
export function problemLine(item) {
  return `${item.file}: ${item.error}`;
}

/** The line of the task list. */
export function taskLine(result, bytes) {
  const moved = (result && result.moved) || 0;
  const skipped = (result && result.skipped) || 0;
  return `${plural(moved, 'file')} moved to the trash${moved ? ` · ${bytes((result && result.freed) || 0)}` : ''}${skipped ? ` · ${skipped} left alone` : ''}`;
}

/** What the tools page says under the card. */
export function cardStatus(info) {
  if (!info) return '';
  return info.files ? `${plural(info.files, 'file')} with no audio, in ${plural(info.albums, 'album')}` : 'Every file has audio';
}

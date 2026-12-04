// What the album tracklists say, in words: how much of an album the library has, what the album page tells about its tracklist, and what the page that asks MusicBrainz for them says. No imports, so that
// node can run it for the tests (tests/test_tracklistrows.py).

const group = (n) => String(Number(n) || 0).replace(/\B(?=(\d{3})+(?!\d))/g, ',');
const plural = (n, one, many = `${one}s`) => `${group(n)} ${Number(n) === 1 ? one : many}`;

/** What a track that the library does not have says on its row. */
export const MISSING = 'Not in your library';

/** How much of an album the library has: "7 of 12 songs". */
export function ofLine(have, total) {
  return `${group(have)} of ${plural(total, 'song')}`;
}

/** The songs of an album, as the line under its name has them: with a tracklist that is used, how many of the album's songs the library has; otherwise, how many songs there are. */
export function songsLine(album) {
  const list = album.tracklist;
  if (list && list.used) return ofLine(list.have, list.total);
  return plural(album.tracks.length, 'song');
}

/** How many songs the album has that the library does not (nothing when none). */
export function missingLine(list) {
  if (!list || !list.used || !list.missing) return '';
  return `${plural(list.missing, 'song')} ${list.missing === 1 ? 'is' : 'are'} not in your library`;
}

/** What the album page tells about where its tracklist is from, when it has one that is used. */
export function sourceLine(list) {
  if (!list || !list.used) return '';
  const year = list.year ? ` (${list.year})` : '';
  const lent = list.elsewhere ? ` ${plural(list.elsewhere, 'song')} ${list.elsewhere === 1 ? 'is' : 'are'} on another album of yours and ${list.elsewhere === 1 ? 'is' : 'are'} listed here too.` : '';
  const extra = list.extra ? ` ${plural(list.extra, 'song')} of yours ${list.extra === 1 ? 'is' : 'are'} not on it, and ${list.extra === 1 ? 'follows' : 'follow'} the rest.` : '';
  return `The tracklist is that of “${list.title}”${year} on MusicBrainz, and your songs are in its order.${lent}${extra}`;
}

/** The label on the row of a song that is on this album and on another one (the album it is filed under), and what it says when it is hovered. */
export const alsoLabel = (track) => `On ${track.album}`;
export const alsoTitle = (track) => `This song is a track of this album as well as of “${track.album}”, where the file is. Opening “${track.album}” shows it there too.`;

/** What the album page says when there is no tracklist to use (or none yet): nothing when it has one that is used. */
export function noticeLine(album) {
  const list = album.tracklist;
  if (list && list.used) return '';
  if (list) return `MusicBrainz has an album called “${list.title}”, but only some of your songs are on it, so its tracklist is not used.`;
  if (album.lookup === 'none') return 'MusicBrainz has no album that fits this one, so there is no tracklist to show.';
  return 'The full tracklist of this album, with the songs you do not have greyed out, comes from MusicBrainz.';
}

/** The label of the button on the album page that asks for the tracklist. */
export function askLabel(album) {
  return album.lookup === 'never' ? 'Find the full tracklist' : 'Look up again';
}

/** The line that the page of the tool opens with. */
export function introLine(info) {
  if (!info || !info.albums) return 'There are no albums with two songs or more in the library yet.';
  const asked = info.found + info.none;
  if (!asked) return `${plural(info.albums, 'album')} could be looked up. MusicBrainz is asked one thing a second, so a large library takes a while: it goes on in the background and keeps each answer.`;
  return `${plural(asked, 'album')} of ${group(info.albums)} ${asked === 1 ? 'has' : 'have'} been looked up: ${group(info.found)} found, ${group(info.none)} that MusicBrainz has nothing for.`;
}

/** The label of the button that starts a look-up. */
export function startLabel(info) {
  if (!info || !info.due) return 'Ask about every album again';
  return `Look up ${plural(info.due, 'album')}`;
}

/** What the albums that are in part come to. */
export function shortLine(info) {
  const short = info?.incomplete;
  if (!short || !short.albums) return '';
  return `${plural(short.albums, 'album')} ${short.albums === 1 ? 'is' : 'are'} in part: ${plural(short.songs, 'song')} ${short.songs === 1 ? 'is' : 'are'} not in your library.`;
}

/** One album of the list of those that are in part. */
export function albumLine(item) {
  return `${ofLine(item.have, item.total)} · ${plural(item.missing, 'song')} missing`;
}

/** What a look-up came to, when it is over. */
export function doneLine(result) {
  if (!result) return '';
  const parts = [`${plural(result.found, 'tracklist')} found`];
  if (result.none) parts.push(`${plural(result.none, 'album')} MusicBrainz has nothing for`);
  if (result.failed) parts.push(`${plural(result.failed, 'answer')} failed`);
  const line = `${parts.join(', ')}.`;
  return result.stopped ? `${line} ${result.stopped}` : line;
}

/** What the card on the tools page says. */
export function cardStatus(info) {
  if (!info) return '';
  const short = info.incomplete && info.incomplete.albums;
  if (short) return `${plural(short, 'album')} in part`;
  if (info.found) return `${plural(info.found, 'album')} checked`;
  return info.albums ? `${plural(info.albums, 'album')} to look up` : 'Nothing to look up yet';
}

/** What the list of tasks says of a look-up that is over. */
export function taskLine(result) {
  const r = result || {};
  return `${plural(r.found || 0, 'tracklist')} found · ${plural(r.none || 0, 'album')} with nothing${r.failed ? ` · ${r.failed} failed` : ''}`;
}

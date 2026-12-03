// What Library spreadsheet says, in words: how much there is, what each table holds, what each download is called, and the address it comes from. No imports, so that node can run it for the
// tests (tests/test_spreadsheetrows.py).

const group = (n) => String(Number(n) || 0).replace(/\B(?=(\d{3})+(?!\d))/g, ',');
const plural = (n, one, many = `${one}s`) => `${group(n)} ${Number(n) === 1 ? one : many}`;

/** The files that can be had: the workbook, and one CSV file of each table. */
export const FILES = ['workbook', 'albums', 'songs', 'artists'];

/** What a download is called on the page. */
export function fileLabel(file, name = '') {
  return file === 'workbook' ? 'Excel workbook (.xlsx)' : `${name || file} (CSV)`;
}

/** How many songs, albums and artists there are, in a line. */
export function introLine(info) {
  if (!info || !info.songs) return 'There is nothing in the library to put in a spreadsheet yet.';
  return `${plural(info.songs, 'song')} on ${plural(info.albums, 'album')} by ${plural(info.artists, 'artist')}.`;
}

/** What is said of the files that have no audio in them (nothing, when there are none). */
export function noAudioLine(count) {
  if (!count) return '';
  return `${plural(count, 'file')} ${count === 1 ? 'has' : 'have'} tags but no audio: the Audio column of the songs says which.`;
}

/** What a table has: its rows, and its columns in order. */
export function sheetLine(sheet) {
  return `${plural(sheet.rows, 'row')}: ${sheet.columns.join(', ')}.`;
}

/** The address a download comes from (`where` asks for the folder and the name of each file). */
export function downloadUrl(file, where) {
  return `/api/tools/spreadsheet/download?file=${encodeURIComponent(file)}&where=${where ? 'true' : 'false'}`;
}

/** What the tools page says under the card. */
export function cardStatus(info) {
  if (!info) return '';
  return info.songs ? `${plural(info.songs, 'song')} on ${plural(info.albums, 'album')}` : 'Nothing in the library yet';
}

// What Fix everything says, in words: what each step would do to the library (the look), what the person chose, and what each step did (the last run). No imports, so that node can run it
// for the tests (tests/test_fixallrows.py).

const group = (n) => String(Number(n) || 0).replace(/\B(?=(\d{3})+(?!\d))/g, ',');
const plural = (n, one, many = `${one}s`) => `${group(n)} ${Number(n) === 1 ? one : many}`;
const listed = (parts) => (parts.length < 2 ? parts.join('') : `${parts.slice(0, -1).join(', ')} and ${parts[parts.length - 1]}`);

const HELP = {
  names: 'Fills in a title, a track number, an artist or an album that a song has none of, from the names of its file and folders. Only what the names say for sure: the guesses stay in Fill in from file names, where you see them.',
  tags: 'Looks up the songs that have no title, artist or album on MusicBrainz and writes the matches that are 90% sure. The less sure ones wait in Fix missing tags.',
  songalbums: 'Asks MusicBrainz which album a song whose album is empty, or only the name of the song, was first released on, and writes that album with the number of the song on it, its disc and the year the album came out. It is what a database says and not what your files say, so this step starts unticked: Fix albums shows the same songs one by one if you want to look at them first. Either way it is one batch that you can undo.',
  albums: 'Makes each album one album: an artist written two ways, an album in pieces, a compilation, and the year that the songs of an album themselves give. Albums that your listening history could name stay in Fix albums, and so do the titles that start with the number of the song (“01 - Intro” on track 1): a title that is there is replaced, so Fix albums shows each song with its title before and after.',
  years: 'Asks MusicBrainz the year of the albums whose songs say 1970 (or another year that cannot be right) and nothing else says which, and writes it.',
  tracklists: 'Asks MusicBrainz what each album holds, for Complete albums. Nothing is written to your songs.',
};

export const stepHelp = (key) => HELP[key] || '';

/** Can a step of the look be run and has it something to do? (MusicBrainz can be asked, where it asks.) */
export const canRun = (step) => Boolean(step.available && step.work);

/** Does a step of the look start ticked? When it can be run, and is not one that writes what a database suggests: that one is ticked by the person. */
export const startsTicked = (step) => canRun(step) && !step.suggested;

const ALBUM_WORDS = { join: ['album in pieces', 'albums in pieces'], artists: ['artist written two ways', 'artists written two ways'], compilation: ['compilation', 'compilations'], years: ['album year', 'album years'] };

/** The albums of a step as it says them: "2 albums in pieces, 1 compilation and 1 artist written two ways". */
const albumKinds = (kinds) => listed(['join', 'artists', 'compilation', 'years'].filter((kind) => (kinds || {})[kind] > 0).map((kind) => plural(kinds[kind], ...ALBUM_WORDS[kind])));

/** What a step of the look would do, in a sentence. */
export function stepLine(step) {
  switch (step.key) {
    case 'names': {
      const guesses = step.guesses ? ` ${plural(step.guesses, 'folder')} of guesses ${step.guesses === 1 ? 'is' : 'are'} left to Fill in from file names.` : '';
      const gets = step.songs === 1 ? 'gets what its file name says' : 'get what their file names say';
      return step.count ? `${plural(step.songs, 'song')} in ${plural(step.count, 'folder')} ${gets}.${guesses}` : `Nothing that the names say for sure.${guesses}`;
    }
    case 'tags': {
      const parts = [];
      if (step.count) parts.push(`${plural(step.count, 'song')} with no title, artist or album will be looked up on MusicBrainz`);
      if (step.waiting) parts.push(`${plural(step.waiting, 'match', 'matches')} of 90% or more already ${step.waiting === 1 ? 'waits' : 'wait'} to be written`);
      return parts.length ? `${parts.join(', and ')}.` : 'No song needs looking up.';
    }
    case 'songalbums': {
      const parts = [];
      const these = step.count === 1 ? ['has', 'its'] : ['have', 'their'];
      if (step.count) parts.push(`MusicBrainz is asked which album ${step.count === 1 ? '' : 'each of '}${plural(step.count, 'song')} that ${these[0]} lost ${these[1]} album was first released on`);
      if (step.waiting) parts.push(`${plural(step.waiting, 'song')} already ${step.waiting === 1 ? 'has' : 'have'} an answer that is not written`);
      return parts.length ? `${parts.join(', and ')}. Each song is given that album, its number on it and the year it came out.` : 'No song has lost its album.';
    }
    case 'albums': {
      const left = step.left ? ` ${plural(step.left, 'album')} ${step.left === 1 ? 'is' : 'are'} left alone.` : '';
      const titles = step.titles ? ` ${plural(step.titles, 'song')} ${step.titles === 1 ? 'has' : 'have'} a title that starts with ${step.titles === 1 ? 'its' : 'their'} own number, left to Fix albums.` : '';
      const what = albumKinds(step.kinds);
      return what ? `${what}: ${plural(step.songs, 'song')} ${step.songs === 1 ? 'is' : 'are'} written to.${left}${titles}` : `Every album is whole.${left}${titles}`;
    }
    case 'years':
      return step.count ? `MusicBrainz is asked the year of ${plural(step.count, 'album')} whose songs say a year that cannot be right.` : 'No album needs MusicBrainz to say its year.';
    case 'tracklists':
      return step.count ? `MusicBrainz is asked what ${plural(step.count, 'album')} ${step.count === 1 ? 'holds' : 'hold'}. Nothing is written to your songs.` : 'MusicBrainz was asked about every album already.';
    default:
      return '';
  }
}

/** What a step of the look says besides: why it cannot be run, or how long it takes (the questions to MusicBrainz are a second apart). */
export function timeLine(step) {
  if (!step.available) return step.why || '';
  return step.minutes ? `About ${plural(step.minutes, 'minute')}` : '';
}

/** The look in a sentence: how many songs were looked at, how many steps can be run and have something to do, and how many would have but need MusicBrainz to be asked (and the address it asks for). */
export function lookLine(plan) {
  const ready = plan.steps.filter(startsTicked).length;
  const suggested = plan.steps.filter((step) => canRun(step) && step.suggested).length;
  const blocked = plan.steps.filter((step) => step.work && !step.available).length;
  const todo = ready ? `${plural(ready, 'step')} ${ready === 1 ? 'has' : 'have'} something to do` : suggested ? 'nothing is ticked' : blocked ? 'nothing can be done yet' : 'nothing needs fixing';
  const wait = blocked ? ` ${plural(blocked, 'step')} ${blocked === 1 ? 'needs' : 'need'} MusicBrainz, which asks for a contact address first (Settings).` : '';
  const ask = suggested ? ` ${plural(suggested, 'step')} ${suggested === 1 ? 'is a suggestion' : 'are suggestions'} and ${suggested === 1 ? 'starts' : 'start'} unticked: tick ${suggested === 1 ? 'it' : 'them'} if you want ${suggested === 1 ? 'it' : 'them'} run.` : '';
  return `${plural(plan.songs, 'song')} looked at: ${todo}.${ask}${wait}`;
}

/** How long the chosen steps take together, in minutes (the steps that ask MusicBrainz). */
export const totalMinutes = (steps, chosen) => steps.filter((step) => chosen.includes(step.key)).reduce((sum, step) => sum + (step.minutes || 0), 0);

/** What the bar says of the choice: how many steps are ticked, and how long they take. */
export function chosenLine(steps, chosen) {
  if (!chosen.length) return 'No step is ticked';
  const minutes = totalMinutes(steps, chosen);
  return `${plural(chosen.length, 'step')} ticked${minutes ? `, about ${plural(minutes, 'minute')}` : ''}`;
}

/** What the person is asked before the files are written to. */
export function confirmText(steps, chosen) {
  const titles = steps.filter((step) => chosen.includes(step.key)).map((step) => step.title);
  const minutes = totalMinutes(steps, chosen);
  return {
    title: 'Fix everything?',
    message: `${listed(titles)}, one after the other. What is written goes into the files themselves, so every other program sees it too; each step is one batch that you can undo from this page afterwards.${minutes ? ` It takes about ${plural(minutes, 'minute')}, most of it waiting for MusicBrainz, and you can stop it at any time: what was written stays written.` : ''}`,
    confirm: 'Fix everything',
  };
}

/** The tools that this one does not run, and why (each moves, copies or deletes files, so a person looks at what it will do first). */
// ------------------------------------------------------------ the albums cut into pieces: a suggestion, never written here

/** What the look found of the albums cut into a piece for every part of a work; empty when there are none. */
export function piecesLine(pieces) {
  if (!pieces || !pieces.artists) return '';
  const they = pieces.artists === 1 ? 'has' : 'have';
  return `${plural(pieces.artists, 'artist')} ${they} albums cut into a piece for every part of a work: as one album for each work, that is ${plural(pieces.saved, 'album')} fewer. `
    + 'Fix everything does not write this, because a title with a colon is often only a title: look at each artist in Mark and fix by hand, where you see every album before it is written.';
}

/** One artist of it: how many albums it has, and how many it would have. */
export const piecesArtistLine = (item) => `${item.artist}: ${plural(item.albums_now, 'album')} now, ${plural(item.albums_after, 'album')} as works`;

/** The artists it found and does not name. */
export const piecesMoreLine = (pieces) => (pieces && pieces.artists > pieces.top.length ? `and ${plural(pieces.artists - pieces.top.length, 'artist')} more` : '');

export const NOT_HERE = [
  { path: '/tools/organize', title: 'Organize files' },
  { path: '/tools/duplicates', title: 'Find duplicates' },
  { path: '/tools/convert', title: 'Convert songs' },
  { path: '/tools/unplayable', title: 'Files that cannot be played' },
];
export const notHereLine = () => `${listed(NOT_HERE.map((tool) => tool.title))} are not part of this: they move, copy or delete files, so each of them shows you what it will do first.`;

// ------------------------------------------------------------ the last run

const STATUS = { done: ['Done', 'good'], partial: ['Done, with a problem', 'ok'], failed: ['Failed', 'low'], stopped: ['Stopped', 'low'] };

export const statusLabel = (status) => (STATUS[status] || [status, 'ok'])[0];
export const statusClass = (status) => (STATUS[status] || [status, 'ok'])[1];

/** A note of the server as a sentence: with the full stop that it may lack, so that what follows it reads as another. */
const sentence = (text) => (/[.!?]$/.test(text) ? text : `${text}.`);

const asked = (detail) => `${detail.found} of ${plural(detail.asked, 'album')} found`;

/** What a step did, in a sentence, from its figures; then what went wrong, if something did. */
export function resultLine(step) {
  const detail = step.detail || {};
  const lines = [];
  if (step.status === 'failed' || step.status === 'stopped') {
    if (step.note) lines.push(sentence(step.note));
    if (step.songs) lines.push(`${plural(step.songs, 'song')} ${step.songs === 1 ? 'was' : 'were'} written to before that.`);
    return lines.join(' ');
  }
  switch (step.key) {
    case 'names':
      lines.push(detail.edited ? `${plural(detail.edited, 'song')} filled in from their file names.` : 'Nothing to fill in.');
      if (detail.guesses) lines.push(`${plural(detail.guesses, 'folder')} of guesses ${detail.guesses === 1 ? 'is' : 'are'} left to Fill in from file names.`);
      break;
    case 'tags':
      lines.push(detail.edited ? `${plural(detail.edited, 'song')} written from MusicBrainz.` : 'Nothing written.');
      if (detail.left) lines.push(`${plural(detail.left, 'match', 'matches')} less sure ${detail.left === 1 ? 'waits' : 'wait'} in Fix missing tags.`);
      if (detail.no_match) lines.push(`${plural(detail.no_match, 'song')} not found.`);
      break;
    case 'songalbums':
      lines.push(detail.asked ? `MusicBrainz was asked about ${plural(detail.asked, 'song')}: it knows an album of ${detail.found}.` : 'No song needed MusicBrainz.');
      lines.push(detail.edited ? `${plural(detail.edited, 'song')} given an album.` : 'No song was given an album.');
      break;
    case 'albums': {
      const what = albumKinds(detail.kinds);
      lines.push(what ? `${what}: ${plural(detail.edited, 'song')} written to.` : 'Every album was whole.');
      break;
    }
    case 'years':
      lines.push(detail.asked ? `MusicBrainz was asked about ${plural(detail.asked, 'album')}: ${detail.found} gave a year.` : 'No album needed MusicBrainz.');
      if (detail.edited) lines.push(`${plural(detail.edited, 'song')} given a year.`);
      break;
    case 'tracklists':
      lines.push(detail.asked ? `MusicBrainz was asked about ${plural(detail.asked, 'album')}: ${asked(detail)}.` : 'Every album had been asked about already.');
      break;
    default:
      break;
  }
  if (step.note) lines.push(sentence(step.note));
  return lines.join(' ');
}

/** What the heading of the last run says: whether it is still going (a run is kept after each of its steps, so a page opened in the middle shows the steps done so far), was stopped, or did not
 * finish (the program was closed in the middle). A run that is going and has kept nothing yet is not the last run on the page: that is the one before it, and it is finished. */
export function runTitle(last, running = false) {
  if (running && !last.finished_at) return 'This run, so far';
  if (last.cancelled) return 'The last run was stopped';
  if (!last.finished_at) return 'The last run did not finish';
  return 'The last run';
}

/** What is said when a run is over: how many steps were done and whether something went wrong. */
export function finishedLine(run) {
  const steps = run.steps || [];
  const bad = steps.filter((step) => step.status !== 'done').length;
  if (run.cancelled) return `Stopped. ${plural(steps.length - 1, 'step')} done before that; what was written stays written.`;
  if (!bad) return `Done: ${plural(steps.length, 'step')}.`;
  return `${plural(steps.length, 'step')} run, ${bad} with a problem.`;
}

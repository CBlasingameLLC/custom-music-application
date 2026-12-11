// What the mixes say of the library, in words: how much of it a mix of a kind of music or a decade can use, what MusicBrainz could be asked to add, and what the page that asks it says. No imports,
// so that node can run it for the tests (tests/test_mixrows.py).

const group = (n) => String(Number(n) || 0).replace(/\B(?=(\d{3})+(?!\d))/g, ',');
const plural = (n, one, many = `${one}s`) => `${group(n)} ${Number(n) === 1 ? one : many}`;
const QUESTION_SECONDS = 1.2; // MusicBrainz answers one question a second; with the answer, a little more (the same figure as Fix everything's)

/** A share as a whole percent: "57%". */
export function percent(part, whole) {
  return whole > 0 ? `${Math.round((100 * part) / whole)}%` : '0%';
}

/** About how many minutes a number of questions to MusicBrainz take: none for none, and at least one for any. */
export function minutes(questions) {
  return questions > 0 ? Math.max(1, Math.round((questions * QUESTION_SECONDS) / 60)) : 0;
}

/** The questions that are left, as "53 artists and 614 songs" (one of them alone when the other is none). */
export function questionsLine(info) {
  const artists = info?.artists?.to_ask || 0;
  const songs = info?.songs?.to_ask || 0;
  if (artists && songs) return `${plural(artists, 'artist')} and ${plural(songs, 'song')}`;
  if (artists) return plural(artists, 'artist');
  if (songs) return plural(songs, 'song');
  return '';
}

/** The line that the page of the tool opens with: how much of the library the mixes of a kind and of a decade can use. */
export function introLine(info) {
  const c = info?.coverage;
  if (!c) return '';
  if (!c.songs) return 'There are no songs in the library yet.';
  return `${group(c.family)} of ${plural(c.songs, 'song')} (${percent(c.family, c.songs)}) are known to be of a kind of music, and ${group(c.decade)} (${percent(c.decade, c.songs)}) of a decade. A mix of a kind or of a decade holds only songs that are known to be of it, so the others are in none of them: they are left out, and never put in by luck.`;
}

/** What is left to ask MusicBrainz, and how long it takes. */
export function askLine(info) {
  const left = questionsLine(info);
  const asked = (info?.artists?.asked || 0) + (info?.songs?.asked || 0);
  if (!left) return asked ? 'MusicBrainz has been asked everything that it can be asked.' : 'There is nothing to ask MusicBrainz.';
  const time = minutes((info.artists?.to_ask || 0) + (info.songs?.to_ask || 0));
  return `MusicBrainz knows the kind of music of an artist, and the year a song first came out. It can be asked about ${left}: one question a second, so about ${plural(time, 'minute')}. It goes on in the background and keeps each answer.`;
}

/** Where the kinds of music that the mixes know come from. */
export function sourcesLine(info) {
  const c = info?.coverage;
  if (!c || !c.family) return '';
  const parts = [];
  if (c.family_tag) parts.push(`${group(c.family_tag)} by the genre of the song itself`);
  if (c.family_artist) parts.push(`${group(c.family_artist)} by what most of its artist's songs are`);
  if (c.family_musicbrainz) parts.push(`${group(c.family_musicbrainz)} by what MusicBrainz says of the artist`);
  if (c.family_mark) parts.push(`${group(c.family_mark)} by what you said`);
  return `Kind of music: ${parts.join(', ')}.`;
}

/** Where the decades that the mixes know come from. */
export function yearsLine(info) {
  const c = info?.coverage;
  if (!c || !c.decade) return '';
  const original = c.decade_original ? `${group(c.decade_original)} by the year MusicBrainz says the song first came out, and ` : '';
  const said = c.decade_mark ? `${group(c.decade_mark)} by what you said, and ` : '';
  return `Decade: ${said}${original}${group(c.decade - (c.decade_original || 0) - (c.decade_mark || 0))} by the year in the tags (leaving out 1970, which only means that no date is known, and the years of collections).`;
}

/** The label of the button that asks. */
export function startLabel(info) {
  const left = questionsLine(info);
  return left ? `Ask about ${left}` : 'Nothing to ask';
}

/** What asking came to, when it is over. */
export function doneLine(result) {
  if (!result) return '';
  const parts = [];
  if (result.artists) parts.push(`${plural(result.artists, 'artist')} asked, ${group(result.placed)} given a kind of music`);
  if (result.songs) parts.push(`${plural(result.songs, 'song')} asked, ${group(result.dated)} given a year`);
  if (!parts.length) parts.push('Nothing was answered');
  if (result.failed) parts.push(`${plural(result.failed, 'answer')} failed`);
  const line = `${parts.join('. ')}.`;
  return result.stopped ? `${line} ${result.stopped}` : line;
}

/** What the page says of asking by itself (`info.auto`): whether it does, and what the last time it was asked came to. `when` puts a moment (an ISO time) into words. */
export function autoLine(info, when = (iso) => iso) {
  const auto = info?.auto;
  if (!auto || !info.contact_set) return '';
  if (auto.setting === 'off') return 'It does not ask by itself: MusicBrainz is asked only when you press the button.';
  if (!auto.on) return 'After the first time you ask, it also asks by itself, in the background, whenever new music comes in.';
  const always = 'It also asks by itself, in the background, whenever new music comes in.';
  const last = auto.last;
  if (!last?.finished) return always;
  const by = last.how === 'auto' ? 'by itself' : 'by you';
  const ended = { stopped: 'it was stopped', 'no answer': 'MusicBrainz did not answer', failed: 'it failed' }[last.outcome];
  if (!ended) return `${always} It was last asked ${by} on ${when(last.finished)}${last.result ? `: ${doneLine({ ...last.result, stopped: '' })}` : '.'}`;
  const again = auto.next_after ? ` It asks again after ${when(auto.next_after)}.` : '';
  return `${always} It was last asked ${by} on ${when(last.finished)}, and ${ended}.${again}`;
}

/** What the list of tasks says of asking that is over. */
export function taskLine(result) {
  const r = result || {};
  return `${plural(r.artists || 0, 'artist')} · ${group(r.placed || 0)} placed · ${plural(r.songs || 0, 'song')} · ${group(r.dated || 0)} dated${r.failed ? ` · ${r.failed} failed` : ''}`;
}

/** What the card on the tools page says. */
export function cardStatus(info) {
  const c = info?.coverage;
  if (!c || !c.songs) return '';
  const left = (info.artists?.to_ask || 0) + (info.songs?.to_ask || 0);
  return left ? `${plural(left, 'question')} to ask` : `${percent(c.family, c.songs)} have a kind of music`;
}

/** The line on the page of the mixes that says there is more to know: nothing when there is nothing to ask. */
export function improveLine(info) {
  const left = questionsLine(info);
  const c = info?.coverage;
  if (!left || !c || !c.songs) return '';
  return `${group(c.songs - c.family)} of ${plural(c.songs, 'song')} are in no mix of a kind of music, because nothing says which it is. MusicBrainz can be asked about ${left}.`;
}

/** The line under a mix that says what it is made of: nothing for a mix that is only what you play. */
export function whyLine(mix) {
  return mix?.why || '';
}

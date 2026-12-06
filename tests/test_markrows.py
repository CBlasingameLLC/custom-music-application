"""What Mark and fix by hand says (static/js/markrows.js, run under node: it has no imports)."""

from __future__ import annotations

import json
import shutil
import subprocess

import pytest

from musictoolkit.web.app import STATIC_DIR

NODE = shutil.which("node")
pytestmark = pytest.mark.skipif(NODE is None, reason="node is not installed")

HARNESS = r"""
import fs from 'node:fs';
const source = fs.readFileSync(process.argv[2], 'utf8');
const m = await import('data:text/javascript,' + encodeURIComponent(source));
const families = [{ key: 'classical', label: 'Classical' }, { key: 'rock', label: 'Rock' }];
const mark = (extra = {}) => ({ id: 1, kind: 'artist', key: 'chopin', label: 'Chopin', field: 'family', value: 'classical', created_at: '2026-12-05T10:00:00+00:00', ...extra });
const album = (extra = {}) => ({ id: 1, album: 'Études, Op. 10', artist: 'Chopin', performer: 'Chopin/Pollini', named_from: 'work', works: ['Études, Op. 10'], songs: 12, changed: 12, album_set: 12, track_set: 12, disc_set: 0, was_albums: 12, unwritable: 0, rows: Array.from({ length: 12 }, (_, i) => ({ id: i + 1, title: `Études, Op. 10: No. ${i + 1}`, part: `No. ${i + 1}`, was: `Études, Op. 10: No. ${i + 1}`, track: i + 1 })), ...extra });
const look = (extra = {}) => ({ token: 'abc', artist: 'Chopin', songs: 66, albums_now: 65, one_song_now: 60, albums_after: 12, saved: 53, untouched: 0, albums: [album(), album({ id: 2, songs: 24 })], ...extra });
const found = { artists: [{ name: 'Chopin', tracks: 66, cover_track_id: 1 }, { name: 'Chopin Jr.', tracks: 1, cover_track_id: 2 }], albums: [{ key: 'k', album: 'Études', artist: 'Chopin', tracks: 12, year: 1990 }], tracks: [{ id: 7, title: 'Nocturne', artist: 'Chopin', album: 'Nocturnes' }, { id: 8, title: 'Untitled', artist: 'Someone', album: '' }] };
const artist = { kind: 'artist', artist: 'Chopin' };
const albumSubject = { kind: 'album', artist: 'Chopin', album: 'Études' };
const song = { kind: 'song', track_id: 7, label: 'Nocturne by Chopin' };
const many = { artists: Array.from({ length: 8 }, (_, i) => ({ name: `A${i}`, tracks: i })), albums: Array.from({ length: 8 }, (_, i) => ({ album: `B${i}`, artist: 'X', tracks: i })), tracks: Array.from({ length: 8 }, (_, i) => ({ id: i, title: `T${i}`, artist: 'X', album: 'Y' })) };
const short = (list) => list.map((s) => [s.kind, s.key, s.title, s.sub, s.subject]);
const out = {};
out.says = [m.saysLine(mark(), families), m.saysLine(mark({ value: 'none' }), families), m.saysLine(mark({ value: 'zzz' }), families), m.saysLine(mark()), m.saysLine(mark({ field: 'year', value: '1998' })), m.saysLine(mark({ field: 'year', value: 'none' }))];
out.marks = [m.marksLine(null), m.marksLine({ marks: 0 }), m.marksLine({ marks: 3, artist_family: 1, artist_year: 1, album_family: 1 }), m.marksLine({ marks: 1, song_year: 1 }), m.marksLine({ marks: 6, artist_family: 2, album_family: 2, song_family: 2 }), m.marksLine({ marks: 1, artist_family: 1 }), m.marksLine({ marks: 12, album_year: 12 }), m.marksLine({ marks: 2400, album_family: 1200, album_year: 1200 })];
out.remove = [m.removeLabel(mark())];
out.subject = [m.subjectLine(artist), m.subjectLine(albumSubject), m.subjectLine(song), m.subjectLine(null)];
out.subjects = [short(m.subjectsOf(found)), short(m.subjectsOf(found, ['artist'])), m.subjectsOf(found, ['song'], 1).map((s) => s.title), m.subjectsOf(null), m.subjectsOf({}, ['artist']), m.subjectsOf(found, ['album']).map((s) => s.key), m.subjectsOf(found, [], 5), m.subjectsOf(found, undefined, 1).map((s) => s.key), m.subjectsOf(many).map((s) => s.key), m.subjectsOf(many, ['artist']).length, m.subjectsOf(many, ['album']).length, m.subjectsOf(many, ['song']).length, m.subjectsOf(many, undefined, 3).length];
out.year = ['', '  ', '1998', '98', '19980', 'abcd', '0999', '1000', null, undefined, ' 1998 ', '12.5'].map((v) => m.yearProblem(v));
const bodies = (subject, form) => m.bodiesFor(subject, form);
out.bodies = [
  bodies(artist, { family: 'rock', year: '', noDecade: false }), bodies(artist, { family: '', year: '1998', noDecade: false }), bodies(artist, { family: 'rock', year: '1998', noDecade: false }), bodies(artist, { family: 'none', year: '', noDecade: true }),
  bodies(artist, { family: '', year: '1998', noDecade: true }), bodies(artist, { family: '', year: '98', noDecade: false }), bodies(artist, { family: '', year: '', noDecade: false }), bodies(null, { family: 'rock' }),
  bodies(albumSubject, { family: 'classical', year: ' 1998 ', noDecade: false }), bodies(song, { family: '', year: '', noDecade: true }), bodies(artist, {}),
];
out.label = [m.markLabel(artist, { family: '', year: '', noDecade: false }), m.markLabel(artist, { family: 'rock', year: '', noDecade: false }), m.markLabel(artist, { family: 'rock', year: '1998', noDecade: false }), m.markLabel(null, { family: 'rock' })];
out.marked = [m.markedLine(1), m.markedLine(2), m.markedLine(1200)];
out.piece = [m.pieceLine({ albums_now: undefined, songs: null, albums_after: '5' }), m.pieceLine({ albums_now: 65, songs: 66, albums_after: 12 }), m.pieceLine({ albums_now: 1, songs: 1, albums_after: 1 }), m.pieceLine({ albums_now: 1234, songs: 2000, albums_after: 1 })];
out.intro = [m.piecesIntro([]), m.piecesIntro(null), m.piecesIntro([{ artist: 'a' }]), m.piecesIntro([{ artist: 'a' }, { artist: 'b' }])];
out.look = [m.lookLine(null), m.lookLine({ artist: 'Chopin', albums: [] }), m.lookLine({ albums: [] }), m.lookLine(look()), m.lookLine(look({ untouched: 1 })), m.lookLine(look({ untouched: 3 })), m.lookLine(look({ albums: [album({ songs: 2, changed: 2 })], albums_after: 1, albums_now: 1 })), m.lookLine(look({ albums: [album({ changed: 0 }), album({ changed: 0 })] })), m.lookLine(look({ albums: [album({ changed: 0 }), album({ changed: 5 })] })), m.lookLine(look({ albums: [album({ changed: 1 })] , albums_after: 65 })), m.lookLine(look({ albums_now: 1234 }))];
out.inOrder = [m.inOrderLine(null), m.inOrderLine(look()), m.inOrderLine(look({ albums: [album({ changed: 0 })] })), m.inOrderLine(look({ albums: [album({ changed: 0 }), album({ changed: 0 }), album()] }))];
out.albumLine = [m.albumLine(album()), m.albumLine(album({ works: ['a', 'b'] })), m.albumLine(album({ songs: 1, was_albums: 1 })), m.albumLine(album({ works: [] }))];
out.howMany = [m.howMany(album()), m.howMany(album({ changed: 3 })), m.howMany(album({ songs: 1, changed: 1 }))];
out.named = [m.namedFrom(album()), m.namedFrom(album({ named_from: 'album' })), m.namedFrom(album({ named_from: 'x' }))];
out.written = [m.written(album()), m.written(album({ album_set: 0, track_set: 5, disc_set: 3 })), m.written(album({ album_set: 1, track_set: 1, disc_set: 1 })), m.written(album({ album_set: 0, track_set: 0, disc_set: 0 })), m.written(album({ album: 'Suite “A”', album_set: 2, track_set: 0, disc_set: 0 }))];
const row = (extra = {}) => ({ id: 1, title: 'Op. 10: No. 1', part: 'No. 1', was: 'Op. 10: No. 1', track: 1, ...extra });
out.rowChanges = [m.rowChanges(album(), row()), m.rowChanges(album(), row({ was: 'Études, Op. 10' })), m.rowChanges(album(), row({ was: '' })), m.rowChanges(album(), row({ was: 'Études, Op. 10', track: 12 }))];
out.rowName = [m.rowName(row()), m.rowName(row({ part: '' })), m.rowName(row({ part: undefined }))];
out.more = [m.moreSongs(album({ songs: 100, rows: new Array(80).fill(0) })), m.moreSongs(album({ songs: 80, rows: new Array(80).fill(0) })), m.moreSongs(album({ songs: 81, rows: new Array(80).fill(0) })), m.moreSongs(album())];
out.chosen = [m.chosenLine(0), m.chosenLine(1), m.chosenLine(12), m.chosenLine(1200)];
out.songsWritten = [m.songsWritten([]), m.songsWritten([album(), album({ changed: 5 })])];
out.confirm = [m.confirmText(2, 36, 'Chopin'), m.confirmText(1, 1, 'Bach')];
out.stale = [m.staleLine(null), m.staleLine({}), m.staleLine({ stale: 0 }), m.staleLine({ stale: 1 }), m.staleLine({ stale: 3 })];
out.batch = [m.batchLine({ tracks: 24, fields: ['album', 'tracknumber'] }), m.batchLine({ tracks: 1, fields: ['x'] }), m.batchLine({ tracks: 1200 }), m.batchLine({ tracks: 6, fields: ['title', 'artist', 'albumartist', 'album', 'genre', 'date', 'tracknumber', 'discnumber'] })];
out.card = [m.cardStatus(null), m.cardStatus({ pieces: [], summary: { marks: 0 } }), m.cardStatus({ pieces: [{}], summary: { marks: 0 } }), m.cardStatus({ pieces: [], summary: { marks: 3 } }), m.cardStatus({ pieces: [{}, {}], summary: { marks: 1 } }), m.cardStatus({})];
out.kind = [m.kindLabel('artist'), m.kindLabel('album'), m.kindLabel('song'), m.kindLabel('x')];
out.kinds = m.KINDS;
console.log(JSON.stringify(out));
"""


@pytest.fixture(scope="module")
def said(tmp_path_factory: pytest.TempPathFactory) -> dict:
    harness = tmp_path_factory.mktemp("markrows") / "harness.mjs"
    harness.write_text(HARNESS, encoding="utf-8")
    done = subprocess.run([NODE or "node", str(harness), str(STATIC_DIR / "js" / "markrows.js")], capture_output=True, encoding="utf-8", timeout=60, check=False)
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout)


def test_a_mark_says_its_kind_of_music_or_its_year_and_what_is_left_out_of_the_mixes(said: dict) -> None:
    assert said['says'] == ['Kind of music: Classical',
     'Kind of music: none (left out of the mixes of a kind of music)',
     'Kind of music: zzz',
     'Kind of music: classical',
     'Year: 1998',
     'Year: none (left out of the mixes of a decade)']


def test_the_marks_are_counted_by_what_they_are_on(said: dict) -> None:
    assert said['marks'] == ['No marks yet.',
     'No marks yet.',
     '3 marks (2 on artists and 1 on an album).',
     '1 mark (1 on a song).',
     '6 marks (2 on artists, 2 on albums and 2 on songs).',
     '1 mark (1 on an artist).',
     '12 marks (12 on albums).',
     '2,400 marks (2,400 on albums).']


def test_the_button_that_takes_a_mark_back_names_what_it_is_on(said: dict) -> None:
    assert said['remove'] == ['Remove the mark on Chopin']


def test_the_subject_of_a_mark_is_told_by_its_kind(said: dict) -> None:
    assert said['subject'] == ['Artist: Chopin', 'Album: Études by Chopin', 'Song: Nocturne by Chopin', '']


def test_the_picker_offers_the_artists_albums_and_songs_that_were_found_of_the_kinds_asked_for(said: dict) -> None:
    assert said['subjects'] == [[['artist', 'artist:Chopin', 'Chopin', '66 songs', {'kind': 'artist', 'artist': 'Chopin'}],
      ['artist', 'artist:Chopin Jr.', 'Chopin Jr.', '1 song', {'kind': 'artist', 'artist': 'Chopin Jr.'}],
      ['album', 'album:Chopin|Études', 'Études', 'Chopin · 12 songs', {'kind': 'album', 'artist': 'Chopin', 'album': 'Études'}],
      ['song', 'song:7', 'Nocturne', 'Chopin · Nocturnes', {'kind': 'song', 'track_id': 7, 'label': 'Nocturne by Chopin'}],
      ['song', 'song:8', 'Untitled', 'Someone', {'kind': 'song', 'track_id': 8, 'label': 'Untitled by Someone'}]],
     [['artist', 'artist:Chopin', 'Chopin', '66 songs', {'kind': 'artist', 'artist': 'Chopin'}],
      ['artist', 'artist:Chopin Jr.', 'Chopin Jr.', '1 song', {'kind': 'artist', 'artist': 'Chopin Jr.'}]],
     ['Nocturne'],
     [],
     [],
     ['album:Chopin|Études'],
     [],
     ['artist:Chopin', 'album:Chopin|Études', 'song:7'],
     ['artist:A0',
      'artist:A1',
      'artist:A2',
      'artist:A3',
      'artist:A4',
      'artist:A5',
      'album:X|B0',
      'album:X|B1',
      'album:X|B2',
      'album:X|B3',
      'album:X|B4',
      'album:X|B5',
      'song:0',
      'song:1',
      'song:2',
      'song:3',
      'song:4',
      'song:5'],
     6,
     6,
     6,
     9]


def test_a_year_is_four_digits_or_nothing(said: dict) -> None:
    assert said['year'] == ['',
     '',
     '',
     'Type the year with four digits, like 1998.',
     'Type the year with four digits, like 1998.',
     'Type the year with four digits, like 1998.',
     'Type the year with four digits, like 1998.',
     '',
     '',
     '',
     '',
     'Type the year with four digits, like 1998.']


def test_the_form_says_the_marks_to_send_for_what_it_is_filled_in_with(said: dict) -> None:
    assert said['bodies'] == [[{'kind': 'artist', 'artist': 'Chopin', 'field': 'family', 'value': 'rock'}],
     [{'kind': 'artist', 'artist': 'Chopin', 'field': 'year', 'value': '1998'}],
     [{'kind': 'artist', 'artist': 'Chopin', 'field': 'family', 'value': 'rock'}, {'kind': 'artist', 'artist': 'Chopin', 'field': 'year', 'value': '1998'}],
     [{'kind': 'artist', 'artist': 'Chopin', 'field': 'family', 'value': 'none'}, {'kind': 'artist', 'artist': 'Chopin', 'field': 'year', 'value': 'none'}],
     [{'kind': 'artist', 'artist': 'Chopin', 'field': 'year', 'value': 'none'}],
     [],
     [],
     [],
     [{'kind': 'album', 'artist': 'Chopin', 'album': 'Études', 'field': 'family', 'value': 'classical'},
      {'kind': 'album', 'artist': 'Chopin', 'album': 'Études', 'field': 'year', 'value': '1998'}],
     [{'kind': 'song', 'track_id': 7, 'field': 'year', 'value': 'none'}],
     []]


def test_the_button_that_marks_says_how_many_marks_it_saves(said: dict) -> None:
    assert said['label'] == ['Save the mark', 'Save the mark', 'Save 2 marks', 'Save the mark']


def test_saving_is_told_in_a_line_that_says_where_the_mark_is_used(said: dict) -> None:
    assert said['marked'] == ['Marked. The mixes use it from now on, over what the tags and MusicBrainz say.',
     '2 marks saved. The mixes use them from now on, over what the tags and MusicBrainz say.',
     '1,200 marks saved. The mixes use them from now on, over what the tags and MusicBrainz say.']


def test_an_artist_cut_into_pieces_is_told_by_its_albums_and_its_songs(said: dict) -> None:
    assert said['piece'] == ['0 albums for 0 songs; 5 albums if each work were one album.',
     '65 albums for 66 songs; 12 albums if each work were one album.',
     '1 album for 1 song; 1 album if each work were one album.',
     '1,234 albums for 2,000 songs; 1 album if each work were one album.']


def test_the_page_says_how_many_artists_have_albums_in_pieces(said: dict) -> None:
    assert said['intro'] == ['No artist in your library has an album for every part of its works. To look at one anyway, find it below.',
     'No artist in your library has an album for every part of its works. To look at one anyway, find it below.',
     '1 artist has songs named “Work: Part” that are an album each, such as an album for every movement of a symphony.',
     '2 artists have songs named “Work: Part” that are an album each, such as an album for every movement of a symphony.']


def test_a_look_says_how_many_songs_are_written_to_and_how_many_albums_the_artist_would_have(said: dict) -> None:
    assert said['look'] == ['No work of this artist has two songs or more by one performer, so there is nothing to put in one album.',
     'No work of Chopin has two songs or more by one performer, so there is nothing to put in one album.',
     'No work of this artist has two songs or more by one performer, so there is nothing to put in one album.',
     '24 songs of Chopin would be written to, in 2 albums. Chopin would have 12 albums instead of 65.',
     '24 songs of Chopin would be written to, in 2 albums. Chopin would have 12 albums instead of 65. 1 song is not part of a work with another song and stays as it is.',
     '24 songs of Chopin would be written to, in 2 albums. Chopin would have 12 albums instead of 65. 3 songs are not part of a work with another song and stay as they are.',
     '2 songs of Chopin would be written to, in 1 album. Chopin would still have 1 album.',
     'Every work of Chopin that has two songs or more is already one album: nothing needs writing.',
     '5 songs of Chopin would be written to, in 1 album. Chopin would have 12 albums instead of 65.',
     '1 song of Chopin would be written to, in 1 album. Chopin would still have 65 albums.',
     '24 songs of Chopin would be written to, in 2 albums. Chopin would have 12 albums instead of 1,234.']


def test_albums_that_are_already_in_order_are_counted_and_not_listed(said: dict) -> None:
    assert said['inOrder'] == ['', '', '1 album is already in order and is not listed.', '2 albums are already in order and are not listed.']


def test_an_album_says_its_songs_its_works_and_the_albums_they_are_on_now(said: dict) -> None:
    assert said['albumLine'] == ['12 songs, on 12 albums now', '12 songs, 2 works, on 12 albums now', '1 song, on 1 album now', '12 songs, on 12 albums now']


def test_an_album_says_how_many_of_its_songs_are_written_to(said: dict) -> None:
    assert said['howMany'] == ['All 12 songs', '3 of 12 songs', 'All 1 song']


def test_an_album_says_where_its_name_comes_from(said: dict) -> None:
    assert said['named'] == ['The name of the work', 'The album its songs already have', 'The name of the work']


def test_an_album_says_what_is_written_to_its_songs_one_sentence_for_each_thing(said: dict) -> None:
    assert said['written'] == [['The album name “Études, Op. 10” is written to 12 songs.', 'The number of the song on the album, in the order of the parts, is written to 12 songs.'],
     ['The number of the song on the album, in the order of the parts, is written to 5 songs.', 'The disc number 1 is written to 3 songs, so that the album is one disc.'],
     ['The album name “Études, Op. 10” is written to 1 song.',
      'The number of the song on the album, in the order of the parts, is written to 1 song.',
      'The disc number 1 is written to 1 song, so that the album is one disc.'],
     [],
     ['The album name “Suite “A”” is written to 2 songs.']]


def test_a_song_shows_its_album_when_that_changes_and_its_number_always(said: dict) -> None:
    assert said['rowChanges'] == [[{'label': 'Album', 'from': 'Op. 10: No. 1', 'to': 'Études, Op. 10'}, {'label': 'Track', 'from': '', 'to': '1'}],
     [{'label': 'Track', 'from': '', 'to': '1'}],
     [{'label': 'Album', 'from': '(no album)', 'to': 'Études, Op. 10'}, {'label': 'Track', 'from': '', 'to': '1'}],
     [{'label': 'Track', 'from': '', 'to': '12'}]]


def test_a_song_is_listed_by_its_part_of_the_work_and_else_by_its_title(said: dict) -> None:
    assert said['rowName'] == ['No. 1', 'Op. 10: No. 1', 'Op. 10: No. 1']


def test_the_songs_that_are_not_listed_are_counted(said: dict) -> None:
    assert said['more'] == ['and 20 more songs', '', 'and 1 more song', '']


def test_the_bar_says_how_many_albums_are_ticked(said: dict) -> None:
    assert said['chosen'] == ['No album is ticked', '1 album ticked', '12 albums ticked', '1,200 albums ticked']


def test_the_songs_written_are_the_songs_changed_in_each_album(said: dict) -> None:
    assert said['songsWritten'] == [0, 17]


def test_the_question_before_writing_says_what_is_written_and_how_to_undo_it(said: dict) -> None:
    assert said['confirm'] == [{'title': 'Write to 36 songs?',
      'message': 'The album name and the number of each song on the album (and the disc number, where the songs of an album are on different discs) are written into the '
                 'files themselves, for 2 albums of Chopin, so every other program sees them too. You can undo this from the “Updated tags” message, or from Recent changes '
                 'on this page.',
      'confirm': 'Write to 36 songs'},
     {'title': 'Write to 1 song?',
      'message': 'The album name and the number of each song on the album (and the disc number, where the songs of an album are on different discs) are written into the '
                 'files themselves, for 1 album of Bach, so every other program sees them too. You can undo this from the “Updated tags” message, or from Recent changes on '
                 'this page.',
      'confirm': 'Write to 1 song'}]


def test_albums_that_changed_since_the_look_are_told(said: dict) -> None:
    assert said['stale'] == ['', '', '', '1 album changed since you looked and was skipped. Look again to see it.', '3 albums changed since you looked and were skipped. Look again to see them.']


def test_a_recent_change_says_its_songs_and_tags(said: dict) -> None:
    assert said['batch'] == ['24 songs · album, track', '1 song · x', '1,200 songs · ', '6 songs · title, artist, album artist, album, genre, year, track, disc']


def test_the_card_on_the_tools_page_says_the_artists_and_marks(said: dict) -> None:
    assert said['card'] == ['', '', '1 artist with albums in pieces', '3 marks', '2 artists with albums in pieces · 1 mark', '']


def test_every_kind_has_a_label(said: dict) -> None:
    assert said['kind'] == ['Artist', 'Album', 'Song', 'x']


def test_a_mark_is_on_an_artist_an_album_or_a_song(said: dict) -> None:
    assert said['kinds'] == ['artist', 'album', 'song']

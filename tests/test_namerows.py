"""What Fill in from file names says (static/js/namerows.js, run under node: it has no imports)."""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

from musictoolkit.web.app import STATIC_DIR

NODE = shutil.which("node")
pytestmark = pytest.mark.skipif(NODE is None, reason="node is not installed")

HARNESS = r"""
import fs from 'node:fs';
const source = fs.readFileSync(process.argv[2], 'utf8');
const m = await import('data:text/javascript,' + encodeURIComponent(source));
const fix = (more = {}) => ({ id: 1, folder: 'Pink Floyd / The Wall', path: '/music/Pink Floyd/The Wall', kind: 'titles', songs: 12, changed: 12, counts: { title: 12 }, rows: [], ...more });
const out = {};
out.kinds = { all: m.KINDS, titles: m.KINDS.map(m.kindTitle), unknown: m.kindTitle('other'), help: m.KINDS.map((k) => m.kindHelp(k)), none: m.kindHelp('other') };
out.ticked = m.KINDS.map(m.startsTicked);
out.how = [fix(), fix({ changed: 5 }), fix({ songs: 1, changed: 1 }), fix({ songs: 1500, changed: 1200 })].map(m.howMany);
out.written = {
  titles: m.written(fix({ counts: { title: 12, track_number: 12, disc_number: 4, artist: 12, album: 12 } })),
  one: m.written(fix({ counts: { title: 1, track_number: 1 } })),
  guesses: m.written(fix({ kind: 'guesses', counts: { artist: 3, album: 1 } })),
  none: m.written(fix({ counts: {} })),
  missing: m.written({ kind: 'titles' }),
};
out.changes = [
  m.rowChanges({ file: 'a.mp3', title: 'In the Flesh', track_number: 1, disc_number: 2, artist: 'Pink Floyd', album: 'The Wall' }),
  m.rowChanges({ file: 'a.mp3', title: '', track_number: 3 }),
  m.rowChanges({ file: 'a.mp3', title: '' }),
  m.rowChanges({ file: 'a.mp3', title: 'Zero', track_number: 0 }),
];
out.more = [m.moreSongs(fix({ changed: 12 }), 6), m.moreSongs(fix({ changed: 7 }), 6), m.moreSongs(fix({ changed: 6 }), 6), m.moreSongs(fix({ changed: 1500 }), 6)];
const look = (more = {}) => ({ fixes: 4, edited_songs: 1234, left: 0, totals: { title: 1000, track_number: 1, disc_number: 0, artist: 7, album: 20 }, ...more });
out.look = [
  m.lookLine(look()),
  m.lookLine(look({ fixes: 1, edited_songs: 1, totals: { title: 1, track_number: 0, disc_number: 0, artist: 0, album: 0 } })),
  m.lookLine(look({ fixes: 0, left: 0 })),
  m.lookLine(look({ fixes: 0, left: 1 })),
  m.lookLine(look({ fixes: 0, left: 3 })),
  m.lookLine(look({ totals: undefined })),
  m.lookLine(look({ fixes: 2, edited_songs: 4, totals: { title: 0, track_number: 0, disc_number: 4, artist: 0, album: 0 } })),
  m.lookLine(look({ fixes: 2, edited_songs: 4, totals: { title: 1, track_number: 1, disc_number: 1, artist: 1, album: 1 } })),
];
out.layout = [
  m.layoutLine({ albums: 12, album_hits: 12, album_sure: true, minimum: 10 }), m.layoutLine({ albums: 1200, album_hits: 800, album_sure: true, minimum: 10 }),
  m.layoutLine({ albums: 12, album_hits: 3, album_sure: false, minimum: 10 }), m.layoutLine({ albums: 9, album_hits: 9, album_sure: false, minimum: 10 }),
  m.layoutLine({ albums: 10, album_hits: 10, album_sure: true, minimum: 10 }), m.layoutLine({ albums: 0, album_hits: 0, album_sure: false, minimum: 10 }), m.layoutLine(undefined),
  m.layoutLine({ albums: 1, album_hits: 1, album_sure: false }),
];
out.unwritable = [1, 2, 1500].map(m.unwritableLine);
out.left = [m.leftLine({ songs: 1, why: 'the file names say no title' }), m.leftLine({ songs: 1200, why: 'x' })];
out.stale = [m.staleLine({ stale: 0 }), m.staleLine({ stale: 1 }), m.staleLine({ stale: 2 }), m.staleLine({}), m.staleLine(null)];
out.chosen = [0, 1, 2, 1500].map(m.chosenLine);
out.confirm = [m.confirmText(1, 1), m.confirmText(3, 1234)];
out.batch = [
  m.batchLine({ tracks: 1, fields: ['title'] }), m.batchLine({ tracks: 12, fields: ['title', 'tracknumber', 'discnumber', 'artist', 'album', 'albumartist', 'genre', 'date'] }),
  m.batchLine({ tracks: 1500, fields: ['other'] }), m.batchLine({ tracks: 2 }),
];
out.status = [
  m.cardStatus(null), m.cardStatus({ scan: { fixes: 3 }, blanks: { titles: 5 } }), m.cardStatus({ scan: { fixes: 1 }, blanks: {} }), m.cardStatus({ scan: { fixes: 0 }, blanks: { titles: 5 } }),
  m.cardStatus({ scan: null, blanks: { titles: 1, numbers: 9 } }), m.cardStatus({ scan: null, blanks: { titles: 1200, numbers: 9 } }), m.cardStatus({ scan: null, blanks: { titles: 0, numbers: 1 } }),
  m.cardStatus({ scan: null, blanks: { titles: 0, numbers: 4000 } }), m.cardStatus({ scan: null, blanks: { titles: 0, numbers: 0 } }), m.cardStatus({ scan: null }),
];
console.log(JSON.stringify(out));
"""


@pytest.fixture(scope="module")
def said(tmp_path_factory: pytest.TempPathFactory) -> dict:
    harness = tmp_path_factory.mktemp("namerows") / "harness.mjs"
    harness.write_text(HARNESS, encoding="utf-8")
    done = subprocess.run([NODE or "node", str(harness), str(STATIC_DIR / "js" / "namerows.js")], capture_output=True, encoding="utf-8", timeout=60, check=False)
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout)


def test_the_kinds_are_named_and_explained_and_only_the_guesses_start_unticked(said: dict) -> None:
    assert said["kinds"]["all"] == ["titles", "details", "guesses"]
    assert said["kinds"]["titles"] == ["Titles", "Numbers, albums and artists", "Guesses"] and said["kinds"]["unknown"] == "other"
    assert all(said["kinds"]["help"]) and len(set(said["kinds"]["help"])) == 3 and said["kinds"]["none"] == ""
    assert "start unticked" in said["kinds"]["help"][2]
    assert said["ticked"] == [True, True, False]


def test_a_folder_says_how_many_of_its_songs_are_written_to(said: dict) -> None:
    assert said["how"] == ["All 12 songs", "5 of 12 songs", "All 1 song", "1,200 of 1,500 songs"]


def test_what_is_written_to_a_folder_is_told_one_thing_at_a_time(said: dict) -> None:
    written = said["written"]
    assert written["titles"] == [
        "A title from the name of the file is written to 12 songs.",
        "A track number from the name of the file is written to 12 songs.",
        "A disc number from the name of the file or folder is written to 4 songs.",
        "The artist from the name of the files is written to 12 songs.",
        "The album from the name of the folder is written to 12 songs.",
    ]
    assert written["one"] == ["A title from the name of the file is written to 1 song.", "A track number from the name of the file is written to 1 song."]
    assert written["guesses"] == ["A guess at the artist from the name of the folder or file is written to 3 songs.", "A guess at the album from the name of the folder is written to 1 song."]
    assert written["none"] == [] and written["missing"] == []


def test_a_song_is_shown_with_what_it_is_given_and_nothing_that_is_blank(said: dict) -> None:
    changes = said["changes"]
    assert changes[0] == [
        {"label": "Title", "to": "In the Flesh"}, {"label": "Track", "to": "1"}, {"label": "Disc", "to": "2"}, {"label": "Artist", "to": "Pink Floyd"}, {"label": "Album", "to": "The Wall"},
    ]
    assert changes[1] == [{"label": "Track", "to": "3"}] and changes[2] == []
    assert changes[3] == [{"label": "Title", "to": "Zero"}, {"label": "Track", "to": "0"}], "a number is shown when it is given, even a zero"


def test_the_songs_that_are_not_listed_are_counted(said: dict) -> None:
    assert said["more"] == ["and 6 more songs", "and 1 more song", "", "and 1,494 more songs"]


def test_what_a_look_found_is_said_in_a_line(said: dict) -> None:
    look = said["look"]
    assert look[0] == "1,234 songs would be written to, in 4 folders: 1,000 titles, 1 track number, 7 artists, 20 albums."
    assert look[1] == "1 song would be written to, in 1 folder: 1 title."
    assert look[2] == "Nothing is blank that the names of your files and folders can fill in."
    assert look[3] == "Nothing could be filled in from the names. 1 folder has songs left alone, with the reason for each below."
    assert look[4] == "Nothing could be filled in from the names. 3 folders have songs left alone, with the reason for each below."
    assert look[5] == "1,234 songs would be written to, in 4 folders."
    assert look[6] == "4 songs would be written to, in 2 folders: 4 disc numbers."
    assert look[7] == "4 songs would be written to, in 2 folders: 1 title, 1 track number, 1 disc number, 1 artist, 1 album."


def test_the_page_says_whether_the_folders_of_the_library_are_named_after_the_albums(said: dict) -> None:
    layout = said["layout"]
    assert layout[0] == "Your library is filed by album (12 of 12 songs that have an album are in a folder of that name), so the name of a folder is taken as the album."
    assert layout[1] == "Your library is filed by album (800 of 1,200 songs that have an album are in a folder of that name), so the name of a folder is taken as the album."
    assert layout[2] == "Only 3 of 12 songs that have an album are in a folder of that name, so an album that a folder name suggests is a guess."
    too_few = "Your library has too few songs with an album to tell whether its folders are named after the albums, so an album that a folder name suggests is a guess."
    assert layout[3] == layout[5] == layout[6] == too_few, "fewer songs than the minimum: nine is too few, and none, and nothing"
    assert layout[4].startswith("Your library is filed by album (10 of 10 songs"), "the minimum itself is enough"
    assert layout[7].startswith("Only 1 of 1 song"), "a minimum that is not given is one song"


def test_songs_in_a_format_that_cannot_be_written_are_told(said: dict) -> None:
    assert said["unwritable"] == [
        "1 song is in a format whose tags cannot be written, so it stays as it is.",
        "2 songs are in a format whose tags cannot be written, so they stay as they are.",
        "1,500 songs are in a format whose tags cannot be written, so they stay as they are.",
    ]


def test_a_folder_that_was_left_alone_is_told_with_its_reason(said: dict) -> None:
    assert said["left"] == ["1 song: the file names say no title.", "1,200 songs: x."]


def test_the_folders_that_changed_since_the_look_are_told(said: dict) -> None:
    assert said["stale"] == [
        "", "1 folder changed since you looked and was skipped. Look again to see it.", "2 folders changed since you looked and were skipped. Look again to see them.", "", "",
    ]


def test_the_bar_says_how_many_folders_are_ticked(said: dict) -> None:
    assert said["chosen"] == ["No folder is ticked", "1 folder ticked", "2 folders ticked", "1,500 folders ticked"]


def test_the_question_before_writing_says_that_the_files_are_written_to_that_only_blanks_are_filled_and_how_to_undo_it(said: dict) -> None:
    one, many = said["confirm"]
    assert one["title"] == "Write to 1 song?" and one["confirm"] == "Write to 1 song"
    assert many["title"] == "Write to 1,234 songs?" and many["confirm"] == "Write to 1,234 songs"
    assert many["message"] == (
        "The titles, numbers, artists and albums shown for 3 folders are written into the files themselves, so every other program sees them too. Only tags that are blank are filled. "
        "You can undo this from the “Updated tags” message, or from Recent changes on this page."
    )
    assert "1 folder " in one["message"]


def test_a_recent_change_is_told_by_its_songs_and_tags(said: dict) -> None:
    assert said["batch"] == [
        "1 song · title", "12 songs · title, track, disc, artist, album, album artist, genre, year", "1,500 songs · other", "2 songs · ",
    ]


def test_the_card_on_the_tools_page_says_what_is_waiting(said: dict) -> None:
    assert said["status"] == [
        "", "3 folders to fill in", "1 folder to fill in", "Nothing to fill in", "1 song with no title", "1,200 songs with no title", "1 song with no track number",
        "4,000 songs with no track number", "", "",
    ]

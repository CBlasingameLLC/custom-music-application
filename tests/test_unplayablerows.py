"""What Files that cannot be played says (static/js/unplayablerows.js, run under node: it has no imports)."""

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
const bytes = (n) => `${n} B`;
const album = (more = {}) => ({ artist: 'Catherine Wheel', album: 'Adam and Eve', songs: 3, total: 3, playable: 0, bytes: 3000, whole: true, ...more });
const out = {};
out.intro = [
  m.introLine({ files: 4, albums: 2, bytes: 1500 }, bytes), m.introLine({ files: 1, albums: 1, bytes: 10 }, bytes), m.introLine({ files: 1200, albums: 1, bytes: 10 }, bytes),
  m.introLine({ files: 0, albums: 0, bytes: 0 }, bytes), m.introLine(null, bytes), m.introLine(undefined, bytes), m.introLine({}, bytes),
];
out.album = [
  m.albumLine(album()), m.albumLine(album({ songs: 1, total: 1 })), m.albumLine(album({ songs: 1, total: 3, playable: 2, whole: false })),
  m.albumLine(album({ songs: 2, total: 12, playable: 10, whole: false })), m.albumLine(album({ songs: 1200, total: 1200 })),
  m.albumLine(album({ songs: 1200, total: 2400, playable: 1200, whole: false })), m.albumLine(album({ songs: 1, total: 2, playable: 1, whole: false })),
];
out.how = [m.howMany(album(), bytes), m.howMany(album({ songs: 1, bytes: 1 }), bytes), m.howMany(album({ songs: 1500, bytes: 99 }), bytes)];
out.more = [m.moreFiles(album(), 3), m.moreFiles(album({ songs: 7 }), 6), m.moreFiles(album({ songs: 12 }), 6), m.moreFiles(album({ songs: 1500 }), 6), m.moreFiles(album({ songs: 3 }), 6), m.moreFiles(album({ songs: 3 }), 0)];
out.chosen = [0, 1, 2, 1500].map(m.chosenLine);
out.confirm = [m.confirmText(1, 1), m.confirmText(2, 3), m.confirmText(1, 1234)];
const done = (more) => m.doneLine({ moved: 3, skipped: 0, freed: 3000, ...more }, bytes);
out.done = [
  done({}), done({ moved: 1, freed: 1 }), done({ moved: 2, skipped: 1, freed: 5 }), done({ moved: 2, skipped: 3, freed: 5 }), done({ moved: 0, skipped: 0, freed: 0 }),
  done({ moved: 0, skipped: 2, freed: 0 }), done({ moved: 0, skipped: 1, freed: 0 }), done({ moved: 1500, freed: 1234567 }), m.doneLine(null, bytes), m.doneLine(undefined, bytes), m.doneLine({}, bytes),
  done({ moved: 1, skipped: 1500, freed: 4 }),
];
out.problem = m.problemLine({ file: '02 - Kelp.mp3', error: 'Could not move it to the trash (the trash is full)' });
const task = (more) => m.taskLine({ moved: 3, skipped: 0, freed: 3000, ...more }, bytes);
out.task = [task({}), task({ moved: 1, freed: 1 }), task({ moved: 2, skipped: 1, freed: 5 }), task({ moved: 0, skipped: 2, freed: 0 }), task({ moved: 1500, freed: 0 }), m.taskLine({}, bytes), m.taskLine(null, bytes), m.taskLine(undefined, bytes), task({ moved: 2, freed: undefined })];
out.status = [
  m.cardStatus(null), m.cardStatus(undefined), m.cardStatus({ files: 0, albums: 0 }), m.cardStatus({ files: 4, albums: 2 }), m.cardStatus({ files: 1, albums: 1 }), m.cardStatus({ files: 1200, albums: 3 }),
  m.cardStatus({ files: 2, albums: 1 }), m.cardStatus({}),
];
console.log(JSON.stringify(out));
"""


@pytest.fixture(scope="module")
def said(tmp_path_factory: pytest.TempPathFactory) -> dict:
    harness = tmp_path_factory.mktemp("unplayablerows") / "harness.mjs"
    harness.write_text(HARNESS, encoding="utf-8")
    done = subprocess.run([NODE or "node", str(harness), str(STATIC_DIR / "js" / "unplayablerows.js")], capture_output=True, encoding="utf-8", timeout=60, check=False)
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout)


def test_the_page_says_how_many_files_have_no_audio_and_that_they_cannot_be_played(said: dict) -> None:
    intro = said["intro"]
    assert intro[0] == "4 files in 2 albums, 1500 B in all. They have tags but no audio, so they cannot be played."
    assert intro[1] == "1 file in 1 album, 10 B in all. It has tags but no audio, so it cannot be played."
    assert intro[2] == "1,200 files in 1 album, 10 B in all. They have tags but no audio, so they cannot be played."
    assert intro[3] == intro[4] == intro[5] == intro[6] == "Every file in your library has audio in it."


def test_an_album_says_whether_none_of_its_songs_play_or_only_some(said: dict) -> None:
    album = said["album"]
    assert album[0] == "None of the 3 songs of this album can be played."
    assert album[1] == "The only song of this album cannot be played."
    assert album[2] == "1 song of the 3 of this album cannot be played; the other 2 can."
    assert album[3] == "2 songs of the 12 of this album cannot be played; the other 10 can."
    assert album[4] == "None of the 1,200 songs of this album can be played."
    assert album[5] == "1,200 songs of the 2,400 of this album cannot be played; the other 1,200 can."
    assert album[6] == "1 song of the 2 of this album cannot be played; the other 1 can."


def test_an_album_says_how_many_files_it_moves_and_how_much_room_they_take(said: dict) -> None:
    assert said["how"] == ["3 files · 3000 B", "1 file · 1 B", "1,500 files · 99 B"]


def test_the_files_that_are_not_listed_are_counted(said: dict) -> None:
    assert said["more"] == ["", "and 1 more file", "and 6 more files", "and 1,494 more files", "", "and 3 more files"]


def test_the_bar_says_how_many_albums_are_ticked(said: dict) -> None:
    assert said["chosen"] == ["No album is ticked", "1 album ticked", "2 albums ticked", "1,500 albums ticked"]


def test_the_question_before_the_move_says_where_the_files_go_that_nothing_is_lost_and_how_to_get_them_back(said: dict) -> None:
    one, few, many = said["confirm"]
    assert one["title"] == "Move 1 file to the trash?" and one["confirm"] == "Move 1 file"
    assert few["title"] == "Move 3 files to the trash?" and few["confirm"] == "Move 3 files"
    assert many["title"] == "Move 1,234 files to the trash?" and many["confirm"] == "Move 1,234 files"
    assert one["danger"] is few["danger"] is many["danger"] is True
    assert few["message"] == (
        "3 files of 2 albums are moved to the trash (the Recycle Bin of a computer, the trash of the drive on a server), and the songs are taken out of your library. "
        "They have tags and no audio: there is no music in them to lose. Until the trash is emptied you can still get them back from it. "
        "Then add the music again with Add music, or copy it into your music folder."
    )
    assert one["message"] == (
        "1 file of 1 album is moved to the trash (the Recycle Bin of a computer, the trash of the drive on a server), and the song is taken out of your library. "
        "It has tags and no audio: there is no music in it to lose. Until the trash is emptied you can still get it back from it. "
        "Then add the music again with Add music, or copy it into your music folder."
    )
    assert many["message"].startswith("1,234 files of 1 album are moved to the trash")


def test_what_was_done_is_said_in_a_line(said: dict) -> None:
    done = said["done"]
    assert done[0] == "Moved 3 files to the trash (3000 B)."
    assert done[1] == "Moved 1 file to the trash (1 B)."
    assert done[2] == "Moved 2 files to the trash (5 B). 1 file could not be moved and was left where it was."
    assert done[3] == "Moved 2 files to the trash (5 B). 3 files could not be moved and were left where they were."
    assert done[4] == "Nothing was moved."
    assert done[5] == "Nothing was moved. 2 files could not be moved and were left where they were."
    assert done[6] == "Nothing was moved. 1 file could not be moved and was left where it was."
    assert done[7] == "Moved 1,500 files to the trash (1234567 B)."
    assert done[8] == done[9] == done[10] == "Nothing was moved."
    assert done[11] == "Moved 1 file to the trash (4 B). 1,500 files could not be moved and were left where they were."


def test_a_file_that_could_not_be_moved_is_told_with_its_reason(said: dict) -> None:
    assert said["problem"] == "02 - Kelp.mp3: Could not move it to the trash (the trash is full)"


def test_the_task_list_says_how_many_went_and_how_many_were_left(said: dict) -> None:
    assert said["task"] == [
        "3 files moved to the trash · 3000 B", "1 file moved to the trash · 1 B", "2 files moved to the trash · 5 B · 1 left alone", "0 files moved to the trash · 2 left alone",
        "1,500 files moved to the trash · 0 B", "0 files moved to the trash", "0 files moved to the trash", "0 files moved to the trash", "2 files moved to the trash · 0 B",
    ]


def test_the_card_on_the_tools_page_says_what_is_waiting(said: dict) -> None:
    assert said["status"] == [
        "", "", "Every file has audio", "4 files with no audio, in 2 albums", "1 file with no audio, in 1 album", "1,200 files with no audio, in 3 albums",
        "2 files with no audio, in 1 album", "Every file has audio",
    ]


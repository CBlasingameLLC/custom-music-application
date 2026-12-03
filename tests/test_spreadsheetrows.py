"""What Library spreadsheet says (static/js/spreadsheetrows.js, run under node: it has no imports)."""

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
const out = {};
out.files = m.FILES;
out.labels = [m.fileLabel('workbook'), m.fileLabel('workbook', 'Albums'), m.fileLabel('albums', 'Albums'), m.fileLabel('songs', ''), m.fileLabel('artists')];
out.intro = [
  m.introLine({ songs: 12345, albums: 1234, artists: 567 }), m.introLine({ songs: 1, albums: 1, artists: 1 }), m.introLine({ songs: 0, albums: 0, artists: 0 }), m.introLine(null), m.introLine(undefined),
  m.introLine({ songs: 2, albums: 1, artists: 1 }),
];
out.audio = [m.noAudioLine(0), m.noAudioLine(undefined), m.noAudioLine(1), m.noAudioLine(2), m.noAudioLine(1500)];
out.sheet = [m.sheetLine({ rows: 1234, columns: ['Artist', 'Album'] }), m.sheetLine({ rows: 1, columns: ['Artist'] }), m.sheetLine({ rows: 0, columns: ['A', 'B', 'C'] })];
out.url = [m.downloadUrl('workbook', true), m.downloadUrl('songs', false), m.downloadUrl('a b&c', true)];
out.status = [m.cardStatus(null), m.cardStatus(undefined), m.cardStatus({ songs: 0, albums: 0 }), m.cardStatus({ songs: 12345, albums: 1234 }), m.cardStatus({ songs: 1, albums: 1 }), m.cardStatus({ songs: 2, albums: 1 })];
console.log(JSON.stringify(out));
"""


@pytest.fixture(scope="module")
def said(tmp_path_factory: pytest.TempPathFactory) -> dict:
    harness = tmp_path_factory.mktemp("spreadsheetrows") / "harness.mjs"
    harness.write_text(HARNESS, encoding="utf-8")
    done = subprocess.run([NODE or "node", str(harness), str(STATIC_DIR / "js" / "spreadsheetrows.js")], capture_output=True, encoding="utf-8", timeout=60, check=False)
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout)


def test_the_files_that_can_be_had_are_the_workbook_and_the_three_tables(said: dict) -> None:
    assert said["files"] == ["workbook", "albums", "songs", "artists"]


def test_a_download_is_called_by_what_it_is(said: dict) -> None:
    assert said["labels"] == ["Excel workbook (.xlsx)", "Excel workbook (.xlsx)", "Albums (CSV)", "songs (CSV)", "artists (CSV)"]


def test_the_page_says_how_many_songs_albums_and_artists_there_are(said: dict) -> None:
    intro = said["intro"]
    assert intro[0] == "12,345 songs on 1,234 albums by 567 artists."
    assert intro[1] == "1 song on 1 album by 1 artist."
    assert intro[5] == "2 songs on 1 album by 1 artist."
    assert intro[2] == intro[3] == intro[4] == "There is nothing in the library to put in a spreadsheet yet."


def test_files_with_no_audio_are_told_only_when_there_are_some(said: dict) -> None:
    audio = said["audio"]
    assert audio[0] == audio[1] == ""
    assert audio[2] == "1 file has tags but no audio: the Audio column of the songs says which."
    assert audio[3] == "2 files have tags but no audio: the Audio column of the songs says which."
    assert audio[4] == "1,500 files have tags but no audio: the Audio column of the songs says which."


def test_a_table_is_told_by_its_rows_and_its_columns(said: dict) -> None:
    assert said["sheet"] == ["1,234 rows: Artist, Album.", "1 row: Artist.", "0 rows: A, B, C."]


def test_a_download_comes_from_an_address_that_says_which_file_and_whether_to_say_where(said: dict) -> None:
    assert said["url"] == [
        "/api/tools/spreadsheet/download?file=workbook&where=true", "/api/tools/spreadsheet/download?file=songs&where=false", "/api/tools/spreadsheet/download?file=a%20b%26c&where=true",
    ]


def test_the_card_on_the_tools_page_says_what_there_is(said: dict) -> None:
    assert said["status"] == ["", "", "Nothing in the library yet", "12,345 songs on 1,234 albums", "1 song on 1 album", "2 songs on 1 album"]

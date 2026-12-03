"""The library as a spreadsheet over HTTP: what there is, the workbook and the CSV files that can be downloaded, what they are called, and that nothing is left behind."""

from __future__ import annotations

import csv
import datetime as dt
import io
import re
import tempfile
from pathlib import Path

import pytest

from musictoolkit.spreadsheet import library
from tests import xlsx_support
from tests.conftest import build_web, make_stub, make_track, scan

URL = "/api/tools/spreadsheet"
XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


@pytest.fixture
def web(tmp_path: Path):
    root = tmp_path / "music"
    for number, title in enumerate(["Adam and Eve", "Phobia"], start=1):
        make_stub(root / "Catherine Wheel" / "Adam and Eve", f"{number:02d} - {title}.mp3", title=title, artist="Catherine Wheel", album="Adam and Eve", track=number)
    for number, title in enumerate(["Salt and Stone", "Kelp"], start=1):
        make_track(root / "Aurora Vale" / "Low Tide", f"{number:02d} - {title}.mp3", "tone_12s.mp3", title=title, artist="Aurora Vale", albumartist="Aurora Vale", album="Low Tide", tracknumber=number)
    web = build_web(tmp_path, root)
    scan(web)
    return web


@pytest.fixture
def bin_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Where the temporary files of a download are made, so that a test can look at what is left in it."""
    folder = tmp_path / "temporary"
    folder.mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(folder))
    return folder


# ============================================================================================================================== what there is


def test_the_page_is_told_how_much_there_is_and_what_each_table_holds(web) -> None:
    info = web.client.get(f"{URL}/info").json()

    assert (info["songs"], info["albums"], info["artists"], info["without_audio"]) == (4, 2, 2, 2)
    assert [(sheet["file"], sheet["name"], sheet["rows"]) for sheet in info["sheets"]] == [("albums", "Albums", 2), ("songs", "Songs", 4), ("artists", "Artists", 2)]
    columns = {sheet["file"]: sheet["columns"] for sheet in info["sheets"]}
    assert columns["albums"] == [item.title for item in library.ALBUM_COLUMNS] + ["Folder"]
    assert columns["songs"] == [item.title for item in library.SONG_COLUMNS] + ["Folder", "File"]
    assert columns["artists"] == [item.title for item in library.ARTIST_COLUMNS]


def test_without_where_the_tables_have_no_folder_and_no_file(web) -> None:
    info = web.client.get(f"{URL}/info", params={"where": "false"}).json()

    columns = {sheet["file"]: sheet["columns"] for sheet in info["sheets"]}
    assert columns["albums"] == [item.title for item in library.ALBUM_COLUMNS]
    assert columns["songs"] == [item.title for item in library.SONG_COLUMNS]


def test_a_library_with_nothing_in_it_says_so(tmp_path: Path) -> None:
    web = build_web(tmp_path, None)

    info = web.client.get(f"{URL}/info").json()

    assert (info["songs"], info["albums"], info["artists"], info["without_audio"]) == (0, 0, 0, 0)
    assert [sheet["rows"] for sheet in info["sheets"]] == [0, 0, 0]


def test_it_needs_the_token_like_everything_else(tmp_path: Path) -> None:
    web = build_web(tmp_path, None, token="secret")

    assert web.client.get(f"{URL}/info").status_code == 401 and web.client.get(f"{URL}/download").status_code == 401
    assert web.client.get(f"{URL}/download", headers={"x-mtk-token": "secret"}).status_code == 200


# ============================================================================================================================== the workbook


def test_the_workbook_is_an_excel_file_with_a_sheet_for_each_table(web, bin_dir) -> None:
    response = web.client.get(f"{URL}/download")

    assert response.status_code == 200 and response.headers["content-type"] == XLSX
    book = xlsx_support.read(response.content)
    assert [sheet.name for sheet in book.sheets] == ["Albums", "Songs", "Artists"]
    assert [len(sheet.rows) - 1 for sheet in book.sheets] == [2, 4, 2]
    songs = book.sheet("Songs").grid()
    where = {cell.value: number for number, cell in enumerate(songs[0])}
    assert [row[where["Title"]].value for row in songs[1:]] == ["Salt and Stone", "Kelp", "Adam and Eve", "Phobia"], "by album artist and album, then by number"
    assert {row[where["Title"]].value: row[where["Audio"]].value for row in songs[1:]} == {"Adam and Eve": "No audio", "Phobia": "No audio", "Salt and Stone": "Yes", "Kelp": "Yes"}


def test_the_download_is_saved_as_music_library_and_the_day(web, bin_dir) -> None:
    response = web.client.get(f"{URL}/download")

    disposition = response.headers["content-disposition"]
    assert disposition.startswith("attachment;")
    assert re.search(r'filename="music-library-\d{4}-\d{2}-\d{2}\.xlsx"', disposition)
    assert library.file_name("workbook", dt.date.today()) in disposition
    assert response.headers["cache-control"] == "no-store"


def test_the_workbook_without_where_has_no_folder_columns(web, bin_dir) -> None:
    response = web.client.get(f"{URL}/download", params={"where": "false"})

    book = xlsx_support.read(response.content)
    assert [len(sheet.rows[0]) for sheet in book.sheets] == [len(library.ALBUM_COLUMNS), len(library.SONG_COLUMNS), len(library.ARTIST_COLUMNS)]


def test_the_workbook_of_a_library_with_nothing_in_it_is_a_workbook_with_headers_only(tmp_path: Path, bin_dir) -> None:
    web = build_web(tmp_path, None)

    response = web.client.get(f"{URL}/download")

    book = xlsx_support.read(response.content)
    assert [len(sheet.rows) for sheet in book.sheets] == [1, 1, 1]


# ============================================================================================================================== the CSV files


@pytest.mark.parametrize(("file", "rows", "first"), [("albums", 2, "Artist"), ("songs", 4, "Artist"), ("artists", 2, "Artist")])
def test_each_table_is_a_csv_file(web, bin_dir, file: str, rows: int, first: str) -> None:
    response = web.client.get(f"{URL}/download", params={"file": file})

    assert response.status_code == 200 and response.headers["content-type"] == "text/csv; charset=utf-8"
    assert response.content.startswith(b"\xef\xbb\xbf")
    table = list(csv.reader(io.StringIO(response.content.decode("utf-8-sig"), newline="")))
    assert table[0][0] == first and len(table) == rows + 1
    assert re.search(rf'filename="music-library-{file}-\d{{4}}-\d{{2}}-\d{{2}}\.csv"', response.headers["content-disposition"])


def test_the_csv_of_the_songs_says_which_files_have_no_audio(web, bin_dir) -> None:
    response = web.client.get(f"{URL}/download", params={"file": "songs"})

    table = list(csv.DictReader(io.StringIO(response.content.decode("utf-8-sig"), newline="")))
    assert {row["Title"]: row["Audio"] for row in table} == {"Adam and Eve": "No audio", "Phobia": "No audio", "Salt and Stone": "Yes", "Kelp": "Yes"}
    assert all(row["Folder"] and row["File"].endswith(".mp3") for row in table)


def test_a_csv_file_without_where_has_no_folder_and_no_file(web, bin_dir) -> None:
    response = web.client.get(f"{URL}/download", params={"file": "songs", "where": "false"})

    header = next(csv.reader(io.StringIO(response.content.decode("utf-8-sig"), newline="")))
    assert "Folder" not in header and "File" not in header and len(header) == len(library.SONG_COLUMNS)


def test_a_file_that_there_is_not_is_refused(web, bin_dir) -> None:
    assert web.client.get(f"{URL}/download", params={"file": "everything"}).status_code == 422
    assert web.client.get(f"{URL}/download", params={"where": "maybe"}).status_code == 422


# ============================================================================================================================== nothing is left behind


def test_the_temporary_file_is_removed_once_it_is_sent(web, bin_dir) -> None:
    for file in ("workbook", "albums", "songs", "artists"):
        assert web.client.get(f"{URL}/download", params={"file": file}).status_code == 200

    assert list(bin_dir.iterdir()) == []


def test_a_download_that_fails_leaves_nothing_behind_and_says_so(web, bin_dir, monkeypatch: pytest.MonkeyPatch) -> None:
    def broken(*args, **kwargs):
        raise RuntimeError("the library cannot be read")

    monkeypatch.setattr(library, "write_workbook", broken)
    monkeypatch.setattr(library, "write_csv", broken)

    for file in ("workbook", "songs"):
        response = web.client.get(f"{URL}/download", params={"file": file})

        assert response.status_code == 500 and "the library cannot be read" in response.json()["detail"]
    assert list(bin_dir.iterdir()) == []


def test_the_library_is_not_changed_by_a_download(web, bin_dir) -> None:
    with web.ctx.db() as conn:
        before = conn.execute("SELECT COUNT(*), SUM(file_size), MAX(date_last_scanned) FROM tracks").fetchone()[:]

    for file in ("workbook", "albums", "songs", "artists"):
        web.client.get(f"{URL}/download", params={"file": file})

    with web.ctx.db() as conn:
        assert conn.execute("SELECT COUNT(*), SUM(file_size), MAX(date_last_scanned) FROM tracks").fetchone()[:] == before

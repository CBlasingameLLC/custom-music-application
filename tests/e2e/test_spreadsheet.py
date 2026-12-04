"""Library spreadsheet in the browser: the card on the tools page, what the page says, the files that are downloaded (and read back), and what the page does at a phone's width."""

from __future__ import annotations

import csv
import io
import re
import shutil
from pathlib import Path

import pytest
from playwright.sync_api import expect

from musictoolkit.spreadsheet import library
from tests import xlsx_support
from tests.conftest import make_stub
from tests.e2e.conftest import add_library, api, wait_until
from tests.e2e.test_accessibility import settled, violations

expect.set_options(timeout=15_000)


def added(page, live) -> None:
    """The test library is added and the page has been told that the scan is over (until then the scan's own news can make the page look again at any moment, which hides what a test is about)."""
    add_library(page, live)
    expect(page.locator(".toast", has_text="Library updated")).to_be_visible()


def with_stubs(page, live) -> None:
    """Added to the test library (nine songs on four albums by three artists): an album of two files that are only tags, by an artist of its own."""
    for number, title in enumerate(["Adam and Eve", "Phobia"], start=1):
        make_stub(live.library / "Catherine Wheel" / "Adam and Eve", f"{number:02d} - {title}.mp3", title=title, artist="Catherine Wheel", album="Adam and Eve", track=number)
    added(page, live)


def open_page(page) -> None:
    page.evaluate("location.hash = '#/tools/spreadsheet'")
    expect(page.get_by_role("heading", name="Library spreadsheet", level=1)).to_be_visible()


def link(page, name: str):
    return page.get_by_role("link", name=name, exact=True)


def saved(download, tmp_path: Path) -> bytes:
    where = tmp_path / download.suggested_filename
    download.save_as(where)
    return where.read_bytes()


# ============================================================================================================================== the tools page


def test_the_tools_page_has_a_card_that_says_how_much_there_is_and_opens_the_page(page, live) -> None:
    with_stubs(page, live)

    page.evaluate("location.hash = '#/tools'")
    tool = page.locator(".tool-card", has_text="Library spreadsheet")

    expect(tool).to_be_visible()
    expect(tool.locator("h2")).to_have_text("Library spreadsheet")
    expect(tool.locator(".tool-status")).to_have_text("11 songs on 5 albums")
    tool.click()
    expect(page.get_by_role("heading", name="Library spreadsheet", level=1)).to_be_visible()


def test_the_card_of_a_library_with_nothing_in_it_says_so(page, live) -> None:
    page.evaluate("location.hash = '#/tools'")

    expect(page.locator(".tool-card", has_text="Library spreadsheet").locator(".tool-status")).to_have_text("Nothing in the library yet")


# ============================================================================================================================== what the page says


def test_the_page_says_how_many_songs_albums_and_artists_there_are_and_what_each_table_holds(page, live) -> None:
    with_stubs(page, live)

    open_page(page)

    stats = page.locator(".stat-row .stat")
    expect(stats).to_have_count(3)
    for number, (value, label) in enumerate([("11", "songs"), ("5", "albums"), ("4", "artists")]):
        expect(stats.nth(number).locator("strong")).to_have_text(value)
        expect(stats.nth(number).locator("span")).to_have_text(label)
    expect(page.locator(".fix-look")).to_have_text("11 songs on 5 albums by 4 artists.")
    expect(page.locator(".page-header")).to_contain_text("Every album, song and artist you have, as an Excel workbook or as CSV files, to keep track of what you own.")
    expect(page.get_by_role("heading", name="What is in it", level=2)).to_be_visible()
    tables = page.get_by_role("list", name="The tables").locator("li")
    expect(tables).to_have_count(3)
    expect(tables.nth(0)).to_have_text(re.compile(r"^Albums · 5 rows: Artist, Album, Year, Songs, Songs on the album, Songs missing, Songs on other albums, Without audio, Length, Size \(MB\), Formats, Genres, Plays, Last played, Added, Folder\.$"))
    expect(tables.nth(1)).to_have_text(re.compile(r"^Songs · 11 rows: Artist, Album artist, Album, Disc, Track, Title, .*, Audio, Also on albums, Folder, File\.$"))
    expect(tables.nth(2)).to_have_text("Artists · 4 rows: Artist, Albums, Songs, Length, Size (MB), Plays, Last played, First added.")
    expect(page.get_by_text("2 files have tags but no audio: the Audio column of the songs says which.")).to_be_visible()
    expect(page.locator(".hint-card")).to_contain_text("The workbook opens in Excel, Numbers, Google Sheets and LibreOffice")


def test_one_of_each_is_told_in_the_singular(page, live) -> None:
    for folder in ("Aurora Vale", "The Fernwoods"):
        shutil.rmtree(live.library / folder)
    for name in ("02 - Neon Rain.mp3", "03 - Signal Fade.mp3"):
        (live.library / "Mara Quinn" / "Static Hearts" / name).unlink()
    added(page, live)

    open_page(page)

    stats = page.locator(".stat-row .stat")
    for number, (value, label) in enumerate([("1", "song"), ("1", "album"), ("1", "artist")]):
        expect(stats.nth(number).locator("strong")).to_have_text(value)
        expect(stats.nth(number).locator("span")).to_have_text(label)
    expect(page.locator(".fix-look")).to_have_text("1 song on 1 album by 1 artist.")
    expect(page.get_by_role("list", name="The tables").locator("li").nth(0)).to_contain_text("1 row:")


def test_a_library_where_every_file_has_audio_does_not_mention_files_with_no_audio(page, live) -> None:
    added(page, live)

    open_page(page)

    expect(page.get_by_role("list", name="The tables")).to_be_visible()
    expect(page.get_by_text("have tags but no audio")).to_have_count(0)
    expect(page.locator(".stat-row .stat").nth(0).locator("strong")).to_have_text("9")


def test_a_library_with_nothing_in_it_has_nothing_to_download(page, live) -> None:
    open_page(page)

    expect(page.get_by_role("heading", name="Nothing to put in a spreadsheet yet")).to_be_visible()
    expect(page.get_by_role("link", name=re.compile(r"\((CSV|\.xlsx)\)"))).to_have_count(0)
    expect(page.locator(".fix-look")).to_have_text("There is nothing in the library to put in a spreadsheet yet.")
    expect(page.locator(".stat-row .stat").nth(0).locator("strong")).to_have_text("0")


def test_a_page_that_cannot_be_drawn_says_why(page, live, monkeypatch: pytest.MonkeyPatch) -> None:
    def broken(conn):
        raise RuntimeError("the library cannot be read")

    monkeypatch.setattr(library, "counts", broken)
    page.allowed_statuses.add(500)

    page.evaluate("location.hash = '#/tools/spreadsheet'")

    expect(page.get_by_role("heading", name="Library spreadsheet", level=1)).to_be_visible()
    expect(page.get_by_text("RuntimeError: the library cannot be read")).to_be_visible()
    expect(link(page, "Excel workbook (.xlsx)")).to_have_count(0)


def test_the_page_follows_the_library_when_it_changes(page, live) -> None:
    with_stubs(page, live)
    open_page(page)
    expect(page.locator(".fix-look")).to_have_text("11 songs on 5 albums by 4 artists.")
    make_stub(live.library / "New Artist" / "New Album", "01 - Fresh.mp3", title="Fresh", artist="New Artist", album="New Album", track=1)

    job = api(page, "/library/scan", "POST", {})["job"]
    wait_until(page, f"fetch('/api/jobs/{job['id']}').then((r) => r.json()).then((j) => j.status === 'done')", 60)

    expect(page.locator(".fix-look")).to_have_text("12 songs on 6 albums by 5 artists.")


# ============================================================================================================================== the downloads


def test_there_is_a_link_for_the_workbook_and_one_for_each_table_as_a_csv_file(page, live) -> None:
    with_stubs(page, live)

    open_page(page)

    base = "/api/tools/spreadsheet/download"
    expect(link(page, "Excel workbook (.xlsx)")).to_have_attribute("href", f"{base}?file=workbook&where=true")
    for name, file in [("Albums (CSV)", "albums"), ("Songs (CSV)", "songs"), ("Artists (CSV)", "artists")]:
        expect(link(page, name)).to_have_attribute("href", f"{base}?file={file}&where=true")
    for name in ("Excel workbook (.xlsx)", "Albums (CSV)", "Songs (CSV)", "Artists (CSV)"):
        expect(link(page, name)).to_have_attribute("download", re.compile(r"^(true)?$"))  # (the attribute is there: a link that is a download)
    expect(link(page, "Excel workbook (.xlsx)")).to_have_class(re.compile(r"\bprimary\b"))
    expect(link(page, "Albums (CSV)")).not_to_have_class(re.compile(r"\bprimary\b"))


def test_the_workbook_is_downloaded_and_has_what_the_page_said(page, live, tmp_path) -> None:
    with_stubs(page, live)
    open_page(page)

    with page.expect_download() as download:
        link(page, "Excel workbook (.xlsx)").click()

    assert re.fullmatch(r"music-library-\d{4}-\d{2}-\d{2}\.xlsx", download.value.suggested_filename)
    book = xlsx_support.read(saved(download.value, tmp_path))
    assert [(sheet.name, len(sheet.rows) - 1) for sheet in book.sheets] == [("Albums", 5), ("Songs", 11), ("Artists", 4)]
    songs = book.sheet("Songs").grid()
    where = {cell.value: number for number, cell in enumerate(songs[0])}
    assert {row[where["Title"]].value: row[where["Audio"]].value for row in songs[1:]}["Phobia"] == "No audio"
    assert all(row[where["Folder"]].value and row[where["File"]].value for row in songs[1:])
    assert book.sheet("Albums").freeze == "A2" and book.sheet("Songs").filter == f"A1:U{len(songs)}"


def test_a_table_is_downloaded_as_a_csv_file(page, live, tmp_path) -> None:
    with_stubs(page, live)
    open_page(page)

    with page.expect_download() as download:
        link(page, "Albums (CSV)").click()

    assert re.fullmatch(r"music-library-albums-\d{4}-\d{2}-\d{2}\.csv", download.value.suggested_filename)
    raw = saved(download.value, tmp_path)
    table = list(csv.DictReader(io.StringIO(raw.decode("utf-8-sig"), newline="")))
    assert raw.startswith(b"\xef\xbb\xbf") and len(table) == 5
    wheel = next(row for row in table if row["Album"] == "Adam and Eve")
    assert (wheel["Artist"], wheel["Songs"], wheel["Without audio"]) == ("Catherine Wheel", "2", "2")


def test_without_where_the_links_ask_for_no_folders_and_the_tables_have_none(page, live, tmp_path) -> None:
    with_stubs(page, live)
    open_page(page)

    page.get_by_role("checkbox", name="Say where each file is (its folder, and the name of the file)").uncheck()

    for name, file in [("Excel workbook (.xlsx)", "workbook"), ("Albums (CSV)", "albums"), ("Songs (CSV)", "songs"), ("Artists (CSV)", "artists")]:
        expect(link(page, name)).to_have_attribute("href", f"/api/tools/spreadsheet/download?file={file}&where=false")
    expect(page.get_by_role("list", name="The tables").locator("li").nth(1)).not_to_contain_text("Folder")
    expect(page.get_by_role("list", name="The tables").locator("li").nth(0)).not_to_contain_text("Folder")
    with page.expect_download() as download:
        link(page, "Songs (CSV)").click()
    header = next(csv.reader(io.StringIO(saved(download.value, tmp_path).decode("utf-8-sig"), newline="")))
    assert "Folder" not in header and "File" not in header and header[-2:] == ["Audio", "Also on albums"]


def test_the_choice_is_there_again_when_it_is_turned_back_on(page, live) -> None:
    with_stubs(page, live)
    open_page(page)
    box = page.get_by_role("checkbox", name="Say where each file is (its folder, and the name of the file)")
    expect(box).to_be_checked()

    box.uncheck()
    box.check()

    expect(link(page, "Excel workbook (.xlsx)")).to_have_attribute("href", "/api/tools/spreadsheet/download?file=workbook&where=true")
    expect(page.get_by_role("list", name="The tables").locator("li").nth(1)).to_contain_text("Folder, File.")


# ============================================================================================================================== a phone and axe


def test_the_page_does_not_run_over_the_edge_of_a_phone(phone, live) -> None:
    with_stubs(phone, live)
    open_page(phone)
    wait_until(phone, "document.querySelectorAll('.export-downloads a').length === 4")

    assert phone.evaluate("document.documentElement.scrollWidth <= window.innerWidth + 1")
    for box in phone.locator(".export-downloads a").all():
        edge = box.bounding_box()
        assert edge is not None and edge["x"] >= 0 and edge["x"] + edge["width"] <= 391
    for box in phone.locator(".export-list li").all():
        edge = box.bounding_box()
        assert edge is not None and edge["x"] >= 0 and edge["x"] + edge["width"] <= 391


@pytest.mark.parametrize("theme", ["dark", "light"])
@pytest.mark.parametrize("state", ["found", "no-where", "nothing"])
def test_every_state_of_the_page_passes_axe_in_both_themes(page, live, state: str, theme: str) -> None:
    page.emulate_media(reduced_motion="reduce")
    if state != "nothing":
        with_stubs(page, live)
    page.evaluate("(theme) => import('/static/js/state.js').then((s) => s.setTheme(theme))", theme)
    open_page(page)
    if state == "no-where":
        page.get_by_role("checkbox", name="Say where each file is (its folder, and the name of the file)").uncheck()
        expect(link(page, "Songs (CSV)")).to_have_attribute("href", re.compile("where=false"))
    settled(page)

    assert violations(page) == []

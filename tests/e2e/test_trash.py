"""Emptying the trash of the drive from the Add music page: what the page says is in it, the question before anything is deleted, what is deleted, and what is said afterwards."""

from __future__ import annotations

import os
import re
import threading
from pathlib import Path

import pytest
from playwright.sync_api import expect

from musictoolkit import emptytrash, host
from tests.conftest import make_track
from tests.e2e.conftest import add_library, api, wait_until
from tests.e2e.test_accessibility import settled, violations

expect.set_options(timeout=20_000)


@pytest.fixture
def trashed(page, live, tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """The test library, with a folder for new music, on a drive (made up: its mount is `drive`) that has a trash with two zips and a record of one of them."""
    drive = tmp_path / "drive"
    for name, size in (("Album One.zip", 1000), ("Album Two.zip", 250)):
        zipped = drive / ".Trash-999" / "files" / name
        zipped.parent.mkdir(parents=True, exist_ok=True)
        zipped.write_bytes(b"z" * size)
    (drive / ".Trash-999" / "info").mkdir()
    (drive / ".Trash-999" / "info" / "Album One.zip.trashinfo").write_text("[Trash Info]")
    monkeypatch.setattr(host, "storage", lambda roots, **_: [{"path": root, "available": True, "mount": str(drive), "trash": host.trash(str(drive))} for root in roots])
    add_library(page, live)
    root = api(page, "/tools/add-music/info")["root"]
    api(page, "/tools/add-music/folder", "POST", {"root": root})
    page.evaluate("location.hash = '#/tools/add-music'")
    expect(page.get_by_role("heading", name="Add music", level=1)).to_be_visible()
    return drive


def callout(page):
    return page.get_by_role("status", name="The trash of this drive")


def empty_the_trash(page) -> None:
    callout(page).get_by_role("button", name="Empty the trash…").click()
    dialog = page.locator(".modal")
    dialog.get_by_label("Type delete to confirm").fill("delete")
    dialog.get_by_role("button", name="Empty the trash").click()


def test_the_page_says_what_the_trash_holds_and_that_it_takes_that_room(page, trashed) -> None:
    expect(callout(page)).to_contain_text("The trash of this drive holds 1.2 KB in 2 files. A zip that was unpacked and moved there keeps taking that room until the trash is emptied.")
    expect(callout(page).get_by_role("button", name="Empty the trash…")).to_be_enabled()


def test_a_trash_with_nothing_in_it_is_not_mentioned(page, trashed) -> None:
    for path in (trashed / ".Trash-999").rglob("*"):
        if path.is_file():
            path.unlink()
    page.evaluate("location.hash = '#/tools'")
    page.evaluate("location.hash = '#/tools/add-music'")

    expect(page.get_by_role("heading", name="Add music", level=1)).to_be_visible()
    expect(page.locator(".example-box")).to_be_visible()
    expect(callout(page)).to_have_count(0)


def test_nothing_is_deleted_until_the_word_is_typed_and_cancel_keeps_everything(page, trashed) -> None:
    callout(page).get_by_role("button", name="Empty the trash…").click()
    dialog = page.locator(".modal")

    expect(dialog).to_contain_text("Empty the trash?")
    expect(dialog).to_contain_text("Everything in the trash of this drive (1.2 KB in 2 files) is deleted for good: it cannot be got back. Your music folders are not touched.")
    expect(dialog.get_by_role("button", name="Empty the trash")).to_be_disabled()
    dialog.get_by_label("Type delete to confirm").fill("dele")
    expect(dialog.get_by_role("button", name="Empty the trash")).to_be_disabled()
    dialog.get_by_role("button", name="Cancel").click()

    expect(dialog).to_have_count(0)
    assert (trashed / ".Trash-999" / "files" / "Album One.zip").exists() and (trashed / ".Trash-999" / "files" / "Album Two.zip").exists()
    expect(callout(page)).to_be_visible()


def test_the_trash_is_emptied_and_the_page_says_what_was_given_back_and_stops_mentioning_it(page, trashed, live) -> None:
    callout(page).get_by_role("button", name="Empty the trash…").click()
    dialog = page.locator(".modal")
    dialog.get_by_label("Type delete to confirm").fill("delete")
    dialog.get_by_role("button", name="Empty the trash").click()

    expect(page.get_by_text("Emptied the trash: 1.2 KB given back (3 files).")).to_be_visible()
    expect(callout(page)).to_have_count(0)
    assert [path.name for path in (trashed / ".Trash-999" / "files").iterdir()] == [] and [path.name for path in (trashed / ".Trash-999" / "info").iterdir()] == []
    assert list(live.library.rglob("*.mp3"))  # (the music is where it was)


def test_what_could_not_be_removed_is_told_with_the_reason(page, trashed, monkeypatch: pytest.MonkeyPatch) -> None:
    real = emptytrash._remove

    def refuse(path: str) -> None:
        if path.endswith("Album Two.zip"):
            raise PermissionError(13, "Permission denied")
        real(path)

    monkeypatch.setattr(emptytrash, "_remove", refuse)
    callout(page).get_by_role("button", name="Empty the trash…").click()
    dialog = page.locator(".modal")
    dialog.get_by_label("Type delete to confirm").fill("delete")
    dialog.get_by_role("button", name="Empty the trash").click()

    expect(page.get_by_text("Emptied the trash: 1012 B given back (2 files). 1 thing could not be removed.")).to_be_visible()
    expect(page.get_by_text(".Trash-999/files/Album Two.zip: Permission denied")).to_be_visible()
    expect(callout(page)).to_contain_text("holds 250 B in 1 file")


def test_the_task_list_says_how_much_was_given_back(page, trashed) -> None:
    callout(page).get_by_role("button", name="Empty the trash…").click()
    dialog = page.locator(".modal")
    dialog.get_by_label("Type delete to confirm").fill("delete")
    dialog.get_by_role("button", name="Empty the trash").click()
    expect(page.get_by_text("Emptied the trash")).to_be_visible()

    page.get_by_role("button", name="Background tasks").click()

    expect(page.locator(".tasks-popover .task", has_text="Emptying the trash")).to_contain_text("1.2 KB given back")


def test_the_button_waits_while_zips_are_being_unpacked_and_comes_back_when_that_is_over(page, trashed, live) -> None:
    gate = threading.Event()

    def unpacking(handle) -> dict:
        gate.wait(30)
        return {"unpacked": [], "problems": []}

    live.ctx.jobs.submit("add-music", "Unpacking 1 zip", unpacking)
    try:
        page.evaluate("location.hash = '#/tools'")
        page.evaluate("location.hash = '#/tools/add-music'")
        expect(page.locator(".job-banner")).to_contain_text("Unpacking 1 zip")
        expect(callout(page).get_by_role("button", name="Empty the trash…")).to_be_disabled()
    finally:
        gate.set()

    expect(page.locator(".job-banner")).to_have_count(0)
    expect(callout(page).get_by_role("button", name="Empty the trash…")).to_be_enabled()


def test_the_button_waits_while_the_trash_is_being_emptied(page, trashed, monkeypatch: pytest.MonkeyPatch) -> None:
    gate, real = threading.Event(), emptytrash._remove

    def slow(path: str) -> None:
        gate.wait(30)
        real(path)

    monkeypatch.setattr(emptytrash, "_remove", slow)
    try:
        empty_the_trash(page)
        expect(page.locator(".job-banner")).to_contain_text("Emptying the trash")
        expect(callout(page).get_by_role("button", name="Empty the trash…")).to_be_disabled()
    finally:
        gate.set()

    expect(page.get_by_text("Emptied the trash: 1.2 KB given back (3 files).")).to_be_visible()


def test_a_job_that_fails_says_so_and_the_page_shows_what_is_left_of_the_trash(page, trashed, monkeypatch: pytest.MonkeyPatch) -> None:
    real = emptytrash._remove

    def fail(path: str) -> None:
        if path.endswith("Album Two.zip"):
            raise RuntimeError("the drive went away")
        real(path)

    monkeypatch.setattr(emptytrash, "_remove", fail)
    page.evaluate("import('/static/js/state.js').then((state) => state.refreshJobs())")  # (the page has been told that the scan of the library is over: that is not what shows the trash again)
    empty_the_trash(page)

    expect(page.get_by_text(re.compile(r"^Emptying the trash of .* failed: RuntimeError: the drive went away$"))).to_be_visible()
    expect(callout(page)).to_contain_text("holds 250 B in 1 file")  # (Album One was removed before it failed: the page looks again, however the job ended)


def test_the_trash_told_is_the_one_of_the_drive_of_the_library_folder_that_is_chosen(page, trashed, live, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    other = tmp_path / "second"
    make_track(other / "Somebody" / "Something", "01 Else.mp3", "tone_12s.mp3", title="Else", artist="Somebody", albumartist="Somebody", album="Something", tracknumber=1)
    api(page, "/library/roots", "POST", {"path": str(other)})
    wait_until(page, "fetch('/api/tracks?limit=100').then(r => r.json()).then(d => d.items.some(t => t.title === 'Else'))", 60)
    api(page, "/tools/add-music/folder", "POST", {"root": api(page, "/tools/add-music/info")["roots"][1]["path"]})
    elsewhere = tmp_path / "second drive"
    (elsewhere / ".Trash-999" / "files").mkdir(parents=True)
    (elsewhere / ".Trash-999" / "files" / "Elsewhere.zip").write_bytes(b"z" * 500)

    def drive_of(root: str) -> Path:
        return elsewhere if os.path.realpath(root) == os.path.realpath(other) else trashed

    monkeypatch.setattr(host, "storage", lambda roots, **_: [{"path": root, "available": True, "mount": str(drive_of(root)), "trash": host.trash(str(drive_of(root)))} for root in roots])
    page.evaluate("location.hash = '#/tools'")
    page.evaluate("location.hash = '#/tools/add-music'")
    expect(callout(page)).to_contain_text("holds 1.2 KB in 2 files")

    page.get_by_label("Library folder").select_option(index=1)

    expect(callout(page)).to_contain_text("holds 500 B in 1 file")


def test_the_page_does_not_run_over_the_edge_of_a_phone(phone, live, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    drive = tmp_path / "drive"
    zipped = drive / ".Trash-999" / "files" / ("A very long name of an album that is a zip " * 3 + ".zip")
    zipped.parent.mkdir(parents=True)
    zipped.write_bytes(b"z" * 5000)
    monkeypatch.setattr(host, "storage", lambda roots, **_: [{"path": root, "available": True, "mount": str(drive), "trash": host.trash(str(drive))} for root in roots])
    add_library(phone, live)
    api(phone, "/tools/add-music/folder", "POST", {"root": api(phone, "/tools/add-music/info")["root"]})
    phone.evaluate("location.hash = '#/tools/add-music'")

    expect(callout(phone)).to_be_visible()

    assert phone.evaluate("document.documentElement.scrollWidth <= window.innerWidth + 1")
    box = callout(phone).bounding_box()
    assert box is not None and box["x"] >= 0 and box["x"] + box["width"] <= 391


@pytest.mark.parametrize("theme", ["dark", "light"])
def test_the_page_with_the_trash_passes_axe_in_both_themes(page, trashed, theme: str) -> None:
    page.emulate_media(reduced_motion="reduce")
    page.evaluate("(theme) => import('/static/js/state.js').then((s) => s.setTheme(theme))", theme)
    expect(callout(page)).to_be_visible()
    settled(page)

    assert violations(page) == []

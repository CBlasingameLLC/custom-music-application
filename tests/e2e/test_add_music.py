"""Add music in the browser: the folder, the zips that turn up in it, unpacking them, the songs that are found, and what is said about a zip that cannot be opened."""

from __future__ import annotations

import re
import threading
import time
import zipfile
from pathlib import Path

from playwright.sync_api import expect

from tests.conftest import make_track, zip_album
from tests.e2e.conftest import add_library, api, row, wait_until

expect.set_options(timeout=20_000)

FIRST_LIGHT = [("01 Sunrise.mp3", "Sunrise", 1), ("02 Horizon.mp3", "Horizon", 2)]
SECOND_WIND = [("01 Gust.mp3", "Gust", 1)]


def open_add_music(page) -> None:
    page.evaluate("location.hash = '#/tools'")
    page.locator(".tool-card", has_text="Add music").click()
    expect(page.get_by_role("heading", name="Add music", level=1)).to_be_visible()


def make_folder(page) -> Path:
    """The folder for new music, made the way the page makes it, and where it is."""
    root = api(page, "/tools/add-music/info")["root"]
    assert api(page, "/tools/add-music/folder", "POST", {"root": root})["folder"]["exists"] is True
    return Path(api(page, "/tools/add-music/info")["folder"]["folder"])


def waiting(page):
    return page.get_by_role("list", name="Zips waiting to be unpacked")


def test_a_folder_is_made_zips_that_turn_up_are_unpacked_and_their_songs_are_found(page, live) -> None:
    add_library(page, live)
    open_add_music(page)

    expect(page.get_by_role("heading", name="There is no folder for new music yet")).to_be_visible()
    page.get_by_role("button", name="Make the folder").click()
    expect(page.get_by_role("heading", name="Nothing waiting")).to_be_visible()
    new = Path(api(page, "/tools/add-music/info")["folder"]["folder"])
    assert new.name == "_new" and new.is_dir() and new.parent == Path(api(page, "/tools/add-music/info")["root"])
    expect(page.locator(".example-box code")).to_have_text(str(new))

    (new / "Later.zip.part").write_bytes(b"PK")  # (a copy that is not finished)
    expect(page.get_by_text("1 file is still being copied or downloaded. It is left alone until it has finished.")).to_be_visible()
    zip_album(new, "First Light", "Nova Rae", FIRST_LIGHT, source="tone_12s.mp3")  # (copied in from another computer, while the page is open: it notices)
    expect(waiting(page)).to_contain_text("Nova Rae - First Light.zip")
    expect(waiting(page)).not_to_contain_text("Later")
    expect(page.locator(".stat", has_text="zip is waiting").locator("strong")).to_have_text("1")
    expect(page.get_by_label("When a zip has been unpacked")).to_have_value("trash")  # (the careful choice, until another is made)
    expect(page.get_by_label("When a zip has been unpacked").locator("option")).to_have_text(["Move it to the trash", "Delete it", "Keep it in _unpacked"])  # (the careful one first)
    expect(page.get_by_text("You can get it back from the trash.")).to_be_visible()
    page.evaluate("location.hash = '#/tools'")
    expect(page.locator(".tool-card", has_text="Add music").locator(".tool-status")).to_have_text("1 zip waiting")
    expect(page.get_by_role("link", name="Organize files")).to_have_count(1)  # (what a card says is its name for a screen reader: the words of this one do not make it another card's name)
    page.locator(".tool-card", has_text="Add music").click()

    page.get_by_label("When a zip has been unpacked").select_option(label="Delete it")
    expect(page.get_by_text("The room is given back at once.")).to_be_visible()
    page.get_by_role("button", name="Unpack 1 zip").click()
    dialog = page.get_by_role("dialog", name="Unpack 1 zip and delete it?")
    expect(dialog).to_be_visible()
    dialog.get_by_role("button", name="Cancel").click()  # (asked once more, because it cannot be taken back: and the answer was no)
    expect(dialog).to_have_count(0)
    assert (new / "Nova Rae - First Light.zip").exists() and not [j for j in api(page, "/jobs")["jobs"] if j["kind"] == "add-music"]

    page.get_by_role("button", name="Unpack 1 zip").click()
    page.get_by_role("dialog").get_by_role("button", name="Unpack and delete").click()

    outcome = page.get_by_role("status", name="What the last unpacking did")
    expect(outcome).to_contain_text("Unpacked 1 zip")
    expect(outcome).to_contain_text("Nova Rae - First Light")
    expect(outcome).to_contain_text("zip deleted")
    expect(outcome.get_by_role("link", name="Organize files")).to_be_visible()
    assert not (new / "Nova Rae - First Light.zip").exists() and sorted(p.name for p in (new / "Nova Rae - First Light").glob("*.mp3")) == ["01 Sunrise.mp3", "02 Horizon.mp3"]
    expect(page.get_by_text("Unpacked 1 zip. Finding the new songs…")).to_be_visible()  # (the message that says so wherever the person is)
    page.get_by_role("button", name="Background tasks").click()
    expect(page.locator(".tasks-popover")).to_contain_text("1 zip unpacked · 3 files")  # (and the list of what has run)
    page.keyboard.press("Escape")

    wait_until(page, "fetch('/api/tracks?limit=100').then(r => r.json()).then(d => d.items.some(t => t.title === 'Sunrise') && d.items.some(t => t.title === 'Horizon'))", 60)  # (found, by the scan the job queued)
    page.evaluate("location.hash = '#/songs'")
    expect(row(page, "Sunrise")).to_be_visible()

    page.evaluate("location.hash = '#/tools/add-music'")  # (away and back: what happened is still said, until it is dismissed)
    outcome = page.get_by_role("status", name="What the last unpacking did")
    expect(outcome).to_contain_text("Unpacked 1 zip")
    outcome.get_by_role("link", name="Organize files").click()
    expect(page.get_by_role("heading", name="Organize files", level=1)).to_be_visible()
    page.evaluate("location.hash = '#/tools/add-music'")
    page.get_by_role("status", name="What the last unpacking did").get_by_role("button", name="Dismiss").click()
    expect(page.get_by_role("status", name="What the last unpacking did")).to_have_count(0)


def test_a_zip_that_cannot_be_unpacked_is_left_alone_with_its_reason_and_the_others_are_done(page, live) -> None:
    add_library(page, live)
    new = make_folder(page)
    (new / "Broken.zip").write_bytes(b"this is not a zip file")
    with zipfile.ZipFile(new / "Sneaky.zip", "w") as archive:
        archive.writestr("../outside.mp3", b"x" * 64)
        archive.writestr("01 Fine.mp3", b"x" * 64)
    zip_album(new, "Second Wind", "Nova Rae", SECOND_WIND, source="tone_12s.mp3")
    (new / "Half Done").mkdir()  # (what an unpacking that was cut short by the power left behind: its folder, with the mark)
    (new / "Half Done" / ".unpacking").touch()
    (new / "Half Done" / "01 Part.mp3").write_bytes(b"x" * 10)
    open_add_music(page)
    expect(page.locator(".stat", has_text="zips are waiting").locator("strong")).to_have_text("3")

    page.get_by_label("When a zip has been unpacked").select_option(label="Keep it in _unpacked")
    page.get_by_label("Find the new songs when it is done").uncheck()
    page.get_by_role("button", name="Unpack 3 zips").click()

    outcome = page.get_by_role("status", name="What the last unpacking did")
    expect(outcome).to_contain_text("Unpacked 1 zip")
    expect(outcome).to_contain_text("2 zips could not be unpacked. They were left where they are")
    left = outcome.get_by_role("list", name="Left alone")
    expect(left).to_contain_text("Broken.zip")
    expect(left).to_contain_text("It is not a whole zip file.")
    expect(left).to_contain_text("Sneaky.zip")
    expect(left).to_contain_text("A name in it points outside the folder it would be unpacked into")
    expect(outcome).to_contain_text("zip kept in _unpacked")
    expect(outcome).to_contain_text("An earlier unpacking was cut short")
    expect(outcome).to_contain_text("Half Done")
    assert not (new / "Half Done").exists()  # (taken away: it was the unpacking's own, and not whole)
    assert (new / "Broken.zip").exists() and (new / "Sneaky.zip").exists() and not (new / "Sneaky").exists()
    assert not (new.parent / "outside.mp3").exists() and not list(live.library.parent.rglob("outside.mp3"))
    assert [p.name for p in (new / "_unpacked").iterdir()] == ["Nova Rae - Second Wind.zip"] and (new / "Nova Rae - Second Wind" / "01 Gust.mp3").is_file()
    expect(waiting(page)).not_to_contain_text("Second Wind")  # (what was kept is not one of the zips waiting)
    assert api(page, "/tools/add-music/info")["folder"]["folders"] == ["Nova Rae - Second Wind"]
    assert not [t for t in api(page, "/tracks?limit=100")["items"] if t["title"] == "Gust"]  # (not asked to look for the songs: they are not in the library yet)

    page.reload()  # (the choice is remembered on this device)
    expect(page.get_by_label("When a zip has been unpacked")).to_have_value("keep")


def test_a_folder_that_is_not_there_is_said_so_and_a_library_without_a_folder_is_asked_for_one(page, live) -> None:
    open_add_music(page)
    expect(page.get_by_role("heading", name="No music folder yet")).to_be_visible()
    expect(page.get_by_role("button", name="Add music folder")).to_be_visible()


def test_on_a_phone_the_page_fits_and_a_long_name_wraps(phone, live) -> None:
    add_library(phone, live)
    new = make_folder(phone)
    zip_album(new, "A Very Long Album Title That Goes On And On Forever", "An Artist With A Rather Long Name Too", FIRST_LIGHT, source="tone_12s.mp3")
    phone.evaluate("location.hash = '#/tools/add-music'")
    expect(waiting(phone)).to_contain_text("An Artist With A Rather Long Name Too - A Very Long Album Title")
    expect(phone.get_by_role("button", name=re.compile(r"^Unpack 1 zip$"))).to_be_visible()

    assert phone.evaluate("document.documentElement.scrollWidth <= window.innerWidth + 1")
    assert phone.evaluate("[...document.querySelectorAll('#main *')].every((el) => el.getBoundingClientRect().right <= window.innerWidth + 1 || getComputedStyle(el).position === 'fixed')")


def test_an_unpacking_that_is_stopped_says_what_that_means(page, live) -> None:
    add_library(page, live)
    make_folder(page)
    gate = threading.Event()
    live.ctx.jobs.submit("scan", "Pretend scan", lambda handle: gate.wait(30) and None)  # (holds the line, so that the unpacking is still waiting when stop is pressed)
    job = live.ctx.jobs.submit("add-music", "Unpacking 1 zip", lambda handle: {"unpacked": [], "problems": []})
    try:
        open_add_music(page)
        banner = page.locator(".job-banner")
        expect(banner).to_contain_text("Unpacking 1 zip")
        banner.get_by_role("button", name="Cancel").click()
        deadline = time.time() + 10  # (the server has to have been told before the line is let go, or the job is over before it is told to stop)
        while not job.cancel_requested and time.time() < deadline:
            time.sleep(0.05)
        assert job.cancel_requested
    finally:
        gate.set()

    outcome = page.get_by_role("status", name="What the last unpacking did")
    expect(outcome).to_contain_text("Stopped. The zips that were already unpacked are in your library folder, and the one that was being unpacked was taken away again.")
    expect(page.get_by_text("Stopped. Zips that were already unpacked are in your library folder")).to_be_visible()  # (the toast)


def test_an_unpacking_that_fails_says_so_and_why(page, live) -> None:
    add_library(page, live)
    make_folder(page)

    def fail(handle):
        raise RuntimeError("the drive went away")

    live.ctx.jobs.submit("add-music", "Unpacking 1 zip", fail)
    page.evaluate("location.hash = '#/tools'")
    page.evaluate("location.hash = '#/tools/add-music'")

    expect(page.get_by_role("status", name="What the last unpacking did")).to_contain_text("Unpacking failed: RuntimeError: the drive went away")
    expect(page.get_by_text("Unpacking 1 zip failed: RuntimeError: the drive went away")).to_be_visible()  # (the message every job that fails gets)
    page.get_by_role("status", name="What the last unpacking did").get_by_role("button", name="Dismiss").click()
    expect(page.get_by_role("status", name="What the last unpacking did")).to_have_count(0)


def test_a_look_that_fails_does_not_blank_the_page_and_the_next_one_that_works_carries_on(page, live) -> None:
    add_library(page, live)
    new = make_folder(page)
    zip_album(new, "First Light", "Nova Rae", FIRST_LIGHT, source="tone_12s.mp3")
    open_add_music(page)
    expect(waiting(page)).to_contain_text("Nova Rae - First Light.zip")

    page.route("**/api/tools/add-music/info*", lambda route: route.fulfill(status=503, json={"detail": "restarting"}))  # (the server is restarting: the page looks every five seconds)
    page.allowed_statuses = {404, 503}
    page.wait_for_timeout(6500)
    expect(waiting(page)).to_contain_text("Nova Rae - First Light.zip")  # (what was shown stays)
    zip_album(new, "Second Wind", "Nova Rae", SECOND_WIND, source="tone_12s.mp3")
    page.unroute("**/api/tools/add-music/info*")

    expect(waiting(page)).to_contain_text("Nova Rae - Second Wind.zip")  # (and the page goes on as soon as a look works)


def test_folders_of_songs_that_are_already_there_are_found_with_a_look_through_the_library(page, live) -> None:
    add_library(page, live)
    new = make_folder(page)
    make_track(new / "Ripped Album", "01 Tidal.mp3", "tone_12s.mp3", title="Tidal", artist="Wren Hollis", albumartist="Wren Hollis", album="Ripped Album", tracknumber=1)
    open_add_music(page)

    expect(page.get_by_role("heading", name="No zips waiting")).to_be_visible()
    expect(page.locator(".stat", has_text="folder already unpacked").locator("strong")).to_have_text("1")  # (no zips: the folder of songs that is there already is counted)
    expect(page.get_by_text("Songs that are already in it are found with a look through the library.")).to_be_visible()
    assert not [t for t in api(page, "/tracks?limit=100")["items"] if t["title"] == "Tidal"]

    page.get_by_role("button", name="Look for new songs").click()

    wait_until(page, "fetch('/api/tracks?limit=100').then(r => r.json()).then(d => d.items.some(t => t.title === 'Tidal'))", 60)


def test_with_more_than_one_library_folder_the_one_to_put_music_in_is_chosen(page, live, tmp_path) -> None:
    add_library(page, live)
    other = tmp_path / "second"
    make_track(other / "Somebody" / "Something", "01 Else.mp3", "tone_12s.mp3", title="Else", artist="Somebody", albumartist="Somebody", album="Something", tracknumber=1)
    api(page, "/library/roots", "POST", {"path": str(other)})
    wait_until(page, "fetch('/api/tracks?limit=100').then(r => r.json()).then(d => d.items.some(t => t.title === 'Else'))", 60)
    first = make_folder(page)
    open_add_music(page)

    choice = page.get_by_label("Library folder")
    expect(choice.locator("option")).to_have_count(2)
    expect(page.locator(".example-box code")).to_have_text(str(first))
    choice.select_option(index=1)
    expect(page.get_by_role("heading", name="There is no folder for new music yet")).to_be_visible()  # (the other one has none yet: each library folder has its own)
    page.get_by_role("button", name="Make the folder").click()
    expect(page.locator(".example-box code")).to_have_text(str(Path(api(page, "/tools/add-music/info", "GET")["roots"][1]["path"]) / "_new"))
    assert (Path(api(page, "/tools/add-music/info")["roots"][1]["path"]) / "_new").is_dir()

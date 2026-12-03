"""Files that cannot be played in the browser: the card on the tools page, the albums that have files with no audio, ticking them, the question, moving them to the trash, and what the page does at a phone's width."""

from __future__ import annotations

import re
import shutil
import threading
import time
from pathlib import Path

import pytest
from playwright.sync_api import expect

from musictoolkit.ingest import unplayable as ingest_unplayable
from tests.conftest import make_stub, make_track
from tests.e2e.conftest import add_library, api, wait_until
from tests.e2e.test_accessibility import settled, violations

expect.set_options(timeout=15_000)

OFF = re.compile(r"\boff\b")
SIZES = {"B": 1, "KB": 1024, "MB": 1024**2}


def shown_size(text: str) -> float:
    """What the page's way of writing a size (`1.5 KB`) says, in bytes."""
    number, unit = text.split()
    return float(number) * SIZES[unit]


def stubs(live) -> dict[str, Path]:
    """Added to the test library: Catherine Wheel's Adam and Eve as three files that are only tags (and a lyrics file that goes with the first), and an album of three songs of which only the second is
    only tags."""
    root, found = live.library, {}
    for number, title in enumerate(["Adam and Eve", "Phobia", "Delicious"], start=1):
        found[title] = make_stub(root / "Catherine Wheel" / "Adam and Eve", f"{number:02d} - {title}.mp3", title=title, artist="Catherine Wheel", album="Adam and Eve", track=number)
    (root / "Catherine Wheel" / "Adam and Eve" / "01 - Adam and Eve.lrc").write_text("[00:01.00]Adam\n", encoding="utf-8")
    for number, title in enumerate(["Salt", "Kelp", "Seaweed"], start=1):
        where = root / "Tide Pool" / "Half Album"
        if title == "Kelp":
            found[title] = make_stub(where, f"{number:02d} - {title}.mp3", title=title, artist="Tide Pool", album="Half Album", track=number)
        else:
            found[title] = make_track(where, f"{number:02d} - {title}.mp3", "tone_12s.mp3", title=title, artist="Tide Pool", albumartist="Tide Pool", album="Half Album", tracknumber=number)
    return found


def with_stubs(page, live) -> dict[str, Path]:
    files = stubs(live)
    add_library(page, live)
    return files


@pytest.fixture
def bin_folder(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Nothing goes to the real trash: 'moved to the trash' puts the file in a folder that a test can look in (the server of the test is in this process)."""
    folder = tmp_path / "bin"
    folder.mkdir()
    thrown: list[str] = []

    def to_trash(path: str) -> None:
        thrown.append(path)
        shutil.move(path, folder / f"{len(thrown)}-{Path(path).name}")

    monkeypatch.setattr("send2trash.send2trash", to_trash)
    return folder


def full_trash(monkeypatch: pytest.MonkeyPatch) -> None:
    """A trash that takes nothing."""

    def refuse(path: str) -> None:
        raise PermissionError("the trash is full")

    monkeypatch.setattr("send2trash.send2trash", refuse)


def hold_the_lane(live, kind: str) -> threading.Event:
    """A job of this kind that runs until the event is set: the page sees a job at work (the server of the test is in this process)."""
    gate = threading.Event()

    def wait(handle) -> None:
        gate.wait(timeout=60)

    live.ctx.jobs.submit(kind, "Reading the library", wait)
    return gate


def open_page(page) -> None:
    page.evaluate("location.hash = '#/tools/unplayable'")
    expect(page.get_by_role("heading", name="Files that cannot be played", level=1)).to_be_visible()


def cards(page):
    return page.locator(".fix-card")


def card(page, album: str):
    return page.locator(".fix-card", has=page.locator(".fix-title strong", has_text=album))


def tick(page, album: str) -> None:
    card(page, album).locator("input[type=checkbox]").check()


def move(page, files: int) -> None:
    page.get_by_role("button", name=f"Move {files} {'file' if files == 1 else 'files'} to the trash", exact=True).click()
    page.locator(".modal").get_by_role("button", name=f"Move {files} {'file' if files == 1 else 'files'}", exact=True).click()


def in_library(live, *titles: str) -> int:
    with live.ctx.db() as conn:
        return sum(conn.execute("SELECT COUNT(*) AS n FROM tracks WHERE title = ?", (title,)).fetchone()["n"] for title in titles)


# ============================================================================================================================== the tools page


def test_the_tools_page_has_a_card_that_says_how_many_files_have_no_audio_and_opens_the_page(page, live) -> None:
    with_stubs(page, live)

    page.evaluate("location.hash = '#/tools'")
    tool = page.locator(".tool-card", has_text="Files that cannot be played")

    expect(tool).to_be_visible()
    expect(tool.locator("h2")).to_have_text("Files that cannot be played")
    expect(tool.locator(".tool-status")).to_have_text("4 files with no audio, in 2 albums")
    tool.click()
    expect(page.get_by_role("heading", name="Files that cannot be played", level=1)).to_be_visible()


def test_the_card_says_that_every_file_has_audio_when_none_is_only_tags(page, live) -> None:
    add_library(page, live)

    page.evaluate("location.hash = '#/tools'")

    expect(page.locator(".tool-card", has_text="Files that cannot be played").locator(".tool-status")).to_have_text("Every file has audio")


# ============================================================================================================================== what is listed


def test_the_page_tells_how_many_files_and_albums_have_no_audio_and_the_room_they_take(page, live) -> None:
    files = with_stubs(page, live)

    open_page(page)

    stats = page.locator(".stat-row .stat")
    expect(stats).to_have_count(3)
    expect(stats.nth(0).locator("strong")).to_have_text("4")
    expect(stats.nth(0).locator("span")).to_have_text("files have no audio")
    expect(stats.nth(1).locator("strong")).to_have_text("2")
    expect(stats.nth(1).locator("span")).to_have_text("albums")
    expect(stats.nth(2).locator("span")).to_have_text("are taken by them")
    total = sum(files[title].stat().st_size for title in ("Adam and Eve", "Phobia", "Delicious", "Kelp"))
    assert abs(shown_size(stats.nth(2).locator("strong").inner_text()) - total) <= 52
    expect(page.locator(".fix-look")).to_have_text(f"4 files in 2 albums, {stats.nth(2).locator('strong').inner_text()} in all. They have tags but no audio, so they cannot be played.")


def test_an_album_is_a_card_with_its_files_and_a_whole_album_is_told_from_part_of_one(page, live) -> None:
    files = with_stubs(page, live)

    open_page(page)

    expect(cards(page)).to_have_count(2)
    wheel, half = cards(page).nth(0), cards(page).nth(1)
    expect(wheel.locator(".fix-title strong")).to_have_text("Adam and Eve")
    expect(wheel.locator(".fix-title .subtle")).to_have_text("· Catherine Wheel")
    expect(wheel.locator(".chip")).to_have_text("Whole album")
    expect(wheel.locator(".fix-says-one")).to_have_text("None of the 3 songs of this album can be played.")
    expect(wheel.locator(".fix-head .subtle").last).to_contain_text("3 files · ")
    expect(wheel.locator(".fix-row .fix-song")).to_have_text(["01 - Adam and Eve.mp3", "02 - Phobia.mp3", "03 - Delicious.mp3"])
    expect(wheel.locator(".fix-row").first.locator(".fix-change em")).to_have_text("Size")
    expect(half.locator(".fix-title strong")).to_have_text("Half Album")
    expect(half.locator(".chip")).to_have_text("Part of an album")
    expect(half.locator(".fix-says-one")).to_have_text("1 song of the 3 of this album cannot be played; the other 2 can.")
    expect(half.locator(".fix-row .fix-song")).to_have_text(["02 - Kelp.mp3"])
    expect(page.locator(".hint-card")).to_be_visible()
    expect(page.locator(".hint-card")).to_contain_text("A file that has audio in it and still does not play is not found here.")
    expect(page.locator(".hint-card").get_by_role("link", name="Add music")).to_have_attribute("href", "#/tools/add-music")
    expect(page.locator(".page-header")).to_contain_text("has nothing to play")
    expect(wheel.get_by_role("list", name="Files of Adam and Eve")).to_be_visible()
    expect(half.get_by_role("list", name="Files of Half Album")).to_be_visible()
    expect(wheel.locator(".chip")).to_have_class(re.compile(r"\bgood\b"))
    expect(half.locator(".chip")).to_have_class(re.compile(r"\bok\b"))
    assert abs(shown_size(wheel.locator(".fix-row .fix-change b").first.inner_text()) - files["Adam and Eve"].stat().st_size) <= 52


def test_the_files_of_an_album_that_are_not_listed_are_counted_and_still_moved(page, live, bin_folder) -> None:
    for number in range(1, 11):
        make_stub(live.library / "Big Stub" / "Ten Files", f"{number:02d} - Song {number}.mp3", title=f"Song {number}", artist="Big Stub", album="Ten Files", track=number)
    add_library(page, live)
    open_page(page)

    big = card(page, "Ten Files")

    expect(big.locator(".fix-row")).to_have_count(8)
    expect(big.locator(".fix-more")).to_have_text("and 2 more files")
    expect(big.locator(".fix-head .subtle").last).to_contain_text("10 files · ")
    tick(page, "Ten Files")
    move(page, 10)
    expect(page.get_by_text("Moved 10 files to the trash")).to_be_visible()
    assert len(list(bin_folder.iterdir())) == 10 and in_library(live, *[f"Song {n}" for n in range(1, 11)]) == 0


def test_more_albums_than_one_page_of_the_server_are_all_listed(page, live) -> None:
    for number in range(101):
        make_stub(live.library / f"Artist {number:03d}" / f"Album {number:03d}", "01 - Song.mp3", title=f"Song {number}", artist=f"Artist {number:03d}", album=f"Album {number:03d}", track=1)
    add_library(page, live)

    open_page(page)

    expect(cards(page)).to_have_count(101)
    expect(page.locator(".stat-row .stat").nth(1).locator("strong")).to_have_text("101")
    page.get_by_role("button", name="Tick all", exact=True).click()
    expect(page.locator(".fix-chosen")).to_have_text("101 albums ticked")
    expect(page.get_by_role("button", name="Move 101 files to the trash", exact=True)).to_be_enabled()


def test_a_library_where_every_file_has_audio_says_so(page, live) -> None:
    add_library(page, live)

    open_page(page)

    expect(page.get_by_role("heading", name="Every file has audio in it")).to_be_visible()
    expect(cards(page)).to_have_count(0)
    expect(page.locator(".stat-row .stat").nth(0).locator("strong")).to_have_text("0")
    expect(page.get_by_role("button", name="Tick all")).to_have_count(0)


# ============================================================================================================================== choosing


def test_no_album_is_ticked_at_first_and_nothing_can_be_moved_until_one_is(page, live) -> None:
    with_stubs(page, live)

    open_page(page)

    expect(page.locator(".fix-chosen")).to_have_text("No album is ticked")
    expect(page.get_by_role("button", name="Move 0 files to the trash", exact=True)).to_be_disabled()
    for box in page.locator(".fix-card input[type=checkbox]").all():
        expect(box).not_to_be_checked()
    expect(cards(page).nth(0)).to_have_class(OFF)


def test_ticking_albums_changes_what_the_button_moves_and_all_can_be_ticked_and_unticked_at_once(page, live) -> None:
    with_stubs(page, live)
    open_page(page)

    tick(page, "Adam and Eve")
    expect(page.locator(".fix-chosen")).to_have_text("1 album ticked")
    expect(page.get_by_role("button", name="Move 3 files to the trash", exact=True)).to_be_enabled()
    expect(card(page, "Adam and Eve")).not_to_have_class(OFF)
    tick(page, "Half Album")
    expect(page.locator(".fix-chosen")).to_have_text("2 albums ticked")
    expect(page.get_by_role("button", name="Move 4 files to the trash", exact=True)).to_be_enabled()
    page.get_by_role("button", name="Untick all", exact=True).click()
    expect(page.locator(".fix-chosen")).to_have_text("No album is ticked")
    expect(page.get_by_role("button", name="Move 0 files to the trash", exact=True)).to_be_disabled()
    page.get_by_role("button", name="Tick all", exact=True).click()
    expect(page.locator(".fix-chosen")).to_have_text("2 albums ticked")
    card(page, "Half Album").locator("input[type=checkbox]").uncheck()
    expect(page.get_by_role("button", name="Move 3 files to the trash", exact=True)).to_be_enabled()


# ============================================================================================================================== moving them


def test_the_question_before_a_move_says_where_the_files_go_and_a_no_moves_nothing(page, live, bin_folder) -> None:
    files = with_stubs(page, live)
    open_page(page)
    tick(page, "Adam and Eve")

    page.get_by_role("button", name="Move 3 files to the trash", exact=True).click()

    modal = page.locator(".modal")
    expect(modal.get_by_role("heading", name="Move 3 files to the trash?")).to_be_visible()
    expect(modal).to_contain_text("3 files of 1 album are moved to the trash (the Recycle Bin of a computer, the trash of the drive on a server), and the songs are taken out of your library.")
    expect(modal).to_contain_text("They have tags and no audio: there is no music in them to lose. Until the trash is emptied you can still get them back from it.")
    modal.get_by_role("button", name="Cancel").click()
    expect(modal).to_have_count(0)
    assert all(path.exists() for path in files.values()) and list(bin_folder.iterdir()) == []
    assert in_library(live, "Phobia") == 1
    expect(cards(page)).to_have_count(2)


def test_the_ticked_album_goes_to_the_trash_its_songs_leave_the_library_and_the_rest_stays(page, live, bin_folder) -> None:
    files = with_stubs(page, live)
    open_page(page)
    tick(page, "Adam and Eve")

    move(page, 3)

    expect(page.locator(".toast.success", has_text="Moved 3 files to the trash (")).to_be_visible()
    expect(cards(page)).to_have_count(1)
    expect(card(page, "Half Album")).to_be_visible()
    expect(page.locator(".stat-row .stat").nth(0).locator("strong")).to_have_text("1")
    expect(page.locator(".stat-row .stat").nth(0).locator("span")).to_have_text("file has no audio")
    expect(page.locator(".stat-row .stat").nth(1).locator("span")).to_have_text("album")
    expect(page.locator(".stat-row .stat").nth(2).locator("span")).to_have_text("is taken by it")
    expect(page.locator(".fix-left")).to_have_count(0)
    gone = [files[title] for title in ("Adam and Eve", "Phobia", "Delicious")]
    assert not any(path.exists() for path in gone) and files["Kelp"].exists() and files["Salt"].exists()
    assert sorted(path.name.split("-", 1)[1].strip() for path in bin_folder.iterdir()) == ["01 - Adam and Eve.lrc", "01 - Adam and Eve.mp3", "02 - Phobia.mp3", "03 - Delicious.mp3"]
    assert not (live.library / "Catherine Wheel").exists(), "the folders that the files left empty are tidied away"
    assert in_library(live, "Adam and Eve", "Phobia", "Delicious") == 0 and in_library(live, "Kelp", "Salt", "Seaweed") == 3
    expect(page.locator(".fix-chosen")).to_have_text("No album is ticked")


def test_the_task_list_says_what_was_moved(page, live, bin_folder) -> None:
    with_stubs(page, live)
    open_page(page)
    tick(page, "Adam and Eve")
    move(page, 3)
    expect(page.get_by_text("Moved 3 files to the trash (")).to_be_visible()

    page.get_by_role("button", name="Background tasks").click()

    task = page.locator(".tasks-popover .task", has_text="Moving 3 files to the trash")
    expect(task).to_contain_text("3 files moved to the trash · ")
    jobs = [job for job in api(page, "/jobs")["jobs"] if job["kind"] == "unplayable-trash"]
    assert [(job["title"], job["status"]) for job in jobs] == [("Moving 3 files to the trash", "done")]


def test_the_tools_page_card_follows_what_was_moved(page, live, bin_folder) -> None:
    with_stubs(page, live)
    open_page(page)
    tick(page, "Adam and Eve")
    move(page, 3)
    expect(page.get_by_text("Moved 3 files to the trash (")).to_be_visible()

    page.evaluate("location.hash = '#/tools'")

    expect(page.locator(".tool-card", has_text="Files that cannot be played").locator(".tool-status")).to_have_text("1 file with no audio, in 1 album")


def test_a_file_that_cannot_be_moved_is_left_and_told_with_the_reason(page, live, monkeypatch: pytest.MonkeyPatch) -> None:
    files = with_stubs(page, live)
    full_trash(monkeypatch)
    open_page(page)
    tick(page, "Half Album")

    move(page, 1)

    expect(page.locator(".toast.info", has_text="Nothing was moved. 1 file could not be moved and was left where it was.")).to_be_visible()
    expect(page.locator(".fix-left summary")).to_have_text("Left where they were (1)")
    expect(page.locator(".fix-left li")).to_have_text("02 - Kelp.mp3: Could not move it to the trash (the trash is full)")
    expect(page.locator(".fix-left li")).to_be_visible()
    assert files["Kelp"].exists() and in_library(live, "Kelp") == 1
    expect(card(page, "Half Album")).to_be_visible()
    expect(page.locator(".fix-chosen")).to_have_text("No album is ticked")


def test_a_song_that_was_given_audio_after_the_page_was_drawn_is_left_alone(page, live, bin_folder) -> None:
    files = with_stubs(page, live)
    open_page(page)
    tick(page, "Half Album")
    shutil.copy(live.library / "Tide Pool" / "Half Album" / "03 - Seaweed.mp3", files["Kelp"])  # (the file was downloaded again, with its music, in the meantime)

    move(page, 1)

    expect(page.get_by_text("Nothing was moved. 1 file could not be moved and was left where it was.")).to_be_visible()
    expect(page.locator(".fix-left li")).to_have_text("02 - Kelp.mp3: This file has audio in it now, so it was left alone")
    assert files["Kelp"].exists() and list(bin_folder.iterdir()) == []


def test_a_move_is_refused_while_the_library_is_being_scanned(page, live, bin_folder) -> None:
    with_stubs(page, live)
    open_page(page)
    tick(page, "Adam and Eve")
    live.ctx.jobs.is_busy = lambda kind=None: kind == "scan"  # (a scan that is running: the server refuses)
    page.allowed_statuses.add(409)

    page.get_by_role("button", name="Move 3 files to the trash", exact=True).click()
    page.locator(".modal").get_by_role("button", name="Move 3 files", exact=True).click()

    expect(page.get_by_text("The library is being read or written to. Try again when that is done.")).to_be_visible()
    assert list(bin_folder.iterdir()) == []


def test_albums_of_one_name_by_different_artists_are_ticked_one_at_a_time(page, live) -> None:
    for artist in ("Alpha", "Beta"):
        make_stub(live.library / artist / "Greatest Hits", "01 - Hit.mp3", title="Hit", artist=artist, album="Greatest Hits", track=1)
    add_library(page, live)
    open_page(page)
    alpha, beta = (page.locator(".fix-card").filter(has_text=f"· {artist}") for artist in ("Alpha", "Beta"))

    alpha.locator("input[type=checkbox]").check()

    expect(page.locator(".fix-chosen")).to_have_text("1 album ticked")
    expect(beta.locator("input[type=checkbox]")).not_to_be_checked()
    expect(page.get_by_role("button", name="Move 1 file to the trash", exact=True)).to_be_enabled()


def test_a_move_that_is_running_is_shown_the_buttons_wait_and_it_can_be_stopped(page, live, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    for number in range(1, 11):
        make_stub(live.library / "Big Stub" / "Ten Files", f"{number:02d} - Song {number}.mp3", title=f"Song {number}", artist="Big Stub", album="Ten Files", track=number)
    add_library(page, live)
    open_page(page)
    gate, thrown, folder = threading.Event(), [], tmp_path / "bin"
    folder.mkdir()

    def slow(path: str) -> None:
        thrown.append(path)
        if len(thrown) == 3:  # (the third file waits until the test lets it go)
            gate.wait(timeout=30)
        shutil.move(path, folder / f"{len(thrown)}-{Path(path).name}")

    monkeypatch.setattr("send2trash.send2trash", slow)
    tick(page, "Ten Files")
    try:
        move(page, 10)
        deadline = time.time() + 20
        while len(thrown) < 3 and time.time() < deadline:
            time.sleep(0.05)
        assert len(thrown) == 3

        banner = page.locator("#main .job-banner")
        expect(banner).to_contain_text("Moving 10 files to the trash · 20%")
        expect(banner.locator(".subtle")).to_have_text("2 of 10 files")
        for name in ("Tick all", "Untick all", "Move 10 files to the trash"):
            expect(page.get_by_role("button", name=name, exact=True)).to_be_disabled()
        banner.get_by_role("button", name="Cancel").click()
        wait_until(page, "fetch('/api/jobs').then((r) => r.json()).then((d) => d.jobs.some((j) => j.kind === 'unplayable-trash' && j.cancel_requested))", 10)
    finally:
        gate.set()

    expect(page.locator(".toast.info", has_text="Stopped. Files that were already moved are in the trash.")).to_be_visible()
    expect(page.locator("#main .job-banner")).to_have_count(0)
    expect(card(page, "Ten Files").locator(".fix-head .subtle").last).to_contain_text("7 files · ")
    assert len(thrown) == 3 and in_library(live, *[f"Song {n}" for n in range(1, 11)]) == 7
    expect(page.locator(".fix-chosen")).to_have_text("No album is ticked")
    expect(page.get_by_role("button", name="Tick all", exact=True)).to_be_enabled()


def test_a_scan_that_finishes_while_the_page_is_open_adds_what_it_found_and_says_nothing_of_the_trash(page, live) -> None:
    with_stubs(page, live)
    open_page(page)
    tick(page, "Adam and Eve")
    expect(cards(page)).to_have_count(2)
    make_stub(live.library / "New Artist" / "New Album", "01 - Fresh.mp3", title="Fresh", artist="New Artist", album="New Album", track=1)

    job = api(page, "/library/scan", "POST", {})["job"]
    wait_until(page, f"fetch('/api/jobs/{job['id']}').then((r) => r.json()).then((j) => j.status === 'done')", 60)

    expect(page.get_by_text("Library updated: 1 added")).to_be_visible()
    expect(cards(page)).to_have_count(3)
    expect(card(page, "New Album")).to_be_visible()
    expect(page.get_by_text("Nothing was moved")).to_have_count(0)
    expect(page.locator(".fix-chosen")).to_have_text("1 album ticked")  # (what was ticked stays ticked: a scan did not move anything)


def test_a_page_that_cannot_be_drawn_says_why(page, live, monkeypatch: pytest.MonkeyPatch) -> None:
    with_stubs(page, live)

    def broken(conn):
        raise RuntimeError("the library cannot be read")

    monkeypatch.setattr(ingest_unplayable, "summary", broken)
    page.allowed_statuses.add(500)

    page.evaluate("location.hash = '#/tools/unplayable'")

    expect(page.get_by_role("heading", name="Files that cannot be played", level=1)).to_be_visible()
    expect(page.get_by_text("RuntimeError: the library cannot be read")).to_be_visible()
    expect(cards(page)).to_have_count(0)


def test_a_move_that_fails_part_way_still_shows_what_was_moved(page, live, bin_folder, monkeypatch: pytest.MonkeyPatch) -> None:
    with_stubs(page, live)
    expect(page.locator(".toast", has_text="Library updated")).to_be_visible()  # (the page has been told that the scan is over: only the failed move can make it look again)
    open_page(page)
    tick(page, "Adam and Eve")

    def broken(*args, **kwargs):
        raise RuntimeError("the disk went away")

    monkeypatch.setattr(ingest_unplayable.moves, "prune_empty_folders", broken)
    move(page, 3)

    expect(page.get_by_text("Moving 3 files to the trash failed: RuntimeError: the disk went away")).to_be_visible()
    expect(cards(page)).to_have_count(1)  # (the songs that were moved are not in the library: the page asks again, and the album is gone)
    expect(page.locator(".stat-row .stat").nth(0).locator("strong")).to_have_text("1")
    expect(card(page, "Half Album")).to_be_visible()
    expect(page.locator(".fix-chosen")).to_have_text("No album is ticked")
    expect(page.locator("#main .job-banner")).to_have_count(0)
    assert in_library(live, "Adam and Eve", "Phobia", "Delicious") == 0 and len(list(bin_folder.iterdir())) == 4


def test_more_files_left_than_are_listed_are_counted(page, live, monkeypatch: pytest.MonkeyPatch) -> None:
    for number in range(1, 22):
        make_stub(live.library / "Stuck Stub" / "Stuck", f"{number:02d} - Song {number}.mp3", title=f"Song {number}", artist="Stuck Stub", album="Stuck", track=number)
    add_library(page, live)
    full_trash(monkeypatch)
    open_page(page)
    tick(page, "Stuck")

    move(page, 21)

    expect(page.locator(".fix-left summary")).to_have_text("Left where they were (21)")
    expect(page.locator(".fix-left li")).to_have_count(21)
    expect(page.locator(".fix-left li").last).to_have_text("and 1 more file")


def test_nothing_can_be_moved_while_the_library_is_being_scanned(page, live) -> None:
    with_stubs(page, live)
    open_page(page)
    tick(page, "Adam and Eve")
    expect(page.get_by_role("button", name="Move 3 files to the trash", exact=True)).to_be_enabled()

    gate = hold_the_lane(live, "scan")
    try:
        expect(page.get_by_role("button", name="Move 3 files to the trash", exact=True)).to_be_disabled()
        expect(page.get_by_role("button", name="Tick all", exact=True)).to_be_disabled()
        expect(page.get_by_role("button", name="Untick all", exact=True)).to_be_disabled()
    finally:
        gate.set()

    expect(page.get_by_role("button", name="Move 3 files to the trash", exact=True)).to_be_enabled()


# ============================================================================================================================== a phone and axe


def test_the_page_does_not_run_over_the_edge_of_a_phone(phone, live) -> None:
    with_stubs(phone, live)
    open_page(phone)
    wait_until(phone, "document.querySelectorAll('.fix-card').length === 2")

    assert phone.evaluate("document.documentElement.scrollWidth <= window.innerWidth + 1")
    for box in phone.locator(".fix-card").all():
        edge = box.bounding_box()
        assert edge is not None and edge["x"] >= 0 and edge["x"] + edge["width"] <= 391
    expect(phone.get_by_role("button", name="Move 0 files to the trash")).to_be_visible()


def test_a_long_album_name_and_file_name_stay_inside_the_card_on_a_phone(phone, live) -> None:
    long = "A Very Long Album Name That Goes On And On And On And Does Not Fit"
    make_stub(live.library / "Some Artist With A Long Name" / long, "01 - A Title That Is Also Very Long And Does Not Fit On One Line Of A Phone.mp3", title="A Title", artist="Some Artist With A Long Name", album=long)
    with_stubs(phone, live)
    open_page(phone)
    wait_until(phone, "document.querySelectorAll('.fix-card').length === 3")

    assert phone.evaluate("document.documentElement.scrollWidth <= window.innerWidth + 1")
    head = card(phone, long).locator(".fix-head")
    box, name = head.locator("input[type=checkbox]").bounding_box(), head.locator(".fix-title").bounding_box()
    assert box is not None and name is not None and box["x"] < name["x"]
    assert name["y"] < box["y"] + box["height"] and box["y"] < name["y"] + name["height"]  # (one row: the box is not left alone above the name)


def test_the_bar_that_stays_on_the_screen_is_one_row_on_a_phone(phone, live) -> None:
    with_stubs(phone, live)
    open_page(phone)
    wait_until(phone, "document.querySelectorAll('.fix-card').length === 2")
    tick(phone, "Adam and Eve")

    phone.add_style_tag(content="html, body, button { font-family: 'DejaVu Sans', sans-serif !important; }")  # (a wide font: what a phone, or a machine with few fonts, falls back to; the bar has to stay one row in it)
    bar = phone.locator(".fix-bar")
    box = bar.bounding_box()
    assert box is not None and box["height"] < 80
    label, button = bar.locator(".fix-chosen").bounding_box(), bar.get_by_role("button").bounding_box()
    assert label is not None and button is not None and abs((label["y"] + label["height"] / 2) - (button["y"] + button["height"] / 2)) < 6, "the label and the button are on one row"
    assert button["x"] + button["width"] <= 16 + 358 + 1, "and the button does not run over the edge"
    expect(bar.locator(".fix-chosen")).to_have_text("1 album ticked")
    expect(bar.get_by_role("button")).to_have_text(["Move 3 files to the trash"])
    assert phone.evaluate("getComputedStyle(document.querySelector('.fix-bar')).position") == "sticky"


@pytest.mark.parametrize("theme", ["dark", "light"])
@pytest.mark.parametrize("state", ["found", "ticked", "nothing", "left-alone"])
def test_every_state_of_the_page_passes_axe_in_both_themes(page, live, state: str, theme: str, monkeypatch: pytest.MonkeyPatch) -> None:
    page.emulate_media(reduced_motion="reduce")
    if state == "nothing":
        add_library(page, live)
    else:
        with_stubs(page, live)
    page.evaluate("(theme) => import('/static/js/state.js').then((s) => s.setTheme(theme))", theme)
    open_page(page)
    if state == "ticked":
        tick(page, "Adam and Eve")
    if state == "left-alone":
        full_trash(monkeypatch)
        tick(page, "Half Album")
        move(page, 1)
        expect(page.locator(".fix-left li")).to_have_count(1)
    settled(page)

    assert violations(page) == []

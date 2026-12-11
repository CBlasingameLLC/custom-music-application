"""Fill in from file names in the browser: the card on the tools page, a look, the folders with what will be written, writing what is ticked, undo, and what the page does at a phone's width."""

from __future__ import annotations

import re
import threading
from pathlib import Path

import mutagen
import pytest
from playwright.sync_api import expect

from musictoolkit.ingest import namefill
from tests.conftest import make_stub, make_track
from tests.e2e.conftest import Kept, add_library, api, wait_until
from tests.e2e.test_accessibility import settled, violations

expect.set_options(timeout=15_000)


def tags_of(path: Path) -> dict:
    tags = mutagen.File(path, easy=True).tags or {}
    return {key: tags[key][0] for key in tags.keys()}


def blanks(live) -> dict[str, Path]:
    """Added to the test library (nine songs that are tagged and filed Artist/Album): three more of those, so that the folders are known to be the albums; an album and a folder of Artist - Title
    names that have no tags at all; and a name that says nothing."""
    root, found = live.library, {}
    for number in range(1, 4):
        found[f"Extra {number}"] = make_track(root / "Extra Artist" / "Extra Album", f"{number:02d} - Extra {number}.mp3", title=f"Extra {number}", artist="Extra Artist", album="Extra Album", tracknumber=number)
    for number, title in enumerate(["In the Flesh", "The Thin Ice", "Another Brick in the Wall"], start=1):
        found[title] = make_track(root / "Pink Floyd" / "The Wall", f"{number:02d} - {title}.mp3")
    for name in ("Queen - Bohemian Rhapsody", "Aurora Vale - Tune 9", "Some Unknown - Thing"):
        found[name] = make_track(root / "Downloads" / "Mix", f"{name}.mp3")
    found["Track 01"] = make_track(root / "Misc Tapes" / "Tape 1", "Track 01.mp3")
    return found


def with_blanks(page, live) -> dict[str, Path]:
    files = blanks(live)
    add_library(page, live)
    return files


def hold_the_lane(live) -> threading.Event:
    """A tag job that runs until the event is set: the page sees a job at work (the server of the test is in this process)."""
    gate = threading.Event()

    def wait(handle) -> None:
        gate.wait(timeout=60)

    live.ctx.jobs.submit("tags", "Saving tags for 1 song", wait)
    return gate


def open_page(page) -> None:
    page.evaluate("location.hash = '#/tools/names'")
    expect(page.get_by_role("heading", name="Fill in from file names", level=1)).to_be_visible()


def look(page) -> None:
    page.get_by_role("button", name="Read the file names").click()
    expect(page.locator(".fix-look")).to_be_visible()


def cards(page):
    return page.locator(".fix-card")


def card(page, folder: str, kind: str):
    return page.locator(".fix-card", has=page.locator(".fix-title strong", has_text=folder)).filter(has=page.locator(".chip", has_text=kind))


def write(page, songs: int) -> None:
    page.get_by_role("button", name=f"Write to {songs} songs").click()
    page.locator(".modal").get_by_role("button", name=f"Write to {songs} songs").click()


# ============================================================================================================================== the tools page


def test_the_tools_page_has_a_card_that_says_how_many_songs_have_no_title_and_opens_the_page(page, live) -> None:
    with_blanks(page, live)

    page.evaluate("location.hash = '#/tools'")
    tool = page.locator(".tool-card", has_text="Fill in from file names")

    expect(tool).to_be_visible()
    expect(tool.locator("h2")).to_have_text("Fill in from file names")
    expect(tool.locator(".tool-status")).to_have_text("7 songs with no title")
    tool.click()
    expect(page.get_by_role("heading", name="Fill in from file names", level=1)).to_be_visible()


def test_the_page_tells_how_many_songs_have_no_title_number_artist_or_album(page, live) -> None:
    with_blanks(page, live)

    open_page(page)

    stats = page.locator(".stat-row .stat")
    expect(stats).to_have_count(4)
    for number, what in enumerate(["songs have no title", "songs have no track number", "songs have no artist", "songs have no album"]):
        expect(stats.nth(number).locator("strong")).to_have_text("7")
        expect(stats.nth(number).locator("span")).to_have_text(what)
    expect(cards(page)).to_have_count(0)


def test_the_card_on_the_tools_page_says_what_a_look_found(page, live) -> None:
    with_blanks(page, live)
    open_page(page)
    look(page)

    page.evaluate("location.hash = '#/tools'")

    expect(page.locator(".tool-card", has_text="Fill in from file names").locator(".tool-status")).to_have_text("6 folders to fill in")


# ============================================================================================================================== a look


def test_a_look_shows_each_folder_with_what_will_be_written_and_the_guesses_unticked(page, live) -> None:
    with_blanks(page, live)
    open_page(page)

    expect(page.get_by_role("button", name="Read the file names")).to_be_enabled()
    look(page)

    expect(page.get_by_role("button", name="Read the file names")).to_have_count(0)
    expect(page.get_by_role("button", name="Look again")).to_be_enabled()
    expect(page.locator(".fix-look")).to_have_text("7 songs would be written to, in 6 folders: 6 titles, 3 track numbers, 7 artists, 7 albums.")
    expect(cards(page)).to_have_count(6)
    wall = card(page, "Pink Floyd / The Wall", "Titles")
    expect(wall.locator("input[type=checkbox]")).to_be_checked()
    expect(wall).to_contain_text("All 3 songs written to")
    expect(wall.locator(".fix-says li")).to_have_text([
        "A title from the name of the file is written to 3 songs.", "A track number from the name of the file is written to 3 songs.", "The album from the name of the folder is written to 3 songs.",
    ])
    rows = wall.locator(".fix-row")
    expect(rows).to_have_count(3)
    expect(rows.nth(0).locator(".fix-song")).to_have_text("01 - In the Flesh.mp3")
    expect(rows.nth(0).locator(".fix-change")).to_have_text(["TitleIn the Flesh", "Track1", "AlbumThe Wall"])
    expect(wall.locator(".fix-from")).to_have_text(str(live.library / "Pink Floyd" / "The Wall"))
    expect(wall.locator(".chip")).to_have_class(re.compile(r"\bgood\b"))
    guess = card(page, "Pink Floyd / The Wall", "Guesses")
    expect(guess.locator(".chip")).to_have_class(re.compile(r"\bok\b"))
    expect(guess.locator("input[type=checkbox]")).not_to_be_checked()
    expect(guess).to_have_class("fix-card off")
    expect(guess.locator(".fix-says li")).to_have_text(["A guess at the artist from the name of the folder or file is written to 3 songs."])
    expect(page.locator(".fix-chosen")).to_have_text("3 folders ticked")
    expect(page.get_by_role("button", name="Write to 7 songs", exact=True)).to_be_enabled()
    expect(page.locator(".hint-card")).to_contain_text("Your library is filed by album (12 of 12 songs that have an album are in a folder of that name)")


def test_an_artist_the_library_has_is_written_with_the_title_and_one_it_does_not_is_a_guess(page, live) -> None:
    with_blanks(page, live)
    open_page(page)
    look(page)

    mix = card(page, "Downloads / Mix", "Titles")
    expect(mix.locator(".fix-says li")).to_have_text([
        "A title from the name of the file is written to 3 songs.", "The artist from the name of the files is written to 1 song.", "The album from the name of the folder is written to 3 songs.",
    ])
    expect(mix.locator(".fix-row", has_text="Aurora Vale - Tune 9.mp3").locator(".fix-change")).to_have_text(["TitleTune 9", "ArtistAurora Vale", "AlbumMix"])
    expect(card(page, "Downloads / Mix", "Guesses").locator(".fix-row .fix-change")).to_have_text(["ArtistQueen", "ArtistSome Unknown"])


def test_the_kinds_can_be_shown_one_at_a_time_and_each_kind_says_what_it_is(page, live) -> None:
    with_blanks(page, live)
    open_page(page)
    look(page)

    chips = page.locator(".chip-row[aria-label='Which folders'] button")
    expect(chips).to_have_text(["All 6", "Titles 2", "Numbers, albums and artists 1", "Guesses 3"])
    chips.nth(3).click()

    expect(cards(page)).to_have_count(3)
    expect(chips.nth(3)).to_have_attribute("aria-pressed", "true")
    expect(page.locator(".dup-help")).to_contain_text("These are guesses, so they start unticked.")
    chips.nth(0).click()
    expect(cards(page)).to_have_count(6)
    expect(page.locator(".dup-help")).to_have_count(0)


def test_ticking_a_folder_and_a_kind_changes_what_is_written_and_a_song_in_two_folders_is_counted_once(page, live) -> None:
    with_blanks(page, live)
    open_page(page)
    look(page)
    wall_guess = card(page, "Pink Floyd / The Wall", "Guesses").locator("input[type=checkbox]")

    wall_guess.check()
    expect(page.get_by_role("button", name="Write to 7 songs", exact=True)).to_be_enabled()
    expect(page.locator(".fix-chosen")).to_have_text("4 folders ticked")
    card(page, "Pink Floyd / The Wall", "Titles").locator("input[type=checkbox]").uncheck()
    expect(page.locator(".fix-chosen")).to_have_text("3 folders ticked")
    expect(page.get_by_role("button", name="Write to 7 songs", exact=True)).to_be_enabled()  # (the three songs of the album are still written to: with their artist, and nothing else)
    page.get_by_role("button", name="Tick all", exact=True).click()
    expect(page.locator(".fix-chosen")).to_have_text("6 folders ticked")
    expect(page.get_by_role("button", name="Write to 7 songs", exact=True)).to_be_enabled()
    page.get_by_role("button", name="Untick all", exact=True).click()
    expect(page.locator(".fix-chosen")).to_have_text("No folder is ticked")
    expect(page.get_by_role("button", name="Write to 0 songs")).to_be_disabled()


def test_all_of_a_kind_can_be_ticked_and_unticked_at_once(page, live) -> None:
    with_blanks(page, live)
    open_page(page)
    look(page)
    page.locator(".chip-row[aria-label='Which folders'] button").nth(3).click()

    page.get_by_role("button", name="Tick all of this kind", exact=True).click()
    expect(page.locator(".fix-chosen")).to_have_text("6 folders ticked")
    page.get_by_role("button", name="Untick all of this kind", exact=True).click()

    expect(page.locator(".fix-chosen")).to_have_text("3 folders ticked")


def test_a_look_that_finds_nothing_says_so(page, live) -> None:
    add_library(page, live)
    open_page(page)

    look(page)

    expect(page.get_by_role("heading", name="Nothing is blank that the names can fill in")).to_be_visible()
    expect(page.locator(".fix-look")).to_have_text("Nothing is blank that the names of your files and folders can fill in.")


def test_what_was_left_alone_is_listed_with_the_reason(page, live) -> None:
    with_blanks(page, live)
    open_page(page)
    look(page)

    page.locator(".fix-left summary").click()

    expect(page.locator(".fix-left summary")).to_have_text("Left alone (1)")
    expect(page.locator(".fix-left li")).to_have_text("Misc Tapes / Tape 1 1 song: the file names say no title: they are only numbers, or words like Track 01 or Untitled.")


def test_a_long_list_is_shown_a_page_at_a_time(page, live) -> None:
    for folder in range(21):
        make_track(live.library / f"Folder {folder:02d}", "01 - Tune.mp3")
    add_library(page, live)
    open_page(page)
    look(page)
    page.locator(".chip-row[aria-label='Which folders'] button").nth(1).click()

    expect(cards(page)).to_have_count(20)
    page.get_by_role("button", name="Show more (1 left)").click()

    expect(cards(page)).to_have_count(21)
    expect(page.get_by_role("button", name="Show more")).to_have_count(0)


def test_songs_in_a_format_that_cannot_be_written_are_told(page, live) -> None:
    files = blanks(live)
    (live.library / "Pink Floyd" / "The Wall" / "04 - Hey You.wma").write_bytes(files["In the Flesh"].read_bytes())
    add_library(page, live)
    open_page(page)

    look(page)

    expect(page.get_by_text("1 song is in a format whose tags cannot be written, so it stays as it is.")).to_be_visible()


def test_the_songs_of_a_folder_that_are_not_listed_are_counted(page, live) -> None:
    for number in range(1, 9):
        make_track(live.library / "Long Artist" / "Long Album", f"{number:02d} - Tune {number}.mp3")
    add_library(page, live)
    open_page(page)
    look(page)

    long = card(page, "Long Artist / Long Album", "Titles")

    expect(long.locator(".fix-row")).to_have_count(6)
    expect(long.locator(".fix-more")).to_have_text("and 2 more songs")
    expect(long).to_contain_text("All 8 songs written to")


def test_a_kind_that_no_folder_has_has_no_chip(page, live) -> None:
    for number in range(1, 4):  # (three more songs that are tagged and filed Artist/Album, so that the folders are known to be the albums: the album of a folder is then sure)
        make_track(live.library / "Extra Artist" / "Extra Album", f"{number:02d} - Extra {number}.mp3", title=f"Extra {number}", artist="Extra Artist", album="Extra Album", tracknumber=number)
    for number, title in enumerate(["In the Flesh", "The Thin Ice", "Another Brick in the Wall"], start=1):
        make_track(live.library / "Pink Floyd" / "The Wall", f"{number:02d} - {title}.mp3", artist="Pink Floyd")
    add_library(page, live)
    open_page(page)

    look(page)

    expect(page.locator(".chip-row[aria-label='Which folders'] button")).to_have_text(["All 1", "Titles 1"])


def test_all_of_a_kind_that_is_ticked_at_once_leaves_the_other_kinds_as_they_are(page, live) -> None:
    with_blanks(page, live)
    open_page(page)
    look(page)
    page.locator(".chip-row[aria-label='Which folders'] button").nth(1).click()  # (the titles: ticked already; the guesses are not)

    page.get_by_role("button", name="Tick all of this kind", exact=True).click()

    expect(page.locator(".fix-chosen")).to_have_text("3 folders ticked")
    page.locator(".chip-row[aria-label='Which folders'] button").nth(0).click()
    expect(page.locator(".fix-chosen")).to_have_text("3 folders ticked")


def test_a_new_look_shows_all_the_kinds_again(page, live) -> None:
    with_blanks(page, live)
    open_page(page)
    look(page)
    chips = page.locator(".chip-row[aria-label='Which folders'] button")
    chips.nth(3).click()
    expect(cards(page)).to_have_count(3)

    page.get_by_role("button", name="Look again").click()

    expect(chips.nth(0)).to_have_attribute("aria-pressed", "true")
    expect(cards(page)).to_have_count(6)
    expect(page.locator(".dup-help")).to_have_count(0)


def test_the_list_of_what_was_left_alone_is_asked_for_once(page, live) -> None:
    with_blanks(page, live)
    open_page(page)
    look(page)
    asked: list[str] = []
    page.on("request", lambda request: asked.append(request.url) if "/tools/names/left/" in request.url else None)

    for _ in range(3):
        page.locator(".fix-left summary").click()
        page.wait_for_timeout(300)

    assert len(asked) == 1, asked
    expect(page.locator(".fix-left li")).to_have_count(1)


def test_a_look_cannot_be_asked_for_before_there_is_a_folder(page, live) -> None:
    open_page(page)

    expect(page.get_by_role("button", name="Read the file names")).to_be_disabled()
    expect(page.get_by_role("heading", name="No music folder yet")).to_be_visible()


def test_a_look_and_an_undo_wait_while_a_job_is_at_work(page, live) -> None:
    with_blanks(page, live)
    open_page(page)
    look(page)
    write(page, 7)
    expect(page.get_by_text("Updated tags on 7 songs")).to_be_visible()
    expect(cards(page)).to_have_count(3)
    expect(page.locator(".batch-row")).to_have_count(1)

    gate = hold_the_lane(live)
    try:
        expect(page.get_by_role("button", name="Look again")).to_be_disabled()
        expect(page.locator(".batch-row").get_by_role("button", name="Undo")).to_be_disabled()
        expect(page.get_by_role("button", name="Tick all", exact=True)).to_be_disabled()
    finally:
        gate.set()

    expect(page.get_by_role("button", name="Look again")).to_be_enabled()
    expect(page.locator(".batch-row").get_by_role("button", name="Undo")).to_be_enabled()


def test_a_tag_edit_from_somewhere_else_does_not_start_a_new_look(page, live) -> None:
    with_blanks(page, live)
    open_page(page)
    asked: list[str] = []
    page.on("request", lambda request: asked.append(request.url) if request.url.endswith("/api/tools/names/scan") else None)
    look(page)
    song = api(page, "/tracks?limit=1")["items"][0]["id"]

    job = api(page, "/tags/edit", "POST", {"ids": [song], "changes": {"genre": "Rock"}})["job"]
    wait_until(page, f"fetch('/api/jobs/{job['id']}').then((r) => r.json()).then((j) => j.status === 'done')", 30)
    page.wait_for_timeout(5000)  # (the page asks which jobs are done every four seconds when none is running)

    assert len(asked) == 1, asked
    expect(cards(page)).to_have_count(6)


# ============================================================================================================================== a look that is replaced while it is being asked about


def forget_the_downloads(live) -> int:
    """Something happens to the library between two looks: the three songs that are named Artist - Title are gone, so that the second look finds fewer folders than the first. Says how many it finds."""
    with live.ctx.db() as conn:
        conn.execute("DELETE FROM tracks WHERE file_path LIKE '%Downloads%'")
        conn.commit()
        return len(namefill.analyze(namefill.load(conn), [str(root) for root in live.ctx.config.library.roots]).fixes)


def all_chip(page):
    return page.locator(".chip-row[aria-label='Which folders'] button").first


def a_kind_chip(page):
    return page.locator(".chip-row[aria-label='Which folders'] button").nth(1)


def test_a_list_that_comes_late_from_a_look_that_has_been_replaced_does_not_replace_the_newer_list(page, live) -> None:
    with_blanks(page, live)
    open_page(page)
    late = Kept(page, "**/api/tools/names/fixes/*", which=0, now=True)
    page.get_by_role("button", name="Read the file names").click()
    late.arrived()  # (the server has told what the first look found; the page has not heard it)
    fewer = forget_the_downloads(live)
    assert fewer < 6
    page.get_by_role("button", name="Read the file names").click()
    expect(all_chip(page)).to_have_text(f"All {fewer}")

    late.let_go()

    expect(all_chip(page)).to_have_text(f"All {fewer}")
    expect(cards(page)).to_have_count(fewer)


def test_a_look_that_has_been_replaced_while_its_list_was_asked_for_is_not_an_error(page, live) -> None:
    with_blanks(page, live)
    open_page(page)
    page.allowed_statuses.add(409)  # (the server says that the first look is out of date: the page does not, the second look is the one that is there)
    refused = Kept(page, "**/api/tools/names/index/*", which=0, now=False)
    page.get_by_role("button", name="Read the file names").click()
    refused.arrived()
    fewer = forget_the_downloads(live)
    page.get_by_role("button", name="Read the file names").click()
    expect(all_chip(page)).to_have_text(f"All {fewer}")

    refused.let_go()

    assert page.get_by_text("out of date").count() == 0, "the page said so"  # (not `expect`: that waits for the message to go, which it does after eight seconds)
    expect(all_chip(page)).to_have_text(f"All {fewer}")
    expect(cards(page)).to_have_count(fewer)


def test_a_kind_that_comes_late_from_a_look_that_has_been_replaced_does_not_change_the_newer_list(page, live) -> None:
    with_blanks(page, live)
    open_page(page)
    look(page)
    late = Kept(page, "**/api/tools/names/fixes/*", which=0, now=True)
    a_kind_chip(page).click()
    late.arrived()
    fewer = forget_the_downloads(live)
    page.get_by_role("button", name="Look again").click()
    expect(all_chip(page)).to_have_text(f"All {fewer}")

    late.let_go()

    expect(all_chip(page)).to_have_text(f"All {fewer}")
    expect(all_chip(page)).to_have_attribute("aria-pressed", "true")
    expect(cards(page)).to_have_count(fewer)


def test_a_kind_of_a_look_that_has_been_replaced_is_not_an_error_when_the_server_says_it_is_out_of_date(page, live) -> None:
    with_blanks(page, live)
    open_page(page)
    look(page)
    page.allowed_statuses.add(409)
    refused = Kept(page, "**/api/tools/names/fixes/*", which=0, now=False)
    a_kind_chip(page).click()
    refused.arrived()
    fewer = forget_the_downloads(live)
    page.get_by_role("button", name="Look again").click()
    expect(all_chip(page)).to_have_text(f"All {fewer}")

    refused.let_go()

    assert page.get_by_text("out of date").count() == 0, "the page said so"  # (not `expect`: that waits for the message to go, which it does after eight seconds)
    expect(cards(page)).to_have_count(fewer)


def twenty_one_folders(page, live) -> None:
    for folder in range(21):
        make_track(live.library / f"Folder {folder:02d}", "01 - Tune.mp3")
    add_library(page, live)
    open_page(page)
    look(page)
    a_kind_chip(page).click()
    expect(cards(page)).to_have_count(20)


def forget_the_last_folder(live) -> None:
    with live.ctx.db() as conn:
        conn.execute("DELETE FROM tracks WHERE file_path LIKE '%Folder 20%'")
        conn.commit()


def test_more_folders_that_come_late_from_a_look_that_has_been_replaced_are_not_added_to_the_newer_list(page, live) -> None:
    twenty_one_folders(page, live)
    late = Kept(page, "**/api/tools/names/fixes/*", which=0, now=True)
    page.get_by_role("button", name="Show more (1 left)").click()
    late.arrived()
    forget_the_last_folder(live)
    page.get_by_role("button", name="Look again").click()
    expect(all_chip(page)).to_have_text("All 40")  # (a folder that is gone is two folders fewer: what its names say for certain, and what they only guess)

    late.let_go()

    expect(all_chip(page)).to_have_text("All 40")
    expect(cards(page)).to_have_count(20)
    expect(page.get_by_role("button", name="Show more (20 left)")).to_be_visible()


def test_more_folders_of_a_look_that_has_been_replaced_are_not_an_error_when_the_server_says_it_is_out_of_date(page, live) -> None:
    twenty_one_folders(page, live)
    page.allowed_statuses.add(409)
    refused = Kept(page, "**/api/tools/names/fixes/*", which=0, now=False)
    page.get_by_role("button", name="Show more (1 left)").click()
    refused.arrived()
    forget_the_last_folder(live)
    page.get_by_role("button", name="Look again").click()
    expect(all_chip(page)).to_have_text("All 40")

    refused.let_go()

    assert page.get_by_text("out of date").count() == 0, "the page said so"  # (not `expect`: that waits for the message to go, which it does after eight seconds)
    expect(cards(page)).to_have_count(20)
    expect(page.get_by_role("button", name="Show more (20 left)")).to_be_visible()


def test_what_was_left_alone_that_comes_late_from_a_look_that_has_been_replaced_is_not_kept_for_the_newer_look(page, live) -> None:
    with_blanks(page, live)
    open_page(page)
    look(page)
    asked: list[str] = []
    page.on("request", lambda request: asked.append(request.url) if "/tools/names/left/" in request.url else None)
    late = Kept(page, "**/api/tools/names/left/*", which=0, now=True)
    page.locator(".fix-left summary").click()
    late.arrived()
    page.get_by_role("button", name="Look again").click()
    expect(page.locator(".fix-left summary")).to_have_text("Left alone (1)")

    late.let_go()
    page.locator(".fix-left summary").click()

    expect(page.locator(".fix-left li")).to_have_count(1)
    assert len(asked) == 2, asked  # (the newer look is asked what it left alone, and does not take the answer of the one before it)


def test_what_was_left_alone_by_a_look_that_has_been_replaced_is_not_an_error_when_the_server_says_it_is_out_of_date(page, live) -> None:
    with_blanks(page, live)
    open_page(page)
    look(page)
    page.allowed_statuses.add(409)
    refused = Kept(page, "**/api/tools/names/left/*", which=0, now=False)
    page.locator(".fix-left summary").click()
    refused.arrived()
    page.get_by_role("button", name="Look again").click()
    expect(page.locator(".fix-left summary")).to_have_text("Left alone (1)")

    refused.let_go()

    assert page.get_by_text("out of date").count() == 0, "the page said so"  # (not `expect`: that waits for the message to go, which it does after eight seconds)


def refuse(page, pattern: str, saying: str) -> None:
    """The server cannot answer these requests (it says why, and the page is to say so)."""
    page.allowed_statuses.add(500)
    page.route(pattern, lambda route: route.fulfill(status=500, content_type="application/json", body='{"detail": "' + saying + '"}'))


def test_a_list_that_cannot_be_read_is_told_and_no_folder_is_shown(page, live) -> None:
    with_blanks(page, live)
    open_page(page)
    refuse(page, "**/api/tools/names/index/*", "The list could not be read")

    page.get_by_role("button", name="Read the file names").click()

    expect(page.get_by_text("The list could not be read")).to_be_visible()
    expect(cards(page)).to_have_count(0)


def test_a_kind_that_cannot_be_read_is_told_and_the_list_stays(page, live) -> None:
    with_blanks(page, live)
    open_page(page)
    look(page)
    refuse(page, "**/api/tools/names/fixes/*", "The kind could not be read")

    a_kind_chip(page).click()

    expect(page.get_by_text("The kind could not be read")).to_be_visible()
    expect(cards(page)).to_have_count(6)


def test_more_folders_that_cannot_be_read_are_told_and_the_list_stays(page, live) -> None:
    twenty_one_folders(page, live)
    refuse(page, "**/api/tools/names/fixes/*", "More could not be read")

    page.get_by_role("button", name="Show more (1 left)").click()

    expect(page.get_by_text("More could not be read")).to_be_visible()
    expect(cards(page)).to_have_count(20)
    expect(page.get_by_role("button", name="Show more (1 left)")).to_be_enabled()


def test_what_was_left_alone_that_cannot_be_read_is_told(page, live) -> None:
    with_blanks(page, live)
    open_page(page)
    look(page)
    refuse(page, "**/api/tools/names/left/*", "The folders left alone could not be read")

    page.locator(".fix-left summary").click()

    expect(page.get_by_text("The folders left alone could not be read")).to_be_visible()


# ============================================================================================================================== writing


def test_the_ticked_folders_are_written_to_the_files_and_the_page_looks_again_and_the_guesses_wait(page, live) -> None:
    files = with_blanks(page, live)
    open_page(page)
    look(page)

    write(page, 7)

    expect(page.get_by_text("Updated tags on 7 songs")).to_be_visible()
    assert tags_of(files["The Thin Ice"]) == {"title": "The Thin Ice", "tracknumber": "2", "album": "The Wall"}
    assert tags_of(files["Aurora Vale - Tune 9"]) == {"title": "Tune 9", "artist": "Aurora Vale", "album": "Mix"}
    assert tags_of(files["Queen - Bohemian Rhapsody"]) == {"title": "Bohemian Rhapsody", "album": "Mix"}, "Queen is only a guess: it was not ticked"
    assert tags_of(files["Track 01"]) == {"album": "Tape 1"}
    expect(cards(page)).to_have_count(3)
    expect(page.locator(".fix-look")).to_have_text("6 songs would be written to, in 3 folders: 6 artists.")
    expect(page.locator(".stat-row .stat").nth(0)).to_contain_text("1")


def test_the_guesses_are_written_when_they_are_ticked(page, live) -> None:
    files = with_blanks(page, live)
    open_page(page)
    look(page)
    page.locator(".chip-row[aria-label='Which folders'] button").nth(3).click()
    page.get_by_role("button", name="Tick all of this kind", exact=True).click()
    page.locator(".chip-row[aria-label='Which folders'] button").nth(0).click()

    write(page, 7)

    expect(page.get_by_text("Updated tags on 7 songs")).to_be_visible()
    assert tags_of(files["Queen - Bohemian Rhapsody"]) == {"title": "Bohemian Rhapsody", "album": "Mix", "artist": "Queen"}
    assert tags_of(files["In the Flesh"]) == {"title": "In the Flesh", "tracknumber": "1", "album": "The Wall", "artist": "Pink Floyd"}
    expect(page.get_by_role("heading", name="Nothing could be filled in")).to_be_visible()


def test_it_can_be_undone_from_the_message_and_the_blanks_come_back(page, live) -> None:
    files = with_blanks(page, live)
    before = {name: tags_of(path) for name, path in files.items()}
    open_page(page)
    look(page)
    write(page, 7)
    expect(page.get_by_text("Updated tags on 7 songs")).to_be_visible()

    page.get_by_role("button", name="Undo", exact=True).first.click()

    expect(page.get_by_text("Undone: 7 songs restored")).to_be_visible()
    assert {name: tags_of(path) for name, path in files.items()} == before
    expect(cards(page)).to_have_count(6)  # (the page looked again: the blanks are back)


def test_it_can_be_undone_later_from_the_recent_changes_of_the_page(page, live) -> None:
    files = with_blanks(page, live)
    before = {name: tags_of(path) for name, path in files.items()}
    open_page(page)
    look(page)
    write(page, 7)
    expect(page.get_by_text("Updated tags on 7 songs")).to_be_visible()
    page.evaluate("location.hash = '#/tools'")
    page.evaluate("location.hash = '#/tools/names'")

    recent = page.locator(".batch-row")
    expect(recent).to_have_count(1)
    expect(recent).to_contain_text("7 songs · album, artist, title, track")
    recent.get_by_role("button", name="Undo").click()

    expect(page.get_by_text("Undone: 7 songs restored")).to_be_visible()
    assert {name: tags_of(path) for name, path in files.items()} == before
    expect(page.locator(".batch-row")).to_have_count(0)


def test_a_folder_that_changed_after_the_look_is_skipped_and_told_and_the_rest_is_written(page, live) -> None:
    files = with_blanks(page, live)
    open_page(page)
    look(page)
    with live.ctx.db() as conn:  # (a song of the album is given a title by something else after the look)
        conn.execute("UPDATE tracks SET title = 'Thin Ice' WHERE file_path LIKE '%Thin Ice%'")
        conn.commit()

    write(page, 7)

    expect(page.get_by_text("1 folder changed since you looked and was skipped. Look again to see it.")).to_be_visible()
    expect(page.get_by_text("Updated tags on 4 songs")).to_be_visible()
    assert tags_of(files["Some Unknown - Thing"])["title"] == "Thing" and tags_of(files["In the Flesh"]) == {}
    wall = card(page, "Pink Floyd / The Wall", "Titles")  # (the new look has the album as it is now: one of its songs has a title)
    expect(wall.locator(".fix-says li").first).to_have_text("A title from the name of the file is written to 2 songs.")


def test_a_look_is_kept_when_the_page_is_left_and_come_back_to(page, live) -> None:
    with_blanks(page, live)
    open_page(page)
    look(page)
    card(page, "Pink Floyd / The Wall", "Titles").locator("input[type=checkbox]").uncheck()

    page.evaluate("location.hash = '#/songs'")
    page.evaluate("location.hash = '#/tools/names'")

    expect(cards(page)).to_have_count(6)
    expect(page.locator(".fix-look")).to_contain_text("7 songs would be written to")
    expect(page.locator(".fix-chosen")).to_have_text("3 folders ticked")  # (the choice starts again: the ticks are the page's)
    expect(page.get_by_role("button", name="Write to 7 songs", exact=True)).to_be_enabled()


def test_the_task_list_says_what_a_look_found(page, live) -> None:
    with_blanks(page, live)
    open_page(page)
    look(page)

    page.get_by_role("button", name="Background tasks").click()

    task = page.locator(".tasks-popover .task", has_text="Reading file names")
    expect(task).to_contain_text("7 songs to fill in · 6 folders")


def test_a_look_is_a_job_of_its_own_kind_with_its_own_title(page, live) -> None:
    with_blanks(page, live)
    open_page(page)

    look(page)

    jobs = [job for job in api(page, "/jobs")["jobs"] if job["kind"] == "names-scan"]
    assert [(job["title"], job["status"]) for job in jobs] == [("Reading file names", "done")]


# ============================================================================================================================== a phone and axe


def test_the_page_does_not_run_over_the_edge_of_a_phone(phone, live) -> None:
    with_blanks(phone, live)
    open_page(phone)
    look(phone)
    wait_until(phone, "document.querySelectorAll('.fix-card').length === 6")

    assert phone.evaluate("document.documentElement.scrollWidth <= window.innerWidth + 1")
    for box in phone.locator(".fix-card").all():
        edge = box.bounding_box()
        assert edge is not None and edge["x"] >= 0 and edge["x"] + edge["width"] <= 391
    expect(phone.get_by_role("button", name="Write to 7 songs")).to_be_visible()


def test_a_long_folder_name_and_file_name_stay_inside_the_card_on_a_phone(phone, live) -> None:
    long = "A Very Long Folder Name That Goes On And On And On"
    make_track(live.library / "Some Artist With A Long Name" / long, "01 - A Title That Is Also Very Long And Does Not Fit On One Line Of A Phone.mp3")
    with_blanks(phone, live)
    open_page(phone)
    look(phone)
    wait_until(phone, "document.querySelectorAll('.fix-card').length === 8")

    assert phone.evaluate("document.documentElement.scrollWidth <= window.innerWidth + 1")
    head = card(phone, long, "Titles").locator(".fix-head")
    box, name = head.locator("input[type=checkbox]").bounding_box(), head.locator(".fix-title").bounding_box()
    assert box is not None and name is not None and box["x"] < name["x"]
    assert name["y"] < box["y"] + box["height"] and box["y"] < name["y"] + name["height"]  # (one row: the box is not left alone above the name)


def test_the_bar_that_stays_on_the_screen_is_one_row_on_a_phone_and_holds_only_the_choice_and_the_write_button(phone, live) -> None:
    with_blanks(phone, live)
    open_page(phone)
    look(phone)
    wait_until(phone, "document.querySelectorAll('.fix-card').length === 6")

    bar = phone.locator(".fix-bar")
    box = bar.bounding_box()
    assert box is not None and box["height"] < 80
    expect(bar.locator(".fix-chosen")).to_have_text("3 folders ticked")
    expect(bar.get_by_role("button")).to_have_text(["Write to 7 songs"])
    assert phone.evaluate("getComputedStyle(document.querySelector('.fix-bar')).position") == "sticky"


@pytest.mark.parametrize("theme", ["dark", "light"])
@pytest.mark.parametrize("state", ["before", "found", "open-kind", "left", "nothing"])
def test_every_state_of_the_page_passes_axe_in_both_themes(page, live, state: str, theme: str) -> None:
    page.emulate_media(reduced_motion="reduce")
    if state == "nothing":
        add_library(page, live)
    else:
        with_blanks(page, live)
    page.evaluate("(theme) => import('/static/js/state.js').then((s) => s.setTheme(theme))", theme)
    open_page(page)
    if state != "before":
        look(page)
    if state == "open-kind":
        page.locator(".chip-row[aria-label='Which folders'] button").nth(3).click()
        expect(cards(page)).to_have_count(3)
    if state == "left":
        page.locator(".fix-left summary").click()
        expect(page.locator(".fix-left li")).to_have_count(1)
    settled(page)

    assert violations(page) == []


def test_a_file_that_is_only_tags_is_left_out_of_the_look(page, live) -> None:
    make_stub(live.library / "Stubs" / "Empty Album", "01 - Hidden Song.mp3", title="", artist="", album="")
    with_blanks(page, live)
    open_page(page)

    look(page)

    expect(page.locator(".fix-look")).to_have_text("7 songs would be written to, in 6 folders: 6 titles, 3 track numbers, 7 artists, 7 albums.")


def test_a_look_that_a_newer_look_overtook_asks_nothing_more_of_the_server(page, live) -> None:
    """The page asks for a look in two steps (what it found, then the first of the list). The server keeps only the newest look, so a step asked for an older one is refused ("out of date"),
    which the browser reports as an error even though the page drops the answer: a look that was overtaken between its two steps does not take the second."""
    with_blanks(page, live)
    open_page(page)
    look(page)
    expect(cards(page)).to_have_count(6)
    held = []

    def hold_the_first(route):
        if held:
            route.continue_()
        else:
            held.append((route, route.fetch()))  # (asked of the server now, while this look is the newest: given to the page later)

    page.route("**/api/tools/names/index/*", hold_the_first)
    page.get_by_role("button", name="Look again").click()
    deadline = 100
    while not held and deadline:
        page.wait_for_timeout(100)
        deadline -= 1
    assert held, "the second look asked for what it found"
    page.get_by_role("button", name="Read the file names").click()  # (a third look, while the second waits for its answer: the page has no list, so the button says so)
    expect(cards(page)).to_have_count(6)
    route, answer = held[0]
    route.fulfill(response=answer)
    page.wait_for_timeout(500)
    expect(cards(page)).to_have_count(6)

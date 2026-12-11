"""Fix albums in the browser: the card on the tools page, a look, the albums with what will be written, writing what is ticked, undo, and what the page does at a phone's width."""

from __future__ import annotations

from pathlib import Path

import mutagen
import pytest
from playwright.sync_api import expect

from musictoolkit.integrations import musicbrainz_client
from tests.conftest import make_track
from tests.e2e.conftest import Kept, add_library, api, wait_until
from tests.e2e.test_accessibility import settled, violations
from tests.test_web_years import Brain
from tests.test_web_realalbum import Brain as SongBrain

expect.set_options(timeout=15_000)

HISTORY = (
    "INSERT INTO play_history (track_id, source, played_at_epoch, ms_played, raw_artist_name, raw_track_name, raw_album_name) VALUES (NULL, 'spotify_import', 1700000000, 200000, "
    "'Dead Kennedys', 'Life Sentence', 'Give Me Convenience or Give Me Death')"
)


def tags_of(path: Path) -> dict:
    tags = mutagen.File(path, easy=True).tags or {}
    return {key: tags[key][0] for key in tags.keys()}


def mess(live) -> dict[str, Path]:
    """Added to the test library: an album whose guests split it, discs that are in the name, a compilation, and a single that has lost its album (the history knows it)."""
    root, found = live.library, {}
    for number, (title, artist) in enumerate(
        [("Wake Up Mr. West", "Kanye West"), ("Heard 'Em Say", "Kanye West, Adam Levine"), ("Touch the Sky", "Kanye West, Lupe Fiasco"), ("Gold Digger", "Kanye West, Jamie Foxx")], start=1
    ):
        found[title] = make_track(root / "Kanye West" / "Late Registration", f"{number:02d} - {title}.mp3", title=title, artist=artist, album="Late Registration", tracknumber=number)
    for disc, titles in ((1, ["In the Flesh?", "The Thin Ice"]), (2, ["Hey You", "Comfortably Numb"])):
        for number, title in enumerate(titles, start=1):
            found[title] = make_track(root / "Pink Floyd" / f"Disc {disc}", f"{number:02d} - {title}.mp3", title=title, artist="Pink Floyd", albumartist="Pink Floyd", album=f"The Wall [Disc {disc}]", tracknumber=number)
    for number, (title, artist) in enumerate([("Song A", "Ed Sheeran"), ("Song B", "Adele"), ("Song C", "Dua Lipa")], start=1):
        found[title] = make_track(root / "Now 54", f"{number:02d} - {title}.mp3", title=title, artist=artist, album="Now 54", tracknumber=number)
    for number, title in enumerate(["Kill the Poor", "Too Drunk to Fuck"], start=1):
        found[title] = make_track(root / "Dead Kennedys" / "GCOGMD", f"{number:02d} - {title}.mp3", title=title, artist="Dead Kennedys", albumartist="Dead Kennedys", album="Give Me Convenience or Give Me Death", tracknumber=number)
    found["Life Sentence"] = make_track(root / "Dead Kennedys" / "Singles", "Life Sentence.mp3", title="Life Sentence", artist="Dead Kennedys", album="Life Sentence", tracknumber=1)
    return found


def with_mess(page, live) -> dict[str, Path]:
    files = mess(live)
    add_library(page, live)
    with live.ctx.db() as conn:
        conn.execute(HISTORY)
        conn.commit()
    return files


def open_page(page) -> None:
    page.evaluate("location.hash = '#/tools/albums'")
    expect(page.get_by_role("heading", name="Fix albums", level=1)).to_be_visible()


def look(page) -> None:
    page.get_by_role("button", name="Look for albums to fix").click()
    expect(page.locator(".fix-look")).to_be_visible()


def cards(page):
    return page.locator(".fix-card")


def card(page, album: str):
    return page.locator(".fix-card", has=page.locator(".fix-title strong", has_text=album))


def write(page, songs: int) -> None:
    page.get_by_role("button", name=f"Write to {songs} songs").click()
    page.locator(".modal").get_by_role("button", name=f"Write to {songs} songs").click()


# ============================================================================================================================== the tools page


def test_the_tools_page_has_a_card_that_says_how_many_albums_have_one_song_and_opens_the_page(page, live) -> None:
    with_mess(page, live)

    page.evaluate("location.hash = '#/tools'")
    tool = page.locator(".tool-card", has_text="Fix albums")

    expect(tool).to_be_visible()
    expect(tool.locator("h2")).to_have_text("Fix albums")
    expect(tool.locator(".tool-status")).to_have_text("9 albums with one song")
    tool.click()
    expect(page.get_by_role("heading", name="Fix albums", level=1)).to_be_visible()


def test_the_page_tells_the_albums_and_how_many_have_one_song_and_what_the_history_can_do(page, live) -> None:
    with_mess(page, live)

    open_page(page)

    stats = page.locator(".stat-row .stat")
    expect(stats.nth(0)).to_contain_text("15")
    expect(stats.nth(0)).to_contain_text("albums in your library")
    expect(stats.nth(1)).to_contain_text("9")
    expect(stats.nth(1)).to_contain_text("albums have one song")
    expect(page.locator(".hint-card")).to_contain_text("named from your listening history (1 play)")
    expect(cards(page)).to_have_count(0)


def test_with_no_history_the_page_says_so_and_points_to_the_import(page, live) -> None:
    mess(live)
    add_library(page, live)

    open_page(page)

    expect(page.locator(".hint-card")).to_contain_text("listening history is not imported on this server")
    page.locator(".hint-card").get_by_role("link", name="Import your history").click()
    expect(page.get_by_role("heading", name="Import Spotify history", level=1)).to_be_visible()


# ============================================================================================================================== a look


def test_a_look_shows_each_album_with_what_will_be_written_and_the_history_s_suggestion_unticked(page, live) -> None:
    with_mess(page, live)
    open_page(page)

    look(page)

    expect(page.locator(".fix-look")).to_have_text("11 songs would be written to, in 4 albums. That makes 15 albums into 8, and the albums with one song from 9 to 1.")
    expect(cards(page)).to_have_count(4)
    late = card(page, "Late Registration")
    expect(late.locator(".fix-title")).to_contain_text("Kanye West")
    expect(late.locator(".fix-says")).to_have_text("The Album artist “Kanye West” is written to 3 songs.")
    expect(late.locator(".fix-from")).to_contain_text("Kanye West, Adam Levine (1)")
    expect(late.locator(".fix-row")).to_have_count(3)
    expect(late.locator(".fix-row").first).to_contain_text("Heard 'Em Say")
    expect(late.locator(".fix-row").first.locator(".fix-change")).to_contain_text("Filed under")
    expect(late.locator(".fix-row").first.locator(".fix-change s")).to_have_text("Kanye West, Adam Levine")
    expect(late.locator(".fix-row").first.locator(".fix-change b")).to_have_text("Kanye West")
    expect(late.get_by_text("3 of 4 songs written to")).to_be_visible()
    wall = card(page, "The Wall")
    expect(wall.locator(".fix-says li")).to_have_text(["The album name “The Wall” is written to 4 songs.", "The disc number is written to 4 songs."])
    expect(wall.locator(".fix-row").nth(2)).to_contain_text("The Wall [Disc 2]")
    expect(wall.locator(".fix-row").nth(2).locator(".fix-change")).to_have_text(["AlbumThe Wall [Disc 2]The Wall", "Disc2"])
    now = card(page, "Now 54")
    expect(now.locator(".fix-title")).to_contain_text("Various Artists")
    expect(now.locator(".fix-says")).to_have_text("“Various Artists” is written as the Album artist of 3 songs.")
    named = card(page, "Give Me Convenience or Give Me Death")
    expect(named.locator(".fix-says")).to_have_text("1 song is given the album “Give Me Convenience or Give Me Death” from your listening history.")
    expect(named.locator(".fix-notes")).to_have_text("Played 1 time on this album in your history.")
    expect(named.locator("input[type=checkbox]")).not_to_be_checked()
    for album in ("Late Registration", "The Wall", "Now 54"):
        expect(card(page, album).locator("input[type=checkbox]")).to_be_checked()
    expect(page.locator(".fix-chosen")).to_have_text("3 albums ticked")
    expect(page.get_by_role("button", name="Write to 10 songs")).to_be_enabled()


def test_the_kinds_can_be_shown_one_at_a_time_and_each_kind_says_what_it_is(page, live) -> None:
    with_mess(page, live)
    open_page(page)
    look(page)
    chips = page.locator(".chip-row[aria-label='Which albums'] button")
    expect(chips).to_have_text(["All 4", "Albums in pieces 2", "Compilations 1", "Albums for songs that have none 1"])
    expect(chips.first).to_have_attribute("aria-pressed", "true")

    chips.nth(2).click()

    expect(cards(page)).to_have_count(1)
    expect(card(page, "Now 54")).to_be_visible()
    expect(chips.nth(2)).to_have_attribute("aria-pressed", "true")
    expect(page.locator(".dup-help")).to_contain_text("share an album name and have no artist in common")
    chips.nth(3).click()
    expect(cards(page)).to_have_count(1)
    expect(page.locator(".dup-help")).to_contain_text("These are suggestions, so they start unticked.")
    chips.nth(0).click()
    expect(cards(page)).to_have_count(4)
    expect(page.locator(".dup-help")).to_have_count(0)


def test_a_new_look_starts_with_all_the_albums_shown_whatever_kind_was_shown_before(page, live) -> None:
    with_mess(page, live)
    open_page(page)
    look(page)
    chips = page.locator(".chip-row[aria-label='Which albums'] button")
    chips.nth(2).click()
    expect(cards(page)).to_have_count(1)

    page.get_by_role("button", name="Look again").click()

    expect(cards(page)).to_have_count(4)
    expect(chips.first).to_have_attribute("aria-pressed", "true")


def test_unticking_an_album_and_ticking_the_suggestion_change_what_is_written(page, live) -> None:
    with_mess(page, live)
    open_page(page)
    look(page)

    card(page, "The Wall").locator("input[type=checkbox]").uncheck()
    card(page, "Give Me Convenience or Give Me Death").locator("input[type=checkbox]").check()

    expect(page.locator(".fix-chosen")).to_have_text("3 albums ticked")
    expect(card(page, "The Wall")).to_have_class("fix-card off")
    expect(page.get_by_role("button", name="Write to 7 songs")).to_be_enabled()


def test_all_of_a_kind_can_be_ticked_and_unticked_at_once(page, live) -> None:
    with_mess(page, live)
    open_page(page)
    look(page)
    chips = page.locator(".chip-row[aria-label='Which albums'] button")

    page.get_by_role("button", name="Untick all", exact=True).click()
    expect(page.locator(".fix-chosen")).to_have_text("No album is ticked")
    expect(page.get_by_role("button", name="Write to 0 songs")).to_be_disabled()
    chips.nth(3).click()
    page.get_by_role("button", name="Tick all of this kind", exact=True).click()
    expect(page.locator(".fix-chosen")).to_have_text("1 album ticked")  # (only the kind that is shown)
    expect(page.get_by_role("button", name="Write to 1 song", exact=True)).to_be_enabled()
    chips.nth(1).click()
    page.get_by_role("button", name="Tick all of this kind", exact=True).click()
    expect(page.locator(".fix-chosen")).to_have_text("3 albums ticked")
    expect(page.get_by_role("button", name="Write to 8 songs", exact=True)).to_be_enabled()
    page.get_by_role("button", name="Untick all of this kind", exact=True).click()
    expect(page.locator(".fix-chosen")).to_have_text("1 album ticked")  # (the other kinds stay as they were)
    expect(page.get_by_role("button", name="Write to 1 song", exact=True)).to_be_enabled()
    chips.nth(0).click()
    page.get_by_role("button", name="Tick all", exact=True).click()
    expect(page.locator(".fix-chosen")).to_have_text("4 albums ticked")
    expect(page.get_by_role("button", name="Write to 11 songs", exact=True)).to_be_enabled()


def test_a_look_that_finds_nothing_says_every_album_is_whole(page, live) -> None:
    add_library(page, live)
    open_page(page)

    look(page)

    expect(page.get_by_role("heading", name="Every album is whole")).to_be_visible()
    expect(cards(page)).to_have_count(0)
    expect(page.locator(".fix-chosen")).to_have_count(0)


def test_what_was_left_alone_is_listed_with_the_reason(page, live) -> None:
    for number, artist in enumerate(["A", "A, B", "A", "A, C"], start=1):
        make_track(live.library / "Hits", f"{number}.mp3", title=f"Hit {number}", artist=artist, album="Hits", tracknumber=1 if number != 2 else 2)
    add_library(page, live)
    open_page(page)

    look(page)

    left = page.locator(".fix-left")
    expect(left.locator("summary")).to_have_text("Left alone (1)")
    left.locator("summary").click()
    expect(left.locator("li")).to_have_text("Hits 4 songs: two of the songs have the same disc and track number and are not the same song, so this may be two albums with one name.")


def test_a_long_list_is_shown_a_page_at_a_time(page, live) -> None:
    for album in range(22):
        for number, artist in enumerate(["Artist", "Artist, G"], start=1):
            make_track(live.library / f"Album {album:02d}", f"{number}.mp3", title=f"Song {album}-{number}", artist=f"{artist} {album}" if number == 1 else f"Artist {album}, G", album=f"Album {album:02d}", tracknumber=number)
    add_library(page, live)
    open_page(page)
    look(page)

    expect(cards(page)).to_have_count(20)
    page.get_by_role("button", name="Show more (2 left)").click()

    expect(cards(page)).to_have_count(22)
    expect(page.get_by_role("button", name="Show more")).to_have_count(0)


# ============================================================================================================================== a look that is replaced while it is being asked about


def forget_now_54(live) -> None:
    """Something happens to the library between two looks: the compilation is gone, so that the second look finds three albums where the first found four."""
    with live.ctx.db() as conn:
        conn.execute("DELETE FROM tracks WHERE file_path LIKE '%Now 54%'")
        conn.commit()


def all_chip(page):
    return page.locator(".chip-row[aria-label='Which albums'] button").first


def a_kind_chip(page):
    return page.locator(".chip-row[aria-label='Which albums'] button").nth(1)


def refuse(page, pattern: str, saying: str) -> None:
    """The server cannot answer these requests (it says why, and the page is to say so)."""
    page.allowed_statuses.add(500)
    page.route(pattern, lambda route: route.fulfill(status=500, content_type="application/json", body='{"detail": "' + saying + '"}'))


def test_a_list_that_comes_late_from_a_look_that_has_been_replaced_does_not_replace_the_newer_list(page, live) -> None:
    with_mess(page, live)
    open_page(page)
    late = Kept(page, "**/api/tools/albums/fixes/*", which=0, now=True)
    page.get_by_role("button", name="Look for albums to fix").click()
    late.arrived()  # (the server has told what the first look found; the page has not heard it)
    forget_now_54(live)
    page.get_by_role("button", name="Look for albums to fix").click()
    expect(all_chip(page)).to_have_text("All 3")

    late.let_go()

    expect(all_chip(page)).to_have_text("All 3")
    expect(cards(page)).to_have_count(3)


def test_a_look_that_has_been_replaced_while_its_list_was_asked_for_is_not_an_error(page, live) -> None:
    with_mess(page, live)
    open_page(page)
    page.allowed_statuses.add(409)  # (the server says that the first look is out of date: the page does not, the second look is the one that is there)
    refused = Kept(page, "**/api/tools/albums/index/*", which=0, now=False)
    page.get_by_role("button", name="Look for albums to fix").click()
    refused.arrived()
    forget_now_54(live)
    page.get_by_role("button", name="Look for albums to fix").click()
    expect(all_chip(page)).to_have_text("All 3")

    refused.let_go()

    assert page.get_by_text("out of date").count() == 0, "the page said so"  # (not `expect`: that waits for the message to go, which it does after eight seconds)
    expect(all_chip(page)).to_have_text("All 3")
    expect(cards(page)).to_have_count(3)


def test_a_kind_that_comes_late_from_a_look_that_has_been_replaced_does_not_change_the_newer_list(page, live) -> None:
    with_mess(page, live)
    open_page(page)
    look(page)
    late = Kept(page, "**/api/tools/albums/fixes/*", which=0, now=True)
    a_kind_chip(page).click()
    late.arrived()
    forget_now_54(live)
    page.get_by_role("button", name="Look again").click()
    expect(all_chip(page)).to_have_text("All 3")

    late.let_go()

    expect(all_chip(page)).to_have_text("All 3")
    expect(all_chip(page)).to_have_attribute("aria-pressed", "true")
    expect(cards(page)).to_have_count(3)


def test_a_kind_of_a_look_that_has_been_replaced_is_not_an_error_when_the_server_says_it_is_out_of_date(page, live) -> None:
    with_mess(page, live)
    open_page(page)
    look(page)
    page.allowed_statuses.add(409)
    refused = Kept(page, "**/api/tools/albums/fixes/*", which=0, now=False)
    a_kind_chip(page).click()
    refused.arrived()
    forget_now_54(live)
    page.get_by_role("button", name="Look again").click()
    expect(all_chip(page)).to_have_text("All 3")

    refused.let_go()

    assert page.get_by_text("out of date").count() == 0, "the page said so"
    expect(cards(page)).to_have_count(3)


def twenty_two_albums(page, live) -> None:
    for album in range(22):
        for number, artist in enumerate(["Artist", "Artist, G"], start=1):
            make_track(live.library / f"Album {album:02d}", f"{number}.mp3", title=f"Song {album}-{number}", artist=f"{artist} {album}" if number == 1 else f"Artist {album}, G", album=f"Album {album:02d}", tracknumber=number)
    add_library(page, live)
    open_page(page)
    look(page)
    expect(cards(page)).to_have_count(20)


def forget_the_last_album(live) -> None:
    with live.ctx.db() as conn:
        conn.execute("DELETE FROM tracks WHERE file_path LIKE '%Album 21%'")
        conn.commit()


def test_more_albums_that_come_late_from_a_look_that_has_been_replaced_are_not_added_to_the_newer_list(page, live) -> None:
    twenty_two_albums(page, live)
    late = Kept(page, "**/api/tools/albums/fixes/*", which=0, now=True)
    page.get_by_role("button", name="Show more (2 left)").click()
    late.arrived()
    forget_the_last_album(live)
    page.get_by_role("button", name="Look again").click()
    expect(all_chip(page)).to_have_text("All 21")

    late.let_go()

    expect(all_chip(page)).to_have_text("All 21")
    expect(cards(page)).to_have_count(20)
    expect(page.get_by_role("button", name="Show more (1 left)")).to_be_visible()


def test_more_albums_of_a_look_that_has_been_replaced_are_not_an_error_when_the_server_says_it_is_out_of_date(page, live) -> None:
    twenty_two_albums(page, live)
    page.allowed_statuses.add(409)
    refused = Kept(page, "**/api/tools/albums/fixes/*", which=0, now=False)
    page.get_by_role("button", name="Show more (2 left)").click()
    refused.arrived()
    forget_the_last_album(live)
    page.get_by_role("button", name="Look again").click()
    expect(all_chip(page)).to_have_text("All 21")

    refused.let_go()

    assert page.get_by_text("out of date").count() == 0, "the page said so"
    expect(cards(page)).to_have_count(20)
    expect(page.get_by_role("button", name="Show more (1 left)")).to_be_visible()


def with_hits(page, live) -> None:
    """The mess, and an album that is left alone with a reason."""
    mess(live)
    for number, artist in enumerate(["A", "A, B", "A", "A, C"], start=1):
        make_track(live.library / "Hits", f"{number}.mp3", title=f"Hit {number}", artist=artist, album="Hits", tracknumber=1 if number != 2 else 2)
    add_library(page, live)
    with live.ctx.db() as conn:
        conn.execute(HISTORY)
        conn.commit()


def test_what_was_left_alone_that_comes_late_from_a_look_that_has_been_replaced_is_not_kept_for_the_newer_look(page, live) -> None:
    with_hits(page, live)
    open_page(page)
    look(page)
    asked: list[str] = []
    page.on("request", lambda request: asked.append(request.url) if "/tools/albums/left/" in request.url else None)
    late = Kept(page, "**/api/tools/albums/left/*", which=0, now=True)
    page.locator(".fix-left summary").click()
    late.arrived()
    page.get_by_role("button", name="Look again").click()
    expect(page.locator(".fix-left summary")).to_have_text("Left alone (1)")

    late.let_go()
    page.locator(".fix-left summary").click()

    expect(page.locator(".fix-left li")).to_have_count(1)
    assert len(asked) == 2, asked  # (the newer look is asked what it left alone, and does not take the answer of the one before it)


def test_what_was_left_alone_by_a_look_that_has_been_replaced_is_not_an_error_when_the_server_says_it_is_out_of_date(page, live) -> None:
    with_hits(page, live)
    open_page(page)
    look(page)
    page.allowed_statuses.add(409)
    refused = Kept(page, "**/api/tools/albums/left/*", which=0, now=False)
    page.locator(".fix-left summary").click()
    refused.arrived()
    page.get_by_role("button", name="Look again").click()
    expect(page.locator(".fix-left summary")).to_have_text("Left alone (1)")

    refused.let_go()

    assert page.get_by_text("out of date").count() == 0, "the page said so"


def test_a_list_that_cannot_be_read_is_told_and_no_album_is_shown(page, live) -> None:
    with_mess(page, live)
    open_page(page)
    refuse(page, "**/api/tools/albums/index/*", "The list could not be read")

    page.get_by_role("button", name="Look for albums to fix").click()

    expect(page.get_by_text("The list could not be read")).to_be_visible()
    expect(cards(page)).to_have_count(0)


def test_a_kind_that_cannot_be_read_is_told_and_the_list_stays(page, live) -> None:
    with_mess(page, live)
    open_page(page)
    look(page)
    refuse(page, "**/api/tools/albums/fixes/*", "The kind could not be read")

    a_kind_chip(page).click()

    expect(page.get_by_text("The kind could not be read")).to_be_visible()
    expect(cards(page)).to_have_count(4)


def test_more_albums_that_cannot_be_read_are_told_and_the_list_stays(page, live) -> None:
    twenty_two_albums(page, live)
    refuse(page, "**/api/tools/albums/fixes/*", "More could not be read")

    page.get_by_role("button", name="Show more (2 left)").click()

    expect(page.get_by_text("More could not be read")).to_be_visible()
    expect(cards(page)).to_have_count(20)
    expect(page.get_by_role("button", name="Show more (2 left)")).to_be_enabled()


def test_what_was_left_alone_that_cannot_be_read_is_told(page, live) -> None:
    with_hits(page, live)
    open_page(page)
    look(page)
    refuse(page, "**/api/tools/albums/left/*", "The albums left alone could not be read")

    page.locator(".fix-left summary").click()

    expect(page.get_by_text("The albums left alone could not be read")).to_be_visible()


# ============================================================================================================================== writing


def test_the_ticked_albums_are_written_to_the_files_the_page_looks_again_and_the_suggestion_waits(page, live) -> None:
    files = with_mess(page, live)
    open_page(page)
    look(page)

    write(page, 10)

    expect(page.get_by_text("Updated tags on 10 songs")).to_be_visible()
    assert tags_of(files["Gold Digger"])["albumartist"] == "Kanye West"
    assert tags_of(files["Hey You"])["album"] == "The Wall" and tags_of(files["Hey You"])["discnumber"] == "2"
    assert tags_of(files["Song B"])["albumartist"] == "Various Artists"
    assert tags_of(files["Life Sentence"])["album"] == "Life Sentence"  # (the suggestion was not ticked)
    expect(cards(page)).to_have_count(1)
    expect(card(page, "Give Me Convenience or Give Me Death")).to_be_visible()
    expect(page.locator(".fix-look")).to_have_text("1 song would be written to, in 1 album. That makes 9 albums into 8, and the albums with one song from 2 to 1.")
    expect(page.locator(".stat-row .stat").nth(0)).to_contain_text("9")


def test_the_suggestion_is_written_when_it_is_ticked(page, live) -> None:
    files = with_mess(page, live)
    open_page(page)
    look(page)
    card(page, "Give Me Convenience or Give Me Death").locator("input[type=checkbox]").check()

    write(page, 11)

    expect(page.get_by_text("Updated tags on 11 songs")).to_be_visible()
    assert tags_of(files["Life Sentence"])["album"] == "Give Me Convenience or Give Me Death"
    expect(page.get_by_role("heading", name="Every album is whole")).to_be_visible()


def test_it_can_be_undone_from_the_message_and_the_albums_come_back(page, live) -> None:
    files = with_mess(page, live)
    before = {title: tags_of(path) for title, path in files.items()}
    open_page(page)
    look(page)
    write(page, 10)
    expect(page.get_by_text("Updated tags on 10 songs")).to_be_visible()

    page.get_by_role("button", name="Undo", exact=True).first.click()

    expect(page.get_by_text("Undone: 10 songs restored")).to_be_visible()
    assert {title: tags_of(path) for title, path in files.items()} == before
    expect(cards(page)).to_have_count(4)  # (the page looked again: the albums are in pieces again)


def test_it_can_be_undone_later_from_the_recent_changes_of_the_page(page, live) -> None:
    files = with_mess(page, live)
    before = {title: tags_of(path) for title, path in files.items()}
    open_page(page)
    look(page)
    write(page, 10)
    expect(page.get_by_text("Updated tags on 10 songs")).to_be_visible()
    page.evaluate("location.hash = '#/tools'")
    page.evaluate("location.hash = '#/tools/albums'")

    recent = page.locator(".batch-row")
    expect(recent).to_have_count(1)
    expect(recent).to_contain_text("10 songs · album, album artist, disc")
    recent.get_by_role("button", name="Undo").click()

    expect(page.get_by_text("Undone: 10 songs restored")).to_be_visible()
    assert {title: tags_of(path) for title, path in files.items()} == before
    expect(page.locator(".batch-row")).to_have_count(0)


def test_an_album_that_changed_after_the_look_is_skipped_and_told_and_the_rest_is_written(page, live) -> None:
    files = with_mess(page, live)
    open_page(page)
    look(page)
    with live.ctx.db() as conn:  # (a song of the album is changed by something else after the look)
        conn.execute("UPDATE tracks SET artist = 'Kanye West feat. Common' WHERE title = 'Wake Up Mr. West'")
        conn.commit()

    write(page, 10)

    expect(page.get_by_text("1 album changed since you looked and was skipped. Look again to see it.")).to_be_visible()
    expect(page.get_by_text("Updated tags on 7 songs")).to_be_visible()
    assert "albumartist" not in tags_of(files["Gold Digger"])
    assert tags_of(files["Song B"])["albumartist"] == "Various Artists"
    expect(card(page, "Late Registration")).to_contain_text("4 songs")  # (the new look has the album as it is now: four songs to write to)


def test_a_look_is_kept_when_the_page_is_left_and_come_back_to(page, live) -> None:
    with_mess(page, live)
    open_page(page)
    look(page)
    card(page, "The Wall").locator("input[type=checkbox]").uncheck()

    page.evaluate("location.hash = '#/songs'")
    page.evaluate("location.hash = '#/tools/albums'")

    expect(cards(page)).to_have_count(4)
    expect(page.locator(".fix-look")).to_contain_text("11 songs would be written to")
    expect(page.locator(".fix-chosen")).to_have_text("3 albums ticked")  # (the choice starts again: the ticks are the page's)
    expect(page.get_by_role("button", name="Write to 10 songs", exact=True)).to_be_enabled()


def test_the_task_list_says_what_a_look_found(page, live) -> None:
    with_mess(page, live)
    open_page(page)
    look(page)

    page.get_by_role("button", name="Background tasks").click()

    task = page.locator(".tasks-popover .task", has_text="Looking for albums in pieces")
    expect(task).to_contain_text("4 albums to fix · 11 songs to write to")


def test_a_look_is_a_job_of_its_own_kind_with_its_own_title(page, live) -> None:
    with_mess(page, live)
    open_page(page)

    look(page)

    jobs = [job for job in api(page, "/jobs")["jobs"] if job["kind"] == "albums-scan"]
    assert [(job["title"], job["status"]) for job in jobs] == [("Looking for albums in pieces", "done")]


# ============================================================================================================================== a phone and axe


def test_the_page_does_not_run_over_the_edge_of_a_phone(phone, live) -> None:
    with_mess(phone, live)
    open_page(phone)
    look(phone)
    wait_until(phone, "document.querySelectorAll('.fix-card').length === 4")

    assert phone.evaluate("document.documentElement.scrollWidth <= window.innerWidth + 1")
    for box in phone.locator(".fix-card").all():
        edge = box.bounding_box()
        assert edge is not None and edge["x"] >= 0 and edge["x"] + edge["width"] <= 391
    expect(phone.get_by_role("button", name="Write to 10 songs")).to_be_visible()


def test_a_long_album_name_stays_on_the_row_of_its_tick_box_on_a_phone(phone, live) -> None:
    with_mess(phone, live)
    open_page(phone)
    look(phone)
    wait_until(phone, "document.querySelectorAll('.fix-card').length === 4")

    head = card(phone, "Give Me Convenience or Give Me Death").locator(".fix-head")
    box, name = head.locator("input[type=checkbox]").bounding_box(), head.locator(".fix-title").bounding_box()

    assert box is not None and name is not None
    assert box["x"] < name["x"]
    assert name["y"] < box["y"] + box["height"] and box["y"] < name["y"] + name["height"]  # (one row: the box is not left alone above the name)


def test_the_bar_that_stays_on_the_screen_is_one_row_on_a_phone_and_holds_only_the_choice_and_the_write_button(phone, live) -> None:
    with_mess(phone, live)
    open_page(phone)
    look(phone)
    wait_until(phone, "document.querySelectorAll('.fix-card').length === 4")

    bar = phone.locator(".fix-bar")
    box = bar.bounding_box()
    assert box is not None and box["height"] < 80  # (the bar is stuck to the top while the albums are scrolled: three rows of it would take a fifth of a phone's screen)
    expect(bar.locator(".fix-chosen")).to_have_text("3 albums ticked")
    expect(bar.get_by_role("button")).to_have_text(["Write to 10 songs"])
    expect(phone.locator(".fix-ticks").get_by_role("button")).to_have_text(["Tick all", "Untick all"])
    assert phone.evaluate("getComputedStyle(document.querySelector('.fix-bar')).position") == "sticky"
    assert phone.evaluate("getComputedStyle(document.querySelector('.fix-ticks')).position") == "static"


@pytest.mark.parametrize("theme", ["dark", "light"])
@pytest.mark.parametrize("state", ["before", "found", "open-kind", "left", "whole", "years"])
def test_every_state_of_the_page_passes_axe_in_both_themes(page, live, state: str, theme: str) -> None:
    page.emulate_media(reduced_motion="reduce")
    if state == "whole":
        add_library(page, live)
    elif state == "years":
        with_epoch(page, live)
    else:
        if state == "left":
            for number, artist in enumerate(["A", "A, B", "A", "A, C"], start=1):
                make_track(live.library / "Hits", f"{number}.mp3", title=f"Hit {number}", artist=artist, album="Hits", tracknumber=1 if number != 2 else 2)
        with_mess(page, live)
    page.evaluate("(theme) => import('/static/js/state.js').then((s) => s.setTheme(theme))", theme)
    open_page(page)
    if state != "before":
        look(page)
    if state == "open-kind":
        page.locator(".chip-row[aria-label='Which albums'] button").nth(3).click()
        expect(cards(page)).to_have_count(1)
    if state in ("left", "years"):  # (a list that is shut still holds a spinner until it is opened: the page is not settled with one)
        page.locator(".fix-left summary").click()
        expect(page.locator(".fix-left li")).to_have_count(1)
    settled(page)

    assert violations(page) == []


# ============================================================================================================================== an artist written two ways


def with_two_metallicas(page, live) -> dict[str, Path]:
    """The test library, and an album of Metallica in which one song has the artist written with a mark after it: two artists, two profiles."""
    files = {}
    for number, (title, artist) in enumerate(
        [("Fade to Black", "Metallica"), ("Creeping Death", "Metallica"), ("Ride the Lightning", "Metallica\U0001f918"), ("The Call of Ktulu", "Metallica")], start=1
    ):
        files[title] = make_track(live.library / "Metallica" / "Ride the Lightning", f"{number:02d} - {title}.mp3", title=title, artist=artist, album="Ride the Lightning", tracknumber=number)
    add_library(page, live)
    return files


def metallicas(page) -> list[str]:
    return [one["name"] for one in api(page, "/artists?q=Metallica")["items"]]


def test_an_artist_written_two_ways_is_a_kind_of_its_own_that_starts_ticked(page, live) -> None:
    with_two_metallicas(page, live)
    assert metallicas(page) == ["Metallica", "Metallica\U0001f918"]
    open_page(page)

    look(page)

    expect(page.locator(".fix-look")).to_have_text("1 song would be written to, in 1 artist. That makes 6 albums into 5, and the albums with one song from 2 to 1.")
    expect(cards(page)).to_have_count(1)
    one = card(page, "Metallica")
    expect(one.locator(".fix-title")).to_have_text("Metallica")  # (an artist's card has no "by")
    expect(one.locator(".chip")).to_have_text("Artists written two ways")
    expect(one.locator(".fix-says")).to_have_text("The artist is written as “Metallica” in 1 song.")
    expect(one.locator(".fix-from")).to_contain_text("Metallica\U0001f918 (1)")
    expect(one.locator(".fix-row")).to_have_count(1)
    expect(one.locator(".fix-row .fix-change s")).to_have_text("Metallica\U0001f918")
    expect(one.locator(".fix-row .fix-change b")).to_have_text("Metallica")
    expect(one.locator("input[type=checkbox]")).to_be_checked()
    expect(page.locator(".fix-chosen")).to_have_text("1 artist ticked")
    expect(page.get_by_role("button", name="Write to 1 song")).to_be_enabled()
    expect(page.locator(".chip-row[aria-label='Which albums'] button")).to_have_text(["All 1", "Artists written two ways 1"])


def test_writing_the_artist_leaves_one_profile_and_the_file_says_it_and_one_undo_puts_it_back(page, live) -> None:
    files = with_two_metallicas(page, live)
    open_page(page)
    look(page)

    page.get_by_role("button", name="Write to 1 song").click()
    expect(page.locator(".modal")).to_contain_text("shown for 1 artist are written into the files themselves")
    page.locator(".modal").get_by_role("button", name="Write to 1 song").click()

    expect(page.locator(".fix-look")).to_have_text("Every album in your library is already one album.")
    assert metallicas(page) == ["Metallica"]
    assert tags_of(files["Ride the Lightning"])["artist"] == "Metallica" and "albumartist" not in tags_of(files["Ride the Lightning"])
    page.locator(".batch-row").first.get_by_role("button", name="Undo").click()
    expect(page.locator(".fix-look")).to_contain_text("1 song would be written to, in 1 artist")
    assert metallicas(page) == ["Metallica", "Metallica\U0001f918"] and tags_of(files["Ride the Lightning"])["artist"] == "Metallica\U0001f918"


def test_the_card_of_an_artist_can_be_unticked_and_then_nothing_is_written(page, live) -> None:
    with_two_metallicas(page, live)
    open_page(page)
    look(page)

    card(page, "Metallica").locator("input[type=checkbox]").uncheck()

    expect(page.locator(".fix-chosen")).to_have_text("No album is ticked")
    expect(page.get_by_role("button", name="Write to 0 songs")).to_be_disabled()


def test_a_song_with_guests_is_in_the_artists_albums_as_the_file_is_read_and_there_is_nothing_to_write(page, live) -> None:
    make_track(live.library / "Kanye West" / "Late Registration", "01 - Gold Digger.mp3", title="Gold Digger", artist="Kanye West feat. Jamie Foxx", album="Late Registration", tracknumber=1)
    make_track(live.library / "Kanye West" / "Late Registration", "02 - Touch the Sky.mp3", title="Touch the Sky", artist="Kanye West", album="Late Registration", tracknumber=2)
    add_library(page, live)

    assert [one["name"] for one in api(page, "/artists?q=Kanye")["items"]] == ["Kanye West"]
    open_page(page)
    look(page)

    expect(page.locator(".fix-look")).to_have_text("Every album in your library is already one album.")


# ============================================================================================================================== an edition in the name, and a song that two fixes write to


def with_dirt(page, live) -> dict[str, Path]:
    """The test library, and Dirt: three songs on the album and a fourth that has a mark after its artist and an edition in the name of its album (two fixes write to it)."""
    files = {}
    for number, (title, artist, album) in enumerate(
        [("Rooster", "Alice In Chains", "Dirt"), ("Them Bones", "Alice In Chains", "Dirt"), ("Down in a Hole", "Alice In Chains", "Dirt"), ("Would?", "Alice In Chains\U0001f918", "Dirt (2022 Remaster)")], start=1
    ):
        files[title] = make_track(live.library / "Alice In Chains" / "Dirt", f"{number:02d} - {title}.mp3", title=title, artist=artist, album=album, tracknumber=number)
    add_library(page, live)
    return files


def test_an_album_with_an_edition_in_its_name_is_one_album_with_the_one_without(page, live) -> None:
    files = with_dirt(page, live)
    open_page(page)

    look(page)

    expect(cards(page)).to_have_count(2)
    album = card(page, "Dirt")
    expect(album.locator(".chip")).to_have_text("Albums in pieces")
    expect(album.locator(".fix-says")).to_have_text("The album name “Dirt” is written to 1 song.")
    expect(album.locator(".fix-row .fix-change").first.locator("s")).to_have_text("Dirt (2022 Remaster)")
    expect(album.locator(".fix-row .fix-change").first.locator("b")).to_have_text("Dirt")
    assert tags_of(files["Would?"])["album"] == "Dirt (2022 Remaster)"


def test_a_song_that_two_cards_write_to_is_counted_once_and_written_once_with_both(page, live) -> None:
    files = with_dirt(page, live)
    open_page(page)
    look(page)

    expect(page.locator(".fix-look")).to_contain_text("1 song would be written to, in 1 album and 1 artist.")
    expect(page.locator(".fix-chosen")).to_have_text("1 album and 1 artist ticked")
    expect(page.get_by_role("button", name="Write to 1 song")).to_be_enabled()  # (it is one song: two cards write to it)
    card(page, "Alice In Chains").locator("input[type=checkbox]").uncheck()
    expect(page.locator(".fix-chosen")).to_have_text("1 album ticked")
    expect(page.get_by_role("button", name="Write to 1 song")).to_be_enabled()
    card(page, "Alice In Chains").locator("input[type=checkbox]").check()
    card(page, "Dirt").locator("input[type=checkbox]").uncheck()
    expect(page.get_by_role("button", name="Write to 1 song")).to_be_enabled()
    card(page, "Dirt").locator("input[type=checkbox]").check()

    page.get_by_role("button", name="Write to 1 song").click()
    expect(page.locator(".modal")).to_contain_text("shown for 1 album and 1 artist are written into the files themselves")
    page.locator(".modal").get_by_role("button", name="Write to 1 song").click()

    expect(page.locator(".fix-look")).to_have_text("Every album in your library is already one album.")
    assert {key: tags_of(files["Would?"])[key] for key in ("artist", "album")} == {"artist": "Alice In Chains", "album": "Dirt"}
    assert [one["name"] for one in api(page, "/artists?q=Alice")["items"]] == ["Alice In Chains"]
    page.locator(".batch-row").first.get_by_role("button", name="Undo").click()
    expect(page.locator(".fix-look")).to_contain_text("1 song would be written to, in 1 album and 1 artist")
    assert {key: tags_of(files["Would?"])[key] for key in ("artist", "album")} == {"artist": "Alice In Chains\U0001f918", "album": "Dirt (2022 Remaster)"}


# ============================================================================================================================== years that cannot be right


@pytest.fixture
def brain(monkeypatch: pytest.MonkeyPatch) -> Brain:
    fake = Brain()
    monkeypatch.setattr(musicbrainz_client, "Lookup", lambda: fake)
    monkeypatch.setattr(musicbrainz_client, "configure", lambda *args: fake.configured.append(args))
    return fake


def with_epoch(page, live, *, contact: bool = True) -> dict[str, Path]:
    """The test library, and two albums of Alice In Chains: Dirt, whose three songs say 1970, and Facelift, whose songs say 1990 and one of them 1970."""
    files = {}
    for number, (title, album, year) in enumerate(
        [("Rooster", "Dirt", "1970"), ("Them Bones", "Dirt", "1970-01-01"), ("Would?", "Dirt", "1970"), ("Man in the Box", "Facelift", "1990"), ("Bleed the Freak", "Facelift", "1990"), ("I Can't Remember", "Facelift", "1970")],
        start=1,
    ):
        files[title] = make_track(live.library / "Alice In Chains" / album, f"{number:02d} - {title}.mp3", title=title, artist="Alice In Chains", albumartist="Alice In Chains", album=album, tracknumber=(number - 1) % 3 + 1, date=year)
    add_library(page, live)
    if contact:
        live.ctx.config.musicbrainz.contact = "me@example.com"
    return files


def test_the_song_of_1970_on_an_album_of_1990_is_given_1990_and_the_album_nothing_says_is_one_to_ask_about(page, live) -> None:
    files = with_epoch(page, live)
    open_page(page)

    look(page)

    expect(page.locator(".fix-look")).to_contain_text("1 song would be written to, in 1 album year.")
    expect(cards(page)).to_have_count(1)
    one = card(page, "Facelift")
    expect(one.locator(".chip")).to_have_text("Years that cannot be right")
    expect(one.locator(".fix-title")).to_have_text("Facelift · Alice In Chains")
    expect(one.locator(".fix-says")).to_have_text("The year 1990 is written to 1 song: the year that the other songs of this album have.")
    expect(one.locator(".fix-from")).to_have_text("The year now: 1970 (1)")
    expect(one.locator(".fix-row .fix-change em")).to_have_text("Year")
    expect(one.locator(".fix-row .fix-change s")).to_have_text("1970")
    expect(one.locator(".fix-row .fix-change b")).to_have_text("1990")
    expect(one.locator("input[type=checkbox]")).to_be_checked()
    ask = page.locator(".fix-ask")
    expect(ask).to_contain_text("1 album has songs with the year 1970 (or another that cannot be right) and nothing in the songs says what year it is. MusicBrainz may know.")
    expect(ask.get_by_role("button", name="Ask MusicBrainz about 1 album")).to_be_enabled()
    page.locator(".fix-left summary").click()
    expect(page.locator(".fix-left li")).to_have_text(["Dirt 3 songs: nothing in its songs says what year it is, and MusicBrainz has not been asked (the album is by Alice In Chains)."])
    assert tags_of(files["I Can't Remember"])["date"] == "1970"  # (a look writes nothing)


def test_asking_musicbrainz_gives_the_other_album_its_year_and_both_are_written_and_undone_with_one_tap(page, live, brain) -> None:
    files = with_epoch(page, live)
    open_page(page)
    look(page)

    page.get_by_role("button", name="Ask MusicBrainz about 1 album").click()

    expect(page.locator(".toast").filter(has_text="MusicBrainz gave the year of the album.")).to_be_visible()
    expect(cards(page)).to_have_count(2)  # (the page looks again by itself)
    expect(page.locator(".fix-ask")).to_have_count(0)
    expect(card(page, "Dirt").locator(".fix-says")).to_have_text("The year 1992 is written to 3 songs: the year MusicBrainz gives for this album.")
    expect(page.locator(".fix-chosen")).to_have_text("2 album years ticked")
    assert len(brain.asked) == 1 and '"Dirt"' in brain.asked[0]
    page.get_by_role("button", name="Write to 4 songs").click()
    expect(page.locator(".modal")).to_contain_text("shown for 2 album years are written into the files themselves")
    page.locator(".modal").get_by_role("button", name="Write to 4 songs").click()

    expect(page.locator(".fix-look")).to_have_text("Every album in your library is already one album.")
    assert [tags_of(files[title])["date"] for title in ("Rooster", "Them Bones", "Would?", "I Can't Remember")] == ["1992", "1992", "1992", "1990"]
    with live.ctx.db() as conn:
        assert {row["title"]: row["year"] for row in conn.execute("SELECT title, year FROM tracks WHERE artist = 'Alice In Chains'")}["Rooster"] == 1992
    page.locator(".batch-row").first.get_by_role("button", name="Undo").click()
    expect(page.locator(".fix-look")).to_contain_text("4 songs would be written to, in 2 album years.")
    assert [tags_of(files[title])["date"] for title in ("Rooster", "Them Bones", "Would?", "I Can't Remember")] == ["1970", "1970-01-01", "1970", "1970"]


def test_musicbrainz_cannot_be_asked_without_the_contact_address_and_the_page_says_where_to_add_it(page, live, brain) -> None:
    with_epoch(page, live, contact=False)
    open_page(page)

    look(page)

    ask = page.locator(".fix-ask")
    expect(ask).to_contain_text("MusicBrainz asks every app to send a contact email with its requests: add yours in Settings first.")
    expect(ask.get_by_role("button", name="Ask MusicBrainz about 1 album")).to_be_disabled()
    assert brain.asked == []


def test_the_years_card_can_be_unticked_and_then_nothing_is_written(page, live) -> None:
    files = with_epoch(page, live)
    open_page(page)
    look(page)

    card(page, "Facelift").locator("input[type=checkbox]").uncheck()

    expect(page.locator(".fix-chosen")).to_have_text("No album is ticked")
    expect(page.get_by_role("button", name="Write to 0 songs")).to_be_disabled()
    assert tags_of(files["I Can't Remember"])["date"] == "1970"



# ============================================================================================================================== songs that have lost their album


@pytest.fixture
def songs_brain(monkeypatch: pytest.MonkeyPatch) -> SongBrain:
    """MusicBrainz as far as the album of a song goes (the tests of the web routes have it): it knows two of the three songs."""
    fake = SongBrain()
    monkeypatch.setattr(musicbrainz_client, "Lookup", lambda: fake)
    monkeypatch.setattr(musicbrainz_client, "configure", lambda *args: fake.configured.append(args))
    return fake


def with_singles(page, live, *, contact: bool = True) -> dict[str, Path]:
    """The test library, and Late Registration as a store filed it, and three songs that have lost their album: a single that is its own title, a song with no album at all and a song that
    MusicBrainz knows nothing of."""
    files = {}
    for number, (title, artist) in enumerate([("Wake Up Mr. West", "Kanye West"), ("Heard 'Em Say", "Kanye West, Adam Levine"), ("Touch the Sky", "Kanye West, Lupe Fiasco")], start=1):
        files[title] = make_track(live.library / "Kanye West" / "Late Registration", f"{number:02d} - {title}.mp3", title=title, artist=artist, album="Late Registration", tracknumber=number, date="2005")
    files["Gold Digger"] = make_track(live.library / "Singles", "Gold Digger.mp3", title="Gold Digger", artist="Kanye West", album="Gold Digger", tracknumber=1)
    files["Jesus Walks"] = make_track(live.library / "Singles", "Jesus Walks.mp3", title="Jesus Walks", artist="Kanye West")
    files["Obscure Song"] = make_track(live.library / "Singles", "Obscure Song.mp3", title="Obscure Song", artist="Nobody Special", album="Obscure Song", tracknumber=1)
    add_library(page, live)
    if contact:
        live.ctx.config.musicbrainz.contact = "me@example.com"
    return files


def ask_songs(page) -> None:
    page.get_by_role("button", name="Ask MusicBrainz about 3 songs").click()
    expect(page.locator(".toast").filter(has_text="MusicBrainz knows an album of 2 of the 3 songs it was asked about; it has none for the other.")).to_be_visible()
    expect(page.locator(".fix-ask")).to_have_count(0)  # (the page looks again by itself, and nothing is left to ask)


def test_the_songs_that_have_lost_their_album_are_told_and_musicbrainz_can_be_asked_about_them(page, live, songs_brain) -> None:
    files = with_singles(page, live)
    open_page(page)

    look(page)

    ask = page.locator(".fix-ask")
    expect(ask).to_contain_text("3 songs have no album of their own (it is empty, or only the name of the song) and your listening history does not say which. MusicBrainz may know which album each was first released on.")
    expect(ask.get_by_role("button", name="Ask MusicBrainz about 3 songs")).to_be_enabled()
    expect(cards(page)).to_have_count(1)  # (Late Registration's own songs: the three others have no album to be joined to, and nothing is guessed)
    assert songs_brain.asked == [] and tags_of(files["Gold Digger"])["album"] == "Gold Digger"  # (a look asks nothing and writes nothing)


def test_asking_musicbrainz_offers_each_song_the_album_with_its_number_and_year_and_they_start_unticked(page, live, songs_brain) -> None:
    with_singles(page, live)
    open_page(page)
    look(page)

    ask_songs(page)

    assert sorted(songs_brain.asked) == [("Kanye West", "Gold Digger"), ("Kanye West", "Jesus Walks"), ("Nobody Special", "Obscure Song")]
    expect(cards(page)).to_have_count(2)
    dropout = card(page, "The College Dropout")
    expect(dropout.locator(".chip")).to_have_text("Albums for songs that have none")
    expect(dropout.locator(".fix-says li")).to_have_text([
        "The number of the song on the album is written to 1 song.",
        "The year 2004 is written to 1 song: the year this album came out, as MusicBrainz has it.",
        "1 song is given the album “The College Dropout” that MusicBrainz knows it first on.",
    ])
    expect(dropout.locator(".fix-row .fix-change")).to_have_text(["Album(no album)The College Dropout", "Track(no number)4", "Year(no year)2004"])
    expect(dropout.locator(".fix-notes")).to_have_text("The first album that MusicBrainz knows this song on.")
    late = card(page, "Late Registration")
    expect(late.locator(".chip")).to_have_text(["Albums in pieces", "With songs named by MusicBrainz"])
    expect(late.locator(".fix-says li")).to_contain_text(["1 song is given the album “Late Registration” that MusicBrainz knows it first on."])
    expect(dropout.locator("input[type=checkbox]")).not_to_be_checked()
    expect(late.locator("input[type=checkbox]")).not_to_be_checked()
    expect(page.locator(".fix-chosen")).to_have_text("No album is ticked")
    expect(page.get_by_role("button", name="Write to 0 songs")).to_be_disabled()
    expect(page.locator(".hint-card.subtle")).to_contain_text("MusicBrainz has been asked about 3 songs that had lost their album: it knows an album of 2.")


def test_the_suggestions_are_written_with_the_number_and_the_year_when_they_are_ticked_and_undone_with_one_tap(page, live, songs_brain) -> None:
    files = with_singles(page, live)
    before = {title: tags_of(path) for title, path in files.items()}
    open_page(page)
    look(page)
    ask_songs(page)

    page.get_by_role("button", name="Tick all", exact=True).click()
    expect(page.locator(".fix-chosen")).to_have_text("2 albums ticked")
    write(page, 4)

    expect(page.get_by_text("Updated tags on 4 songs")).to_be_visible()
    gold, walks = tags_of(files["Gold Digger"]), tags_of(files["Jesus Walks"])
    assert (gold["album"], gold["tracknumber"], gold["date"]) == ("Late Registration", "5", "2005")
    assert (walks["album"], walks["tracknumber"], walks["date"]) == ("The College Dropout", "4", "2004")
    assert tags_of(files["Heard 'Em Say"])["albumartist"] == "Kanye West"
    assert tags_of(files["Obscure Song"])["album"] == "Obscure Song"  # (what MusicBrainz knows nothing of is left as it was)
    expect(page.locator(".fix-look")).to_have_text("Every album in your library is already one album.")
    page.get_by_role("button", name="Undo", exact=True).first.click()
    expect(page.get_by_text("Undone: 4 songs restored")).to_be_visible()
    assert {title: tags_of(path) for title, path in files.items()} == before


def test_what_musicbrainz_has_no_album_for_is_not_asked_again_by_the_next_look(page, live, songs_brain) -> None:
    with_singles(page, live)
    open_page(page)
    look(page)
    ask_songs(page)

    page.get_by_role("button", name="Look again").click()

    expect(page.locator(".fix-look")).to_be_visible()
    expect(page.locator(".fix-ask")).to_have_count(0)
    assert len(songs_brain.asked) == 3  # (three songs, three questions, and the look after the answers asked nothing)


def test_musicbrainz_cannot_be_asked_the_albums_of_songs_without_the_contact_address_and_the_page_says_where_to_add_it(page, live, songs_brain) -> None:
    with_singles(page, live, contact=False)
    open_page(page)

    look(page)

    ask = page.locator(".fix-ask")
    expect(ask).to_contain_text("MusicBrainz asks every app to send a contact email with its requests: add yours in Settings first.")
    expect(ask.get_by_role("button", name="Ask MusicBrainz about 3 songs")).to_be_disabled()
    assert songs_brain.asked == []


def test_with_songs_to_ask_about_and_albums_of_1970_the_page_says_to_ask_about_the_songs_first(page, live, songs_brain) -> None:
    for number, title in enumerate(["Rooster", "Them Bones", "Would?"], start=1):
        make_track(live.library / "Alice In Chains" / "Dirt", f"{number:02d} - {title}.mp3", title=title, artist="Alice In Chains", albumartist="Alice In Chains", album="Dirt", tracknumber=number, date="1970")
    with_singles(page, live)
    open_page(page)

    look(page)

    asks = page.locator(".fix-ask")
    expect(asks).to_have_count(2)
    expect(asks.nth(0)).to_contain_text("3 songs have no album of their own")
    expect(asks.nth(1)).to_contain_text("1 album has songs with the year 1970")
    expect(asks.nth(1)).to_contain_text("Ask about the songs above first: once they are on their real albums, fewer albums are left to ask about.")
    page.get_by_role("button", name="Ask MusicBrainz about 3 songs").click()
    expect(page.locator(".toast").filter(has_text="MusicBrainz knows an album of 2 of the 3 songs it was asked about")).to_be_visible()
    expect(page.locator(".fix-ask")).to_have_count(1)  # (the songs were asked about: what is left is the album of 1970, and it no longer says to ask about the songs first)
    expect(page.locator(".fix-ask")).to_contain_text("1 album has songs with the year 1970")
    expect(page.locator(".fix-ask")).not_to_contain_text("Ask about the songs above first")


def test_while_the_songs_are_asked_about_the_page_says_so_and_nothing_else_can_be_started_from_it(page, live, songs_brain) -> None:
    import threading

    with_singles(page, live)
    open_page(page)
    look(page)
    songs_brain.gate = threading.Event()
    try:
        page.get_by_role("button", name="Ask MusicBrainz about 3 songs").click()

        expect(page.locator(".job-banner")).to_contain_text("Asking MusicBrainz for the album of 3 songs")
        expect(page.get_by_role("button", name="Ask MusicBrainz about 3 songs")).to_be_disabled()
        expect(page.get_by_role("button", name="Look again")).to_be_disabled()
    finally:
        songs_brain.gate.set()
    expect(page.locator(".toast").filter(has_text="MusicBrainz knows an album of 2 of the 3 songs it was asked about")).to_be_visible()
    expect(page.get_by_role("button", name="Look again")).to_be_enabled()


def test_a_stop_while_the_songs_are_asked_about_keeps_what_musicbrainz_said_and_tells_so(page, live, songs_brain) -> None:
    import threading

    with_singles(page, live)
    open_page(page)
    look(page)
    songs_brain.gate = threading.Event()
    page.get_by_role("button", name="Ask MusicBrainz about 3 songs").click()
    expect(page.locator(".job-banner")).to_contain_text("Asking MusicBrainz for the album of 3 songs")
    job = next(job for job in live.ctx.jobs.active() if job.kind == "song-albums")
    live.ctx.jobs.cancel(job.id)
    songs_brain.gate.set()

    expect(page.locator(".toast").filter(has_text="Stopped. What MusicBrainz has said is kept.")).to_be_visible()


def test_a_song_the_history_names_is_not_asked_about(page, live, songs_brain) -> None:
    with_singles(page, live)
    with live.ctx.db() as conn:
        conn.execute(
            "INSERT INTO play_history (track_id, source, played_at_epoch, ms_played, raw_artist_name, raw_track_name, raw_album_name) VALUES (NULL, 'spotify_import', 1700000000, 200000, "
            "'Kanye West', 'Gold Digger', 'Late Registration')"
        )
        conn.commit()
    open_page(page)

    look(page)

    expect(page.locator(".fix-ask")).to_contain_text("2 songs have no album of their own")
    expect(card(page, "Late Registration").locator(".chip")).to_have_text(["Albums in pieces"])  # (the history's name is a suggestion of its own kind of card, and starts as before)


@pytest.mark.parametrize("theme", ["dark", "light"])
@pytest.mark.parametrize("state", ["to-ask", "asked"])
def test_the_songs_that_have_lost_their_album_pass_axe_in_both_themes(page, live, songs_brain, state: str, theme: str) -> None:
    page.emulate_media(reduced_motion="reduce")
    with_singles(page, live)
    page.evaluate("(theme) => import('/static/js/state.js').then((s) => s.setTheme(theme))", theme)
    open_page(page)
    look(page)
    if state == "asked":
        ask_songs(page)
        expect(cards(page)).to_have_count(2)
    settled(page)

    assert violations(page) == []


def test_the_page_does_not_run_over_the_edge_of_a_phone_with_the_songs_to_ask_about_and_the_suggestions(phone, live, songs_brain) -> None:
    with_singles(phone, live)
    open_page(phone)
    look(phone)
    assert phone.evaluate("document.documentElement.scrollWidth <= window.innerWidth + 1")
    phone.get_by_role("button", name="Ask MusicBrainz about 3 songs").click()
    expect(phone.locator(".fix-ask")).to_have_count(0)
    wait_until(phone, "document.querySelectorAll('.fix-card').length === 2")

    assert phone.evaluate("document.documentElement.scrollWidth <= window.innerWidth + 1")
    for box in phone.locator(".fix-card").all():
        edge = box.bounding_box()
        assert edge is not None and edge["x"] >= 0 and edge["x"] + edge["width"] <= 391
    head = card(phone, "Late Registration").locator(".fix-head")
    box, name = head.locator("input[type=checkbox]").bounding_box(), head.locator(".fix-title").bounding_box()
    assert box is not None and name is not None and box["x"] < name["x"]
    assert name["y"] < box["y"] + box["height"] and box["y"] < name["y"] + name["height"]  # (the two chips of the card wrap under the name: the tick box is not pushed away from it)


# ============================================================================================================================== titles that start with the number of the song


NUMBERED = [("01 - Wake Up Mr. West", 1), ("02 - Heard 'Em Say", 2), ("3. Touch the Sky", 3), ("99 Problems", 4), ("7 Rings", 5), ("5 - Hey Mama", 6)]
WRITTEN = {"01 - Wake Up Mr. West": "Wake Up Mr. West", "02 - Heard 'Em Say": "Heard 'Em Say", "3. Touch the Sky": "Touch the Sky"}


def of_kind(page, chip: str):
    """The card that has this kind's name on it (an album can have two cards: its pieces, and its titles)."""
    return page.locator(".fix-card", has=page.locator(".chip", has_text=chip))


def with_numbers(page, live) -> dict[str, Path]:
    """The test library, and Late Registration as a program that names files by number leaves it: three songs whose title starts with their own number ("01 - ", "02 - " and "3. ") and three
    that start with a number that is not theirs ("99 Problems", "7 Rings" and "5 - Hey Mama", which is the sixth song)."""
    files = {}
    for title, number in NUMBERED:
        files[title] = make_track(live.library / "Kanye West" / "Late Registration", f"{number:02d}.mp3", title=title, artist="Kanye West", albumartist="Kanye West", album="Late Registration", tracknumber=number)
    add_library(page, live)
    return files


def with_numbers_and_guests(page, live) -> dict[str, Path]:
    """The test library, and Late Registration with a guest after the artist on two songs (Fix albums joins it) and a number in the title of two songs: the second song is in both fixes."""
    files = {}
    for number, (title, artist) in enumerate(
        [("01 - Wake Up Mr. West", "Kanye West"), ("02 - Heard 'Em Say", "Kanye West, Adam Levine"), ("Touch the Sky", "Kanye West, Lupe Fiasco"), ("Gold Digger", "Kanye West")], start=1
    ):
        files[title] = make_track(live.library / "Kanye West" / "Late Registration", f"{number:02d}.mp3", title=title, artist=artist, album="Late Registration", tracknumber=number)
    add_library(page, live)
    return files


def test_titles_that_start_with_their_number_are_a_kind_of_their_own_that_starts_ticked_and_shows_each_song_before_and_after(page, live) -> None:
    files = with_numbers(page, live)
    open_page(page)

    look(page)

    expect(page.locator(".fix-look")).to_have_text("3 songs would be written to, in 1 album’s titles.")  # (no album is joined: nothing is said of how many albums that makes)
    expect(cards(page)).to_have_count(1)
    one = card(page, "Late Registration")
    expect(one.locator(".fix-title")).to_have_text("Late Registration · Kanye West")
    expect(one.locator(".chip")).to_have_text("Titles that start with their number")
    expect(one.locator(".fix-says")).to_have_text("The title is written without the number it starts with (the number of the song on its album) in 3 songs.")
    expect(one.locator(".fix-from")).to_have_count(0)
    expect(one.get_by_text("3 of 6 songs written to")).to_be_visible()
    expect(one.locator(".fix-row")).to_have_count(3)  # (the songs that stay are not listed)
    expect(one.locator(".fix-row strong")).to_have_text(["01 - Wake Up Mr. West", "02 - Heard 'Em Say", "3. Touch the Sky"])
    first = one.locator(".fix-row").first
    expect(first.locator(".fix-change")).to_have_count(1)
    expect(first.locator(".fix-change em")).to_have_text("Title")
    expect(first.locator(".fix-change s")).to_have_text("01 - Wake Up Mr. West")
    expect(first.locator(".fix-change b")).to_have_text("Wake Up Mr. West")
    expect(one.locator(".fix-row").nth(2).locator(".fix-change s")).to_have_text("3. Touch the Sky")
    expect(one.locator(".fix-row").nth(2).locator(".fix-change b")).to_have_text("Touch the Sky")
    for stays in ("99 Problems", "7 Rings", "5 - Hey Mama"):
        expect(one.get_by_text(stays)).to_have_count(0)
    expect(one.locator("input[type=checkbox]")).to_be_checked()
    expect(page.locator(".fix-chosen")).to_have_text("1 album’s titles ticked")
    expect(page.get_by_role("button", name="Write to 3 songs")).to_be_enabled()
    expect(page.locator(".chip-row[aria-label='Which albums'] button")).to_have_text(["All 1", "Titles that start with their number 1"])
    assert all(tags_of(path)["title"] == title for title, path in files.items())  # (a look writes nothing)


def test_the_page_says_before_any_look_that_it_writes_titles_without_the_number_of_the_song(page, live) -> None:
    add_library(page, live)

    open_page(page)

    expect(page.locator(".page-header p.subtle")).to_contain_text("Titles that start with the number of the song, such as “01 - Intro”, are written without it.")


def test_the_kind_of_the_titles_says_what_it_does_and_what_it_leaves(page, live) -> None:
    with_numbers(page, live)
    open_page(page)
    look(page)

    page.locator(".chip-row[aria-label='Which albums'] button").nth(1).click()

    expect(cards(page)).to_have_count(1)
    expect(page.locator(".dup-help")).to_contain_text("The number is taken out of the title, so it is “Intro”.")
    expect(page.locator(".dup-help")).to_contain_text("“99 Problems” and “7 Rings” are left as they are.")
    expect(page.locator(".dup-help")).to_contain_text("every song is listed with its title before and after")


def test_the_titles_are_written_without_their_number_and_nothing_else_of_any_song_changes_and_one_undo_puts_them_back(page, live) -> None:
    files = with_numbers(page, live)
    before = {title: tags_of(path) for title, path in files.items()}
    open_page(page)
    look(page)

    page.get_by_role("button", name="Write to 3 songs").click()
    expect(page.locator(".modal")).to_contain_text("the title")
    expect(page.locator(".modal")).to_contain_text("shown for 1 album’s titles are written into the files themselves")
    page.locator(".modal").get_by_role("button", name="Write to 3 songs").click()

    expect(page.get_by_text("Updated tags on 3 songs")).to_be_visible()
    expected = {title: {**tags, "title": WRITTEN[title]} if title in WRITTEN else tags for title, tags in before.items()}
    assert {title: tags_of(path) for title, path in files.items()} == expected  # (three titles, and not one other tag of any song)
    expect(page.locator(".fix-look")).to_have_text("Every album in your library is already one album.")
    with live.ctx.db() as conn:
        assert {row["title"] for row in conn.execute("SELECT title FROM tracks WHERE artist = 'Kanye West'")} == {"Wake Up Mr. West", "Heard 'Em Say", "Touch the Sky", "99 Problems", "7 Rings", "5 - Hey Mama"}
    recent = page.locator(".batch-row")
    expect(recent).to_have_count(1)
    expect(recent).to_contain_text("3 songs · title")
    page.get_by_role("button", name="Undo", exact=True).first.click()

    expect(page.get_by_text("Undone: 3 songs restored")).to_be_visible()
    assert {title: tags_of(path) for title, path in files.items()} == before
    expect(cards(page)).to_have_count(1)  # (the page looked again: the numbers are in the titles again)
    expect(page.locator(".fix-look")).to_have_text("3 songs would be written to, in 1 album’s titles.")


def test_the_titles_can_be_undone_later_from_the_recent_changes_of_the_page(page, live) -> None:
    files = with_numbers(page, live)
    before = {title: tags_of(path) for title, path in files.items()}
    open_page(page)
    look(page)
    write(page, 3)
    expect(page.get_by_text("Updated tags on 3 songs")).to_be_visible()
    page.evaluate("location.hash = '#/tools'")
    page.evaluate("location.hash = '#/tools/albums'")

    recent = page.locator(".batch-row")
    expect(recent).to_have_count(1)
    expect(recent).to_contain_text("3 songs · title")
    recent.get_by_role("button", name="Undo").click()

    expect(page.get_by_text("Undone: 3 songs restored")).to_be_visible()
    assert {title: tags_of(path) for title, path in files.items()} == before


def test_the_card_of_the_titles_can_be_unticked_and_then_nothing_is_written(page, live) -> None:
    files = with_numbers(page, live)
    open_page(page)
    look(page)

    card(page, "Late Registration").locator("input[type=checkbox]").uncheck()

    expect(page.locator(".fix-chosen")).to_have_text("No album is ticked")
    expect(page.get_by_role("button", name="Write to 0 songs")).to_be_disabled()
    assert all(tags_of(path)["title"] == title for title, path in files.items())


def test_the_tools_page_says_the_albums_to_fix_after_a_look_that_found_titles_and_the_card_says_what_the_page_does_with_them(page, live) -> None:
    with_numbers(page, live)
    open_page(page)
    look(page)

    page.evaluate("location.hash = '#/tools'")

    tool = page.locator(".tool-card", has_text="Fix albums")
    expect(tool.locator(".tool-status")).to_have_text("1 album to fix")
    expect(tool).to_contain_text("Titles that start with the number of the song, such as 01 - Intro on track 1, are written without it.")


def test_the_task_list_says_how_many_songs_the_titles_would_be_written_to(page, live) -> None:
    with_numbers(page, live)
    open_page(page)
    look(page)

    page.get_by_role("button", name="Background tasks").click()

    expect(page.locator(".tasks-popover .task", has_text="Looking for albums in pieces")).to_contain_text("1 album to fix · 3 songs to write to")


def test_a_song_that_a_join_and_the_titles_both_write_to_is_counted_once_and_written_once_with_both(page, live) -> None:
    files = with_numbers_and_guests(page, live)
    before = {title: tags_of(path) for title, path in files.items()}
    open_page(page)
    look(page)

    expect(cards(page)).to_have_count(2)
    expect(page.locator(".fix-look")).to_contain_text("3 songs would be written to, in 1 album and 1 album’s titles.")
    expect(page.locator(".fix-chosen")).to_have_text("1 album and 1 album’s titles ticked")
    expect(page.get_by_role("button", name="Write to 3 songs")).to_be_enabled()  # (the second song is in both cards: two and two songs are three)
    of_kind(page, "Titles that start with their number").locator("input[type=checkbox]").uncheck()
    expect(page.locator(".fix-chosen")).to_have_text("1 album ticked")
    expect(page.get_by_role("button", name="Write to 2 songs")).to_be_enabled()
    of_kind(page, "Titles that start with their number").locator("input[type=checkbox]").check()
    of_kind(page, "Albums in pieces").locator("input[type=checkbox]").uncheck()
    expect(page.locator(".fix-chosen")).to_have_text("1 album’s titles ticked")
    expect(page.get_by_role("button", name="Write to 2 songs")).to_be_enabled()
    of_kind(page, "Albums in pieces").locator("input[type=checkbox]").check()

    page.get_by_role("button", name="Write to 3 songs").click()
    expect(page.locator(".modal")).to_contain_text("shown for 1 album and 1 album’s titles are written into the files themselves")
    page.locator(".modal").get_by_role("button", name="Write to 3 songs").click()

    expect(page.get_by_text("Updated tags on 3 songs")).to_be_visible()
    heard = tags_of(files["02 - Heard 'Em Say"])
    assert (heard["title"], heard["albumartist"]) == ("Heard 'Em Say", "Kanye West")
    assert tags_of(files["01 - Wake Up Mr. West"])["title"] == "Wake Up Mr. West" and "albumartist" not in tags_of(files["Gold Digger"])
    expect(page.locator(".fix-look")).to_have_text("Every album in your library is already one album.")
    expect(page.locator(".batch-row")).to_contain_text("3 songs · album artist, title")
    page.locator(".batch-row").first.get_by_role("button", name="Undo").click()
    expect(page.get_by_text("Undone: 3 songs restored")).to_be_visible()
    assert {title: tags_of(path) for title, path in files.items()} == before


def test_a_long_title_is_shown_in_full_before_and_after_and_does_not_run_over_the_edge_of_a_phone(phone, live) -> None:
    long = "Everything I Do (I Do It for You) (Theme from the Motion Picture Robin Hood: Prince of Thieves) [Remastered 2007 Version]"
    make_track(live.library / "Bryan Adams" / "Waking Up the Neighbours", "01.mp3", title=f"01 - {long}", artist="Bryan Adams", albumartist="Bryan Adams", album="Waking Up the Neighbours", tracknumber=1)
    add_library(phone, live)
    open_page(phone)
    look(phone)
    wait_until(phone, "document.querySelectorAll('.fix-card').length === 1")

    assert phone.evaluate("document.documentElement.scrollWidth <= window.innerWidth + 1")
    row = card(phone, "Waking Up the Neighbours").locator(".fix-row")
    expect(row.locator(".fix-change s")).to_have_text(f"01 - {long}")
    expect(row.locator(".fix-change b")).to_have_text(long)  # (the page does not cut it)
    for box in phone.locator(".fix-card").all():
        edge = box.bounding_box()
        assert edge is not None and edge["x"] >= 0 and edge["x"] + edge["width"] <= 391


@pytest.mark.parametrize("theme", ["dark", "light"])
def test_the_titles_pass_axe_in_both_themes(page, live, theme: str) -> None:
    page.emulate_media(reduced_motion="reduce")
    with_numbers(page, live)
    page.evaluate("(theme) => import('/static/js/state.js').then((s) => s.setTheme(theme))", theme)
    open_page(page)
    look(page)
    page.locator(".chip-row[aria-label='Which albums'] button").nth(1).click()
    expect(cards(page)).to_have_count(1)
    settled(page)

    assert violations(page) == []

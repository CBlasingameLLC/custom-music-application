"""Complete albums in the browser: the card on the tools page, the look-up, the albums that are in part, and an album page that lists every track with the ones the library does not have greyed out."""

from __future__ import annotations

import re

import pytest
from playwright.sync_api import expect

from musictoolkit.ingest import tracklistcache as cache
from musictoolkit.ingest import tracklists as T
from musictoolkit.integrations import musicbrainz_client
from musictoolkit.web import queries
from tests.conftest import make_track
from tests.e2e.conftest import add_library, api, wait_until
from tests.e2e.test_accessibility import settled, violations
from tests.test_web_tracklists import Brain

expect.set_options(timeout=15_000)

PLAYER = "import('/static/js/player.js')"
WALL = ["In the Flesh?", "The Thin Ice", "Another Brick in the Wall, Part 1", "The Happiest Days of Our Lives", "Mother", "Goodbye Blue Sky", "Hey You", "Comfortably Numb"]


@pytest.fixture
def brain(monkeypatch: pytest.MonkeyPatch) -> Brain:
    fake = Brain()
    monkeypatch.setattr(musicbrainz_client, "Lookup", lambda: fake)
    monkeypatch.setattr(musicbrainz_client, "configure", lambda *args: None)
    return fake


def with_albums(page, live, *, contact: str = "me@example.com") -> None:
    """Three songs of The Wall (named by the alphabet, with no numbers on them), two of Animals, and an album that MusicBrainz does not know (on top of the three albums the test library has: six in all)."""
    for number, title in enumerate(sorted(WALL[:3]), start=1):
        make_track(live.library / "Pink Floyd" / "The Wall", f"{number}.mp3", title=title, artist="Pink Floyd", album="The Wall")
    for number, title in enumerate(["Sheep", "Dogs"], start=1):
        make_track(live.library / "Pink Floyd" / "Animals", f"{number}.mp3", title=title, artist="Pink Floyd", album="Animals")
    for number, title in enumerate(["One", "Two"], start=1):
        make_track(live.library / "Me" / "Home Recording", f"{number}.mp3", title=title, artist="Me", album="Home Recording")
    add_library(page, live)
    live.ctx.config.musicbrainz.contact = contact


def open_page(page) -> None:
    page.evaluate("location.hash = '#/tools/tracklists'")
    expect(page.get_by_role("heading", name="Complete albums", level=1)).to_be_visible()


def look_up(page) -> None:
    page.get_by_role("button", name=re.compile(r"^Look up \d+ albums?$")).click()
    expect(page.get_by_text("tracklists found")).to_be_visible()


def open_album(page, album: str = "The Wall", artist: str = "Pink Floyd") -> None:
    page.evaluate(f"location.hash = '#/album/{queries.album_key(artist, album)}'")
    expect(page.get_by_role("heading", name=album, level=1)).to_be_visible()


def rows(page):
    return page.locator(".trow")


def queue(page) -> list[str]:
    return page.evaluate(f"{PLAYER}.then((m) => {{ const s = m.player.get(); return s.order.map((i) => s.items[i].title); }})")


def overflow(page) -> int:
    return page.evaluate("document.documentElement.scrollWidth - window.innerWidth")


# ============================================================================================================================== the tools page


def test_the_tools_page_has_a_card_that_says_how_many_albums_can_be_looked_up_and_opens_the_page(page, live) -> None:
    with_albums(page, live)

    page.evaluate("location.hash = '#/tools'")
    tool = page.locator(".tool-card", has_text="Complete albums")

    expect(tool).to_be_visible()
    expect(tool.locator("h2")).to_have_text("Complete albums")
    expect(tool.locator(".tool-status")).to_have_text("6 albums to look up")
    tool.click()
    expect(page.get_by_role("heading", name="Complete albums", level=1)).to_be_visible()


def test_the_page_says_how_many_albums_there_are_and_what_the_look_up_will_do(page, live, brain) -> None:
    with_albums(page, live)

    open_page(page)

    stats = page.locator(".stat-row .stat")
    expect(stats).to_have_count(4)
    expect(stats.nth(0).locator("strong")).to_have_text("6")
    expect(stats.nth(1).locator("strong")).to_have_text("0")
    expect(page.locator(".fix-look")).to_contain_text("6 albums could be looked up.")
    expect(page.get_by_role("button", name="Look up 6 albums")).to_be_enabled()
    expect(page.locator(".short-album")).to_have_count(0)


def test_without_a_contact_address_the_page_says_so_and_the_look_up_cannot_start(page, live, brain) -> None:
    with_albums(page, live, contact="")

    open_page(page)

    expect(page.locator(".hint-card").first).to_contain_text("MusicBrainz asks every app to send a contact email")
    expect(page.locator(".hint-card").first.get_by_role("link", name="Add yours in Settings")).to_have_attribute("href", re.compile("#/settings$"))
    expect(page.get_by_role("button", name="Look up 6 albums")).to_be_disabled()


def test_a_look_up_finds_the_tracklists_and_lists_the_albums_that_are_in_part(page, live, brain) -> None:
    with_albums(page, live)
    open_page(page)

    look_up(page)

    expect(page.get_by_text("2 tracklists found, 4 albums MusicBrainz has nothing for.")).to_be_visible()
    stats = page.locator(".stat-row .stat strong")
    expect(stats).to_have_text(["6", "6", "2", "7"])
    listed = page.locator(".short-album")
    expect(listed).to_have_count(2)
    expect(listed.nth(0)).to_contain_text("The Wall")
    expect(listed.nth(0)).to_contain_text("1979 · Pink Floyd")
    expect(listed.nth(0)).to_contain_text("3 of 8 songs · 5 songs missing")
    expect(listed.nth(1)).to_contain_text("Animals")
    expect(listed.nth(1)).to_contain_text("2 of 4 songs · 2 songs missing")
    expect(page.get_by_text("2 albums are in part: 7 songs are not in your library.")).to_be_visible()
    expect(page.get_by_role("button", name="Ask about every album again").first).to_be_visible()


def test_an_album_that_is_in_part_links_to_its_page(page, live, brain) -> None:
    with_albums(page, live)
    open_page(page)
    look_up(page)

    page.locator(".short-album", has_text="The Wall").click()

    expect(page.get_by_role("heading", name="The Wall", level=1)).to_be_visible()
    expect(page.locator(".trow.ghost")).to_have_count(5)


def test_the_task_list_says_what_a_look_up_found(page, live, brain) -> None:
    with_albums(page, live)
    open_page(page)
    look_up(page)

    page.get_by_role("button", name="Background tasks").click()

    task = page.locator(".tasks-popover .task", has_text="Looking up 6 albums on MusicBrainz")
    expect(task).to_contain_text("2 tracklists found · 4 albums with nothing")
    jobs = [job for job in api(page, "/jobs")["jobs"] if job["kind"] == "tracklists"]
    assert [(job["title"], job["status"]) for job in jobs] == [("Looking up 6 albums on MusicBrainz", "done")]


def test_the_page_offers_to_ask_about_every_album_again_when_all_were_asked(page, live, brain) -> None:
    with_albums(page, live)
    open_page(page)
    look_up(page)
    brain.asked.clear()

    expect(page.get_by_role("button", name="Ask about every album again")).to_have_count(1)
    page.get_by_role("button", name="Ask about every album again").click()

    expect(page.get_by_text("2 tracklists found, 4 albums MusicBrainz has nothing for.")).to_have_count(2)  # (the message of the first look-up is still there, and the second's comes)
    assert len([call for call in brain.asked if call[0] == "search"]) == 6


# ============================================================================================================================== an album


def test_an_album_lists_every_track_with_the_missing_ones_greyed_out_in_the_artists_order(page, live, brain) -> None:
    with_albums(page, live)
    open_page(page)
    look_up(page)

    open_album(page)

    expect(rows(page)).to_have_count(8)
    titles = page.locator(".trow .title-text .t1")
    expect(titles.nth(0)).to_have_text("In the Flesh?")
    expect(titles.nth(1)).to_have_text("The Thin Ice")
    expect(titles.nth(2)).to_have_text("Another Brick in the Wall, Part 1")
    expect(titles.nth(3)).to_contain_text("The Happiest Days of Our Lives")
    ghosts = page.locator(".trow.ghost")
    expect(ghosts).to_have_count(5)
    expect(ghosts.nth(0)).to_contain_text("The Happiest Days of Our Lives")
    expect(ghosts.nth(0).locator(".badge.missing")).to_have_text("Not in your library")
    expect(ghosts.nth(0).locator(".num-text")).to_have_text("4")
    expect(ghosts.nth(4)).to_contain_text("Comfortably Numb")
    expect(page.locator(".trow:not(.ghost) .num-text")).to_have_text(["1", "2", "3"])
    expect(page.locator(".hero-text p").first).to_contain_text("3 of 8 songs")
    expect(page.locator(".album-note")).to_contain_text("5 songs are not in your library")
    expect(page.locator(".album-note")).to_contain_text("The tracklist is that of “The Wall” (1979) on MusicBrainz, and your songs are in its order.")


def test_a_greyed_out_track_has_no_play_button_no_menu_and_is_not_selected(page, live, brain) -> None:
    with_albums(page, live)
    open_page(page)
    look_up(page)
    open_album(page)
    ghost = page.locator(".trow.ghost").first

    expect(ghost).to_have_attribute("aria-disabled", "true")
    expect(ghost.locator(".row-play")).to_have_count(0)
    expect(ghost.locator("button")).to_have_count(0)
    ghost.click(force=True)  # (`force`: the row says it is disabled, and a person can still press it)
    ghost.dblclick(force=True)
    ghost.click(button="right", force=True)
    page.keyboard.press("Enter")

    expect(page.locator(".menu")).to_have_count(0)
    expect(page.locator(".trow.selected")).to_have_count(0)
    assert queue(page) == []


def test_select_all_takes_only_the_songs_the_library_has(page, live, brain) -> None:
    with_albums(page, live)
    open_page(page)
    look_up(page)
    open_album(page)

    page.locator(".trow:not(.ghost)").first.click()
    page.keyboard.press("Control+a")

    expect(page.locator(".trow.selected")).to_have_count(3)
    expect(page.locator(".selection-bar")).to_contain_text("3 songs selected")
    expect(page.locator(".trow.ghost.selected")).to_have_count(0)


def test_play_plays_the_songs_the_library_has_in_the_artists_order(page, live, brain) -> None:
    with_albums(page, live)
    open_page(page)
    look_up(page)
    open_album(page)

    page.locator(".hero-actions").get_by_role("button", name="Play", exact=True).click()

    wait_until(page, f"{PLAYER}.then((m) => m.player.get().items.length === 3)")
    assert queue(page) == ["In the Flesh?", "The Thin Ice", "Another Brick in the Wall, Part 1"]


def test_a_row_that_is_pressed_plays_that_song_and_not_the_one_at_its_number_among_the_rows(page, live, brain) -> None:
    with_albums(page, live)
    open_page(page)
    look_up(page)
    open_album(page)

    page.locator(".trow:not(.ghost)").nth(2).dblclick()

    wait_until(page, f"{PLAYER}.then((m) => m.player.get().items.length === 3)")
    current = page.evaluate(f"{PLAYER}.then((m) => {{ const s = m.player.get(); return s.items[s.order[s.pos]].title; }})")
    assert current == "Another Brick in the Wall, Part 1"


def test_the_songs_of_an_album_are_in_the_artists_order_when_the_album_is_played_from_its_card(page, live, brain) -> None:
    with_albums(page, live)
    open_page(page)
    look_up(page)
    page.evaluate("location.hash = '#/albums'")
    card = page.locator(".card", has_text="The Wall")

    card.hover()
    card.locator(".card-play").click()

    wait_until(page, f"{PLAYER}.then((m) => m.player.get().items.length === 3)")
    assert queue(page) == ["In the Flesh?", "The Thin Ice", "Another Brick in the Wall, Part 1"]


def test_an_album_card_says_how_many_songs_the_album_has_on_the_whole(page, live, brain) -> None:
    with_albums(page, live)
    open_page(page)
    look_up(page)

    page.evaluate("location.hash = '#/albums'")

    expect(page.locator(".card", has_text="The Wall").locator(".card-sub.of")).to_have_text("3 of 8 songs")
    expect(page.locator(".card", has_text="Animals").locator(".card-sub.of")).to_have_text("2 of 4 songs")
    expect(page.locator(".card", has_text="Home Recording").locator(".card-sub.of")).to_have_count(0)


# ============================================================================================================================== an album that has no tracklist (yet)


def test_an_album_that_was_never_asked_about_offers_to_find_its_tracklist_and_does_it(page, live, brain) -> None:
    with_albums(page, live)
    open_album(page)
    expect(page.locator(".album-note")).to_contain_text("comes from MusicBrainz")
    expect(page.locator(".trow.ghost")).to_have_count(0)

    page.get_by_role("button", name="Find the full tracklist").click()

    expect(page.locator(".trow.ghost")).to_have_count(5)
    expect(page.locator(".trow .title-text .t1").first).to_have_text("In the Flesh?")
    expect(page.get_by_role("button", name="Look up again")).to_be_visible()
    assert [call for call in brain.asked if call[0] == "search"] == [("search", 'releasegroup:"The Wall" AND artist:"Pink Floyd"')]


def test_an_album_that_musicbrainz_has_nothing_for_says_so_and_can_be_asked_again(page, live, brain) -> None:
    with_albums(page, live)
    open_album(page, "Home Recording", "Me")

    page.get_by_role("button", name="Find the full tracklist").click()

    expect(page.locator(".album-note")).to_contain_text("MusicBrainz has no album that fits this one")
    expect(page.get_by_role("button", name="Look up again")).to_be_visible()
    expect(page.locator(".trow.ghost")).to_have_count(0)


def test_without_a_contact_address_asking_for_one_album_says_what_to_do(page, live, brain) -> None:
    with_albums(page, live, contact="")
    page.allowed_statuses.add(409)
    open_album(page)

    page.get_by_role("button", name="Find the full tracklist").click()

    expect(page.get_by_text("Add yours in Settings first.")).to_be_visible()
    expect(page.get_by_role("button", name="Find the full tracklist")).to_be_enabled()


def test_a_tracklist_that_holds_too_few_of_the_songs_is_not_used_and_says_so(page, live, brain) -> None:
    for number, title in enumerate(["Mother", "Alpha", "Beta", "Gamma", "Delta"], start=1):
        make_track(live.library / "Pink Floyd" / "The Wall", f"{number}.mp3", title=title, artist="Pink Floyd", album="The Wall")
    add_library(page, live)
    live.ctx.config.musicbrainz.contact = "me@example.com"
    with live.ctx.db() as conn:
        tracks = [T.Track(1, number, title) for number, title in enumerate(WALL, start=1)]
        cache.save(conn, "Pink Floyd", "The Wall", T.Found(T.Tracklist("r", "g", "Pink Floyd", "The Wall", 1979, tracks), T.Match()), 5)
        conn.commit()
    open_album(page)

    expect(page.locator(".album-note")).to_contain_text("only some of your songs are on it, so its tracklist is not used")
    expect(page.locator(".trow.ghost")).to_have_count(0)
    expect(rows(page)).to_have_count(5)


# ============================================================================================================================== a phone, and the pages in both themes


def test_the_pages_do_not_run_over_the_edge_of_a_phone(phone, live, brain) -> None:
    with_albums(phone, live)
    open_page(phone)
    look_up(phone)
    assert overflow(phone) <= 0, "the page of the tool"

    open_album(phone)
    expect(phone.locator(".trow.ghost")).to_have_count(5)

    assert overflow(phone) <= 0, "the album"


@pytest.mark.parametrize("theme", ["dark", "light"])
@pytest.mark.parametrize("state", ["tool", "album", "album-without"])
def test_every_state_of_the_pages_passes_axe_in_both_themes(page, live, brain, state: str, theme: str) -> None:
    with_albums(page, live)
    if state == "album-without":
        open_album(page)
    else:
        open_page(page)
        look_up(page)
        if state == "album":
            open_album(page)
    page.evaluate(f"document.documentElement.dataset.theme = {theme!r}")
    settled(page)

    assert violations(page) == []

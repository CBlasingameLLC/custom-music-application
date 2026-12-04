"""Complete albums in the browser: the card on the tools page, the look-up, the albums that are in part, and an album page that lists every track with the ones the library does not have greyed out."""

from __future__ import annotations

import re
import threading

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


def with_gaps(page, live, *, contact: str = "me@example.com") -> None:
    """Four songs of The Wall that are its tracks 1, 3, 5 and 7 of eight, with no numbers on them: a greyed-out row comes between them (and after the last), so that no row of a song is where its number among the songs is."""
    for number, title in enumerate([WALL[0], WALL[2], WALL[4], WALL[6]], start=1):
        make_track(live.library / "Pink Floyd" / "The Wall", f"{number}.mp3", title=title, artist="Pink Floyd", album="The Wall")
    add_library(page, live)
    live.ctx.config.musicbrainz.contact = contact


def ask_for_the_wall(page, live) -> None:
    with_gaps(page, live)
    open_page(page)
    look_up(page)
    open_album(page)
    expect(rows(page)).to_have_count(8)


def open_page(page) -> None:
    page.evaluate("location.hash = '#/tools/tracklists'")
    expect(page.get_by_role("heading", name="Complete albums", level=1)).to_be_visible()


FOUND = re.compile(r"\d+ tracklists? found")
LOOK_UPS = "fetch('/api/jobs').then((r) => r.json()).then((j) => { const asked = j.jobs.filter((x) => x.kind === 'tracklists'); return asked.length === N && asked.every((x) => x.status === 'done'); })"  # (N look-ups, all over)


def look_up(page) -> None:
    page.get_by_role("button", name=re.compile(r"^Look up \d+ albums?$")).click()
    expect(page.get_by_text(FOUND)).to_be_visible()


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


def test_the_page_offers_to_ask_about_every_album_again_beside_the_albums_that_were_not_asked_about(page, live, brain) -> None:
    with_albums(page, live)
    live.ctx.config.musicbrainz.contact = "me@example.com"
    job = api(page, "/tools/tracklists/start", method="POST", body={"album": queries.album_key("Pink Floyd", "Animals")})["job"]
    wait_until(page, f"fetch('/api/jobs/{job['id']}').then((r) => r.json()).then((j) => j.status === 'done')")

    open_page(page)

    expect(page.get_by_role("button", name=re.compile(r"^Look up \d+ albums?$"))).to_have_count(1)
    expect(page.get_by_role("button", name="Ask about every album again")).to_have_count(1)


def test_the_first_button_asks_about_the_albums_that_were_not_asked_about_and_the_second_about_all_of_them(page, live, brain) -> None:
    with_albums(page, live)
    live.ctx.config.musicbrainz.contact = "me@example.com"
    job = api(page, "/tools/tracklists/start", method="POST", body={"album": queries.album_key("Pink Floyd", "Animals")})["job"]
    wait_until(page, f"fetch('/api/jobs/{job['id']}').then((r) => r.json()).then((j) => j.status === 'done')")
    open_page(page)
    bodies: list[dict] = []
    page.on("request", lambda r: bodies.append(r.post_data_json) if r.url.endswith("/api/tools/tracklists/start") and r.method == "POST" else None)

    page.get_by_role("button", name=re.compile(r"^Look up \d+ albums?$")).click()
    wait_until(page, LOOK_UPS.replace("N", "2"), 30)  # (the one that was made with the album's key, and this one)
    page.get_by_role("button", name="Ask about every album again").click()
    wait_until(page, LOOK_UPS.replace("N", "3"), 30)

    assert bodies == [{"force": False}, {"force": True}]


def test_the_second_button_asks_about_every_album_even_the_one_that_was_asked_about(page, live, brain) -> None:
    with_albums(page, live)
    live.ctx.config.musicbrainz.contact = "me@example.com"
    job = api(page, "/tools/tracklists/start", method="POST", body={"album": queries.album_key("Pink Floyd", "Animals")})["job"]
    wait_until(page, f"fetch('/api/jobs/{job['id']}').then((r) => r.json()).then((j) => j.status === 'done')")
    open_page(page)
    bodies: list[dict] = []
    page.on("request", lambda r: bodies.append(r.post_data_json) if r.url.endswith("/api/tools/tracklists/start") and r.method == "POST" else None)
    brain.asked.clear()

    page.get_by_role("button", name="Ask about every album again").click()
    wait_until(page, LOOK_UPS.replace("N", "2"), 30)

    assert bodies == [{"force": True}]
    assert len([call for call in brain.asked if call[0] == "search"]) == 6, "all of them, and not only the five that were not asked about"


def test_while_a_look_up_is_running_neither_button_can_be_pressed(page, live, brain) -> None:
    with_albums(page, live)
    live.ctx.config.musicbrainz.contact = "me@example.com"
    job = api(page, "/tools/tracklists/start", method="POST", body={"album": queries.album_key("Pink Floyd", "Animals")})["job"]
    wait_until(page, f"fetch('/api/jobs/{job['id']}').then((r) => r.json()).then((j) => j.status === 'done')")
    open_page(page)
    brain.gate = gate = threading.Event()
    try:
        page.get_by_role("button", name=re.compile(r"^Look up \d+ albums?$")).click()

        expect(page.get_by_role("button", name=re.compile(r"^Look up \d+ albums?$"))).to_be_disabled()
        expect(page.get_by_role("button", name="Ask about every album again")).to_be_disabled()
    finally:
        gate.set()
    expect(page.get_by_text(FOUND)).to_be_visible()
    expect(page.get_by_role("button", name="Ask about every album again")).to_be_enabled()


def test_the_figures_follow_a_look_up_that_stops_half_way_with_an_error(page, live, brain, monkeypatch: pytest.MonkeyPatch) -> None:
    with_albums(page, live)
    live.ctx.config.musicbrainz.contact = "me@example.com"
    real = cache.save
    saved: list[str] = []

    def flaky(conn, artist, album, *args, **kwargs):
        if saved:
            raise RuntimeError("the disk is full")
        saved.append(album)
        return real(conn, artist, album, *args, **kwargs)

    monkeypatch.setattr(cache, "save", flaky)
    revision = "import('/static/js/state.js').then((m) => m.library.get().rev)"
    wait_until(page, f"{revision}.then((rev) => rev > 0)", 20)  # (the page has heard that the scan of the library is over: what it hears of the look-up is all that is left to hear)
    open_page(page)
    expect(page.locator(".stat", has_text="looked up").locator("strong")).to_have_text("0")
    before = page.evaluate(revision)

    page.get_by_role("button", name=re.compile(r"^Look up \d+ albums?$")).click()

    expect(page.get_by_text(re.compile(r"failed: .*the disk is full"))).to_be_visible()
    expect(page.locator(".stat", has_text="looked up").locator("strong")).to_have_text("1")
    assert page.evaluate(revision) > before, "every page that shows the albums is told that something of them was kept"


def test_a_page_of_albums_in_part_shows_the_next_page_when_asked(page, live, brain) -> None:
    with_albums(page, live)
    with live.ctx.db() as conn:
        for number in range(55):
            artist, album = f"Artist {number:03d}", f"Album {number:03d}"
            for title in ("One", "Two"):
                conn.execute("INSERT INTO tracks (file_path, title, artist, album_artist, album, is_missing) VALUES (?, ?, ?, ?, ?, 0)", (f"/music/{artist}/{album}/{title}.mp3", title, artist, artist, album))
            tracks = [T.Track(1, place, title, 1000, f"rec-{number}-{place}") for place, title in enumerate(("One", "Two", "Three"), start=1)]
            cache.save(conn, artist, album, T.Found(T.Tracklist(f"r{number}", f"g{number}", artist, album, 2000, tracks), T.Match()), 2)
        conn.commit()
    asked: list[str] = []
    page.on("request", lambda r: asked.append(r.url) if "/api/tools/tracklists/albums" in r.url else None)
    open_page(page)
    expect(page.locator(".short-album")).to_have_count(50)

    page.get_by_role("button", name=re.compile(r"^Show more \(5 left\)$")).click()

    expect(page.locator(".short-album")).to_have_count(55)
    assert len(set(page.locator(".short-album").evaluate_all("(links) => links.map((a) => a.getAttribute('href'))"))) == 55, "the next five, not the first fifty again"
    assert any("offset=50" in url for url in asked)
    expect(page.get_by_role("button", name=re.compile(r"^Show more"))).to_have_count(0)


def test_when_every_album_that_was_found_is_whole_the_page_says_so(page, live, brain) -> None:
    for number, title in enumerate(["Dogs", "Pigs (Three Different Ones)", "Sheep", "Pigs on the Wing"], start=1):
        make_track(live.library / "Pink Floyd" / "Animals", f"{number}.mp3", title=title, artist="Pink Floyd", album="Animals")
    add_library(page, live)
    live.ctx.config.musicbrainz.contact = "me@example.com"
    open_page(page)

    look_up(page)

    expect(page.get_by_role("heading", name="Every album that was found is whole")).to_be_visible()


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


def test_a_greyed_out_row_has_the_length_of_its_track(page, live, brain) -> None:
    ask_for_the_wall(page, live)

    expect(page.locator(".trow.ghost").first.locator(".time")).to_have_text("3:00")


def test_a_range_of_rows_with_greyed_out_rows_in_it_takes_only_the_songs(page, live, brain) -> None:
    ask_for_the_wall(page, live)

    rows(page).nth(0).click()
    rows(page).nth(6).click(modifiers=["Shift"])

    expect(page.locator(".trow.selected")).to_have_count(4)
    expect(page.locator(".selection-bar")).to_contain_text("4 songs selected")


def test_moving_the_cursor_onto_a_greyed_out_row_selects_nothing(page, live, brain) -> None:
    ask_for_the_wall(page, live)
    sent: list[str] = []
    page.on("request", lambda r: sent.append(r.post_data or "") if "/api/tracks/bulk" in r.url else None)
    rows(page).nth(0).click()
    expect(page.locator(".trow.selected")).to_have_count(1)

    page.keyboard.press("ArrowDown")

    expect(page.locator(".trow.ghost.cursor")).to_have_count(1)
    expect(page.locator(".trow.selected")).to_have_count(0)
    page.keyboard.press("5")  # (what is selected is what a rating is given to: nothing is)
    page.wait_for_timeout(500)
    assert sent == []


def test_a_greyed_out_row_has_no_menu_from_the_keyboard(page, live, brain) -> None:
    ask_for_the_wall(page, live)
    page.locator(".trow.ghost").first.click(force=True)

    page.keyboard.press("ContextMenu")
    page.keyboard.press("Shift+F10")

    expect(page.locator(".menu")).to_have_count(0)


def test_a_greyed_out_row_cannot_be_picked_out_from_the_keyboard(page, live, brain) -> None:
    ask_for_the_wall(page, live)
    sent: list[str] = []
    page.on("request", lambda r: sent.append(r.post_data or "") if "/api/tracks/bulk" in r.url else None)
    page.locator(".trow.ghost").first.click(force=True)

    page.keyboard.press("Control+Space")  # (what is picked out is what a rating is given to: nothing is)
    page.keyboard.press("5")
    page.wait_for_timeout(500)

    assert sent == []


def test_a_greyed_out_row_is_not_rated_from_the_keyboard(page, live, brain) -> None:
    ask_for_the_wall(page, live)
    sent: list[str] = []
    page.on("request", lambda r: sent.append(r.url) if "/api/tracks/bulk" in r.url else None)
    page.locator(".trow.ghost").first.click(force=True)

    page.keyboard.press("5")
    page.wait_for_timeout(500)

    assert sent == []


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
    ask_for_the_wall(page, live)  # (rows: In the Flesh?, a greyed-out one, Another Brick, a greyed-out one, Mother, a greyed-out one, Hey You, a greyed-out one)

    rows(page).nth(4).dblclick()

    wait_until(page, f"{PLAYER}.then((m) => m.player.get().items.length === 4)")
    current = page.evaluate(f"{PLAYER}.then((m) => {{ const s = m.player.get(); return s.items[s.order[s.pos]].title; }})")
    assert current == "Mother" and queue(page) == [WALL[0], WALL[2], WALL[4], WALL[6]]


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


def test_the_button_of_an_album_says_it_is_looking_and_cannot_be_pressed_at_once_and_without_waiting_for_the_next_check_of_the_jobs(page, live, brain) -> None:
    with_albums(page, live)
    open_album(page)
    brain.gate = gate = threading.Event()
    held: list = []
    page.route("**/api/jobs", lambda route: held.append(route))  # (nothing the server says of its jobs gets to the page for now: what the page knows of the look-up is what it was told by the answer to the ask)
    try:
        page.get_by_role("button", name="Find the full tracklist").click()

        button = page.get_by_role("button", name="Looking up…")
        expect(button).to_be_visible()
        expect(button).to_be_disabled()
    finally:
        page.unroute("**/api/jobs")  # (what was held goes on to the server as it was asked)
        gate.set()
    expect(page.locator(".trow.ghost")).to_have_count(5)
    expect(page.get_by_role("button", name="Look up again")).to_be_enabled()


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


# ============================================================================================================================== a song that is a track of two albums


def with_a_collection(page, live) -> None:
    """The three songs of The Wall that the library has, and a collection of the band ("Echoes") with one song of its own (Money). Its tracklist has a song that is filed under The Wall (The Thin Ice) and one that the
    library does not have (Wish You Were Here). Both tracklists were found before (what MusicBrainz said is what the library kept, so that no look-up is needed)."""
    for number, title in enumerate(sorted(WALL[:3]), start=1):
        make_track(live.library / "Pink Floyd" / "The Wall", f"{number}.mp3", title=title, artist="Pink Floyd", album="The Wall")
    make_track(live.library / "Pink Floyd" / "Echoes", "1.mp3", title="Money", artist="Pink Floyd", album="Echoes")
    add_library(page, live)
    with live.ctx.db() as conn:
        for album, titles in (("The Wall", WALL), ("Echoes", ["Money", "The Thin Ice", "Wish You Were Here"])):
            tracklist = T.Tracklist(f"r-{album}", f"g-{album}", "Pink Floyd", album, 1979, [T.Track(1, number, title) for number, title in enumerate(titles, start=1)])
            cache.save(conn, "Pink Floyd", album, T.Found(tracklist, T.Match()), len(cache.songs_of(conn, "Pink Floyd", album)))
        conn.commit()


def test_a_song_that_is_filed_under_another_album_is_listed_on_this_one_in_its_place_and_says_where_it_is(page, live) -> None:
    with_a_collection(page, live)

    open_album(page, "Echoes")

    expect(rows(page)).to_have_count(3)
    titles = page.locator(".trow .title-text .t1")
    expect(titles.nth(0)).to_have_text("Money")
    expect(titles.nth(1)).to_contain_text("The Thin Ice")
    expect(titles.nth(2)).to_contain_text("Wish You Were Here")
    lent = rows(page).nth(1)
    expect(lent).not_to_have_class(re.compile(r"\bghost\b"))  # (a song of the library: it plays, it is selected)
    expect(lent.locator(".num-text")).to_have_text("2")
    expect(lent.locator("a.badge.also")).to_have_text("On The Wall")
    expect(lent.locator("a.badge.also")).to_have_attribute("href", f"#/album/{queries.album_key('Pink Floyd', 'The Wall')}")
    expect(rows(page).nth(0).locator(".badge.also")).to_have_count(0)  # (Money is filed under this album: nothing to say of it)
    expect(page.locator(".trow.ghost")).to_have_count(1)
    expect(page.locator(".trow.ghost").locator(".badge.missing")).to_have_text("Not in your library")
    expect(page.locator(".hero-text p").first).to_contain_text("2 of 3 songs")
    expect(page.locator(".album-note")).to_contain_text("1 song is on another album of yours and is listed here too.")
    expect(page.locator(".album-note")).to_contain_text("1 song is not in your library")


def test_the_label_of_such_a_song_opens_the_album_it_is_filed_under_where_the_song_has_no_label(page, live) -> None:
    with_a_collection(page, live)
    open_album(page, "Echoes")

    rows(page).nth(1).locator("a.badge.also").click()

    expect(page.get_by_role("heading", name="The Wall", level=1)).to_be_visible()
    expect(page.locator(".trow", has_text="The Thin Ice")).to_have_count(1)
    expect(page.locator(".badge.also")).to_have_count(0)
    expect(page.locator(".trow", has_text="Money")).to_have_count(0)  # (a track of the collection, not of The Wall)


def test_the_album_is_played_with_the_song_of_the_other_album_in_its_place(page, live) -> None:
    with_a_collection(page, live)
    open_album(page, "Echoes")

    page.locator(".hero-actions").get_by_role("button", name="Play", exact=True).click()

    wait_until(page, f"{PLAYER}.then((m) => m.player.get().items.length === 2)")
    assert queue(page) == ["Money", "The Thin Ice"]


def test_edit_tags_of_an_album_does_not_take_the_songs_that_are_filed_under_another_album(page, live) -> None:
    with_a_collection(page, live)
    open_album(page, "Echoes")

    page.locator(".hero-actions").get_by_role("button", name="Edit tags").click()

    dialog = page.locator(".modal")
    expect(dialog.get_by_label("Title")).to_have_value("Money")  # (one song, not two: another album's file is not edited from this page)
    dialog.get_by_role("button", name="Cancel").click()
    expect(dialog).to_have_count(0)
    open_album(page)  # (The Wall: its own three songs)
    page.locator(".hero-actions").get_by_role("button", name="Edit tags").click()
    expect(page.locator(".modal")).to_contain_text("Edit tags for 3 songs")


def test_the_cards_and_the_albums_in_part_count_a_song_that_is_a_track_of_two_albums_on_both(page, live) -> None:
    with_a_collection(page, live)

    page.evaluate("location.hash = '#/albums'")

    expect(page.locator(".card", has_text="Echoes").locator(".card-sub.of")).to_have_text("2 of 3 songs")
    expect(page.locator(".card", has_text="The Wall").locator(".card-sub.of")).to_have_text("3 of 8 songs")
    open_page(page)
    listed = page.locator(".short-album")
    expect(listed.filter(has_text="Echoes")).to_contain_text("2 of 3 songs · 1 song missing")
    expect(listed.filter(has_text="The Wall")).to_contain_text("3 of 8 songs · 5 songs missing")


def test_a_deluxe_edition_is_an_album_of_its_own_with_a_tracklist_of_its_own_that_the_standard_album_does_not_share(page, live, brain) -> None:
    for number, title in enumerate(sorted(WALL[:3]), start=1):
        make_track(live.library / "Pink Floyd" / "The Wall", f"{number}.mp3", title=title, artist="Pink Floyd", album="The Wall")
    for number, title in enumerate(["Hey You", "Mother"], start=1):
        make_track(live.library / "Pink Floyd" / "The Wall (Deluxe Edition)", f"{number}.mp3", title=title, artist="Pink Floyd", album="The Wall (Deluxe Edition)")
    add_library(page, live)
    live.ctx.config.musicbrainz.contact = "me@example.com"
    open_page(page)

    look_up(page)

    assert [call for call in brain.asked if call[0] == "search" and "Pink Floyd" in call[1]] == [("search", 'releasegroup:"The Wall" AND artist:"Pink Floyd"')] * 2  # (asked about twice: they are two albums)
    open_album(page)
    expect(rows(page)).to_have_count(8)
    expect(page.locator(".trow:not(.ghost) .title-text .t1")).to_have_text(["In the Flesh?", "The Thin Ice", "Another Brick in the Wall, Part 1"])
    expect(page.locator(".hero-text p").first).to_contain_text("3 of 8 songs")
    open_album(page, "The Wall (Deluxe Edition)")
    expect(rows(page)).to_have_count(8)
    expect(page.locator(".trow:not(.ghost) .title-text .t1")).to_have_text(["Mother", "Hey You"])
    expect(page.locator(".hero-text p").first).to_contain_text("2 of 8 songs")


# ============================================================================================================================== a phone, and the pages in both themes


def test_the_pages_do_not_run_over_the_edge_of_a_phone(phone, live, brain) -> None:
    with_albums(phone, live)
    open_page(phone)
    look_up(phone)
    assert overflow(phone) <= 0, "the page of the tool"

    open_album(phone)
    expect(phone.locator(".trow.ghost")).to_have_count(5)

    assert overflow(phone) <= 0, "the album"


def test_the_page_of_an_album_with_a_song_of_another_album_does_not_run_over_the_edge_of_a_phone(phone, live) -> None:
    with_a_collection(phone, live)

    open_album(phone, "Echoes")

    expect(phone.locator("a.badge.also")).to_have_count(1)
    assert overflow(phone) <= 0


@pytest.mark.parametrize("theme", ["dark", "light"])
@pytest.mark.parametrize("state", ["tool", "album", "album-without", "album-lent"])
def test_every_state_of_the_pages_passes_axe_in_both_themes(page, live, brain, state: str, theme: str) -> None:
    if state == "album-lent":
        with_a_collection(page, live)
        open_album(page, "Echoes")
        expect(page.locator("a.badge.also")).to_have_count(1)
    else:
        with_albums(page, live)
    if state == "album-without":
        open_album(page)
    elif state != "album-lent":
        open_page(page)
        look_up(page)
        if state == "album":
            open_album(page)
    page.evaluate("(theme) => import('/static/js/state.js').then((s) => s.setTheme(theme))", theme)  # (the accent follows the theme: the colour of a label is the one for that theme)
    settled(page)

    assert violations(page) == []

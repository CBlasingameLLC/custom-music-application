"""This Is <artist> and the artists that go with an artist (on the artist's page), and the songs recommended for a playlist (on the playlist's page)."""

from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone

from playwright.sync_api import expect

from tests.conftest import make_track
from tests.e2e.conftest import add_library, api
from tests.e2e.test_accessibility import settled, violations

expect.set_options(timeout=15_000)

EARLIER = datetime(2025, 6, 1, 12, tzinfo=timezone.utc)


def band(live, artist: str, count: int, genre: str = "Rock", year: int = 2005) -> None:
    """`count` playable songs of one artist, one album."""
    for number in range(1, count + 1):
        make_track(live.library / artist, f"{number:02d}.mp3", source="tone_12s.mp3", title=f"{artist} Song {number}", artist=artist, albumartist=artist, album=f"{artist} Album",
                   genre=genre, date=year, tracknumber=number)


def played_together(live, one: str, other: str, times: int = 3) -> None:
    """Songs of `one` and of `other` played in the same sittings (two minutes apart), on `times` days."""
    with live.ctx.db() as conn:
        ids = {row["title"]: row["id"] for row in conn.execute("SELECT id, title FROM tracks")}
        for number in range(1, times + 1):
            when = int((EARLIER - timedelta(days=number)).timestamp())
            for title, offset in ((f"{one} Song {number}", 0), (f"{other} Song {number}", 120)):
                conn.execute(
                    "INSERT INTO play_history (source, played_at_epoch, ms_played, track_id, raw_artist_name, raw_track_name) VALUES ('future_scrobble', ?, 180000, ?, 'a', 't')",
                    (when + offset, ids[title]),
                )
        conn.commit()


def open_artist(page, name: str) -> None:
    page.evaluate(f"location.hash = '#/artist/{name.replace(' ', '%20')}'")
    expect(page.get_by_role("heading", name=name, level=1, exact=True)).to_be_visible()


def shelf(page):
    return page.locator(".shelf", has=page.get_by_role("heading", name="Fans also like"))


# ============================================================================================================================== This Is <artist>


def test_an_artist_with_songs_enough_has_a_this_is_that_opens_as_a_mix_and_plays(page, live) -> None:
    band(live, "Rocker", 7)
    add_library(page, live)
    open_artist(page, "Rocker")

    page.get_by_role("button", name="This Is Rocker").click()

    expect(page.get_by_role("heading", name="This Is Rocker", level=1, exact=True)).to_be_visible()
    expect(page.locator(".trow:not(.skeleton)")).to_have_count(7)
    page.locator(".hero-actions").get_by_role("button", name="Play", exact=True).click()
    expect(page.locator(".playerbar .pb-text .t1")).to_contain_text("Rocker Song")


def test_an_artist_with_too_few_songs_has_no_this_is(page, live) -> None:
    band(live, "Small Act", 3)
    add_library(page, live)

    open_artist(page, "Small Act")

    expect(page.locator(".hero-actions").get_by_role("button", name="Shuffle")).to_be_visible()
    expect(page.get_by_role("button", name=re.compile(r"^This Is"))).to_have_count(0)


def test_the_songs_you_play_most_come_first_in_it(page, live) -> None:
    band(live, "Rocker", 7)
    add_library(page, live)
    played_together(live, "Rocker", "Rocker", times=1)  # (song 1 twice: it was played on the one day, and then again)
    with live.ctx.db() as conn:
        song = conn.execute("SELECT id FROM tracks WHERE title = 'Rocker Song 6'").fetchone()["id"]
        for number in range(5):
            conn.execute(
                "INSERT INTO play_history (source, played_at_epoch, ms_played, track_id, raw_artist_name, raw_track_name) VALUES ('future_scrobble', ?, 180000, ?, 'a', 't')",
                (int((EARLIER - timedelta(days=10 + number)).timestamp()), song),
            )
        conn.commit()
    open_artist(page, "Rocker")
    page.get_by_role("button", name="This Is Rocker").click()

    expect(page.locator(".trow:not(.skeleton)").first.locator(".t1")).to_have_text("Rocker Song 6")


# ============================================================================================================================== Fans also like


def test_the_artists_that_go_with_an_artist_are_on_a_shelf_that_says_why_and_opens_them(page, live) -> None:
    band(live, "Rocker", 7)
    band(live, "Rocker Friend", 6, year=2006)
    band(live, "Jazzer", 6, genre="Jazz", year=1960)
    add_library(page, live)
    played_together(live, "Rocker", "Jazzer")

    open_artist(page, "Rocker")

    expect(page.get_by_role("heading", name="Fans also like")).to_be_visible()
    expect(shelf(page).locator(".card", has_text="Rocker Friend")).to_contain_text("Of the same kind of music")
    expect(shelf(page).locator(".card", has_text="Jazzer")).to_contain_text("Played in the same sittings")
    expect(shelf(page).locator(".card", has_text="Rocker Friend")).to_contain_text("6 songs")
    shelf(page).locator(".card", has_text="Jazzer").click()
    expect(page.get_by_role("heading", name="Jazzer", level=1, exact=True)).to_be_visible()
    expect(shelf(page).locator(".card", has_text="Rocker")).to_contain_text("Played in the same sittings")  # (and the other way round)


def test_an_artist_that_nothing_goes_with_has_no_shelf(page, live) -> None:
    band(live, "Alone In Gospel", 6, genre="Gospel", year=1990)
    add_library(page, live)

    open_artist(page, "Alone In Gospel")

    expect(page.get_by_role("heading", name="Albums")).to_be_visible()
    expect(page.get_by_role("heading", name="Fans also like")).to_have_count(0)


# ============================================================================================================================== Recommended for a playlist


def make_playlist(page, name: str, titles: list[str]) -> int:
    ids = {item["title"]: item["id"] for item in api(page, "/tracks?limit=1000")["items"]}
    return api(page, "/playlists", "POST", {"name": name, "track_ids": [ids[title] for title in titles]})["id"]


def recommended(page):
    return page.locator(".recommended")


def test_a_playlist_has_recommended_songs_with_a_button_that_adds_one(page, live) -> None:
    band(live, "Mine", 5)
    band(live, "Others", 8)
    add_library(page, live)
    playlist = make_playlist(page, "Road", [f"Mine Song {n}" for n in range(1, 6)])
    page.evaluate(f"location.hash = '#/playlist/{playlist}'")

    expect(page.get_by_role("heading", name="Recommended")).to_be_visible()
    rows = recommended(page).locator(".trow:not(.skeleton)")
    expect(rows.first).to_be_visible()
    first = rows.first.locator(".t1").inner_text()
    assert not first.startswith("Mine Song"), "a song that is in the playlist is not recommended"
    rows.first.get_by_role("button", name=re.compile(r"^Add to this playlist")).click()

    expect(page.locator(".toast").filter(has_text=f"Added “{first}” to the playlist")).to_be_visible()
    wait = api(page, f"/playlists/{playlist}")
    assert wait["tracks"] == 6
    expect(page.locator(".hero-text")).to_contain_text("6 songs")
    expect(recommended(page).locator(".trow .t1", has_text=first)).to_have_count(0)  # (it is in the playlist now: no longer recommended)


def test_a_song_that_could_not_be_added_says_so_and_the_playlist_stays_as_it_was(page, live) -> None:
    band(live, "Mine", 5)
    band(live, "Others", 8)
    add_library(page, live)
    playlist = make_playlist(page, "Road", [f"Mine Song {n}" for n in range(1, 6)])
    page.evaluate(f"location.hash = '#/playlist/{playlist}'")
    rows = recommended(page).locator(".trow:not(.skeleton)")
    expect(rows.first).to_be_visible()
    page.allowed_statuses.add(500)  # (a refusal that this test provokes)
    page.route(f"**/api/playlists/{playlist}/tracks", lambda route: route.fulfill(status=500, json={"detail": "The playlist could not be saved"}))

    rows.first.get_by_role("button", name=re.compile(r"^Add to this playlist")).click()

    expect(page.locator(".toast.error", has_text="The playlist could not be saved")).to_be_visible()
    expect(page.locator(".toast", has_text="to the playlist")).to_have_count(0)  # (the error toast is there: the answer was heard, and no "Added" toast comes after it)
    assert api(page, f"/playlists/{playlist}")["tracks"] == 5


def test_show_others_asks_again(page, live) -> None:
    band(live, "Mine", 5)
    band(live, "Others", 8)
    add_library(page, live)
    playlist = make_playlist(page, "Road", [f"Mine Song {n}" for n in range(1, 6)])
    page.evaluate(f"location.hash = '#/playlist/{playlist}'")
    expect(recommended(page).locator(".trow:not(.skeleton)").first).to_be_visible()

    with page.expect_request(re.compile(rf"/api/playlists/{playlist}/recommended\?seed=\d+")):
        page.get_by_role("button", name="Show others").click()

    expect(recommended(page).locator(".trow:not(.skeleton)").first).to_be_visible()


def test_show_others_cannot_be_pressed_again_until_the_answer_has_come(page, live) -> None:
    band(live, "Mine", 5)
    band(live, "Others", 8)
    add_library(page, live)
    playlist = make_playlist(page, "Road", [f"Mine Song {n}" for n in range(1, 6)])
    page.evaluate(f"location.hash = '#/playlist/{playlist}'")
    expect(recommended(page).locator(".trow:not(.skeleton)").first).to_be_visible()
    button = page.get_by_role("button", name="Show others")
    expect(button).to_be_enabled()
    held = []
    asking = re.compile(rf"/api/playlists/{playlist}/recommended\?seed=\d+")
    page.route(asking, lambda route: held.append(route))  # (the answer is kept back until the test lets it go)

    button.click()

    for _ in range(100):
        if held:
            break
        page.wait_for_timeout(50)
    assert held, "the others were asked for"
    expect(button).to_be_disabled()  # (asked for, and not answered)
    page.unroute(asking)  # (the request that was kept back goes on its way)
    expect(button).to_be_enabled()


def test_a_recommended_song_is_played_from_its_own_place_in_the_list(page, live) -> None:
    band(live, "Mine", 5)
    band(live, "Others", 8)
    add_library(page, live)
    playlist = make_playlist(page, "Road", [f"Mine Song {n}" for n in range(1, 6)])
    page.evaluate(f"location.hash = '#/playlist/{playlist}'")
    rows = recommended(page).locator(".trow:not(.skeleton)")
    expect(rows.nth(2)).to_be_visible()
    third = rows.nth(2).locator(".t1").inner_text()
    assert third != rows.first.locator(".t1").inner_text()

    rows.nth(2).locator(".t1").dblclick()

    expect(page.locator(".pb-text .t1")).to_have_text(third)


def test_a_playlist_with_nothing_in_it_says_what_is_needed_and_a_smart_one_has_no_recommendations(page, live) -> None:
    band(live, "Mine", 5)
    add_library(page, live)
    empty = make_playlist(page, "Empty", [])
    smart = api(page, "/playlists", "POST", {"name": "Rock", "kind": "smart", "rules": {"match": "all", "rules": [{"field": "genre", "op": "is", "value": "Rock"}]}})["id"]

    page.evaluate(f"location.hash = '#/playlist/{empty}'")
    expect(page.get_by_text("Nothing to recommend yet")).to_be_visible()
    expect(page.get_by_role("button", name="Show others")).to_be_disabled()
    page.evaluate(f"location.hash = '#/playlist/{smart}'")
    expect(page.get_by_role("heading", name="Rock", level=1, exact=True)).to_be_visible()
    expect(page.get_by_role("heading", name="Recommended")).to_have_count(0)


# ============================================================================================================================== axe


def test_the_artist_page_and_the_playlist_page_pass_axe_in_both_themes(page, live) -> None:
    page.emulate_media(reduced_motion="reduce")
    band(live, "Rocker", 7)
    band(live, "Rocker Friend", 6, year=2006)
    band(live, "Jazzer", 6, genre="Jazz", year=1960)
    add_library(page, live)
    played_together(live, "Rocker", "Jazzer")
    playlist = make_playlist(page, "Road", [f"Rocker Song {n}" for n in range(1, 4)])
    for theme in ("dark", "light"):
        page.evaluate("(theme) => import('/static/js/state.js').then((s) => s.setTheme(theme))", theme)
        open_artist(page, "Rocker")
        expect(shelf(page).locator(".card").first).to_be_visible()
        settled(page)
        assert violations(page) == []
        page.evaluate(f"location.hash = '#/playlist/{playlist}'")
        expect(recommended(page).locator(".trow:not(.skeleton)").first).to_be_visible()
        settled(page)
        assert violations(page) == []

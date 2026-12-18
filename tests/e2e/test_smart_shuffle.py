"""Smart Shuffle (a playlist shuffled with songs that go with it mixed in, marked, and added from Now Playing) and the shelf of "This Is" on Home and on the page of the mixes."""

from __future__ import annotations

import pytest
from playwright.sync_api import expect

from tests.e2e.conftest import add_library, api, wait_until
from tests.e2e.test_accessibility import settled, violations
from tests.e2e.test_discovery import band, make_playlist

expect.set_options(timeout=15_000)

PLAYER = "import('/static/js/player.js')"
WHY = "Smart Shuffle: goes with Road"


def road(page, live, songs: int = 6) -> int:
    """A playlist "Road" of `songs` songs of one band, and another band of the same kind and time in the library."""
    band(live, "Mine", songs)
    band(live, "Others", 8)
    add_library(page, live)
    playlist = make_playlist(page, "Road", [f"Mine Song {n}" for n in range(1, songs + 1)])
    page.evaluate(f"location.hash = '#/playlist/{playlist}'")
    expect(page.get_by_role("heading", name="Road", level=1)).to_be_visible()
    return playlist


def queue(page) -> list[dict]:
    return page.evaluate(f"{PLAYER}.then((m) => {{ const s = m.player.get(); return s.order.map((i) => ({{ title: s.items[i].title, smart: s.items[i].smart || null }})); }})")


def test_smart_shuffle_plays_the_playlist_with_a_song_that_goes_with_it_after_every_three(page, live) -> None:
    road(page, live)

    page.get_by_role("button", name="Smart Shuffle").click()

    wait_until(page, f"{PLAYER}.then((m) => m.player.get().source === 'Smart Shuffle: Road' && m.player.get().items.length === 8)", 15)
    songs = queue(page)
    assert "".join("+" if song["smart"] else "." for song in songs) == "...+...+"
    assert all(song["title"].startswith("Others Song") for song in songs if song["smart"])
    assert sorted(song["title"] for song in songs if not song["smart"]) == sorted(f"Mine Song {n}" for n in range(1, 7))
    assert all(song["smart"] == {"why": WHY, "playlist": song["smart"]["playlist"], "name": "Road"} for song in songs if song["smart"])
    page.evaluate("location.hash = '#/now'")
    page.get_by_role("tab", name="Up next").click()
    expect(page.locator(".queue-head")).to_contain_text("Playing from Smart Shuffle: Road")
    expect(page.locator(".qrow .t3.t-smart")).to_have_count(2)
    expect(page.locator(".qrow .t3.t-smart").first).to_have_text(WHY)


def test_a_song_smart_shuffle_mixed_in_says_so_on_now_playing_and_is_added_to_the_playlist_from_there(page, live) -> None:
    playlist = road(page, live)
    page.get_by_role("button", name="Smart Shuffle").click()
    wait_until(page, f"{PLAYER}.then((m) => m.player.get().items.length === 8)", 15)
    added = queue(page)[3]["title"]
    page.evaluate(f"{PLAYER}.then((m) => m.jumpTo(3))")
    page.evaluate("location.hash = '#/now'")

    line = page.locator(".np-smart")
    expect(line).to_contain_text(WHY)
    line.get_by_role("button", name="Add to playlist").click()

    expect(page.locator(".toast").filter(has_text=f"Added “{added}” to Road")).to_be_visible()
    expect(line.get_by_role("button", name="Add to playlist")).to_have_count(0)
    expect(line).to_contain_text("Added")
    assert api(page, f"/playlists/{playlist}")["tracks"] == 7
    page.evaluate(f"{PLAYER}.then((m) => m.jumpTo(7))")
    expect(line).to_contain_text(WHY)
    expect(line.get_by_role("button", name="Add to playlist")).to_be_visible()  # (another song mixed in can be added in its turn)
    page.evaluate(f"{PLAYER}.then((m) => m.jumpTo(0))")
    expect(page.locator(".np-smart")).to_have_count(0)  # (a song of the playlist itself has no such line)


def test_with_shuffle_on_the_songs_mixed_in_keep_their_places(page, live) -> None:
    road(page, live)
    page.evaluate(f"{PLAYER}.then((m) => m.player.set({{ shuffle: true }}))")

    page.get_by_role("button", name="Smart Shuffle").click()

    wait_until(page, f"{PLAYER}.then((m) => m.player.get().source === 'Smart Shuffle: Road' && m.player.get().items.length === 8)", 15)
    assert "".join("+" if song["smart"] else "." for song in queue(page)) == "...+...+"
    assert page.evaluate(f"{PLAYER}.then((m) => m.player.get().shuffle)") is False  # (the order is already shuffled: shuffling it again would lose the places)


def test_a_smart_shuffle_that_could_not_be_made_says_so_and_plays_nothing(page, live) -> None:
    playlist = road(page, live)
    page.allowed_statuses.add(500)
    page.route(f"**/api/playlists/{playlist}/smart-shuffle", lambda route: route.fulfill(status=500, json={"detail": "The songs could not be read"}))

    page.get_by_role("button", name="Smart Shuffle").click()

    expect(page.locator(".toast").filter(has_text="The songs could not be read")).to_be_visible()
    assert page.evaluate(f"{PLAYER}.then((m) => m.player.get().items.length)") == 0


def test_a_song_that_could_not_be_added_says_so_and_can_be_added_again(page, live) -> None:
    playlist = road(page, live)
    page.get_by_role("button", name="Smart Shuffle").click()
    wait_until(page, f"{PLAYER}.then((m) => m.player.get().items.length === 8)", 15)
    page.evaluate(f"{PLAYER}.then((m) => m.jumpTo(3))")
    page.evaluate("location.hash = '#/now'")
    page.allowed_statuses.add(500)
    page.route(f"**/api/playlists/{playlist}/tracks", lambda route: route.fulfill(status=500, json={"detail": "The playlist could not be saved"}))

    page.locator(".np-smart").get_by_role("button", name="Add to playlist").click()

    expect(page.locator(".toast").filter(has_text="The playlist could not be saved")).to_be_visible()
    expect(page.locator(".np-smart").get_by_role("button", name="Add to playlist")).to_be_visible()
    assert api(page, f"/playlists/{playlist}")["tracks"] == 6


def test_a_playlist_that_nothing_goes_with_plays_shuffled_on_its_own_and_says_so(page, live) -> None:
    band(live, "Choir", 5, genre="Gospel", year=1950)
    add_library(page, live)
    playlist = make_playlist(page, "Hymns", [f"Choir Song {n}" for n in range(1, 6)])
    page.evaluate(f"location.hash = '#/playlist/{playlist}'")

    page.get_by_role("button", name="Smart Shuffle").click()

    expect(page.locator(".toast").filter(has_text="Nothing to add to this playlist yet: it plays shuffled on its own.")).to_be_visible()
    wait_until(page, f"{PLAYER}.then((m) => m.player.get().source === 'Smart Shuffle: Hymns' && m.player.get().items.length === 5)", 15)


def test_a_smart_playlist_and_an_empty_one_have_no_smart_shuffle_to_press(page, live) -> None:
    band(live, "Mine", 5)
    add_library(page, live)
    smart = api(page, "/playlists", "POST", {"name": "All Rock", "kind": "smart", "rules": {"match": "all", "rules": [{"field": "genre", "op": "is", "value": "Rock"}]}})["id"]
    empty = make_playlist(page, "Empty", [])

    page.evaluate(f"location.hash = '#/playlist/{smart}'")
    expect(page.locator(".hero-actions").get_by_role("button", name="Shuffle", exact=True)).to_be_visible()
    expect(page.get_by_role("button", name="Smart Shuffle")).to_have_count(0)
    page.evaluate(f"location.hash = '#/playlist/{empty}'")
    expect(page.get_by_role("heading", name="Empty", level=1)).to_be_visible()
    expect(page.get_by_role("button", name="Smart Shuffle")).to_be_disabled()


# ============================================================================================================================== This Is on Home


def played(live, title: str, times: int) -> None:
    with live.ctx.db() as conn:
        song = conn.execute("SELECT id FROM tracks WHERE title = ?", (title,)).fetchone()["id"]
        for n in range(times):
            conn.execute(
                "INSERT INTO play_history (source, played_at_epoch, ms_played, track_id, raw_artist_name, raw_track_name) VALUES ('future_scrobble', ?, 180000, ?, 'a', 't')",
                (1_700_000_000 + n * 600, song),
            )
        conn.commit()


def this_is_shelf(page):
    return page.locator(".shelf", has=page.get_by_role("heading", name="This Is", exact=True))


def test_home_has_a_this_is_for_each_artist_you_play_most_and_it_plays(page, live) -> None:
    band(live, "Rocker", 6)
    band(live, "Crooner", 6, genre="Jazz", year=1960)
    band(live, "Unheard", 6)
    add_library(page, live)
    played(live, "Crooner Song 2", 3)
    played(live, "Rocker Song 4", 1)
    page.evaluate("location.hash = '#/'")

    shelf = this_is_shelf(page)
    expect(shelf.locator(".card-title")).to_have_text(["This Is Crooner", "This Is Rocker"])
    expect(shelf.locator(".card-sub").first).to_have_text("6 songs · The songs of Crooner you care for most")
    shelf.get_by_role("button", name="Play This Is Crooner").click()

    expect(page.locator(".playerbar .pb-text .t1")).to_have_text("Crooner Song 2")  # (the song played most comes first)
    shelf.locator(".card-title", has_text="This Is Rocker").click()
    expect(page.get_by_role("heading", name="This Is Rocker", level=1, exact=True)).to_be_visible()


def test_with_nothing_played_or_starred_there_is_no_this_is_shelf(page, live) -> None:
    band(live, "Rocker", 6)
    add_library(page, live)
    page.evaluate("location.hash = '#/'")
    expect(page.locator(".dj-strip")).to_be_visible()

    expect(this_is_shelf(page)).to_have_count(0)


def test_the_page_of_the_mixes_has_the_this_is_too(page, live) -> None:
    for number in range(3):
        band(live, f"Band {number}", 9)
    add_library(page, live)
    played(live, "Band 1 Song 1", 2)
    page.evaluate("location.hash = '#/mixes'")

    expect(page.get_by_role("heading", name="This Is", exact=True)).to_be_visible()
    expect(page.locator(".mix-card .card-title", has_text="This Is Band 1")).to_be_visible()


@pytest.mark.parametrize("theme", ["dark", "light"])
def test_the_new_parts_have_nothing_axe_finds_wrong(page, live, theme) -> None:
    road(page, live)
    played(live, "Mine Song 1", 2)
    page.evaluate(f"import('/static/js/state.js').then((s) => s.setTheme('{theme}'))")
    settled(page)
    assert violations(page) == [], "the playlist's page"
    page.get_by_role("button", name="Smart Shuffle").click()
    wait_until(page, f"{PLAYER}.then((m) => m.player.get().items.length === 8)", 15)
    page.evaluate(f"{PLAYER}.then((m) => {{ m.jumpTo(3); m.pause(); }})")
    page.evaluate("location.hash = '#/now'")
    expect(page.locator(".np-smart")).to_be_visible()
    settled(page)
    assert violations(page) == [], "Now Playing"
    page.evaluate("location.hash = '#/'")
    expect(this_is_shelf(page)).to_be_visible()
    settled(page)
    assert violations(page) == [], "Home"

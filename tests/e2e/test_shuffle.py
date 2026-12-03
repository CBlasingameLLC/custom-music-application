"""A shuffle opens with any song, not always the same one (a Shuffle button used to keep the first song of the list first, so only the skips were new), and a song that is pressed still opens
its list. The Play and Shuffle buttons, Play while shuffle is on, the mixes on Home, and an album that begins with a file that is only tags."""

from __future__ import annotations

import re

from playwright.sync_api import expect

from tests.conftest import make_stub, make_track
from tests.e2e.conftest import add_library, api, play, wait_until

expect.set_options(timeout=15_000)

PLAYER = "import('/static/js/player.js')"

# Notes, for every queue that is made from now on, the song it opens with (put in the page; `window.__opened` is what it has seen so far).
WATCH = """
(async () => {
  const m = await import('/static/js/player.js');
  window.__opened = [];
  m.onQueueReplaced(() => {
    const s = m.player.get();
    window.__opened.push({ title: s.items[s.order[s.pos]].title, shuffle: s.shuffle, songs: s.items.length, order: s.order.length, distinct: new Set(s.order).size, pos: s.pos, source: s.source });
  });
})()
"""


def watch(page) -> None:
    page.evaluate(WATCH)


def opened(page) -> list[dict]:
    return page.evaluate("window.__opened")


def press(page, button, times: int) -> list[dict]:
    """Press a button `times` times, each time waiting for the queue that the press made, and say what each queue opened with."""
    before = len(opened(page))
    for n in range(1, times + 1):
        button.click()
        wait_until(page, f"window.__opened.length >= {before + n}", 30)
    return opened(page)[before:]


def titles(queues: list[dict]) -> list[str]:
    return [q["title"] for q in queues]


def open_mix(page, title: str) -> None:
    page.locator(".mix-card", has=page.get_by_text(title, exact=True)).first.click()
    expect(page.get_by_role("heading", name=title, exact=True)).to_be_visible()


# ------------------------------------------------------------------------------------------- the buttons


def test_the_shuffle_button_of_a_mix_opens_with_any_song_and_not_always_the_same(page, live):
    add_library(page, live)
    page.evaluate("location.hash = '#/'")
    open_mix(page, "Never played")
    watch(page)

    queues = press(page, page.locator(".hero-actions").get_by_role("button", name="Shuffle", exact=True), 20)

    assert len(set(titles(queues))) >= 4, f"twenty shuffles of nine songs opened with {sorted(set(titles(queues)))}"
    assert all(q["shuffle"] and q["songs"] == q["order"] == q["distinct"] == 9 and q["pos"] == 0 for q in queues), "every song once, from the start of the order that was made"


def test_the_shuffle_button_of_the_songs_page_opens_with_any_song_and_not_always_the_same(page, live):
    add_library(page, live)
    watch(page)

    queues = press(page, page.locator(".page-actions").get_by_role("button", name="Shuffle", exact=True), 20)

    assert len(set(titles(queues))) >= 4, f"twenty shuffles of nine songs opened with {sorted(set(titles(queues)))}"
    assert all(q["shuffle"] and q["songs"] == 9 and q["distinct"] == 9 for q in queues)
    assert len({q["title"] for q in queues}) > 1


def test_the_shuffle_tile_on_home_opens_with_any_song_and_not_always_the_same(page, live):
    add_library(page, live)
    page.evaluate("location.hash = '#/'")
    watch(page)

    queues = press(page, page.get_by_role("button", name="Shuffle everything"), 20)

    assert len(set(titles(queues))) >= 4, f"twenty shuffles of nine songs opened with {sorted(set(titles(queues)))}"
    assert all(q["shuffle"] and q["songs"] == 9 for q in queues)


def test_the_play_button_of_a_mix_page_still_plays_the_list_as_it_is_shown(page, live):
    add_library(page, live)
    page.evaluate("location.hash = '#/'")
    open_mix(page, "Never played")
    songs = api(page, "/mixes/unheard")["tracks"]
    watch(page)

    queues = press(page, page.locator(".hero-actions").get_by_role("button", name="Play", exact=True), 3)

    assert titles(queues) == [songs[0]["title"]] * 3
    assert not any(q["shuffle"] for q in queues)


# ------------------------------------------------------------------------------------------- shuffle is on


def test_play_while_shuffle_is_on_opens_with_any_song_and_a_song_that_is_pressed_still_opens_the_list(page, live):
    add_library(page, live)
    page.evaluate(f"{PLAYER}.then((m) => m.toggleShuffle())")  # (shuffle on, with nothing queued: what the button in the player bar does then)
    watch(page)

    queues = press(page, page.locator(".page-actions").get_by_role("button", name="Play", exact=True), 20)

    assert len(set(titles(queues))) >= 4, f"twenty plays of nine songs, with shuffle on, opened with {sorted(set(titles(queues)))}"
    assert all(q["shuffle"] and q["songs"] == 9 for q in queues)

    for title in ("Drift", "Wires", "Gravel Dust"):  # (a song that was pressed is the one that opens, and the rest are shuffled after it)
        before = len(opened(page))
        play(page, title)
        wait_until(page, f"window.__opened.length > {before}", 30)
        last = opened(page)[-1]
        assert last["title"] == title and last["shuffle"] and last["pos"] == 0 and last["distinct"] == 9, last


def test_play_while_shuffle_is_off_starts_at_the_top_of_the_list(page, live):
    add_library(page, live)
    watch(page)
    first = page.locator(".trow:not(.skeleton) .t1").first.inner_text().replace("No audio", "").strip()

    queues = press(page, page.locator(".page-actions").get_by_role("button", name="Play", exact=True), 3)

    assert titles(queues) == [first] * 3 and not any(q["shuffle"] for q in queues)



def test_a_shuffle_that_is_asked_for_names_no_song_and_a_song_that_is_named_is_kept_while_shuffle_is_on(page, live):
    """What the buttons rely on, said to the player itself: `shuffle: true` is a Shuffle button, whatever index comes with it; a song that is named is the one that opens when the list is shuffled by the setting."""
    add_library(page, live)
    watch(page)
    page.evaluate(
        f"""{PLAYER}.then(async (m) => {{
          const {{ items }} = await fetch('/api/tracks?limit=50').then((r) => r.json());
          window.__items = items;
          const times = async (play) => {{ for (let i = 0; i < 20; i++) {{ play(); await new Promise((r) => setTimeout(r, 60)); }} }};
          await times(() => m.playQueue(items, 3, {{ shuffle: true }}));
          m.player.set({{ shuffle: true }});
          await times(() => m.playQueue(items, 3));
          await times(() => m.playQueue(items, 3, {{ shuffle: false }}));
          m.player.set({{ shuffle: true }});
          await times(() => m.playQueue(items, null));
        }})"""
    )
    queues = opened(page)
    assert len(queues) == 80
    asked, kept, in_order, anywhere = (queues[n : n + 20] for n in (0, 20, 40, 60))
    named = page.evaluate("window.__items[3].title")
    assert len(set(titles(asked))) >= 4 and all(q["shuffle"] for q in asked), "a Shuffle button names no song, whatever index it was given"
    assert titles(kept) == [named] * 20 and all(q["shuffle"] for q in kept), "the song that was pressed opens, with the rest shuffled"
    assert titles(in_order) == [named] * 20 and not any(q["shuffle"] for q in in_order), "asked not to shuffle, the list is played in order from that song"
    assert len(set(titles(anywhere))) >= 4 and all(q["shuffle"] for q in anywhere), "no song named, and shuffle on: any song"


def test_play_in_the_menu_of_the_songs_that_are_selected_opens_with_any_of_them_while_shuffle_is_on(page, live):
    add_library(page, live)
    page.evaluate(f"{PLAYER}.then((m) => m.toggleShuffle())")
    page.locator(".trow").nth(0).locator(".t1").click()
    page.locator(".trow").nth(2).locator(".t1").click(modifiers=["Shift"])
    expect(page.locator(".selection-bar")).to_contain_text("3 songs selected")
    watch(page)
    queues = []

    for n in range(1, 21):
        page.locator(".trow").nth(1).locator(".t1").click(button="right")
        page.get_by_role("menuitem", name="Play (3)", exact=True).click()
        wait_until(page, f"window.__opened.length >= {n}", 30)
    queues = opened(page)

    assert len(set(titles(queues))) >= 2, f"twenty plays of three songs from the menu, with shuffle on, opened with {sorted(set(titles(queues)))}"
    assert all(q["shuffle"] and q["songs"] == 3 for q in queues)


# ------------------------------------------------------------------------------------------- the mixes of Home


def test_a_mix_card_plays_a_draw_shuffled_and_a_mix_with_an_order_as_it_is(page, live):
    add_library(page, live)
    page.evaluate("location.hash = '#/'")
    expect(page.get_by_role("heading", name="Made for you")).to_be_visible()
    assert api(page, "/mixes/unheard")["ordered"] is False and api(page, "/mixes/new-arrivals")["ordered"] is True
    watch(page)

    def card(title: str):
        shelf_card = page.locator(".mix-card", has=page.get_by_text(title, exact=True)).first
        shelf_card.hover()
        return shelf_card.get_by_role("button", name=f"Play {title}")

    newest = api(page, "/mixes/new-arrivals")["tracks"]
    ordered = press(page, card("New in your library"), 3)
    assert titles(ordered) == [newest[0]["title"]] * 3, "a mix with an order of its own is played in it"
    assert not any(q["shuffle"] for q in ordered)

    drawn = press(page, card("Never played"), 20)
    assert len(set(titles(drawn))) >= 4, f"twenty plays of a mix that is a draw opened with {sorted(set(titles(drawn)))}"
    assert all(q["shuffle"] and q["songs"] == 9 for q in drawn)


# ------------------------------------------------------------------------------------------- files that are only tags


def test_an_album_that_begins_with_a_file_that_is_only_tags_plays_from_its_first_song_with_sound(page, live):
    half = live.library / "Half Band" / "Half Album"
    make_stub(half, "01 - Silent.mp3", title="Silent", artist="Half Band", album="Half Album", track=1)
    make_track(half, "02 - Heard.mp3", "tone_12s.mp3", title="Heard", artist="Half Band", albumartist="Half Band", album="Half Album", tracknumber=2)
    make_track(half, "03 - Later.mp3", "tone_12s.mp3", title="Later", artist="Half Band", albumartist="Half Band", album="Half Album", tracknumber=3)
    add_library(page, live)
    page.evaluate("location.hash = '#/albums'")
    page.locator(".card", has=page.get_by_text("Half Album", exact=True)).first.click()
    expect(page.get_by_role("heading", name="Half Album", exact=True)).to_be_visible()
    watch(page)
    actions = page.locator(".hero-actions")

    played = press(page, actions.get_by_role("button", name="Play", exact=True), 1)

    assert titles(played) == ["Heard"] and played[0]["songs"] == 2 and not played[0]["shuffle"], "the file that is only tags is not in the queue and not where it starts"
    expect(page.locator(".toast.error")).to_have_count(0)
    shuffled = press(page, actions.get_by_role("button", name="Shuffle", exact=True), 12)
    assert set(titles(shuffled)) == {"Heard", "Later"}, "a shuffle opens with a song that can be played, and with either of them"
    assert all(q["songs"] == 2 for q in shuffled)
    expect(page.locator(".toast.error")).to_have_count(0)
    play(page, "Silent")  # (a song that is pressed and is only tags is still refused, by name)
    expect(page.locator(".toast.error")).to_contain_text(re.compile(r"Can't play \"Silent\": it has tags but no audio in it\."))


def open_album(page, title: str) -> None:
    page.evaluate("location.hash = '#/albums'")
    page.locator(".card", has=page.get_by_text(title, exact=True)).first.click()
    expect(page.get_by_role("heading", name=title, exact=True)).to_be_visible()


def test_a_playlist_that_begins_with_a_file_that_is_only_tags_plays_from_its_first_song_with_sound(page, live):
    half = live.library / "Half Band" / "Half Album"
    make_stub(half, "01 - Silent.mp3", title="Silent", artist="Half Band", album="Half Album", track=1)
    make_track(half, "02 - Heard.mp3", "tone_12s.mp3", title="Heard", artist="Half Band", albumartist="Half Band", album="Half Album", tracknumber=2)
    add_library(page, live)
    ids = {t["title"]: t["id"] for t in api(page, "/tracks?limit=50")["items"]}
    made = api(page, "/playlists", "POST", {"name": "Silent first"})
    api(page, f"/playlists/{made['id']}/tracks", "POST", {"ids": [ids["Silent"], ids["Heard"]]})
    page.evaluate(f"location.hash = '#/playlist/{made['id']}'")
    expect(page.get_by_role("heading", name="Silent first", exact=True)).to_be_visible()
    watch(page)

    played = press(page, page.locator(".hero-actions").get_by_role("button", name="Play", exact=True), 1)

    assert titles(played) == ["Heard"] and played[0]["songs"] == 1
    expect(page.locator(".toast.error")).to_have_count(0)


def test_an_album_that_is_only_tags_says_so_when_it_is_played_or_shuffled(page, live):
    ghost = live.library / "Ghost Band" / "Ghost Album"
    make_stub(ghost, "01 - Ghost One.mp3", title="Ghost One", artist="Ghost Band", album="Ghost Album", track=1)
    make_stub(ghost, "02 - Ghost Two.mp3", title="Ghost Two", artist="Ghost Band", album="Ghost Album", track=2)
    make_stub(live.library / "Lone Band" / "Lone Album", "01 - Lone Song.mp3", title="Lone Song", artist="Lone Band", album="Lone Album", track=1)
    add_library(page, live)

    open_album(page, "Ghost Album")
    watch(page)
    actions = page.locator(".hero-actions")
    toast = page.locator(".toast.error")
    actions.get_by_role("button", name="Play", exact=True).click()
    expect(toast.filter(has_text="Can't play these songs: they have tags but no audio in them.").first).to_be_visible()
    actions.get_by_role("button", name="Shuffle", exact=True).click()
    expect(toast.filter(has_text="Can't play these songs: they have tags but no audio in them.").first).to_be_visible()

    open_album(page, "Lone Album")
    page.locator(".hero-actions").get_by_role("button", name="Play", exact=True).click()
    expect(toast.filter(has_text='Can\'t play "Lone Song": it has tags but no audio in it.').first).to_be_visible()
    assert opened(page) == [], "nothing was queued"
    expect(page.locator(".playerbar .pb-text .t1")).to_have_count(0)


def test_the_play_button_of_an_album_card_opens_with_any_song_while_shuffle_is_on(page, live):
    add_library(page, live)
    page.evaluate(f"{PLAYER}.then((m) => m.toggleShuffle())")
    page.evaluate("location.hash = '#/albums'")
    card = page.locator(".card", has=page.get_by_text("Northern Lights", exact=True)).first
    expect(card).to_be_visible()
    watch(page)
    card.hover()

    queues = press(page, card.get_by_role("button", name="Play Northern Lights"), 20)

    assert len(set(titles(queues))) >= 2, f"twenty plays of a three-song album, with shuffle on, opened with {sorted(set(titles(queues)))}"
    assert all(q["shuffle"] and q["songs"] == 3 and set(titles([q])) <= {"Glacier", "Polar Night", "Drift"} for q in queues)


def test_play_of_the_songs_that_are_selected_opens_with_any_of_them_while_shuffle_is_on(page, live):
    add_library(page, live)
    page.evaluate(f"{PLAYER}.then((m) => m.toggleShuffle())")
    page.locator(".trow").nth(0).locator(".t1").click()
    page.locator(".trow").nth(2).locator(".t1").click(modifiers=["Shift"])
    bar = page.locator(".selection-bar")
    expect(bar).to_contain_text("3 songs selected")
    watch(page)

    queues = press(page, bar.get_by_role("button", name="Play", exact=True), 20)

    assert len(set(titles(queues))) >= 2, f"twenty plays of three songs, with shuffle on, opened with {sorted(set(titles(queues)))}"
    assert all(q["shuffle"] and q["songs"] == 3 for q in queues)

"""The Auto-DJ in the browser: starting it from Home, a reason for every song, topping the queue up when few are left, the slider, skips written down, and what ends it."""

from __future__ import annotations

import re

import pytest
from playwright.sync_api import expect

from tests.e2e.conftest import add_library, api, play, signed_in_page, wait_until

expect.set_options(timeout=15_000)
PLAYER = "import('/static/js/player.js')"
SONGS = 9  # the songs of the test library, every one of them never played: all of them "new"


def asked(page) -> list[dict]:
    """What the page asks the DJ for, as the asks are made."""
    calls: list[dict] = []
    page.on("request", lambda r: calls.append(r.post_data_json) if r.url.endswith("/api/dj/next") and r.method == "POST" else None)
    return calls


def until(page, ready, seconds: float = 15.0) -> None:
    """Wait for `ready()` (a Python check on what has been collected) to be true, letting the page carry on meanwhile."""
    for _ in range(int(seconds * 10)):
        if ready():
            return
        page.wait_for_timeout(100)
    raise AssertionError(f"timed out after {seconds}s")


def home(page) -> None:
    page.evaluate("location.hash = '#/'")
    expect(page.locator(".dj-strip")).to_be_visible()


def start(page) -> None:
    """Start the DJ from Home and wait for the queue it makes."""
    home(page)
    page.get_by_role("button", name="Start the DJ").click()
    wait_until(page, f"{PLAYER}.then((m) => m.player.get().source === 'DJ' && m.player.get().items.length >= {SONGS} && m.player.get().playing)", 20)


def open_queue(page) -> None:
    page.evaluate("location.hash = '#/now'")
    page.get_by_role("tab", name="Up next").click()
    expect(page.locator(".qrow").first).to_be_visible()


def skips(page) -> int:
    return api(page, "/dj/status")["skips"]


# ------------------------------------------------------------------------------------------- starting


def test_home_offers_the_dj_and_starting_it_plays_songs_each_with_its_reason(page, live):
    add_library(page, live)
    home(page)
    strip = page.locator(".dj-strip")
    expect(strip.get_by_role("heading", name="DJ", exact=True)).to_be_visible()
    expect(strip.get_by_role("button", name="Mixed")).to_have_attribute("aria-pressed", "true")
    expect(strip.get_by_role("button", name="Familiar")).to_have_attribute("aria-pressed", "false")

    start(page)

    expect(page.locator(".playerbar .pb-text .t1")).not_to_be_empty()
    expect(strip.get_by_role("button", name="Stop the DJ")).to_be_visible()
    page.evaluate("location.hash = '#/now'")
    expect(page.locator(".np-why")).to_have_text(re.compile(r"^Just added \(1 of \d\): Added today and not played yet$"))  # (the songs were all added today: a set of the songs just added, and the reason of the song itself)
    page.get_by_role("tab", name="Up next").click()
    expect(page.locator(".qrow")).to_have_count(SONGS)
    expect(page.locator(".queue-head")).to_contain_text("Playing from DJ")
    reasons = page.locator(".qrow .t3").all_inner_texts()
    assert len(reasons) == SONGS and all(reason.endswith("Added today and not played yet") for reason in reasons), "every waiting song says why it is there"
    assert re.match(r"^.+ \(1 of \d\): ", reasons[0]) and sum(1 for reason in reasons if re.match(r"^.+ \(\d of \d\): ", reason)) >= 3, "and which set it is in, and which song of it (the songs that are in no set say only why they are there)"


def test_nothing_is_offered_for_an_empty_library_and_there_is_no_strip_to_start_it_from(page, live):
    page.evaluate("location.hash = '#/'")
    expect(page.get_by_role("heading", name="Add your music")).to_be_visible()  # (an empty library shows the welcome screen, not Home)
    expect(page.locator(".dj-strip")).to_have_count(0)
    assert api(page, "/dj/next", "POST", {"count": 5}) == {"tracks": [], "relaxed": []}


def test_stopping_the_dj_leaves_the_queue_as_it_is_and_the_button_offers_to_start_again(page, live):
    add_library(page, live)
    start(page)
    home(page)
    expect(page.locator(".dj-strip").get_by_role("button", name="Stop the DJ")).to_be_visible()
    page.locator(".dj-strip").get_by_role("button", name="Stop the DJ").click()
    expect(page.locator(".dj-strip").get_by_role("button", name="Start the DJ")).to_be_enabled()
    assert page.evaluate("JSON.parse(localStorage.getItem('mtk.dj.v1')).on") is False
    wait_until(page, f"{PLAYER}.then((m) => m.player.get().items.length >= {SONGS})")  # (stopping the DJ leaves the queue as it is)


# ------------------------------------------------------------------------------------------- topping up


def test_the_dj_adds_songs_when_three_or_fewer_are_left_and_tells_the_server_what_has_been_played(page, live):
    add_library(page, live)
    calls = asked(page)
    start(page)
    open_queue(page)
    expect(page.locator(".qrow")).to_have_count(SONGS)
    assert len(calls) == 1, "nine songs queued: nothing more is asked for yet"

    page.locator(".qrow").nth(6).dblclick()  # (two songs are now left)

    wait_until(page, "document.querySelectorAll('.qrow').length > 9", 20)
    assert len(calls) == 2
    top_up = calls[1]
    assert len(top_up["recent"]) == 7 and len(top_up["queued"]) == 2 and top_up["kinds"] == ["new"] * SONGS and top_up["mix"] == 0.5
    told = page.evaluate(f"{PLAYER}.then((m) => m.player.get().items.slice(0, {SONGS}).map((t) => t.dj.set))")
    assert top_up["sets"] is True and top_up["tail"] == [{"type": found["type"], "key": found["key"]} if found else {"type": "single", "key": ""} for found in told], "and which set each of them was in, so that the next sets are not the last ones again"
    assert top_up["seed"] > calls[0]["seed"], "each ask has a seed of its own, so that the draws differ"
    added = page.evaluate(f"{PLAYER}.then((m) => m.player.get().items.slice({SONGS}).map((t) => t.id))")
    assert added and not set(added) & set(top_up["queued"]), "what was already waiting is not added a second time"
    assert all(t["dj"]["kind"] == "new" for t in page.evaluate(f"{PLAYER}.then((m) => m.player.get().items.slice({SONGS}))")), "and each added song says what kind it is"


def test_a_song_left_early_is_written_down_as_a_skip_and_one_heard_through_is_not(page, live):
    add_library(page, live)
    play(page, "Glacier")
    wait_until(page, f"{PLAYER}.then((m) => m.player.get().playing && m.deckState().decks.some((d) => d.time > 0.5))", 15)
    page.locator(".playerbar").get_by_role("button", name="Next", exact=True).click()
    wait_until(page, "fetch('/api/dj/status').then((r) => r.json()).then((s) => s.skips === 1)", 10)

    # The next song is let play until it has counted as a play (ten seconds of its twelve): moving on from it is not a skip.
    wait_until(page, "fetch('/api/home').then((r) => r.json()).then((h) => h.totals.plays >= 1)", 25)
    page.locator(".playerbar").get_by_role("button", name="Next", exact=True).click()
    page.wait_for_timeout(1000)
    assert skips(page) == 1


def test_jumping_to_another_song_in_the_queue_is_a_skip_but_the_song_just_clicked_again_is_not(page, live):
    add_library(page, live)
    start(page)
    open_queue(page)
    page.locator(".qrow.current").dblclick()  # (the song that is playing, started again: nothing was left)
    page.wait_for_timeout(800)
    assert skips(page) == 0
    page.locator(".qrow").nth(3).dblclick()
    wait_until(page, "fetch('/api/dj/status').then((r) => r.json()).then((s) => s.skips === 1)", 10)


# ------------------------------------------------------------------------------------------- the slider


def test_the_slider_is_heard_at_the_next_song_and_is_remembered(page, live):
    add_library(page, live)
    calls = asked(page)
    start(page)
    open_queue(page)
    group = page.get_by_role("group", name="How new the DJ's songs are")
    expect(group.get_by_role("button", name="Mixed")).to_have_attribute("aria-pressed", "true")

    group.get_by_role("button", name="New to you").click()

    expect(group.get_by_role("button", name="New to you")).to_have_attribute("aria-pressed", "true")
    until(page, lambda: any(c["mix"] == 1 for c in calls))
    assert any(c["mix"] == 1 and c["queued"] == [] for c in calls), "what was waiting is taken away, and chosen again with the new slider"
    page.reload()
    page.wait_for_selector("#main")
    home(page)
    expect(page.locator(".dj-strip").get_by_role("button", name="New to you")).to_have_attribute("aria-pressed", "true")


# ------------------------------------------------------------------------------------------- what ends it, and what carries it on


def test_a_queue_the_dj_did_not_make_ends_the_dj(page, live):
    add_library(page, live)
    start(page)
    page.evaluate("location.hash = '#/songs'")
    page.wait_for_selector(".trow:not(.skeleton)")
    play(page, "Glacier")
    wait_until(page, f"{PLAYER}.then((m) => m.player.get().source !== 'DJ')", 10)
    wait_until(page, "JSON.parse(localStorage.getItem('mtk.dj.v1')).on === false", 10)
    home(page)
    expect(page.locator(".dj-strip").get_by_role("button", name="Start the DJ")).to_be_visible()


def test_the_dj_switch_above_any_queue_makes_it_endless(page, live):
    add_library(page, live)
    calls = asked(page)
    play(page, "Glacier")
    wait_until(page, f"{PLAYER}.then((m) => m.player.get().playing)", 15)
    open_queue(page)
    switch = page.get_by_role("button", name="DJ", exact=True)
    expect(switch).to_have_attribute("aria-pressed", "false")
    assert not page.get_by_role("group", name="How new the DJ's songs are").count(), "the slider shows when the DJ is on"

    switch.click()
    expect(switch).to_have_attribute("aria-pressed", "true")
    expect(page.get_by_role("group", name="How new the DJ's songs are")).to_be_visible()

    count = page.locator(".qrow").count()
    page.locator(".qrow").nth(count - 2).dblclick()  # (one song left)
    wait_until(page, f"document.querySelectorAll('.qrow').length > {count}", 20)
    assert calls and calls[-1]["queued"] and calls[-1]["kinds"] == [], "a queue that was not the DJ's has no kinds yet: the DJ starts its shares from here"


def test_a_queue_that_ends_with_a_podcast_episode_or_a_station_is_not_added_to(page, live):
    add_library(page, live)
    calls = asked(page)
    start(page)
    page.evaluate(
        f"""{PLAYER}.then((m) => {{ const s = m.player.get(); m.player.set({{ items: [...s.items, {{ kind: 'episode', id: 1, title: 'An episode', podcast_title: 'A show', duration: 600 }}], order: [...s.order, s.items.length] }}); }})"""
    )
    open_queue(page)
    page.locator(".qrow").nth(SONGS - 1).dblclick()  # (the last song: only the episode is left)
    page.wait_for_timeout(1500)
    assert len(calls) == 1, "nothing more was asked for: the queue ends with an episode, which is not the DJ's to carry on"


# ------------------------------------------------------------------------------------------- Settings


def test_settings_says_what_the_dj_has_to_draw_on_and_forgets_the_skips(page, live):
    add_library(page, live)
    first = api(page, "/tracks?limit=1")["items"][0]["id"]
    assert api(page, "/dj/skip", "POST", {"track_id": first, "ms_heard": 1500}) == {"noted": True}
    page.evaluate("location.hash = '#/settings'")
    card = page.locator("section.card-panel", has=page.get_by_role("heading", name="DJ", exact=True))
    expect(card.locator("li.diag", has_text="Songs it can choose from")).to_contain_text(str(SONGS))
    expect(card.locator("li.diag", has_text="Never played")).to_contain_text(str(SONGS))
    expect(card.locator("li.diag", has_text="Skips noted")).to_contain_text("1 (1 in the last 30 days)")
    card.get_by_text("How the DJ chooses").click()
    expect(card).to_contain_text("a third of any thirty songs")

    card.get_by_role("button", name="Forget the skips").click()
    page.locator(".modal").get_by_role("button", name="Forget", exact=True).click()

    expect(card.locator("li.diag", has_text="Skips noted")).to_contain_text("0 (0 in the last 30 days)")
    expect(card.get_by_role("button", name="Forget the skips")).to_be_disabled()


# ------------------------------------------------------------------------------------------- a phone, and accessibility


def test_on_a_phone_the_strip_fits_and_the_reason_is_under_the_title_and_in_the_queue(phone, live):
    page = phone
    add_library(page, live)
    home(page)
    strip = page.locator(".dj-strip")
    box = strip.bounding_box()
    assert box["x"] >= 0 and box["x"] + box["width"] <= 390 and page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
    for name in ("Familiar", "Mixed", "New to you"):
        chip = strip.get_by_role("button", name=name).bounding_box()
        assert chip["x"] >= 0 and chip["x"] + chip["width"] <= 390 and chip["height"] >= 32, f"{name} can be tapped"

    page.get_by_role("button", name="Start the DJ").tap()
    wait_until(page, f"{PLAYER}.then((m) => m.player.get().source === 'DJ' && m.player.get().playing)", 20)
    page.evaluate("location.hash = '#/now'")
    expect(page.locator(".np-page-player .np-why")).to_contain_text("Added today and not played yet")
    page.get_by_role("tab", name="Up next").tap()
    expect(page.locator(".np-page-queue .qrow .t3").first).to_be_visible()
    expect(page.locator(".np-page-queue").get_by_role("button", name="DJ", exact=True)).to_have_attribute("aria-pressed", "true")
    assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")


@pytest.mark.parametrize("theme", ["dark", "light"])
def test_the_dj_screens_pass_axe_with_the_dj_off_and_on(browser, live, theme):
    """Home with the strip, the same strip while the DJ plays, the queue with the DJ's switch and slider, and Settings with its card."""
    from tests.e2e.test_accessibility import CLEAR, violations  # (skips this test too when axe is not installed)

    pages = signed_in_page(browser, live)
    page = next(pages)
    page.emulate_media(reduced_motion="reduce")
    add_library(page, live)
    page.evaluate(f"import('/static/js/state.js').then((s) => s.setTheme('{theme}'))")
    found: list[str] = []

    def look(where: str) -> None:
        page.evaluate(CLEAR)
        found.extend(f"{theme} {where}: {line}" for line in violations(page))

    home(page)
    look("Home, the DJ off")
    start(page)
    home(page)
    look("Home, the DJ on")
    open_queue(page)
    look("the queue, the DJ on")
    page.evaluate("location.hash = '#/settings'")
    expect(page.get_by_role("heading", name="DJ", exact=True)).to_be_visible()
    look("Settings")
    page.get_by_text("How the DJ chooses").click()
    look("Settings, how the DJ chooses")
    assert not found, "\n".join(found)
    next(pages, None)


# ------------------------------------------------------------------------------------------- sets


def settings_switch(page):
    page.evaluate("location.hash = '#/settings'")
    expect(page.get_by_role("heading", name="DJ", exact=True)).to_be_visible()
    return page.get_by_role("checkbox", name=re.compile(r"^Play in sets"))


def test_the_dj_plays_in_sets_unless_it_is_switched_off_in_settings_and_says_how_many_albums_it_can_play_in_order(page, live):
    add_library(page, live)
    box = settings_switch(page)
    expect(box).to_be_checked()
    expect(page.locator(".diag", has_text="Albums it can play in order")).to_contain_text("0 (albums with four songs or more)")

    calls = asked(page)
    box.uncheck()
    expect(box).not_to_be_checked()
    assert page.evaluate("JSON.parse(localStorage.getItem('mtk.dj.v1')).sets") is False
    start(page)

    assert calls[0]["sets"] is False and calls[0]["tail"] == []
    page.evaluate("location.hash = '#/now'")
    expect(page.locator(".np-why")).to_have_text("Added today and not played yet")
    assert page.evaluate(f"{PLAYER}.then((m) => m.player.get().items.every((t) => !t.dj.set))")


def test_the_page_tells_the_dj_of_the_last_sixty_songs_played_the_songs_waiting_the_last_twenty_kinds_and_the_sets_of_the_last_forty_songs(page, live):
    add_library(page, live)

    told = page.evaluate("""import('/static/js/dj.js').then((m) => {
        const kinds = ['familiar', 'rediscover', 'new'];
        const items = Array.from({ length: 150 }, (_, i) => ({ id: i + 1, dj: { kind: kinds[i % 3], set: i % 5 === 0 ? undefined : { type: 'genre', key: 'g' + i } } }));
        return m.queueFor({ items, order: items.map((_, i) => i), pos: 119 });
    })""")

    assert told["recent"] == list(range(61, 121)), "the last sixty songs that were played, and the one that is playing last"
    assert told["queued"] == list(range(121, 151))
    assert told["kinds"] == [["familiar", "rediscover", "new"][i % 3] for i in range(130, 150)], "the kinds of the last twenty songs"
    assert told["tail"] == [{"type": "genre", "key": f"g{i}"} if i % 5 else {"type": "single", "key": ""} for i in range(110, 150)], "the set of each of the last forty (a song in none is a set of its own)"


def test_switching_sets_to_what_they_already_are_changes_nothing_and_takes_nothing_away(page, live):
    add_library(page, live)
    start(page)
    waiting = f"{PLAYER}.then((m) => {{ const s = m.player.get(); return s.order.slice(s.pos + 1).map((i) => s.items[i].id); }})"
    before = page.evaluate(waiting)
    assert before
    calls = asked(page)

    page.evaluate("import('/static/js/dj.js').then((m) => m.setSets(true))")  # (sets are on)
    page.wait_for_timeout(1500)

    assert page.evaluate(waiting) == before and not calls, "what was waiting is still waiting, and nothing was asked for"


def test_switching_sets_off_while_the_dj_plays_takes_away_what_was_waiting_and_asks_again(page, live):
    add_library(page, live)
    start(page)
    calls = asked(page)

    settings_switch(page).uncheck()

    until(page, lambda: any(call["sets"] is False for call in calls))
    waiting = f"{PLAYER}.then((m) => {{ const s = m.player.get(); return s.order.slice(s.pos + 1).map((i) => s.items[i]); }})"
    wait_until(page, f"{waiting}.then((w) => w.length > 0 && w.every((t) => t.dj && !t.dj.set))", 20)  # (the song that is playing is in the set it was chosen in; what was waiting is chosen again, one at a time)
    page.evaluate("location.hash = '#/now'")
    page.get_by_role("tab", name="Up next").click()
    reasons = page.locator(".qrow:not(.current) .t3").all_inner_texts()
    assert reasons and set(reasons) == {"Added today and not played yet"}

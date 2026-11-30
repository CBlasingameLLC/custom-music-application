"""Now Playing on a phone: a row of pages that snap, one screen each (Player, Lyrics, Up next, Sound), not one long page to scroll. A swipe or a tap on a tab goes from one page to the
next and stops on it, a brisk swipe still moves one page, the page of the app does not scroll, and what happens to the queue does not take the row to another page."""

from __future__ import annotations

import pytest
from playwright.sync_api import expect

from tests.e2e.conftest import PHONE, add_library, signed_in_page, touch_swipe, wait_until

expect.set_options(timeout=10_000)
PLAYER = "import('/static/js/player.js')"
PAGES = ("Player", "Lyrics", "Up next", "Sound")

WHERE = """() => {
  const pager = document.querySelector('.np-pager');
  const view = document.querySelector('#main');
  return { at: pager.scrollLeft / pager.clientWidth, width: pager.clientWidth, pages: pager.scrollWidth / pager.clientWidth, view: [view.scrollTop, view.scrollHeight, view.clientHeight],
           inert: [...pager.children].map((p) => p.hasAttribute('inert')), tab: [...document.querySelectorAll('.np-phone [role=tab]')].findIndex((t) => t.getAttribute('aria-selected') === 'true') };
}"""


@pytest.fixture
def now(browser, live):
    """A phone, a few songs queued and one playing, and Now Playing open on its first page."""
    pages = signed_in_page(browser, live, device=PHONE)
    page = next(pages)
    add_library(page, live)
    page.evaluate(
        f"""{PLAYER}.then(async (m) => {{
          const {{ items }} = await fetch('/api/tracks?limit=50&sort=title').then((r) => r.json());
          await m.playQueue(items, 0);
        }})"""
    )
    wait_until(page, f"{PLAYER}.then((m) => m.player.get().playing && m.deckState().decks.some((d) => d.time > 0.2))", 15)
    page.evaluate("location.hash = '#/now'")
    page.wait_for_selector(".np-pager")
    yield page
    next(pages, None)


def settled(page, timeout: float = 4.0) -> dict:
    """Where the row of pages is once it has stopped moving."""
    last, still = None, 0
    for _ in range(int(timeout * 10)):
        now = page.evaluate(WHERE)
        still = still + 1 if last and now["at"] == last["at"] else 0
        last = now
        if still >= 3:
            return now
        page.wait_for_timeout(100)
    return last


def swipe(page, distance: int, fast: bool = False, hold: int = 0) -> None:
    """A finger drawn across the pages (a negative distance is to the left, which brings the next page). With `hold` it rests at the end before it lifts: a drag that is let go of, not a flick."""
    touch_swipe(page, page.locator(".np-pager").bounding_box(), distance, fast, hold=hold)


def test_now_playing_is_four_pages_in_a_row_and_the_page_of_the_app_does_not_scroll(now):
    at = settled(now)
    assert at["pages"] == 4 and at["at"] == 0 and at["inert"] == [False, True, True, True]
    assert at["view"][0] == 0 and at["view"][1] == at["view"][2], "the page of the app is as tall as the screen has room for: nothing to scroll"
    assert [t.inner_text().strip() for t in now.locator(".np-phone [role=tab]").all()] == list(PAGES)
    for name in ("Pause", "Previous", "Next"):
        expect(now.locator(".np-page:not([inert])").get_by_role("button", name=name)).to_be_visible()  # (the cover and the controls fit on the screen with no scrolling)


def test_a_tap_on_a_tab_goes_to_its_page_and_stops_on_it(now):
    now.get_by_role("tab", name="Up next").click()
    at = settled(now)
    assert at["at"] == 2 and at["tab"] == 2 and at["inert"] == [True, True, False, True], at
    now.get_by_role("tab", name="Player").click()
    at = settled(now)
    assert at["at"] == 0 and at["tab"] == 0


def test_a_swipe_goes_to_the_next_page_and_lights_its_tab(now):
    swipe(now, -260)
    at = settled(now)
    assert at["at"] == 1 and at["tab"] == 1 and at["inert"] == [True, False, True, True], at
    swipe(now, 260)
    at = settled(now)
    assert at["at"] == 0 and at["tab"] == 0, at


def test_a_brisk_swipe_moves_one_page_and_not_two(now):
    swipe(now, -330, fast=True)  # (about 1.6 pixels a millisecond: a flick of the thumb, with a page's width of finger travel)
    at = settled(now)
    assert at["at"] == 1, at  # (the pages stop the finger: scroll-snap-stop)


def test_the_row_comes_to_rest_on_a_page_and_never_between_two(now):
    swipe(now, -90, hold=250)  # (less than half a page, held and let go: no speed left to carry it on)
    assert settled(now)["at"] == 0
    swipe(now, -230, hold=250)  # (more than half)
    assert settled(now)["at"] == 1


def test_the_queue_moving_on_does_not_take_the_row_to_the_page_of_the_queue(now):
    now.get_by_role("tab", name="Up next").click()
    settled(now)
    now.get_by_role("tab", name="Player").click()
    assert settled(now)["at"] == 0
    for _ in range(2):  # (the next songs come on: the queue brings its current row into view, on its own page only)
        now.evaluate(f"{PLAYER}.then((m) => m.next())")
        now.wait_for_timeout(700)
    assert settled(now)["at"] == 0 and now.evaluate(WHERE)["tab"] == 0


def test_the_lyrics_page_has_its_own_controls_so_that_the_music_stays_in_the_hand(now):
    now.get_by_role("tab", name="Lyrics").click()
    settled(now)
    page = now.locator(".np-page:not([inert])")
    for name in ("Pause", "Previous", "Next"):
        expect(page.get_by_role("button", name=name)).to_be_visible()
    expect(page.get_by_label("Seek")).to_be_visible()
    page.get_by_role("button", name="Next").click()
    wait_until(now, f"{PLAYER}.then((m) => m.current(m.player.get()).title !== 'Drift')", 8)

"""What a thumb does on a phone, beyond tapping: the small player is moved aside for the next song or the one before, and a shelf of cards snaps to a card and runs to the edge of the screen."""

from __future__ import annotations

from playwright.sync_api import expect

from tests.e2e.conftest import PHONE, add_library, signed_in_page, touch_swipe, wait_until

expect.set_options(timeout=10_000)
PLAYER = "import('/static/js/player.js')"
TITLE = f"{PLAYER}.then((m) => m.current(m.player.get()).title)"


def phone_playing(browser, live):
    pages = signed_in_page(browser, live, device=PHONE)
    page = next(pages)
    add_library(page, live)
    page.evaluate(
        f"""{PLAYER}.then(async (m) => {{
          const {{ items }} = await fetch('/api/tracks?limit=50&sort=title').then((r) => r.json());
          await m.playQueue(items, 1);
        }})"""
    )
    wait_until(page, f"{PLAYER}.then((m) => m.player.get().playing && m.deckState().decks.some((d) => d.time > 0.2))", 15)
    return pages, page


def test_the_small_player_is_moved_aside_for_the_next_song_and_for_the_one_before(browser, live):
    pages, page = phone_playing(browser, live)
    page.evaluate("location.hash = '#/songs'")
    page.wait_for_selector(".miniplayer")
    first = page.evaluate(TITLE)
    mini = page.locator(".mini-main")

    touch_swipe(page, mini.bounding_box(), -140)
    wait_until(page, f"{TITLE}.then((t) => t !== {first!r})", 8)
    assert page.evaluate("location.hash") == "#/songs", "a swipe is not a tap: Now Playing stays shut"
    second = page.evaluate(TITLE)
    page.wait_for_timeout(400)

    touch_swipe(page, mini.bounding_box(), 140)  # (to the right: the one before; the song has only just begun, so this is not a restart)
    wait_until(page, f"{TITLE}.then((t) => t === {first!r})", 8)
    assert second != first
    page.wait_for_timeout(400)
    assert page.evaluate("document.querySelector('.mini-main').style.transform") == "", "the small player comes back to its place"
    next(pages, None)


def test_a_short_drag_on_the_small_player_changes_nothing_and_a_tap_still_opens_now_playing(browser, live):
    pages, page = phone_playing(browser, live)
    page.evaluate("location.hash = '#/songs'")
    page.wait_for_selector(".miniplayer")
    first = page.evaluate(TITLE)
    touch_swipe(page, page.locator(".mini-main").bounding_box(), -30)
    page.wait_for_timeout(500)
    assert page.evaluate(TITLE) == first
    page.locator(".mini-main").tap()
    page.wait_for_selector('#main[data-route="/now"]')
    next(pages, None)


def test_a_shelf_snaps_to_a_card_and_runs_to_the_edge_of_the_screen(browser, live):
    pages = signed_in_page(browser, live, device=PHONE)
    page = next(pages)
    add_library(page, live)
    page.evaluate("location.hash = '#/'")
    page.wait_for_selector(".shelf-row .card")
    page.wait_for_timeout(600)
    wide = page.evaluate("[...document.querySelectorAll('.shelf-row')].map((el) => el.scrollWidth > el.clientWidth + 2)")
    assert any(wide), f"no shelf of the test library has more cards than the screen shows: {wide}"
    row = page.locator(".shelf-row").nth(wide.index(True))
    row.scroll_into_view_if_needed()
    style = row.evaluate("(el) => { const s = getComputedStyle(el); return { snap: s.scrollSnapType, left: el.getBoundingClientRect().left, right: el.getBoundingClientRect().right, window: innerWidth } }")
    assert style["snap"] == "x mandatory" and style["left"] <= 0 and style["right"] >= style["window"], style  # (the row runs from one edge of the screen to the other)

    touch_swipe(page, row.bounding_box(), -200)
    page.wait_for_timeout(900)
    rest = row.evaluate(
        "(el) => { const pad = parseFloat(getComputedStyle(el).scrollPaddingInlineStart) || 0; return { scroll: el.scrollLeft, stops: [...[...el.children].map((c) => c.offsetLeft - pad), el.scrollWidth - el.clientWidth] } }"
    )
    assert rest["scroll"] > 0 and min(abs(rest["scroll"] - stop) for stop in rest["stops"]) < 1.5, rest  # (it stopped with a card at the edge, or at the end of the row: not between two cards)
    next(pages, None)


def test_the_top_bar_is_solid_and_has_an_edge_only_once_the_page_is_scrolled_under_it(browser, live):
    pages = signed_in_page(browser, live, device=PHONE)
    page = next(pages)
    add_library(page, live)
    page.evaluate("location.hash = '#/'")
    page.wait_for_selector(".shelf-row .card")
    bar = "(() => { const s = getComputedStyle(document.querySelector('.topbar')); return { fill: s.backgroundColor, edge: s.boxShadow, blur: s.backdropFilter, marked: document.querySelector('.main-col').hasAttribute('data-scrolled') }; })()"
    top = page.evaluate(bar)
    assert top["fill"] not in ("rgba(0, 0, 0, 0)", "transparent") and top["blur"] in ("none", "") and top["marked"] is False
    assert "0px 1px 0px 0px" in top["edge"] and "rgba(0, 0, 0, 0)" in top["edge"], top  # (an edge that is not there yet)

    page.evaluate("document.querySelector('#main').scrollTop = 200")
    page.wait_for_timeout(500)
    scrolled = page.evaluate(bar)
    assert scrolled["marked"] is True and scrolled["edge"] != top["edge"], scrolled

    page.evaluate("document.querySelector('#main').scrollTop = 0")
    page.wait_for_timeout(500)
    assert page.evaluate(bar)["marked"] is False
    next(pages, None)

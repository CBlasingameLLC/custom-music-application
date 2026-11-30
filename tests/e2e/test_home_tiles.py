"""Home's row of things to start: the DJ, Shuffle and a Jam, as tiles of one button each. The row has to fit every width a screen has, a tap anywhere on a tile has to do what the tile
says (and the three segments that say how new the DJ's songs are have to stay buttons of their own), the keyboard has to show where it is, and a finger must not leave a tile looking
as if a pointer were over it."""

from __future__ import annotations

import pytest
from playwright.sync_api import expect

from tests.e2e.conftest import PHONE, add_library, signed_in_page, wait_until
from tests.e2e.test_jam import jam_live, start_jam  # noqa: F401  (the app as `mtk serve` makes it: a Jam can be started from it)

expect.set_options(timeout=15_000)
PLAYER = "import('/static/js/player.js')"
WIDTHS = [320, 360, 390, 430, 720, 721, 800, 900, 1024, 1280, 1920]

SHAPE = """() => {
  const box = (e) => { const r = e.getBoundingClientRect(); return { x: r.x, y: r.y, w: r.width, h: r.height, right: r.right, bottom: r.bottom }; };
  const q = (s) => document.querySelector(s);
  return {
    layout: document.documentElement.dataset.layout, overflow: document.documentElement.scrollWidth - window.innerWidth,
    row: box(q('.launch-row')), dj: box(q('.dj-strip')), shuffle: box(q('.shuffle-strip')), jam: box(q('.jam-strip')), seg: box(q('.dj-strip .seg')),
    chips: [...document.querySelectorAll('.dj-strip .seg .chip')].map(box),
    lines: [...document.querySelectorAll('.dj-strip .seg .chip')].map((c) => {  // (how many lines the words of a segment are on: a phone's segment is tall enough to hold two without showing it)
      const r = document.createRange(); r.selectNodeContents(c); return new Set([...r.getClientRects()].map((q) => Math.round(q.top))).size;
    }),
    clipped: [...document.querySelectorAll('.launch')].map((t) => t.scrollWidth - t.clientWidth),
    goes: [...document.querySelectorAll('.launch .launch-go')].map(box),
  };
}"""


def home(page) -> None:
    page.evaluate("location.hash = '#/'")
    expect(page.locator(".jam-strip")).to_be_visible()


def test_the_row_of_tiles_fits_every_width_and_the_segments_stay_on_one_line(browser, jam_live):
    pages = signed_in_page(browser, jam_live)
    page = next(pages)
    add_library(page, jam_live)
    home(page)
    expect(page.locator(".page-header .page-actions")).to_have_count(0)  # (Shuffle is a tile now: a header with nothing to put in it has no place for it either)
    for width in WIDTHS:
        page.set_viewport_size({"width": width, "height": 844})
        wait_until(page, f"document.documentElement.dataset.layout === '{'phone' if width <= 720 else 'desktop'}'")
        page.wait_for_timeout(150)
        s = page.evaluate(SHAPE)
        where = f"at {width} px"
        assert s["overflow"] <= 0, f"the page is wider than the screen {where}"
        assert all(c <= 0 for c in s["clipped"]), f"a tile is cut off {where}: {s['clipped']}"
        for name in ("dj", "shuffle", "jam"):
            t = s[name]
            assert t["x"] >= s["row"]["x"] - 0.5 and t["right"] <= s["row"]["right"] + 0.5, f"the {name} tile is outside its row {where}"
        assert s["seg"]["x"] >= s["dj"]["x"] and s["seg"]["right"] <= s["dj"]["right"], f"the segments are outside the DJ's tile {where}"
        assert len({round(c["y"]) for c in s["chips"]}) == 1 and all(c["h"] < 44 for c in s["chips"]), f"a segment's words go over two lines {where}"
        assert s["lines"] == [1, 1, 1], f"the words of a segment are on more than one line {where}: {s['lines']}"
        assert all(g["w"] >= 34 and g["h"] >= 34 for g in s["goes"]), f"a round button is too small to hit {where}"
        # the segments beside the DJ's words where the tile is wide enough, and under them where it is not
        beside = 640 <= s["row"]["w"] <= 799 or s["row"]["w"] >= 1100
        dj_go = s["goes"][0]
        assert (s["seg"]["y"] < dj_go["bottom"]) == beside, f"the segments {'beside' if beside else 'under'} the words {where}"
        if s["row"]["w"] < 640:  # (the segments fill the control under the words, not three buttons at its left; on the narrowest screens the longest word keeps its room and they are not equal)
            assert s["chips"][-1]["right"] >= s["seg"]["right"] - 6 and s["chips"][0]["x"] <= s["seg"]["x"] + 6, f"the segments fill the control {where}"
        # three tiles in a row where there is room for them, and the DJ above the other two where there is not
        if s["row"]["w"] >= 800:
            assert abs(s["dj"]["y"] - s["shuffle"]["y"]) < 1 and abs(s["shuffle"]["y"] - s["jam"]["y"]) < 1 and s["dj"]["w"] > 1.5 * s["shuffle"]["w"], f"one row of three {where}"
        else:
            assert s["dj"]["bottom"] <= s["shuffle"]["y"] and abs(s["shuffle"]["y"] - s["jam"]["y"]) < 1, f"the DJ over Shuffle and Jam {where}"
            assert abs(s["shuffle"]["w"] - s["jam"]["w"]) < 1 and abs(s["shuffle"]["w"] * 2 + 12 - s["dj"]["w"]) < 1.5, f"the two small tiles share the row {where}"
    next(pages, None)


def test_a_tap_anywhere_on_a_tile_does_what_it_says_and_the_segments_are_buttons_of_their_own(browser, jam_live):
    pages = signed_in_page(browser, jam_live, device=PHONE)
    page = next(pages)
    add_library(page, jam_live)
    home(page)
    assert page.evaluate(f"{PLAYER}.then((m) => m.player.get().order.length)") == 0

    # choosing how new the songs are is not starting the DJ
    new = page.locator(".dj-strip").get_by_role("button", name="New to you")
    new.tap()
    expect(new).to_have_attribute("aria-pressed", "true")
    page.wait_for_timeout(500)
    assert page.evaluate(f"{PLAYER}.then((m) => m.player.get().order.length)") == 0, "a segment is its own button: it does not start the DJ"

    border = "getComputedStyle(document.querySelector('.dj-strip')).borderTopColor"
    idle_border = page.evaluate(border)

    # the words of a tile, and its empty corner: not the round button
    title = page.locator(".dj-strip .launch-title").bounding_box()
    page.touchscreen.tap(title["x"] + 4, title["y"] + title["height"] / 2)
    wait_until(page, f"{PLAYER}.then((m) => m.player.get().source === 'DJ' && m.player.get().playing)", 20)
    expect(page.locator(".dj-strip.on").get_by_role("button", name="Stop the DJ")).to_be_visible()
    assert page.evaluate(border) != idle_border, "a tile that is running does not look like one that is not"
    page.locator(".dj-strip").get_by_role("button", name="Stop the DJ").tap()
    expect(page.locator(".dj-strip").get_by_role("button", name="Start the DJ")).to_be_enabled()

    tile = page.locator(".shuffle-strip").bounding_box()
    page.touchscreen.tap(tile["x"] + 10, tile["y"] + tile["height"] - 10)
    wait_until(page, f"{PLAYER}.then((m) => m.player.get().source === 'Library' && m.player.get().playing)", 20)

    tile = page.locator(".jam-strip").bounding_box()
    page.touchscreen.tap(tile["x"] + 10, tile["y"] + tile["height"] - 10)
    expect(page.get_by_role("heading", name="Jam", level=1)).to_be_visible()
    next(pages, None)


def test_the_keyboard_reaches_each_tile_and_the_ring_goes_round_the_whole_tile(browser, jam_live):
    pages = signed_in_page(browser, jam_live)
    page = next(pages)
    add_library(page, jam_live)
    home(page)
    for tile, label in ((".dj-strip", "Start the DJ"), (".shuffle-strip", "Shuffle everything"), (".jam-strip", "Start a Jam")):
        for _ in range(60):
            page.keyboard.press("Tab")
            if page.evaluate(f"document.activeElement.closest('{tile}') !== null && document.activeElement.classList.contains('launch-go')"):
                break
        else:
            raise AssertionError(f"the keyboard never reached the round button of {tile}")
        assert page.evaluate("document.activeElement.getAttribute('aria-label')") == label
        ring = page.evaluate("(() => { const s = getComputedStyle(document.activeElement.closest('.launch')); return [s.outlineStyle, parseFloat(s.outlineWidth)]; })()")
        assert ring == ["solid", 2], f"the ring of {tile} is {ring}"
        own = page.evaluate("getComputedStyle(document.activeElement).outlineStyle")
        assert own == "none", "the round button has no ring of its own: the tile, which the button covers, has it"
    next(pages, None)


def test_a_pointer_that_hovers_lights_a_tile_and_a_finger_does_not_leave_it_lit(browser, jam_live):
    colour = "(() => getComputedStyle(document.querySelector('.shuffle-strip .launch-go')).backgroundColor)()"
    segment = "(() => getComputedStyle(document.querySelector('.dj-strip .seg .chip:not(.on)')).backgroundColor)()"
    pages = signed_in_page(browser, jam_live)
    page = next(pages)
    add_library(page, jam_live)
    home(page)
    resting, resting_segment = page.evaluate(colour), page.evaluate(segment)
    box = page.locator(".shuffle-strip").bounding_box()
    page.mouse.move(box["x"] + 12, box["y"] + box["height"] - 12)
    page.wait_for_timeout(300)
    assert page.evaluate(colour) != resting, "a mouse over a tile lights its round button"
    chip = page.locator(".dj-strip .seg .chip:not(.on)").first.bounding_box()
    page.mouse.move(chip["x"] + chip["width"] / 2, chip["y"] + chip["height"] / 2)
    page.wait_for_timeout(300)
    assert page.evaluate(segment) != resting_segment, "a mouse over a segment lights it"
    next(pages, None)

    pages = signed_in_page(browser, jam_live, device=PHONE)
    phone = next(pages)
    home(phone)
    resting, resting_segment = phone.evaluate(colour), phone.evaluate(segment)
    box = phone.locator(".shuffle-strip").bounding_box()
    phone.mouse.move(box["x"] + 12, box["y"] + box["height"] - 12)  # (what a finger leaves behind on a phone: the page thinks the pointer is still there)
    phone.wait_for_timeout(300)
    assert phone.evaluate(colour) == resting, "a touch screen does not hover"
    chip = phone.locator(".dj-strip .seg .chip:not(.on)").first.bounding_box()
    phone.mouse.move(chip["x"] + chip["width"] / 2, chip["y"] + chip["height"] / 2)
    phone.wait_for_timeout(300)
    assert phone.evaluate(segment) == resting_segment
    next(pages, None)


def test_a_dj_that_is_starting_says_so_and_one_that_cannot_start_says_why_inside_its_tile(browser, jam_live):
    pages = signed_in_page(browser, jam_live)
    page = next(pages)
    page.allowed_statuses.add(500)  # (the server refuses, on purpose)
    add_library(page, jam_live)
    held = []
    page.route("**/api/dj/next", lambda route: held.append(route))  # (the answer waits until the test gives it)
    home(page)
    go = page.locator(".dj-strip .launch-go")
    go.click()
    expect(page.locator("#dj-strip-sub")).to_have_text("Starting…")
    expect(go).to_be_disabled()
    expect(go.locator(".spinner")).to_be_visible()
    for _ in range(100):
        if held:
            break
        page.wait_for_timeout(50)
    assert held, "the page asked the server for songs"

    held[0].fulfill(status=500, content_type="application/json", body='{"detail": "There is nothing to choose from"}')
    error = page.locator(".dj-strip .dj-error")
    expect(error).to_contain_text("There is nothing to choose from")
    expect(page.locator(".dj-strip .launch-text .dj-error")).to_be_visible()  # (under the tile's words, not a row of its own)
    expect(go).to_be_enabled()
    expect(page.locator("#dj-strip-sub")).to_have_text("An endless queue from what you play")
    tile, message = page.locator(".dj-strip").bounding_box(), error.bounding_box()
    assert tile["x"] <= message["x"] and message["x"] + message["width"] <= tile["x"] + tile["width"], "the message is inside the tile"
    assert page.evaluate("document.documentElement.scrollWidth - window.innerWidth") <= 0
    next(pages, None)


def test_the_switch_above_the_queue_is_the_same_segmented_control_as_the_one_on_home(browser, jam_live):
    pages = signed_in_page(browser, jam_live)
    page = next(pages)
    add_library(page, jam_live)
    home(page)
    page.locator(".dj-strip").get_by_role("button", name="Start the DJ").click()
    wait_until(page, f"{PLAYER}.then((m) => m.player.get().source === 'DJ' && m.player.get().playing)", 20)
    page.evaluate("location.hash = '#/now'")
    page.get_by_role("tab", name="Up next").click()
    switch = page.locator(".dj-switch")
    expect(switch.locator(".seg")).to_be_visible()
    expect(switch.locator(".seg .chip")).to_have_count(3)
    expect(switch.get_by_role("button", name="Mixed")).to_have_attribute("aria-pressed", "true")
    switch.get_by_role("button", name="Familiar").click()
    expect(switch.get_by_role("button", name="Familiar")).to_have_attribute("aria-pressed", "true")
    expect(switch.get_by_role("button", name="Mixed")).to_have_attribute("aria-pressed", "false")
    page.evaluate("location.hash = '#/'")  # (the same choice, on Home)
    expect(page.locator(".dj-strip").get_by_role("button", name="Familiar")).to_have_attribute("aria-pressed", "true")
    next(pages, None)


@pytest.mark.parametrize("theme", ["dark", "light"])
def test_the_tiles_pass_axe_in_every_accent_with_nothing_running_and_with_the_dj_and_a_jam_running(browser, jam_live, theme):
    """The tinted tiles of what is running are drawn from the accent: each of the accents that ship has to leave their words readable, in both themes."""
    from tests.e2e.test_accessibility import CLEAR, violations  # (skips this test too when axe is not installed)

    pages = signed_in_page(browser, jam_live)
    page = next(pages)
    page.emulate_media(reduced_motion="reduce")
    add_library(page, jam_live)
    found: list[str] = []

    def look(accent: str, where: str) -> None:
        page.evaluate("([a, t]) => import('/static/js/state.js').then((s) => { s.setAccent(a); s.setTheme(t); })", [accent, theme])
        home(page)
        page.evaluate(CLEAR)
        found.extend(f"{theme}, {accent}, {where}: {line}" for line in violations(page))

    for accent in ("violet", "blue", "amber", "graphite"):
        look(accent, "nothing running")
    page.locator(".dj-strip").get_by_role("button", name="Start the DJ").click()
    wait_until(page, f"{PLAYER}.then((m) => m.player.get().source === 'DJ' && m.player.get().playing)", 20)
    start_jam(page)
    for accent in ("violet", "blue", "amber", "graphite"):
        look(accent, "the DJ and a Jam running")
        expect(page.locator(".dj-strip.on")).to_be_visible()
        expect(page.locator(".jam-strip.on")).to_be_visible()
    assert not found, "\n".join(found)
    next(pages, None)


# ------------------------------------------------------------------------------------------- Safari's engine


@pytest.fixture
def iphone(_playwright) -> dict:
    """What Playwright knows of an iPhone: Safari's name, the small touch screen, the pixel density."""
    return dict(_playwright.devices["iPhone 15"])


def test_the_tiles_lay_out_and_answer_a_finger_in_safaris_engine(webkit, jam_live, iphone):
    """Container queries, `:has()`, one control of three segments, a tap on the whole tile: the engine an iPhone has (Chromium stands in for it everywhere else)."""
    pages = signed_in_page(webkit, jam_live, device=iphone)
    page = next(pages)
    assert page.evaluate("document.documentElement.dataset.layout") == "phone"
    add_library(page, jam_live)
    home(page)
    assert page.evaluate("CSS.supports('selector(:has(*))')"), "this engine does not know :has(), which the keyboard's ring on a tile rests on"

    s = page.evaluate(SHAPE)
    assert s["overflow"] <= 0 and all(c <= 0 for c in s["clipped"]), "nothing is wider than the screen or cut off"
    assert s["dj"]["bottom"] <= s["shuffle"]["y"] and abs(s["shuffle"]["y"] - s["jam"]["y"]) < 1, "the DJ above two half tiles"
    assert abs(s["shuffle"]["w"] * 2 + 12 - s["dj"]["w"]) < 1.5, "the two small tiles share the row"
    assert s["lines"] == [1, 1, 1] and s["chips"][-1]["right"] >= s["seg"]["right"] - 6, "one control of three, filling its tile, each word on one line"
    assert all(g["w"] >= 34 and g["h"] >= 34 for g in s["goes"])

    # What is under a finger: the words and the empty corner of a tile are the tile's button (its corners are stretched over the tile), and a segment is the segment.
    # (Starting the DJ or Shuffle is not tried here: a headless WebKit cannot start audio without crashing, the release before this one too.)
    under = "([x, y]) => { const e = document.elementFromPoint(x, y); return e && (e.closest('.launch-go') ? 'the tile' : e.closest('.chip') ? 'a segment' : e.tagName); }"
    title = page.locator(".dj-strip .launch-title").bounding_box()
    assert page.evaluate(under, [title["x"] + 4, title["y"] + title["height"] / 2]) == "the tile"
    for tile in (".shuffle-strip", ".jam-strip"):
        box = page.locator(tile).bounding_box()
        assert page.evaluate(under, [box["x"] + 10, box["y"] + box["height"] - 10]) == "the tile", tile
    chip = page.locator(".dj-strip .seg .chip").first.bounding_box()
    assert page.evaluate(under, [chip["x"] + chip["width"] / 2, chip["y"] + chip["height"] / 2]) == "a segment"
    new = page.locator(".dj-strip").get_by_role("button", name="New to you")
    new.tap()
    expect(new).to_have_attribute("aria-pressed", "true")
    page.wait_for_timeout(300)
    assert page.evaluate(f"{PLAYER}.then((m) => m.player.get().order.length)") == 0, "a segment is its own button"
    tile = page.locator(".jam-strip").bounding_box()
    page.touchscreen.tap(tile["x"] + 10, tile["y"] + tile["height"] - 10)
    expect(page.get_by_role("heading", name="Jam", level=1)).to_be_visible()
    next(pages, None)

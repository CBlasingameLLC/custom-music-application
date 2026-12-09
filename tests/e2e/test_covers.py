"""Covers in the browser: a cover is drawn at the size of the picture it asked for, on every page.

A cover has no width of its own: it is as wide as the box it is in. A tile that does not give it one (the albums that Complete albums lists were in part) gets a cover as wide as the whole tile,
and the 64-pixel picture it asked for was drawn 324 pixels wide, a blur. The pictures are stood in for by a pixel (what the page does with a picture is not under test, what size it draws it at is).
"""

from __future__ import annotations

import base64

import pytest
from playwright.sync_api import expect

from tests.e2e.conftest import wait_until
from tests.e2e.test_accessibility import settled
from tests.e2e.test_tracklists import brain, look_up, open_page, with_albums  # noqa: F401  (the fixture and the set-up of the Complete albums tests)

expect.set_options(timeout=15_000)

PIXEL = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNkYPhfDwAChwGA60e6kgAAAABJRU5ErkJggg==")

PAGES = [
    "#/", "#/songs", "#/albums", "#/artists", "#/playlists", "#/favorites", "#/recent", "#/radio", "#/podcasts", "#/discover", "#/stats", "#/history", "#/tools", "#/tools/tracklists",
    "#/tools/albums", "#/tools/missing", "#/tools/duplicates", "#/tools/organize", "#/tools/names", "#/tools/enrich", "#/tools/unplayable", "#/discs", "#/devices", "#/settings",
]

# Every cover of the page that has a picture, with the size of the picture it asked for ("?size=64") and the width it is drawn at: those drawn wider than the picture they asked for.
TOO_BIG = """() => {
  const covers = [...document.querySelectorAll('.cover img')].map((img) => ({
    asked: Number((img.currentSrc.split('size=')[1] || '0').split('&')[0]), drawn: Math.round(img.closest('.cover').getBoundingClientRect().width), name: img.currentSrc.replace(location.origin, '').slice(0, 48),
    inside: img.closest('.cover').parentElement.className.slice(0, 32),
  }));
  return { covers: covers.length, wide: covers.filter((cover) => cover.drawn > cover.asked / (window.devicePixelRatio || 1) * 1.15 + 1) };
}"""


# Every picture that is in view has been asked for. The browser says which picture an image is for (currentSrc) in a task of its own, a moment after the image is drawn (and a lazy image, after a frame
# as well: measured in Chromium, it is empty in the task that adds the image and in the next one), so a look at it as soon as the cover is there can find nothing, and on a slow machine did.
ASKED = """() => [...document.querySelectorAll('.cover img')].filter((img) => { const box = img.getBoundingClientRect(); return box.bottom > 0 && box.top < innerHeight; }).every((img) => img.currentSrc !== '')"""


@pytest.fixture
def pictures(page):
    page.route("**/api/art/**", lambda route: route.fulfill(status=200, content_type="image/png", body=PIXEL))


def test_the_covers_of_the_albums_in_part_are_small_and_the_text_is_beside_them(page, live, brain, pictures) -> None:
    with_albums(page, live)
    open_page(page)
    look_up(page)

    tiles = page.locator(".short-album")
    expect(tiles).to_have_count(2)
    for number in range(2):
        cover, text = tiles.nth(number).locator(".cover").bounding_box(), tiles.nth(number).locator(".short-text").bounding_box()
        assert round(cover["width"]) == 56 and round(cover["height"]) == 56, cover
        assert text["x"] >= cover["x"] + cover["width"], f"the text is beside the cover, not under or over it: {cover} {text}"
        wait_until(page, f"!!document.querySelectorAll('.short-album .cover img')[{number}]?.currentSrc")  # (it is empty until the browser has said which picture it is for)
        asked = page.evaluate("(n) => Number(document.querySelectorAll('.short-album .cover img')[n].currentSrc.split('size=')[1])", number)
        assert asked >= 56 * page.evaluate("window.devicePixelRatio"), "the picture is as sharp as the cover is big"


@pytest.mark.parametrize(("width", "height"), [(1280, 800), (390, 844)], ids=["a computer", "a phone"])
def test_no_cover_on_any_page_is_drawn_larger_than_the_picture_it_asked_for(page, live, brain, pictures, width: int, height: int) -> None:
    with_albums(page, live)
    open_page(page)
    look_up(page)
    page.set_viewport_size({"width": width, "height": height})
    seen = 0
    pages = [*PAGES]
    for kind in ("album", "artist"):  # (and a page of an album and of an artist: their address is the first card's)
        page.evaluate(f"location.hash = '#/{kind}s'")
        settled(page)
        link = page.evaluate("(kind) => document.querySelector(`a[href*=\"#/${kind}/\"]`)?.getAttribute('href') || null", kind)
        assert link, f"a {kind} to open"
        pages.append(link[link.index("#"):])

    wide = []
    for address in pages:
        page.evaluate(f"location.hash = '{address}'")
        settled(page)
        wait_until(page, f"({ASKED})()")
        found = page.evaluate(TOO_BIG)
        seen += found["covers"]
        wide += [f"{address}: {cover}" for cover in found["wide"]]

    assert not wide, "covers drawn larger than the picture they asked for:\n" + "\n".join(wide)
    assert seen >= 10, f"only {seen} covers were looked at: the pages did not draw what they were meant to"

"""The lyrics of a song that has them timed, on a phone: the line that is sung stays where it is looked for as the music goes on, the page does not move with it, a person who
scrolls the lyrics themselves is not fought, and the lyrics find the way back by themselves (or with a button)."""

from __future__ import annotations

import pytest
from playwright.sync_api import expect

from tests.e2e.conftest import PHONE, add_library, signed_in_page, wait_until

expect.set_options(timeout=10_000)
PLAYER = "import('/static/js/player.js')"
LINES = 40  # one every quarter of a second: the songs of the test library are 12 seconds long


@pytest.fixture
def song(browser, live):
    """A page on a phone, with a song that has forty timed lines, paused at the start of it, and its lyrics showing."""
    glacier = next(live.library.rglob("01 - Glacier.mp3"))
    glacier.with_suffix(".lrc").write_text(
        "\n".join(f"[00:{i * 0.25:05.2f}]Line {i} of a long song, so long that it is two lines on a phone" for i in range(LINES)), encoding="utf-8"
    )
    pages = signed_in_page(browser, live, device=PHONE)
    page = next(pages)
    add_library(page, live)
    page.evaluate(
        f"""{PLAYER}.then(async (m) => {{
          const {{ items }} = await fetch('/api/tracks?limit=50&sort=title').then((r) => r.json());
          await m.playQueue(items.filter((t) => t.title === 'Glacier'), 0);
        }})"""
    )
    wait_until(page, f"{PLAYER}.then((m) => m.player.get().playing && m.deckState().decks.some((d) => d.time > 0.2))", 15)
    page.evaluate(f"{PLAYER}.then((m) => m.pause())")
    page.evaluate("location.hash = '#/now'")
    page.get_by_role("tab", name="Lyrics").click()
    expect(page.get_by_role("tab", name="Lyrics")).to_have_attribute("aria-selected", "true")
    page.wait_for_selector(".lyrics.synced p")
    page.wait_for_timeout(600)  # (the pages have stopped moving)
    yield page
    next(pages, None)


WHERE = """() => {
  const box = document.querySelector('.lyrics.synced');
  const line = box.querySelector('p.active');
  if (!line) return null;
  const b = box.getBoundingClientRect();
  const l = line.getBoundingClientRect();
  return { where: (l.top + l.height / 2 - b.top) / b.height, scroll: box.scrollTop, page: document.scrollingElement.scrollTop, index: [...box.children].indexOf(line), box: [b.top, b.bottom] };
}"""


def sing(page, line: int) -> None:
    """The music is at this line."""
    page.evaluate(f"{PLAYER}.then((m) => m.seek({line * 0.25 + 0.05}))")
    wait_until(page, f"(() => {{ const p = document.querySelector('.lyrics.synced p.active'); return p && [...p.parentElement.children].indexOf(p) === {line}; }})()", 5)


def opened_at(page, line: int) -> dict:
    """The lyrics have just been opened with the music at this line: the line is where it is looked for, reached in one jump and not by travelling there (the position is looked at until it is
    right, and may have been only two places: where the box starts, and where it is kept)."""
    seen: list = []
    at = None
    for _ in range(50):
        at = page.evaluate(WHERE)
        if at and (not seen or seen[-1] != at["scroll"]):
            seen.append(at["scroll"])
        if at and at["index"] == line and 0.3 < at["where"] < 0.5:
            break
        page.wait_for_timeout(40)
    assert at["index"] == line and 0.3 < at["where"] < 0.5, at
    assert len(seen) <= 2, f"the lyrics travelled to the line instead of opening at it: {seen}"
    return at


def settled(page, timeout: float = 4.0) -> dict:
    """Where the active line is once the scrolling has stopped."""
    last, still = None, 0
    for _ in range(int(timeout * 10)):
        now = page.evaluate(WHERE)
        still = still + 1 if now and last and now["scroll"] == last["scroll"] else 0
        last = now
        if still >= 3:
            return now
        page.wait_for_timeout(100)
    return last


def test_the_line_that_is_sung_stays_where_it_is_looked_for_as_the_music_goes_on(song):
    for line in (3, 12, 25, 36, 39):
        sing(song, line)
        at = settled(song)
        assert 0.3 < at["where"] < 0.5, (line, at)  # (a little above the middle, where a person's eyes are)
        assert at["page"] == 0, "the page does not move with the lyrics"


def test_the_lyrics_open_at_the_line_that_is_being_sung_without_travelling_to_it(browser, live):
    glacier = next(live.library.rglob("01 - Glacier.mp3"))
    glacier.with_suffix(".lrc").write_text("\n".join(f"[00:{i * 0.25:05.2f}]Line {i} of a long song" for i in range(LINES)), encoding="utf-8")
    pages = signed_in_page(browser, live, device=PHONE)
    page = next(pages)
    add_library(page, live)
    page.evaluate(
        f"""{PLAYER}.then(async (m) => {{
          const {{ items }} = await fetch('/api/tracks?limit=50&sort=title').then((r) => r.json());
          await m.playQueue(items.filter((t) => t.title === 'Glacier'), 0);
        }})"""
    )
    wait_until(page, f"{PLAYER}.then((m) => m.player.get().playing && m.deckState().decks.some((d) => d.time > 0.2))", 15)
    page.evaluate(f"{PLAYER}.then((m) => {{ m.pause(); m.seek(9.05); }})")  # (line 36: a line is sung a little before its time, as the lyrics are read)
    page.evaluate("location.hash = '#/now'")
    page.wait_for_selector(".lyrics.synced p")
    opened_at(page, 36)  # (the lyrics are drawn on their page whether it is showing or not)
    next(pages, None)


def test_a_person_who_scrolls_the_lyrics_is_not_fought_and_a_button_takes_them_back(song):
    sing(song, 5)
    settled(song)
    song.evaluate("document.querySelector('.lyrics.synced').dispatchEvent(new Event('touchstart', { bubbles: true }))")
    song.evaluate("document.querySelector('.lyrics.synced').scrollTop = 0")  # (the person scrolls to the top)
    song.evaluate("document.querySelector('.lyrics.synced').dispatchEvent(new Event('scroll'))")
    sing(song, 30)  # (the music goes on)
    song.wait_for_timeout(1200)
    assert song.evaluate("document.querySelector('.lyrics.synced').scrollTop") < 40, "the lyrics stay where the person put them"
    back = song.get_by_role("button", name="Back to the current line")
    expect(back).to_be_visible()

    back.click()
    at = settled(song)
    assert at["index"] == 30 and 0.3 < at["where"] < 0.5, at
    expect(back).to_have_count(0)


def test_the_lyrics_follow_the_music_again_by_themselves_a_few_seconds_after_the_last_touch(song):
    sing(song, 5)
    settled(song)
    song.evaluate("document.querySelector('.lyrics.synced').dispatchEvent(new Event('touchstart', { bubbles: true }))")
    sing(song, 30)
    expect(song.get_by_role("button", name="Back to the current line")).to_be_visible()
    song.wait_for_timeout(5500)
    expect(song.get_by_role("button", name="Back to the current line")).to_have_count(0)
    at = settled(song)
    assert at["index"] == 30 and 0.3 < at["where"] < 0.5, at


def test_touching_a_line_goes_to_it_and_the_lyrics_follow_from_there(song):
    sing(song, 2)
    settled(song)
    song.locator(".lyrics.synced p").nth(20).click()
    wait_until(song, f"{PLAYER}.then((m) => m.player.get().position > 4.9 && m.player.get().position < 5.6)", 5)
    wait_until(song, "(() => { const p = document.querySelector('.lyrics.synced p.active'); return p && [...p.parentElement.children].indexOf(p) === 20; })()", 5)
    at = settled(song)
    assert 0.3 < at["where"] < 0.5, at

"""The mini player: a small window of its own (mini.html) that shows what the main window is playing and drives it.

It is a second page of the same app: it has no audio, and what it shows and what it asks cross to the main page over a BroadcastChannel (js/minirows.js says what crosses and when; the tests of that
are in tests/test_minirows.py). Here the two are real pages of one browser, as in a browser's pop-up and in the desktop app's own second window.
"""

from __future__ import annotations

import re

import pytest
from playwright.sync_api import expect

from tests.e2e.conftest import add_library, api, wait_until

expect.set_options(timeout=10_000)
axe_module = pytest.importorskip("axe_playwright_python.sync_playwright", reason="pip install -e '.[e2e]' for the accessibility checks")
from tests.e2e.test_accessibility import violations  # noqa: E402
PLAYER = "import('/static/js/player.js')"
MINI = "/static/mini.html"


@pytest.fixture
def playing(page, live):
    """The main page, with three songs queued and the first one playing."""
    add_library(page, live)
    page.evaluate(
        f"""{PLAYER}.then(async (m) => {{
          const {{ items }} = await fetch('/api/tracks?limit=50&sort=title').then((r) => r.json());
          await m.playQueue(items.slice(0, 3), 0);
        }})"""
    )
    wait_until(page, f"{PLAYER}.then((m) => m.player.get().playing && m.deckState().decks.some((d) => d.time > 0.2))", 15)
    return page


def watched(page):
    """A page of its own that reports what goes wrong in it, as the app's own pages do (the test fails at the end if it saw any)."""
    problems: list[str] = []
    page.allowed_statuses = {404}
    page.on("console", lambda m: problems.append(f"console: {m.text}") if m.type == "error" and not any(f"status of {c}" in m.text for c in page.allowed_statuses) else None)
    page.on("pageerror", lambda e: problems.append(f"uncaught: {e}"))
    page.on("response", lambda r: problems.append(f"HTTP {r.status}: {r.url}") if r.status >= 400 and "/api/art/" not in r.url and r.status not in page.allowed_statuses else None)
    return problems


@pytest.fixture
def mini(playing, live):
    """The mini player, open beside the main page in the same browser (so it is signed in as the main page is), at the size it opens at."""
    window = playing.context.new_page()
    problems = watched(window)
    window.set_viewport_size({"width": 360, "height": 132})
    window.goto(live.base + MINI)
    yield window
    window.close()
    assert not problems, "the mini player reported problems:\n" + "\n".join(problems)


def state(main) -> dict:
    """What the main page's player says, as a small dictionary."""
    return main.evaluate(
        f"""{PLAYER}.then((m) => {{
          const s = m.player.get();
          const item = m.current(s);
          return {{ playing: s.playing, shuffle: s.shuffle, repeat: s.repeat, volume: s.volume, muted: s.muted, position: s.position, title: item && item.title, favorite: Boolean(item && item.favorite) }};
        }})"""
    )


def test_it_shows_what_plays_and_moves_with_it(playing, mini):
    shown = state(playing)["title"]
    expect(mini.locator(".mw")).to_have_attribute("data-state", "playing")
    expect(mini.locator(".mw-title")).to_have_text(shown)
    expect(mini.locator(".mw-sub")).not_to_be_empty()
    expect(mini.locator("main")).to_have_attribute("aria-label", "Mini player")
    expect(mini).to_have_title(re.compile("^▶.*" + re.escape(shown)))  # (the title of the window says what plays, for the taskbar; set once the view is drawn, so waited for)
    # The song goes on: so does the clock of the small window (it is told a few times a second, and counts in between).
    first = mini.locator(".mw-seek .time").first.inner_text()
    mini.wait_for_timeout(1600)
    assert mini.locator(".mw-seek .time").first.inner_text() != first
    # Another song: the title changes.
    playing.evaluate(f"{PLAYER}.then((m) => m.next())")
    wait_until(playing, f"{PLAYER}.then((m) => m.current(m.player.get()).title !== {shown!r})", 10)
    expect(mini.locator(".mw-title")).not_to_have_text(shown)
    expect(mini.locator(".mw-title")).to_have_text(state(playing)["title"])


def test_the_loading_line_is_gone_once_it_has_drawn(mini):
    """What the page says while its script loads is replaced, not left under the player (a screen reader would read it)."""
    mini.wait_for_selector(".mw")
    assert mini.locator(".boot").count() == 0
    assert mini.locator("#mini").evaluate("(root) => root.children.length") == 1


def test_it_has_no_audio_of_its_own(mini):
    """The window that plays the music is the only one that plays: the small one does not load the player, and has nothing that could make a sound."""
    mini.wait_for_selector(".mw")
    assert mini.evaluate("document.querySelectorAll('audio, video').length") == 0
    loaded = mini.evaluate("performance.getEntriesByType('resource').map((r) => new URL(r.name).pathname)")
    for heavy in ("/static/js/player.js", "/static/js/state.js", "/static/js/components.js", "/static/js/main.js"):
        assert heavy not in loaded, f"the mini player loaded {heavy}"


def test_the_buttons_drive_the_player(playing, mini):
    assert state(playing)["playing"]
    mini.get_by_role("button", name="Pause", exact=True).click()
    wait_until(playing, f"{PLAYER}.then((m) => !m.player.get().playing)", 5)
    expect(mini.get_by_role("button", name="Play", exact=True)).to_be_visible()  # (what the main window did is what it shows: the button turns into Play)
    mini.get_by_role("button", name="Play", exact=True).click()
    wait_until(playing, f"{PLAYER}.then((m) => m.player.get().playing)", 5)

    before = state(playing)["title"]
    mini.get_by_role("button", name="Next", exact=True).click()
    wait_until(playing, f"{PLAYER}.then((m) => m.current(m.player.get()).title !== {before!r})", 5)
    expect(mini.locator(".mw-title")).to_have_text(state(playing)["title"])
    playing.evaluate(f"{PLAYER}.then((m) => m.seek(0.1))")
    wait_until(playing, f"{PLAYER}.then((m) => m.player.get().position < 1)", 5)
    # (previous goes to the one before when the song has only just begun)
    mini.get_by_role("button", name="Previous", exact=True).click()
    wait_until(playing, f"{PLAYER}.then((m) => m.current(m.player.get()).title === {before!r})", 5)

    mini.get_by_role("button", name="Shuffle: off", exact=True).click()
    wait_until(playing, f"{PLAYER}.then((m) => m.player.get().shuffle)", 5)
    expect(mini.get_by_role("button", name="Shuffle: on", exact=True)).to_have_attribute("aria-pressed", "true")
    mini.get_by_role("button", name="Repeat: off", exact=True).click()
    wait_until(playing, f"{PLAYER}.then((m) => m.player.get().repeat === 'all')", 5)
    expect(mini.get_by_role("button", name="Repeat: all", exact=True)).to_have_attribute("aria-pressed", "true")


def test_the_space_bar_plays_and_pauses_from_the_small_window(playing, mini):
    """The window's own keyboard: the space bar, when it is not on a button or a slider, does what the play button does."""
    mini.locator(".mw-title").click()  # (focus is in the page, on nothing that takes the key itself)
    mini.keyboard.press("Space")
    wait_until(playing, f"{PLAYER}.then((m) => !m.player.get().playing)", 5)
    mini.keyboard.press("Space")
    wait_until(playing, f"{PLAYER}.then((m) => m.player.get().playing)", 5)


def test_a_place_in_the_song_is_chosen_on_the_line(playing, mini):
    seek = mini.get_by_role("slider", name="Seek", exact=True)
    seek.fill("8")
    wait_until(playing, f"{PLAYER}.then((m) => m.player.get().position > 7.5)", 5)
    # The place the person chose is held a moment (the player's answer lags): it does not jump back to where the song was.
    assert float(seek.input_value()) > 7.5
    expect(seek).to_have_attribute("aria-valuetext", "0:08 of 0:12")


CLICK_AND_WAIT = """() => new Promise((resolve) => {
  const play = () => document.querySelector('.mw-play');
  const wanted = play().getAttribute('aria-label') === 'Pause' ? 'Play' : 'Pause';
  const started = performance.now();
  const give_up = setTimeout(() => resolve(99999), 3000);
  const observer = new MutationObserver(() => {
    if (play().getAttribute('aria-label') === wanted) {
      clearTimeout(give_up);
      observer.disconnect();
      resolve(performance.now() - started);
    }
  });
  observer.observe(document.querySelector('#mini'), { subtree: true, attributes: true, childList: true });
  play().click();
})"""


def test_what_a_button_does_shows_in_the_small_window_at_once(playing, mini):
    """Pressing pause or play in the small window is a round trip (to the player and back): it takes a few milliseconds, not the half second that the place in the song is told at."""
    expect(mini.locator(".mw")).to_have_attribute("data-state", "playing")
    waited = [mini.evaluate(CLICK_AND_WAIT) for _ in range(6)]
    assert max(waited) < 100, f"the button's answer came after {[round(w) for w in waited]} milliseconds"


WATCH_THE_CLOCK = """(label) => { window.__arrived = null;
  if (window.__watch) window.__watch.disconnect(); // (the one of the time before is not to answer for this one)
  const seen = () => { if (window.__arrived === null && document.querySelector('.mw-seek .time').textContent === label) window.__arrived = Date.now(); };
  window.__watch = new MutationObserver(seen);
  window.__watch.observe(document.querySelector('#mini'), { subtree: true, characterData: true, childList: true });
}"""


def test_a_place_chosen_while_the_music_is_paused_reaches_the_small_window_within_a_second(playing, mini):
    """A seek in the main window just after it paused is held for the gap (the place is told at most twice a second) and then sent by the player's timer: it does not wait for the next beat or hello (two seconds)."""
    expect(mini.locator(".mw")).to_have_attribute("data-state", "playing")
    waited = []
    for target in (3, 10, 3, 10, 3):  # (never where the song has got to by itself: it goes on for 0.7 s of each)
        mini.evaluate(WATCH_THE_CLOCK, f"0:{target:02d}")
        started = playing.evaluate(
            f"""{PLAYER}.then(async (m) => {{
              m.toggle();
              while (m.player.get().playing) await new Promise((resolve) => setTimeout(resolve, 5)); // (paused, and the small window has been told so)
              const t = Date.now();
              m.seek({target});
              return t;
            }})"""
        )
        wait_until(mini, "window.__arrived !== null", 5)
        waited.append(mini.evaluate("window.__arrived") - started)
        playing.evaluate(f"{PLAYER}.then((m) => m.toggle())")  # (plays again)
        wait_until(playing, f"{PLAYER}.then((m) => m.player.get().playing)", 5)
        mini.wait_for_timeout(700)
    assert max(waited) < 1000, f"a place chosen while paused reached the small window after {waited} milliseconds"


def test_the_place_chosen_stays_where_it_was_chosen_for_a_moment_and_does_not_follow_the_music(playing, mini):
    """After a seek the line shows the place that was chosen, not the place the music has got to since: it waits for the player's answer without jumping."""
    seek = mini.get_by_role("slider", name="Seek", exact=True)
    seek.fill("5")
    mini.wait_for_timeout(250)  # (the music has gone on a quarter of a second: 5.2 or so)
    assert float(seek.input_value()) == 5.0
    wait_until(playing, f"{PLAYER}.then((m) => m.player.get().position > 5.1)", 5)
    mini.wait_for_timeout(1000)
    assert float(seek.input_value()) > 5.5, "and then it follows the music again"


def test_the_song_is_made_a_favorite_from_the_small_window(playing, mini):
    assert not state(playing)["favorite"]
    mini.get_by_role("button", name="Add to favorites", exact=True).click()
    wait_until(playing, f"{PLAYER}.then((m) => Boolean(m.current(m.player.get()).favorite))", 5)
    expect(mini.get_by_role("button", name="Remove from favorites", exact=True)).to_have_attribute("aria-pressed", "true")
    assert api(playing, "/tracks?favorite=true&limit=5")["items"], "the song was not kept as a favorite"
    mini.get_by_role("button", name="Remove from favorites", exact=True).click()
    wait_until(playing, f"{PLAYER}.then((m) => !m.current(m.player.get()).favorite)", 5)
    expect(mini.get_by_role("button", name="Add to favorites", exact=True)).to_have_attribute("aria-pressed", "false")


def resized(mini, width: int, height: int, layout: str, volume: bool) -> None:
    """The window is made this size, and the page has taken the shape it should have for it (and has the volume if there is room for it)."""
    mini.set_viewport_size({"width": width, "height": height})
    expect(mini.locator(".mw")).to_have_attribute("data-layout", layout)
    expect(mini.locator(".mw")).to_have_attribute("data-volume", "true" if volume else "false")
    expect(mini.locator(".mw-volume")).to_have_count(1 if volume else 0)


SHAPES = [(240, 72, "micro", False), (360, 119, "micro", False), (360, 120, "bar", False), (360, 132, "bar", False), (480, 132, "bar", True), (320, 340, "card", False), (360, 520, "card", True), (640, 200, "bar", True)]


def test_the_shape_follows_the_size_of_the_window(mini):
    """Small, a line (the picture, what plays, play and next); wider, a bar with the place in the song; taller, a card with the picture above, and the volume once there is room for it."""
    shapes = {}
    for width, height, layout, volume in SHAPES:
        resized(mini, width, height, layout, volume)
        found = mini.evaluate(
            """() => {
              const box = (selector) => { const e = document.querySelector(selector); const r = e && e.getBoundingClientRect(); return e && r.width && r.height ? { w: r.width, h: r.height, x: r.x, y: r.y } : null; };
              const root = document.querySelector('.mw');
              return { layout: root.dataset.layout, art: box('.mw-art'), title: box('.mw-title'), play: box('.mw-play'), next: box('button[aria-label=Next]'), seek: box('.mw-seek'),
                       volume: box('.mw-volume'), shuffle: box('button[aria-label^=Shuffle]'), overflow: root.scrollWidth > root.clientWidth || root.scrollHeight > root.clientHeight,
                       page: document.scrollingElement.scrollWidth > innerWidth || document.scrollingElement.scrollHeight > innerHeight };
            }"""
        )
        shapes[(width, height)] = found
        assert not found["page"], f"the page scrolls at {width}x{height}"
        assert found["play"] and found["next"] and found["title"], f"the title or the play button is not shown at {width}x{height}: {found}"
        for name in ("play", "next", "title", "art", "seek", "volume", "shuffle"):
            box = found[name]
            if box is None:  # (not in this shape)
                continue
            assert box["x"] >= 0 and box["y"] >= 0 and box["x"] + box["w"] <= width + 0.5 and box["y"] + box["h"] <= height + 0.5, f"{name} is outside the window at {width}x{height}: {box}"
    assert shapes[(240, 72)]["seek"] is None and shapes[(240, 72)]["shuffle"] is None
    assert shapes[(360, 132)]["seek"] and shapes[(360, 132)]["volume"] is None
    assert shapes[(480, 132)]["volume"]
    assert shapes[(320, 340)]["volume"] is None
    assert shapes[(360, 520)]["volume"]
    # The picture of a card is a square as large as the room it has: it grows with the window.
    small, large = shapes[(320, 340)]["art"], shapes[(360, 520)]["art"]
    assert abs(small["w"] - small["h"]) < 1 and abs(large["w"] - large["h"]) < 1
    assert large["w"] > small["w"] * 0.95 and large["w"] >= 300


# The size of the window is read when the page is first drawn, and listened to a moment later, when the effects of the first drawing run: a window that is made another size in between has to
# take its shape from the size it has then. Here the page is told it is 520 px high from the moment it starts to listen (`resize` is what it listens for).
RESIZED_WHEN_IT_STARTS_TO_LISTEN = """(() => {
  let height = null;
  const real = Object.getOwnPropertyDescriptor(window, 'innerHeight');
  Object.defineProperty(window, 'innerHeight', { configurable: true, get() { return height === null ? real.get.call(window) : height; } });
  const add = window.addEventListener.bind(window);
  window.addEventListener = (type, ...rest) => {
    if (type === 'resize') height = 520;
    return add(type, ...rest);
  };
})();"""


# What the desktop app's window has and a browser's pop-up has not: the pin (the page finds it in window.mtk.mini).
DESKTOP_BRIDGE = "window.mtk = { mini: { state: async () => ({ open: true, pinned: true }), setPinned: async (on) => Boolean(on), showApp: async () => true, toggle: async () => ({ open: false }) } };"
OVERLAP = """() => {
  const boxes = (nodes) => Array.from(nodes, (e) => { const r = e.getBoundingClientRect(); return { name: e.getAttribute('aria-label') || e.title || e.tagName, x: r.x, y: r.y, w: r.width, h: r.height }; }).filter((b) => b.w > 0 && b.h > 0);
  const top = boxes(document.querySelectorAll('.mw-top button'));
  const others = boxes(Array.from(document.querySelectorAll('.mw button, .mw input')).filter((e) => !e.closest('.mw-top')));
  const touching = [];
  for (const a of top) for (const b of others) if (a.x < b.x + b.w && b.x < a.x + a.w && a.y < b.y + b.h && b.y < a.y + a.h) touching.push(`${a.name} over ${b.name}`);
  return { top: top.map((a) => a.name), touching };
}"""


@pytest.mark.parametrize("desktop", [False, True])
def test_the_buttons_of_the_window_itself_lie_over_no_other_button_in_any_shape(playing, live, desktop):
    """The buttons that show when the pointer is over the window (the pin, the way back to the app, close) lie over the rest of a small window. Over a button they would take its clicks, though they are not seen (opacity 0): at 240 by 72
    they lay over the top of Next (axe: "partially obscured", found by CI's browser). Measured here as boxes, in every shape, with the pin (desktop) and without it (a pop-up)."""
    window = playing.context.new_page()
    problems = watched(window)
    if desktop:
        window.add_init_script(DESKTOP_BRIDGE)
    window.set_viewport_size({"width": 360, "height": 132})
    window.goto(live.base + MINI)
    for width, height, layout, volume in SHAPES:
        resized(window, width, height, layout, volume)
        found = window.evaluate(OVERLAP)
        assert len(found["top"]) == (3 if desktop else 2), found
        assert found["touching"] == [], f"{width}x{height}: {found['touching']}"
    window.close()
    assert not problems, "the mini player reported problems:\n" + "\n".join(problems)


def test_a_bar_with_more_text_than_room_keeps_its_picture_inside_the_window(mini):
    """Text that is made much larger (a person's own font size) does not push the picture out of a bar: the row is as tall as the window, whatever it holds."""
    resized(mini, 360, 132, "bar", False)
    mini.add_style_tag(content=".mw-title { font-size: 40px; } .mw-sub { font-size: 30px; }")
    mini.wait_for_timeout(200)
    art = mini.evaluate("(() => { const r = document.querySelector('.mw-art').getBoundingClientRect(); return { top: r.top, bottom: r.bottom, left: r.left, right: r.right }; })()")
    assert art["top"] >= 0 and art["bottom"] <= 132.5 and art["left"] >= 0 and art["right"] <= 360.5, art


def test_a_window_made_another_size_before_the_page_listens_takes_the_shape_of_that_size(playing, live):
    window = playing.context.new_page()
    problems = watched(window)
    window.add_init_script(RESIZED_WHEN_IT_STARTS_TO_LISTEN)
    window.set_viewport_size({"width": 360, "height": 132})
    window.goto(live.base + MINI)
    expect(window.locator(".mw")).to_have_attribute("data-layout", "card")
    window.close()
    assert not problems, "\n".join(problems)


def test_the_volume_is_set_from_the_small_window(playing, mini):
    resized(mini, 360, 520, "card", True)
    volume = mini.get_by_role("slider", name="Volume", exact=True)
    volume.fill("0.3")
    wait_until(playing, f"{PLAYER}.then((m) => Math.abs(m.player.get().volume - 0.3) < 0.01)", 5)
    expect(volume).to_have_attribute("aria-valuetext", "30 percent")
    mini.get_by_role("button", name="Mute", exact=True).click()
    wait_until(playing, f"{PLAYER}.then((m) => m.player.get().muted)", 5)
    expect(mini.get_by_role("button", name="Unmute", exact=True)).to_be_visible()
    expect(volume).to_have_attribute("aria-valuetext", "Muted")


def test_it_says_so_when_the_music_window_is_gone(playing, mini):
    expect(mini.locator(".mw")).to_have_attribute("data-state", "playing")
    playing.close()
    expect(mini.locator(".mw")).to_have_attribute("data-state", "gone", timeout=15_000)
    expect(mini.get_by_text("Waiting for Music Toolkit")).to_be_visible()
    expect(mini).to_have_title("Music Toolkit")


def test_it_says_so_after_six_seconds_when_the_music_window_goes_quiet_without_a_goodbye(playing, mini):
    """A window that hangs or crashes says nothing, not even goodbye: the small one takes the player for gone after six seconds of silence, and says so in its title too."""
    expect(mini.locator(".mw")).to_have_attribute("data-state", "playing")
    expect(mini).to_have_title(re.compile("^▶ "))
    playing.evaluate("() => { BroadcastChannel.prototype.postMessage = function () {}; }")  # (from here the music window says nothing at all)
    mini.wait_for_timeout(1500)
    assert mini.locator(".mw").get_attribute("data-state") == "playing", "not at once: there was no goodbye"
    expect(mini.locator(".mw")).to_have_attribute("data-state", "gone", timeout=12_000)
    expect(mini).to_have_title("Music Toolkit")
    expect(mini.get_by_text("Waiting for Music Toolkit")).to_be_visible()


def test_it_stays_in_touch_with_a_player_whose_timers_have_stopped(playing, mini):
    """A window behind others may have its timers slowed to a crawl: the small one asks again every two seconds (hello), and what answers that is an event, not a timer."""
    expect(mini.locator(".mw")).to_have_attribute("data-state", "playing")
    playing.evaluate(f"{PLAYER}.then((m) => m.pause())")
    expect(mini.get_by_role("button", name="Play", exact=True)).to_be_visible()
    playing.evaluate("() => { const last = setTimeout(() => {}, 0); for (let id = 1; id <= last; id++) { clearInterval(id); clearTimeout(id); } }")  # (every timer of the player's window, the host's beat among them)
    mini.wait_for_timeout(8000)  # (more than the six seconds that say the player is gone)
    assert mini.locator(".mw").get_attribute("data-state") == "playing"
    expect(mini.get_by_role("button", name="Play", exact=True)).to_be_visible()


def test_the_small_window_knows_at_once_when_the_music_window_goes(playing, mini):
    """A window that is closed or leaves the page says goodbye: the small one does not wait the six seconds of silence that say the player is gone."""
    expect(mini.locator(".mw")).to_have_attribute("data-state", "playing")
    playing.goto("about:blank")
    expect(mini.locator(".mw")).to_have_attribute("data-state", "gone", timeout=3000)


def test_a_new_window_is_told_at_once(playing, live):
    """A small window that opens while the music is paused does not wait for the beat of the player (two seconds) to know what it is: the player answers its hello."""
    shown = state(playing)["title"]
    playing.evaluate(f"{PLAYER}.then((m) => m.pause())")  # (a song that plays is told again twice a second, which would answer for the hello)
    wait_until(playing, f"{PLAYER}.then((m) => !m.player.get().playing)", 5)
    for _ in range(4):
        late = playing.context.new_page()
        problems = watched(late)
        late.goto(live.base + MINI)
        expect(late.locator(".mw-title")).to_have_text(shown, timeout=600)
        late.close()
        assert not problems, "\n".join(problems)


def test_a_window_opened_after_the_song_was_over_says_play_and_a_song_begun_later_brings_pause(playing, live):
    """The window's data-state is "playing" for any song it shows, over or not: what says that music plays is the button, Play for a song that is over and Pause once one begins. (The installer's own
    test once waited 30 s for a Pause that was not there: it pressed it on a song of one second that a runner, slow to open the window, had played to its end by then.)"""
    playing.evaluate(
        f"""{PLAYER}.then(async (m) => {{
          const {{ items }} = await fetch('/api/tracks?limit=50&sort=title').then((r) => r.json());
          await m.playQueue(items.slice(0, 1), 0);
        }})"""
    )
    wait_until(playing, f"{PLAYER}.then((m) => m.player.get().playing && m.deckState().decks.some((d) => d.time > 0.2))", 15)
    playing.evaluate(f"{PLAYER}.then((m) => {{ const deck = m.deckState().decks.find((d) => d.time > 0.2); m.seek(deck.duration - 0.3); }})")
    wait_until(playing, f"{PLAYER}.then((m) => !m.player.get().playing)", 15)  # (the only song is over, and nothing follows it)
    late = playing.context.new_page()
    problems = watched(late)
    late.set_viewport_size({"width": 360, "height": 132})
    late.goto(live.base + MINI)
    expect(late.locator(".mw")).to_have_attribute("data-state", "playing")  # (it shows the song that was)
    expect(late.get_by_role("button", name="Play", exact=True)).to_be_visible()
    expect(late.get_by_role("button", name="Pause", exact=True)).to_have_count(0)
    playing.locator(".trow").first.locator(".t1").dblclick()  # (a song that begins now reaches a window that is already open)
    expect(late.get_by_role("button", name="Pause", exact=True)).to_be_visible()
    expect(late.locator(".mw-title")).to_have_text(state(playing)["title"])
    late.get_by_role("button", name="Pause", exact=True).click()
    wait_until(playing, f"{PLAYER}.then((m) => !m.player.get().playing)", 5)
    late.close()
    assert not problems, "\n".join(problems)


def test_nothing_playing_says_so(page, live):
    window = page.context.new_page()
    problems = watched(window)
    window.goto(live.base + MINI)
    expect(window.locator(".mw")).to_have_attribute("data-state", "idle")
    expect(window.get_by_text("Nothing playing", exact=True)).to_be_visible()
    window.close()
    assert not problems, "\n".join(problems)


# A browser with no picture-in-picture windows of pages (Firefox, Safari, and Chrome on an address that is not secure): what pipAvailable() finds there.
NO_PIP = "Object.defineProperty(window, 'documentPictureInPicture', { value: undefined, configurable: true });"


def open_from_the_bar(main):
    """Press the player bar's button and give back the window it opens, at the size the app asks for. (Playwright gives a page that a page opens a size of its own until it is told one, and
    until then the edges of a picture-in-picture window are not where its hit-testing finds them; a real window is the size it was opened at.)"""
    with main.context.expect_page() as opened:
        main.get_by_role("button", name="Mini player", exact=True).click()
    window = opened.value
    window.set_viewport_size({"width": 360, "height": 132})
    return window


def test_without_picture_in_picture_the_player_bar_opens_it_as_a_pop_up_window(playing, live):
    """A browser that cannot open a picture-in-picture window of a page: the button opens a pop-up window of a small size, the mini player's own page."""
    playing.evaluate(NO_PIP)
    popup = open_from_the_bar(playing)
    popup.wait_for_load_state()
    assert popup.url == live.base + MINI
    expect(popup.locator(".mw")).to_have_attribute("data-state", "playing")
    expect(popup.locator(".mw-top button")).to_have_count(2)  # (the way back to the app, and close: a pop-up has nothing of the kind but its address bar)
    popup.close()


def test_a_browser_that_can_opens_it_in_a_picture_in_picture_window_and_the_button_puts_it_away(playing):
    """Chrome and Edge: a window that stays on top, with no address bar: only the browser's own thin strip, which has the way back to the app and close, so the player has no buttons of its own for
    those and its bar has the whole width."""
    playing.evaluate("""(() => {
      const real = documentPictureInPicture.requestWindow.bind(documentPictureInPicture);
      documentPictureInPicture.requestWindow = (options) => { window.__asked = options; return real(options); };
    })()""")
    window = open_from_the_bar(playing)
    assert window.url == "about:blank"
    assert playing.evaluate("window.__asked") == {"width": 360, "height": 132}, "the size the window opens at"
    expect(window.locator(".mw")).to_have_attribute("data-state", "playing")
    expect(window.locator(".mw")).to_have_class(re.compile(r"\bpip\b"))
    shown = state(playing)["title"]
    expect(window.locator(".mw-title")).to_have_text(shown)
    expect(window.locator(".mw-top")).to_have_count(0)
    assert window.evaluate("getComputedStyle(document.querySelector('.mw')).position") == "fixed", "the style sheets of the mini player are in the window"
    assert window.evaluate("document.body.classList.contains('mini-page')"), "the page of the window is a mini player's page"
    wait_until(window, f"document.title.startsWith('\u25b6') && document.title.includes({shown!r})", 5)  # (what plays, in the window's title)
    with window.expect_event("close"):
        playing.get_by_role("button", name="Mini player", exact=True).click()
    playing.wait_for_timeout(500)
    assert playing.context.pages == [playing], "the button put it away and opened no other"


def test_the_picture_in_picture_window_drives_the_player(playing):
    window = open_from_the_bar(playing)
    window.get_by_role("button", name="Pause", exact=True).click()
    wait_until(playing, f"{PLAYER}.then((m) => !m.player.get().playing)", 5)
    expect(window.get_by_role("button", name="Play", exact=True)).to_be_visible()
    window.get_by_role("button", name="Play", exact=True).click()
    wait_until(playing, f"{PLAYER}.then((m) => m.player.get().playing)", 5)
    before = state(playing)["title"]
    window.get_by_role("button", name="Next", exact=True).click()
    wait_until(playing, f"{PLAYER}.then((m) => m.current(m.player.get()).title !== {before!r})", 5)
    expect(window.locator(".mw-title")).to_have_text(state(playing)["title"])
    # The space bar, pressed in that window, is heard there (not in the page that plays).
    window.locator(".mw-title").click()  # (focus is in the window, on nothing that takes the key itself)
    window.keyboard.press("Space")
    wait_until(playing, f"{PLAYER}.then((m) => !m.player.get().playing)", 5)


def test_the_picture_in_picture_window_takes_the_shape_of_its_size_and_its_bar_has_the_whole_width(playing):
    window = open_from_the_bar(playing)
    for width, height, layout, volume in SHAPES:
        resized(window, width, height, layout, volume)
    resized(window, 360, 132, "bar", False)
    assert window.evaluate("parseFloat(getComputedStyle(document.querySelector('.mw-line')).paddingRight)") == 0


def test_the_picture_of_the_song_is_asked_for_at_an_address_of_the_app(playing, live):
    """The window's own page is about:blank: an address in it is read against the address of the page that opened it, so a picture is the app's own."""
    window = open_from_the_bar(playing)
    window.wait_for_selector(".mw-art")
    src = window.evaluate("document.querySelector('.mw-art img') && document.querySelector('.mw-art img').src")
    if src is not None:  # (a song with no picture shows the sign of a song)
        assert src.startswith(live.base + "/api/"), src  # (read against the address of the page that opened the window)


def test_the_picture_in_picture_window_follows_the_look_of_the_app(playing):
    window = open_from_the_bar(playing)
    start = window.evaluate("document.documentElement.dataset.theme")
    other = "light" if start == "dark" else "dark"
    playing.evaluate(f"import('/static/js/state.js').then((s) => s.setTheme({other!r}))")
    wait_until(window, f"document.documentElement.dataset.theme === {other!r}", 5)
    playing.evaluate("import('/static/js/state.js').then((s) => s.setAccent('#e5484d'))")
    accent = "getComputedStyle(document.documentElement).getPropertyValue('--accent').trim()"
    wait_until(playing, f"{accent} !== ''", 5)
    wait_until(window, f"{accent} === {playing.evaluate(accent)!r}", 5)


def test_a_picture_in_picture_window_closed_from_its_own_strip_can_be_opened_again(playing):
    """The browser's close (or the way back to the tab) closes the window without the page's button: the next press opens a new one, and does not try to put the old one away."""
    first = open_from_the_bar(playing)
    expect(first.locator(".mw")).to_have_attribute("data-state", "playing")
    first.close()
    again = open_from_the_bar(playing)
    expect(again.locator(".mw")).to_have_attribute("data-state", "playing")
    expect(again.locator(".mw-title")).to_have_text(state(playing)["title"])


@pytest.mark.parametrize("theme", ["dark", "light"])
def test_the_picture_in_picture_window_passes_the_accessibility_checks(playing, theme):
    playing.evaluate(f"import('/static/js/state.js').then((s) => s.setTheme({theme!r}))")
    window = open_from_the_bar(playing)
    wait_until(window, f"document.documentElement.dataset.theme === {theme!r}", 5)
    for width, height, layout, volume in ((240, 72, "micro", False), (360, 132, "bar", False), (360, 520, "card", True)):
        resized(window, width, height, layout, volume)
        window.wait_for_timeout(150)
        found = violations(window)
        assert not found, f"{theme}, {width}x{height}:\n" + "\n".join(found)


def test_it_follows_the_theme_chosen_in_the_app(playing, mini):
    mini.wait_for_selector(".mw")
    start = mini.evaluate("document.documentElement.dataset.theme")
    other = "light" if start == "dark" else "dark"
    playing.evaluate(f"import('/static/js/state.js').then((s) => s.setTheme({other!r}))")
    wait_until(mini, f"document.documentElement.dataset.theme === {other!r}", 5)


def test_a_snapshot_cannot_make_the_page_ask_for_another_address(playing, mini, live):
    """What crosses is data about a song: a picture that is not one of this app's own is not drawn (nothing is fetched from an address a message names)."""
    playing.evaluate(f"{PLAYER}.then((m) => m.pause())")  # (a song that plays is told again twice a second: this one is told when it changes)
    wait_until(playing, f"{PLAYER}.then((m) => !m.player.get().playing)", 5)
    expect(mini.get_by_role("button", name="Play", exact=True)).to_be_visible()
    requested: list[str] = []
    mini.on("request", lambda r: requested.append(r.url))
    playing.evaluate(
        """() => { window.__c = new BroadcastChannel('mtk-mini-v1');
          window.__c.postMessage({ v: 1, type: 'state', now: { has: true, kind: 'track', title: 'T', subtitle: 'S', art: 'https://example.invalid/x.png', playing: false, position: 1, duration: 10 } }); }"""
    )
    expect(mini.locator(".mw-title")).to_have_text("T")
    expect(mini.locator(".mw-art img")).to_have_count(0)  # (no picture of an address that is not this app's: the placeholder is drawn)
    mini.wait_for_timeout(300)
    assert not [u for u in requested if "example.invalid" in u]
    # (the next beat of the real player puts the real song back)
    expect(mini.locator(".mw-title")).not_to_have_text("T", timeout=5000)


@pytest.mark.parametrize("theme", ["dark", "light"])
def test_it_passes_the_accessibility_checks_in_every_shape(playing, mini, theme):
    """axe (WCAG 2.0 and 2.1 A and AA, 2.2 AA and its best practices, as for every other screen) finds nothing in either theme, in each shape, with a song and with none."""
    playing.evaluate(f"import('/static/js/state.js').then((s) => s.setTheme({theme!r}))")
    wait_until(mini, f"document.documentElement.dataset.theme === {theme!r}", 5)
    for width, height, layout, volume in SHAPES:
        resized(mini, width, height, layout, volume)
        mini.wait_for_timeout(150)
        found = violations(mini)
        assert not found, f"{theme}, {width}x{height}:\n" + "\n".join(found)
    # Nothing playing, and the window that plays gone.
    resized(mini, 360, 132, "bar", False)
    playing.close()
    expect(mini.locator(".mw")).to_have_attribute("data-state", "gone", timeout=15_000)
    found = violations(mini)
    assert not found, f"{theme}, waiting:\n" + "\n".join(found)

"""The remote in real browsers: a computer plays, a phone on the same server sees it and presses its buttons, the music
moves from one to the other, a screen that says no is not controlled, the names, and what axe finds."""

from __future__ import annotations

import re

import pytest
from playwright.sync_api import expect

from tests.e2e.conftest import add_library, play, wait_until
from tests.e2e.test_accessibility import settled, violations

expect.set_options(timeout=15_000)

PLAYER = "import('/static/js/player.js')"


def state(page, key: str):
    return page.evaluate(f"{PLAYER}.then((m) => m.player.get().{key})")


def title(page):
    return page.evaluate(f"{PLAYER}.then((m) => m.current()?.title || null)")


def playing_on_computer(page, live, song: str = "Glacier") -> None:
    add_library(page, live)
    play(page, song)
    wait_until(page, f"{PLAYER}.then((m) => m.player.get().playing && m.current()?.title === {song!r})", 15)


def open_remote(phone) -> None:
    phone.evaluate("location.hash = '#/remote'")
    expect(phone.get_by_role("heading", name="Remote", level=1)).to_be_visible()


def panel(phone):
    return phone.locator(".remote-panel")


def test_the_phone_sees_what_the_computer_plays(page, phone, live) -> None:
    playing_on_computer(page, live)
    open_remote(phone)

    screens = phone.get_by_role("navigation", name="Screens").get_by_role("link")
    expect(screens).to_have_count(1)  # (the phone itself is not one of the others)
    expect(screens.first).to_contain_text("Linux (Chrome)")
    expect(screens.first).to_contain_text("Playing: Glacier")
    expect(panel(phone).get_by_role("heading", name="Glacier", level=2)).to_be_visible()
    expect(panel(phone)).to_contain_text("Aurora Vale")
    expect(panel(phone).get_by_role("button", name="Pause", exact=True)).to_be_visible()
    expect(panel(phone).get_by_role("heading", name=re.compile("^Up next on"))).to_be_visible()


def test_the_phones_buttons_work_the_computers_player(page, phone, live) -> None:
    playing_on_computer(page, live)
    open_remote(phone)
    buttons = panel(phone)

    sent = []
    phone.on("request", lambda r: sent.append(r.post_data) if r.method == "POST" and "/commands" in r.url else None)
    buttons.get_by_role("button", name="Pause", exact=True).click()
    wait_until(page, f"{PLAYER}.then((m) => !m.player.get().playing)", 5)
    assert sent == ['{"action":"pause"}'], "Pause says pause (a toggle that crossed a Play on its way would start the music again)"
    expect(buttons.get_by_role("button", name="Play", exact=True)).to_be_visible()  # (the phone shows what the computer then said)

    buttons.get_by_role("button", name="Play", exact=True).click()
    wait_until(page, f"{PLAYER}.then((m) => m.player.get().playing)", 5)

    before = title(page)
    buttons.get_by_role("button", name="Next", exact=True).click()
    wait_until(page, f"{PLAYER}.then((m) => (m.current()?.title || null) !== {before!r})", 5)
    expect(buttons.get_by_role("heading", level=2)).to_have_text(title(page))

    buttons.get_by_role("button", name="Repeat is off").click()
    wait_until(page, f"{PLAYER}.then((m) => m.player.get().repeat === 'all')", 5)
    expect(buttons.get_by_role("button", name="Repeating the queue")).to_be_visible()

    buttons.get_by_role("button", name=re.compile("^Shuffle is")).click()
    wait_until(page, f"{PLAYER}.then((m) => m.player.get().shuffle === true)", 5)


def test_the_phone_moves_the_computers_place_in_the_song_and_its_volume(page, phone, live) -> None:
    playing_on_computer(page, live)
    open_remote(phone)
    expect(panel(phone).get_by_label("Where in the song")).to_be_enabled()

    panel(phone).get_by_label("Where in the song").fill("8")
    wait_until(page, f"{PLAYER}.then((m) => m.player.get().position >= 7.5)", 5)

    panel(phone).get_by_label(re.compile("^Volume of")).fill("30")
    wait_until(page, f"{PLAYER}.then((m) => Math.abs(m.player.get().volume - 0.3) < 0.001)", 5)


def test_the_music_moves_from_the_computer_to_the_phone_and_back(page, phone, live) -> None:
    playing_on_computer(page, live)
    page.evaluate(f"{PLAYER}.then((m) => m.seek(6))")
    open_remote(phone)

    panel(phone).get_by_role("button", name="Play it on this device").click()
    wait_until(phone, f"{PLAYER}.then((m) => m.current()?.title === 'Glacier')", 10)
    wait_until(phone, f"{PLAYER}.then((m) => m.player.get().position >= 5.5)", 5)  # (from where it was, not from the start)
    wait_until(page, f"{PLAYER}.then((m) => !m.player.get().playing)", 5)  # (paused there)
    assert state(phone, "source") == "From Linux (Chrome)"
    queue = "{PLAYER}.then((m) => {{ const s = m.player.get(); return s.order.map((i) => s.items[i].title); }})"
    there, here = page.evaluate(queue.format(PLAYER=PLAYER)), phone.evaluate(queue.format(PLAYER=PLAYER))
    assert here == there[there.index("Glacier"):], "the same songs in the same order, from the one that was playing"

    wait_until(phone, f"{PLAYER}.then((m) => m.player.get().playing)", 5)
    panel(phone).get_by_role("button", name="Move this device's music there").click()
    wait_until(page, f"{PLAYER}.then((m) => m.player.get().playing && m.player.get().source === 'From iPhone')", 10)
    assert title(page) == "Glacier"
    assert state(phone, "playing") is False, "the phone it left is paused"


def test_a_screen_that_says_no_is_seen_but_not_controlled(page, phone, live) -> None:
    playing_on_computer(page, live)
    page.evaluate("import('/static/js/remote.js').then((m) => m.setControllable(false))")
    phone.evaluate("Promise.all([import('/static/js/remote.js'), fetch('/api/tracks?limit=2').then((r) => r.json())]).then(([r, t]) => r.obey({action: 'play_tracks', track_ids: t.items.map((x) => x.id), start: 0, at: 0}))")
    wait_until(phone, f"{PLAYER}.then((m) => m.player.get().items.length > 0)", 5)
    open_remote(phone)

    expect(panel(phone).get_by_text("does not take orders from other devices")).to_be_visible()
    expect(panel(phone).get_by_role("button", name="Pause", exact=True)).to_be_disabled()
    expect(panel(phone).get_by_label("Where in the song")).to_be_disabled()
    expect(panel(phone).get_by_role("button", name="Move this device's music there")).to_be_disabled()
    phone.allowed_statuses = {403, 404}
    phone.evaluate("import('/static/js/remote.js').then((m) => m.otherSpeakers()).then((s) => fetch(`/api/remote/speakers/${s[0].id}/commands`, {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({action: 'pause'})}))")
    page.wait_for_timeout(1500)
    assert state(page, "playing") is True


def test_a_screen_is_named_in_its_settings_and_the_others_see_the_name(page, phone, live) -> None:
    add_library(page, live)
    page.evaluate("location.hash = '#/settings'")
    card = page.locator(".card-panel", has=page.get_by_role("heading", name="Remote"))
    name = card.get_by_label("Name of this screen")
    expect(name).to_have_value("Linux (Chrome)")
    name.fill("Living room")
    name.press("Enter")
    expect(page.get_by_text("Saved").first).to_be_visible()

    open_remote(phone)
    expect(phone.get_by_role("navigation", name="Screens").get_by_role("link").first).to_contain_text("Living room")
    expect(phone.get_by_role("navigation", name="Screens")).to_contain_text("Nothing playing")

    page.reload()
    expect(page.locator(".card-panel", has=page.get_by_role("heading", name="Remote")).get_by_label("Name of this screen")).to_have_value("Living room")


def test_with_no_other_screen_the_page_says_how_to_get_one(phone, live) -> None:
    open_remote(phone)

    expect(phone.get_by_role("heading", name="No other screens are on")).to_be_visible()
    expect(phone.get_by_text('This one is "iPhone".')).to_be_visible()
    phone.get_by_role("link", name="Name this screen").click()
    expect(phone.get_by_role("heading", name="Settings", level=1)).to_be_visible()


def test_a_screen_that_closes_drops_off_the_list(browser, phone, live) -> None:
    from tests.e2e.conftest import signed_in_page

    pages = signed_in_page(browser, live)
    other = next(pages)
    open_remote(phone)
    expect(phone.get_by_role("navigation", name="Screens").get_by_role("link")).to_have_count(1)

    other.close()  # (says goodbye as it goes)
    expect(phone.get_by_role("heading", name="No other screens are on")).to_be_visible(timeout=5_000)
    with pytest.raises(StopIteration):
        next(pages)


def test_the_choices_behind_the_page(phone, live) -> None:
    result = phone.evaluate("""Promise.all([import('/static/js/remote.js'), import('/static/js/views/remote.js')]).then(([r, v]) => [
      r.defaultName('Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130.0 Safari/537.36 Edg/130.0', false),
      r.defaultName('Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130.0 Safari/537.36', false),
      r.defaultName('Mozilla/5.0 (Macintosh; Intel Mac OS X 14_5) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.5 Safari/605.1.15', false),
      r.defaultName('Mozilla/5.0 (X11; Linux x86_64; rv:130.0) Gecko/20100101 Firefox/130.0', false),
      r.defaultName('Mozilla/5.0 (iPhone; CPU iPhone OS 17_5 like Mac OS X)', false),
      r.defaultName('anything', true), r.defaultName('a robot', false),
      r.deviceKind('Mozilla/5.0 (iPhone; CPU iPhone OS 17_5 like Mac OS X)', false),
      r.deviceKind('Mozilla/5.0 (Linux; Android 14; Pixel 8) Mobile Safari', false),
      r.deviceKind('Mozilla/5.0 (Linux; Android 14; SM-X710) Safari', false),
      r.deviceKind('Mozilla/5.0 (Windows NT 10.0)', true),
      r.deviceKind('Mozilla/5.0 (SMART-TV; Linux; Tizen 7.0)', false),
      r.deviceKind('Mozilla/5.0 (Windows NT 10.0)', false),
      v.positionNow({ position: 10, duration: 200, playing: true }, 1.5, 2),
      v.positionNow({ position: 10, duration: 200, playing: false }, 1.5, 2),
      v.positionNow({ position: 199, duration: 200, playing: true }, 3, 0),
      v.positionNow(null, 3, 0),
      v.chosen([{ id: 'a', state: {} }, { id: 'b', state: { playing: true } }], 'a').id,
      v.chosen([{ id: 'a', state: {} }, { id: 'b', state: { playing: true } }], 'gone').id,
      v.chosen([{ id: 'a', state: {} }, { id: 'b', state: {} }], '').id,
      v.chosen([], 'x'),
    ])""")

    assert result == [
        "Windows (Edge)", "Windows (Chrome)", "Mac (Safari)", "Linux (Firefox)", "iPhone", "Windows app", "This device",
        "phone", "phone", "tablet", "desktop-app", "tv", "computer",
        13.5, 10, 200, 0,
        "a", "b", "a", None,
    ]


def test_what_a_speaker_reports_and_what_it_does_when_told(phone, live) -> None:
    add_library(phone, live)
    result = phone.evaluate("""Promise.all([import('/static/js/remote.js'), import('/static/js/player.js'), fetch('/api/tracks?limit=5&sort=title').then((r) => r.json())])
      .then(async ([r, m, songs]) => {
        const ids = songs.items.map((t) => t.id);
        await r.obey({ action: 'play_tracks', track_ids: ids, start: 2, at: 0, source: 'Test' });
        const s = r.stateOf();
        await r.obey({ action: 'play' });
        await new Promise((done) => setTimeout(done, 400));
        const stillPlaying = m.player.get().playing;
        await r.obey({ action: 'repeat', repeat: 'one' });
        const repeat = m.player.get().repeat;
        await r.obey({ action: 'shuffle', shuffle: false });
        return { stillPlaying, ids, first: s.item.track_id, queue: s.queue, upcoming: s.upcoming.length, source: s.source, repeat, shuffle: m.player.get().shuffle };
      })""")

    assert result["first"] == result["ids"][2]
    assert result["queue"] == result["ids"][2:] + result["ids"][:0], "from the song playing on, in playing order"
    assert result["upcoming"] == 2 and result["source"] == "Test"
    assert result["repeat"] == "one" and result["shuffle"] is False
    assert result["stillPlaying"] is True, "Play on a screen that is playing leaves it playing"


def test_on_a_phone_nothing_runs_off_the_side(page, phone, live) -> None:
    playing_on_computer(page, live)
    open_remote(phone)
    expect(panel(phone).get_by_role("heading", name="Glacier", level=2)).to_be_visible()

    assert phone.evaluate("document.documentElement.scrollWidth <= window.innerWidth")


@pytest.mark.parametrize("theme", ["dark", "light"])
def test_axe_finds_nothing_wrong_in_either_theme(page, phone, live, theme) -> None:
    playing_on_computer(page, live)
    phone.evaluate(f"import('/static/js/state.js').then((s) => s.setTheme('{theme}'))")
    open_remote(phone)
    expect(panel(phone).get_by_role("heading", name="Glacier", level=2)).to_be_visible()
    settled(phone)
    assert violations(phone) == []

    page.evaluate(f"import('/static/js/state.js').then((s) => s.setTheme('{theme}'))")
    page.evaluate("location.hash = '#/settings'")
    expect(page.locator(".card-panel", has=page.get_by_role("heading", name="Remote"))).to_be_visible()
    settled(page)
    assert violations(page) == []

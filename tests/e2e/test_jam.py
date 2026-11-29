"""A Jam in the browser: the host starts one from the app (no terminal), a guest joins from a second phone, and what each of them sees and can do.

The server is the real app with a stand-in for the `tailscale` command (see tests/fake_tailscale.py): what Funnel would do is written down, and nothing leaves this machine. The guests' page is the
real second app, on a port of its own; a guest's phone is a second browser context on it.
"""

from __future__ import annotations

import threading
import time
from contextlib import contextmanager
from types import SimpleNamespace

import pytest
import uvicorn
from playwright.sync_api import expect

from tests.conftest import build_music_dir, build_web
from tests.e2e.conftest import PHONE, TOKEN, add_library, api, play, signed_in_page, wait_until
from tests.test_jam_funnel import CAPS, Fake

expect.set_options(timeout=15_000)
HOST = "musicpi.tail1234.ts.net"
PLAYER = "import('/static/js/player.js')"


@pytest.fixture
def jam_live(tmp_path, monkeypatch):
    """The app on a real port as `mtk serve` makes it (it can run a Jam), with the guests' page on any free port while one runs."""
    fake = Fake(tmp_path, monkeypatch, certs=[HOST], capmap=CAPS)
    library = build_music_dir(tmp_path / "music", source="tone_12s.mp3")
    web = build_web(tmp_path, None, token=TOKEN, with_jam=True)
    web.ctx.jam.tailscale = fake.tailscale
    web.ctx.jam.port = 0
    server = uvicorn.Server(uvicorn.Config(web.app, host="127.0.0.1", port=0, log_level="warning"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    deadline = time.time() + 15
    while not server.started:
        assert time.time() < deadline, "the test server did not start"
        time.sleep(0.02)
    port = server.servers[0].sockets[0].getsockname()[1]
    yield SimpleNamespace(base=f"http://127.0.0.1:{port}", url=f"http://127.0.0.1:{port}/?token={TOKEN}", ctx=web.ctx, library=library, fake=fake)
    server.should_exit = True
    thread.join(timeout=15)


@pytest.fixture
def host(browser, jam_live):
    """The host's phone, on a computer-sized screen, signed in."""
    yield from signed_in_page(browser, jam_live)


@pytest.fixture
def host_phone(browser, jam_live):
    """The host's phone, as an iPhone."""
    yield from signed_in_page(browser, jam_live, device=PHONE)


@contextmanager
def guest(browser, jam_live, code: str, statuses: tuple[int, ...] = (), offline_ok: bool = False, scheme: str = "light"):
    """A guest's phone (a second browser, with no sign-in of the app: a guest has none) on the guests' page. Anything the page reports that is not expected fails the test."""
    context = browser.new_context(**PHONE, locale="en-US", timezone_id="UTC", color_scheme=scheme)
    page = context.new_page()
    problems: list[str] = []
    page.on("console", lambda m: problems.append(f"console: {m.text}") if m.type == "error" and not (offline_ok and "ERR_" in m.text) and not any(f"status of {s}" in m.text for s in statuses) else None)
    page.on("pageerror", lambda e: problems.append(f"uncaught: {e}"))
    page.on("response", lambda r: problems.append(f"HTTP {r.status}: {r.url}") if r.status >= 400 and r.status not in statuses else None)
    page.goto(f"http://127.0.0.1:{jam_live.ctx.jam._live_port}/j/{code}")
    expect(page.locator("#app h1")).to_be_visible()
    try:
        yield page
    finally:
        context.close()
    assert not problems, "the guests' page reported problems:\n" + "\n".join(problems)


def start_jam(page, mode: str = "auto") -> dict:
    """What the host does: open the Jam page, choose what happens to the songs, and tap Start."""
    page.evaluate("location.hash = '#/jam'")
    if mode == "ask":
        page.get_by_role("button", name="Ask me first").click()
    page.get_by_role("button", name="Start the Jam").click()
    expect(page.locator(".jam-code")).to_be_visible()
    return api(page, "/jam")["jam"]


def join(phone, name: str) -> None:
    phone.get_by_label("Your name").fill(name)
    phone.get_by_role("button", name="Join", exact=True).click()
    expect(phone.get_by_text(f"You are {name}.")).to_be_visible()


def ask_for(phone, words: str, title: str) -> None:
    """A guest looks a song up and taps Add."""
    phone.get_by_label("Search songs, artists or albums").fill(words)
    phone.get_by_role("button", name=f"Add {title}", exact=True).click()


def queue_titles(page, count: int = 5) -> list[str]:
    """The host's queue from the song that is playing on."""
    return page.evaluate(f"{PLAYER}.then((m) => {{ const s = m.player.get(); return s.order.slice(Math.max(s.pos, 0), Math.max(s.pos, 0) + {count}).map((i) => s.items[i].title); }})")


def queue_has(title: str, by: str | None = None) -> str:
    """A check for `wait_until` (or `evaluate`): is this song in the host's queue, and if `by` is given, was it a guest of that name who asked for it."""
    check = f"t.title === {title!r}" + (f" && t.jam && t.jam.by === {by!r}" if by else "")
    return f"{PLAYER}.then((m) => m.player.get().items.some((t) => {check}))"


def overflow(page) -> int:
    return page.evaluate("document.documentElement.scrollWidth - window.innerWidth")


# ------------------------------------------------------------------------------------------- the host's side


def test_the_host_starts_a_jam_with_one_tap_from_the_app_and_ends_it_the_same_way(host, jam_live):
    add_library(host, jam_live)
    host.evaluate("location.hash = '#/'")
    strip = host.locator(".jam-strip")
    expect(strip).to_contain_text("Let the passengers add songs from their own phones")
    expect(host.locator(".sidebar").get_by_role("link", name="Jam")).to_be_visible()
    strip.get_by_role("link", name="Start a Jam").click()

    expect(host.get_by_role("heading", name="Jam", level=1)).to_be_visible()
    expect(host.get_by_role("button", name="Add their songs straight away")).to_have_attribute("aria-pressed", "true")
    host.get_by_role("button", name="Start the Jam").click()
    expect(host.locator(".jam-code")).to_be_visible()
    jam = api(host, "/jam")["jam"]
    assert host.locator(".jam-code").inner_text().replace(" ", "") == jam["code"] and len(jam["code"]) == 8
    expect(host.locator(".jam-link")).to_have_value(f"https://{HOST}:8443/j/{jam['code']}")
    wait_until(host, "(() => { const i = document.querySelector('img.jam-qr'); return i && i.complete && i.naturalWidth > 0; })()")
    assert jam_live.fake.state["on"] == [8443], "Funnel was turned on by the app, with no terminal"
    expect(host.get_by_text("Nobody yet. Show them the code.")).to_be_visible()

    host.evaluate("location.hash = '#/'")
    expect(strip).to_contain_text("Jam is running: 0 guests")
    host.reload()
    host.wait_for_selector("#main")
    host.evaluate("location.hash = '#/jam'")
    expect(host.locator(".jam-code")).to_have_text(jam["code"][:4] + " " + jam["code"][4:])  # (opened again in the middle of a Jam, it is still there)

    host.get_by_role("button", name="End the Jam").click()
    host.locator(".modal-actions").get_by_role("button", name="End the Jam").click()
    expect(host.get_by_role("button", name="Start the Jam")).to_be_visible()
    assert jam_live.fake.state["on"] == [] and api(host, "/jam")["jam"] is None, "ending it takes the page off the internet"


def test_a_guest_joins_finds_a_song_and_adds_it_and_it_is_in_the_hosts_queue_with_the_guests_name(browser, host, jam_live):
    add_library(host, jam_live)
    jam = start_jam(host)
    with guest(browser, jam_live, jam["code"]) as phone:
        expect(phone.get_by_role("heading", name="Join the Jam")).to_be_visible()
        join(phone, "Mia")
        expect(phone.get_by_text("No song is playing right now.")).to_be_visible()
        ask_for(phone, "glacier", "Glacier")
        expect(phone.get_by_role("status")).to_have_text("Added “Glacier”.")
        expect(phone.get_by_role("region", name="Your songs")).to_contain_text("In the queue")

        wait_until(host, queue_has("Glacier", "Mia"), 20)
        expect(host.locator(".jam-list li", has_text="Mia")).to_contain_text("here")
        host.evaluate("location.hash = '#/now'")
        expect(host.locator(".np-jam")).to_have_text("Added by Mia")
        host.get_by_role("tab", name="Up next").click()
        expect(host.locator(".qrow .t3.t-jam")).to_have_text("Added by Mia")
        expect(host.locator(".queue-head").get_by_role("link", name="Jam · 1 guest")).to_be_visible()

        ask_for(phone, "drift", "Drift")
        wait_until(host, queue_has("Drift", "Mia"), 20)
        assert queue_titles(host, 2) == ["Glacier", "Drift"], "the songs come in the order they were asked for"
        wait_until(phone, "[...document.querySelectorAll('li')].some((li) => li.textContent.includes('Drift'))")
        expect(phone.get_by_role("region", name="Up next")).to_contain_text("Drift")


def test_in_ask_mode_the_host_says_yes_or_no_and_the_guest_sees_the_answer(browser, host, jam_live):
    add_library(host, jam_live)
    jam = start_jam(host, "ask")
    with guest(browser, jam_live, jam["code"]) as phone:
        join(phone, "Sam")
        expect(phone.get_by_text("The host says yes to each song first.")).to_be_visible()
        ask_for(phone, "glacier", "Glacier")
        expect(phone.get_by_role("status")).to_contain_text("is waiting for the host to say yes")
        ask_for(phone, "drift", "Drift")
        waiting = host.locator("section", has=host.get_by_role("heading", name="Waiting for your yes"))
        expect(waiting.locator("li")).to_have_count(2)
        expect(waiting).to_contain_text("Sam")
        waiting.locator("li", has_text="Glacier").get_by_role("button", name="Add").click()
        waiting.locator("li", has_text="Drift").get_by_role("button", name="No").click()
        expect(phone.get_by_text("The host passed on: Drift")).to_be_visible()
        expect(phone.get_by_role("region", name="Your songs")).to_contain_text("Playing now")  # (the host's queue was empty: the song the host said yes to is the one that is on)
        wait_until(host, queue_has("Glacier", "Sam"), 20)
        assert not host.evaluate(queue_has("Drift")), "a song the host said no to is not in the queue"
        expect(host.get_by_role("heading", name="Waiting for your yes")).to_have_count(0)


def test_switching_the_jam_to_adding_straight_away_takes_in_what_was_waiting(browser, host, jam_live):
    add_library(host, jam_live)
    jam = start_jam(host, "ask")
    with guest(browser, jam_live, jam["code"]) as phone:
        join(phone, "Sam")
        ask_for(phone, "porch", "Porch Light")
        expect(host.get_by_role("heading", name="Waiting for your yes")).to_be_visible()
        host.get_by_role("button", name="Add their songs straight away").click()
        wait_until(host, queue_has("Porch Light", "Sam"), 20)
        expect(host.get_by_role("button", name="Add their songs straight away")).to_have_attribute("aria-pressed", "true")
        expect(phone.get_by_text("The host says yes to each song first.")).to_have_count(0)


def test_a_skip_the_guests_vote_for_is_done_on_the_hosts_phone_and_is_not_held_against_the_song(browser, host, jam_live):
    add_library(host, jam_live)
    play(host, "Glacier")
    wait_until(host, f"{PLAYER}.then((m) => m.player.get().playing && m.player.get().position > 0.3)", 20)
    host.evaluate(f"{PLAYER}.then((m) => m.pause())")  # (a song of twelve seconds that is left playing would end by itself before the vote is counted)
    jam = start_jam(host)
    with guest(browser, jam_live, jam["code"]) as phone:
        join(phone, "Mia")
        expect(phone.get_by_role("region", name="Playing now")).to_contain_text("Glacier")
        phone.get_by_role("button", name="Vote to skip").click()
        expect(phone.get_by_role("status")).to_have_text("Skipping…")
        wait_until(host, f"{PLAYER}.then((m) => m.current().title !== 'Glacier')", 20)
        host.wait_for_timeout(1500)
        assert api(host, "/dj/status")["skips"] == 0, "the guests' vote says nothing of the host's taste"
        host.evaluate(f"{PLAYER}.then((m) => m.next())")  # (the host's own skip is written down, so the zero above is not a broken pipe)
        wait_until(host, "fetch('/api/dj/status').then((r) => r.json()).then((s) => s.skips === 1)", 20)


def test_what_a_guest_asked_for_waits_its_turn_when_the_host_plays_something_else(browser, host, jam_live):
    add_library(host, jam_live)
    play(host, "Wires")
    jam = start_jam(host)
    with guest(browser, jam_live, jam["code"]) as phone:
        join(phone, "Mia")
        ask_for(phone, "glacier", "Glacier")
        wait_until(host, queue_has("Glacier", "Mia"), 20)
        assert queue_titles(host, 2) == ["Wires", "Glacier"], "a guest's song comes right after the one that is playing"
        host.evaluate("location.hash = '#/songs'")
        play(host, "Porch Light")
        wait_until(host, f"{PLAYER}.then((m) => m.current().title === 'Porch Light')", 20)
        assert queue_titles(host, 2) == ["Porch Light", "Glacier"], "and stays there when something else is played: it comes after the song that starts"


def test_what_a_guest_asked_for_stays_when_the_dj_changes_its_mix(browser, host, jam_live):
    add_library(host, jam_live)
    host.evaluate("location.hash = '#/'")
    host.get_by_role("button", name="Start the DJ").click()
    wait_until(host, f"{PLAYER}.then((m) => m.player.get().source === 'DJ' && m.player.get().items.length >= 9 && m.player.get().playing)", 30)
    jam = start_jam(host)
    with guest(browser, jam_live, jam["code"]) as phone:
        join(phone, "Mia")
        ask_for(phone, "porch", "Porch Light")
        wait_until(host, queue_has("Porch Light", "Mia"), 20)
        first = queue_titles(host, 2)
        assert first[1] == "Porch Light", "the guest's song comes right after the one that is playing, before what the DJ chose"
        host.evaluate("location.hash = '#/'")
        host.locator(".dj-strip").get_by_role("button", name="New to you").click()  # (the DJ throws away what is waiting, and chooses again)
        wait_until(host, f"{PLAYER}.then((m) => {{ const s = m.player.get(); return s.order.length - s.pos > 3; }})", 20)
        again = queue_titles(host, 2)
        assert again[1] == "Porch Light", "and is still there when the DJ has chosen again"
        assert sum(1 for t in host.evaluate(f"{PLAYER}.then((m) => m.player.get().items.map((t) => t.title))") if t == "Porch Light") == 1, "once"


def test_taking_a_guest_out_tells_the_guest_and_empties_the_list(browser, host, jam_live):
    add_library(host, jam_live)
    jam = start_jam(host)
    with guest(browser, jam_live, jam["code"], statuses=(403,)) as phone:  # (the answer to the guest's next look is a refusal, and the page says why)
        join(phone, "Mia")
        row = host.locator(".jam-list li", has_text="Mia")
        expect(row).to_be_visible()
        row.get_by_role("button", name="Take out").click()
        expect(host.get_by_text("Nobody yet. Show them the code.")).to_be_visible()
        expect(phone.get_by_text("You were taken out of this Jam.")).to_be_visible()


def test_a_guest_who_leaves_can_join_again_and_a_guest_who_reloads_is_still_in(browser, host, jam_live):
    add_library(host, jam_live)
    jam = start_jam(host)
    with guest(browser, jam_live, jam["code"]) as phone:
        join(phone, "Mia")
        phone.reload()
        expect(phone.get_by_text("You are Mia.")).to_be_visible()  # (this phone remembers it is in the Jam)
        phone.get_by_role("button", name="Leave").click()
        expect(phone.get_by_text("You left the Jam.")).to_be_visible()
        phone.get_by_role("button", name="Join again").click()
        join(phone, "Mia")
        assert [g["name"] for g in api(host, "/jam")["jam"]["guests"]] == ["Mia"], "the guest who left is not counted twice"


def test_when_the_host_ends_the_jam_a_guest_is_told_that_it_cannot_be_reached(browser, host, jam_live):
    add_library(host, jam_live)
    jam = start_jam(host)
    with guest(browser, jam_live, jam["code"], offline_ok=True) as phone:
        join(phone, "Mia")
        host.get_by_role("button", name="End the Jam").click()
        host.locator(".modal-actions").get_by_role("button", name="End the Jam").click()
        expect(host.get_by_role("button", name="Start the Jam")).to_be_visible()
        expect(phone.get_by_role("status")).to_contain_text("Can't reach the Jam. If the host has ended it, you can close this page.", timeout=45_000)


def test_a_code_that_is_not_right_is_said_and_nothing_else(browser, host, jam_live):
    add_library(host, jam_live)
    start_jam(host)
    with guest(browser, jam_live, "ZZZZZZZZ", statuses=(404,)) as phone:
        expect(phone.get_by_role("heading", name="Join the Jam")).to_be_visible()
        phone.get_by_label("Your name").fill("Mia")
        phone.get_by_role("button", name="Join", exact=True).click()
        expect(phone.get_by_text("That code is not right, or the Jam has ended.")).to_be_visible()


# ------------------------------------------------------------------------------------------- setting it up, on the host's phone


def test_settings_says_whether_the_server_is_ready_and_tries_a_whole_round_before_anybody_is_waiting(host, jam_live):
    host.evaluate("location.hash = '#/settings'")
    card = host.locator("section.card-panel", has=host.get_by_role("heading", name="Jam", exact=True))
    expect(card.get_by_role("list", name="What is known about whether a Jam can start")).to_be_visible()
    expect(card).to_contain_text("Tailscale is installed")
    expect(card).to_contain_text("The server has an HTTPS name on the tailnet")
    card.get_by_role("button", name="Try it now").click()
    expect(card.locator(".test-result.ok")).to_contain_text("It works")
    assert jam_live.fake.state["on"] == [] and any(c.startswith("funnel --bg --https=8443") for c in jam_live.fake.calls)

    jam_live.fake.set(mode="denied")
    card.get_by_role("button", name="Try it now").click()
    problem = card.locator(".jam-problem")
    expect(problem).to_contain_text("The app is not allowed to change Tailscale's settings")
    expect(problem).to_contain_text("sudo tailscale set --operator=")
    expect(problem.get_by_role("button", name="Copy the command")).to_be_visible()


def test_a_server_that_funnel_is_not_approved_for_says_where_to_approve_it_and_then_it_starts(host, jam_live):
    host.allowed_statuses.add(409)
    jam_live.fake.set(mode="not_enabled")
    host.evaluate("location.hash = '#/jam'")
    host.get_by_role("button", name="Start the Jam").click()
    problem = host.locator(".jam-problem")
    expect(problem).to_contain_text("Funnel has not been approved for this server yet")
    expect(problem.get_by_role("link", name="Open login.tailscale.com")).to_have_attribute("href", "https://login.tailscale.com/f/funnel?node=nTESTNODE1CNTRL")
    assert jam_live.fake.state["on"] == []
    jam_live.fake.set(mode="ok")  # (approved, in the other tab)
    host.get_by_role("button", name="Start the Jam").click()
    expect(host.locator(".jam-code")).to_be_visible()
    expect(problem).to_have_count(0)


def test_the_jam_is_not_offered_where_the_app_cannot_run_one(browser, live):
    pages = signed_in_page(browser, live)
    page = next(pages)
    add_library(page, live)
    page.evaluate("location.hash = '#/'")
    expect(page.locator(".dj-strip")).to_be_visible()
    expect(page.locator(".jam-strip")).to_have_count(0)
    expect(page.locator(".sidebar").get_by_role("link", name="Jam")).to_have_count(0)
    page.evaluate("location.hash = '#/settings'")
    expect(page.get_by_role("heading", name="DJ", exact=True)).to_be_visible()
    expect(page.locator("section.card-panel", has=page.get_by_role("heading", name="Jam", exact=True))).to_have_count(0)
    page.evaluate("location.hash = '#/jam'")
    expect(page.get_by_text("A Jam needs the server")).to_be_visible()
    next(pages, None)


# ------------------------------------------------------------------------------------------- phones


def test_the_hosts_page_and_the_guests_page_fit_a_phone(browser, host_phone, jam_live):
    add_library(host_phone, jam_live)
    host_phone.evaluate("location.hash = '#/'")
    expect(host_phone.locator(".jam-strip")).to_be_visible()
    assert overflow(host_phone) <= 0
    jam = start_jam(host_phone, "ask")
    expect(host_phone.locator(".jam-qr")).to_be_visible()
    assert overflow(host_phone) <= 0
    with guest(browser, jam_live, jam["code"]) as phone:
        assert overflow(phone) <= 0
        phone.get_by_label("Your name").fill("A guest with quite a long name")
        phone.get_by_role("button", name="Join", exact=True).click()
        expect(phone.get_by_text("You are A guest with quite a lon.")).to_be_visible()  # (a name is cut at 24 letters)
        ask_for(phone, "neon", "Neon Rain")
        expect(host_phone.get_by_role("heading", name="Waiting for your yes")).to_be_visible()
        assert overflow(phone) <= 0 and overflow(host_phone) <= 0
        host_phone.evaluate("location.hash = '#/'")
        expect(host_phone.locator(".jam-strip")).to_contain_text("Jam is running: 1 guest")
        assert overflow(host_phone) <= 0


# ------------------------------------------------------------------------------------------- accessibility


@pytest.mark.parametrize("theme", ["light", "dark"])
def test_the_jam_screens_pass_axe_in_both_themes(browser, jam_live, theme):
    """The host's pages (Home, the start, the running Jam with a song waiting for a yes, Settings, the queue) and the guests' page (the join form, and the page of a guest in a Jam)."""
    from tests.e2e.test_accessibility import CLEAR, violations  # (skips this test too when axe is not installed)

    pages = signed_in_page(browser, jam_live)
    page = next(pages)
    page.emulate_media(reduced_motion="reduce")
    add_library(page, jam_live)
    page.evaluate(f"import('/static/js/state.js').then((s) => s.setTheme('{theme}'))")
    found: list[str] = []

    def look(where: str, on=None) -> None:
        if on is None:
            page.evaluate(CLEAR)
        found.extend(f"{theme} {where}: {line}" for line in violations(on or page))

    page.evaluate("location.hash = '#/'")
    expect(page.locator(".jam-strip")).to_be_visible()
    look("Home, no Jam")
    page.evaluate("location.hash = '#/jam'")
    expect(page.get_by_role("button", name="Start the Jam")).to_be_visible()
    look("the start")
    jam = start_jam(page, "ask")
    page.evaluate("location.hash = '#/'")
    expect(page.locator(".jam-strip")).to_contain_text("is running")
    look("Home, a Jam running")
    page.evaluate("location.hash = '#/settings'")
    expect(page.get_by_role("button", name="Try it now")).to_be_disabled()
    look("Settings, a Jam running")

    with guest(browser, jam_live, jam["code"], scheme=theme) as phone:
        phone.emulate_media(reduced_motion="reduce")
        look("the guests' join page", phone)
        join(phone, "Mia")
        ask_for(phone, "glacier", "Glacier")
        expect(phone.get_by_role("status")).to_contain_text("waiting for the host")
        look("the guests' page, a song waiting", phone)
        page.evaluate("location.hash = '#/jam'")
        expect(page.get_by_role("heading", name="Waiting for your yes")).to_be_visible()
        look("the running Jam, a song waiting")
        page.get_by_role("button", name="Add", exact=True).click()
        wait_until(page, queue_has("Glacier", "Mia"), 20)
        page.evaluate("location.hash = '#/now'")
        page.get_by_role("tab", name="Up next").click()
        expect(page.locator(".qrow .t3.t-jam")).to_be_visible()
        look("the queue, a guest's song")
        phone.get_by_label("Search songs, artists or albums").fill("drift")
        expect(phone.get_by_role("button", name="Add Drift", exact=True)).to_be_visible()
        look("the guests' page, a search", phone)
    assert not found, "\n".join(found)
    next(pages, None)

"""The Windows app joins the Pi: set up in Settings, then a phone using the Pi works the computer's player. The Pi is a
second app in this process, with a token; the computer's requests to it are handed to it directly."""

from __future__ import annotations

import pytest
from playwright.sync_api import expect

from musictoolkit.web.upstream import Upstream
from tests.e2e.conftest import add_library, play, wait_until
from tests.e2e.test_accessibility import settled, violations
from tests.test_upstream import PI, TOKEN, ToPi
from tests.conftest import build_web

expect.set_options(timeout=15_000)
PLAYER = "import('/static/js/player.js')"


@pytest.fixture
def pi(tmp_path_factory, live):
    """The Pi, and the computer (`live`) set to reach it through the hand-over."""
    pi = build_web(tmp_path_factory.mktemp("pi"), None, token=TOKEN)
    link = ToPi(pi.client)
    live.ctx.upstream = Upstream(lambda: live.ctx.config.remote, session=link)
    yield pi
    live.ctx.config.remote.server = live.ctx.config.remote.token = ""


def card(page):
    return page.locator(".card-panel", has=page.get_by_role("heading", name="Remote"))


def join(page, token=TOKEN):
    page.evaluate("location.hash = '#/settings'")
    section = card(page).locator("details.join-server")
    section.locator("summary").click()
    section.get_by_label("Server address").fill("pi.example.ts.net/")
    section.get_by_label("Its token").fill(token)
    section.get_by_role("button", name="Save and test").click()
    return section


def speakers_on_pi(pi):
    return pi.client.get("/api/remote/speakers", headers={"X-MTK-Token": TOKEN}).json()["items"]


def test_set_up_in_settings_the_computer_shows_up_on_the_pi_and_the_phone_there_controls_it(page, live, pi) -> None:
    add_library(page, live)
    section = join(page)

    expect(section.get_by_role("status")).to_have_text(f"Connected: this app shows up on {PI} as a speaker.")
    expect(section.get_by_label("Server address")).to_have_value(PI)
    expect(section.get_by_label("Its token")).to_have_value("")
    expect(section.get_by_text("saved")).to_be_visible()
    assert TOKEN not in page.content()

    page.evaluate("location.hash = '#/songs'")
    page.wait_for_selector(".trow:not(.skeleton)")
    play(page, "Glacier")
    wait_until(page, f"{PLAYER}.then((m) => m.player.get().playing)", 15)
    found = None
    for _ in range(80):
        listed = speakers_on_pi(pi)
        found = next((s for s in listed if (s["state"].get("item") or {}).get("title") == "Glacier"), None)
        if found:
            break
        page.wait_for_timeout(250)
    assert found, "the computer's player shows up on the Pi"

    assert pi.client.post(f"/api/remote/speakers/{found['id']}/commands", json={"action": "pause"}, headers={"X-MTK-Token": TOKEN}).status_code == 202
    wait_until(page, f"{PLAYER}.then((m) => !m.player.get().playing)", 10)


def test_a_wrong_token_is_said_in_settings(page, live, pi) -> None:
    section = join(page, token="not-the-token")

    expect(section.get_by_role("status")).to_have_text(f"{PI} did not accept the token")


def test_stopping_takes_the_computer_off_the_pi(page, live, pi) -> None:
    section = join(page)
    expect(section.get_by_role("status")).to_contain_text("Connected")

    section.get_by_role("button", name="Stop").click()
    expect(page.get_by_text("This app no longer shows up on the other server")).to_be_visible()
    assert live.ctx.config.remote.server == "" and live.ctx.config.remote.token == ""
    expect(section.get_by_label("Server address")).to_have_value("")


def test_an_address_that_is_not_a_server_is_refused_in_words(page, live, pi) -> None:
    page.allowed_statuses = {404, 422}
    page.evaluate("location.hash = '#/settings'")
    section = card(page).locator("details.join-server")
    section.locator("summary").click()
    section.get_by_label("Server address").fill("https://pi.example.ts.net/api?token=1")
    section.get_by_role("button", name="Save and test").click()

    expect(page.get_by_text("with nothing after it")).to_be_visible()
    assert live.ctx.config.remote.server == ""


@pytest.mark.parametrize("theme", ["dark", "light"])
def test_axe_finds_nothing_wrong_in_either_theme(page, live, pi, theme) -> None:
    page.evaluate(f"import('/static/js/state.js').then((s) => s.setTheme('{theme}'))")
    section = join(page)
    expect(section.get_by_role("status")).to_contain_text("Connected")
    settled(page)
    assert violations(page) == []


def test_changing_only_the_address_keeps_the_saved_token(page, live, pi) -> None:
    section = join(page)
    expect(section.get_by_role("status")).to_contain_text("Connected")

    section.get_by_label("Server address").fill("https://pi.example.ts.net/")  # (the same server, written another way; the token field left empty)
    section.get_by_role("button", name="Save and test").click()

    expect(section.get_by_role("status")).to_have_text(f"Connected: this app shows up on {PI} as a speaker.")
    assert live.ctx.config.remote.token == TOKEN

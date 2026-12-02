"""Settings, Update this server, in a browser: an update followed from the press of the button to the page being loaded again, the card of a server that has no updater, what each
failure says, and the card at a phone's width and in both themes. The updater itself (it is root's, and runs under systemd) is played by the test: it writes the files it writes
(tests/test_updater_helper.py is where its own behaviour is tested, against a stand-in computer)."""

from __future__ import annotations

import json
import os
import threading
import time
from pathlib import Path

import pytest
from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import expect

from musictoolkit import __version__
from musictoolkit.updates import CheckError, Release, Updates
from tests.e2e.conftest import api
from tests.e2e.test_accessibility import settled, violations
from tests.e2e.test_openfiles import SHELL

expect.set_options(timeout=15_000)

CURRENT = "0.23.0"


def days_ago(days: float) -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() - days * 86400))


class Updater:
    """The server's updater as the page meets it: the files it keeps, the release GitHub names, and (through the test) what it says while it works."""

    def __init__(self, live, tmp_path: Path, *, installed: bool = True, release: Release | CheckError | None = None) -> None:
        self.ctx = live.ctx
        self.folder = tmp_path / "updater"
        self.folder.mkdir()
        self.helper = self.folder / "musictoolkit-update"
        self.units = (self.folder / "update.path", self.folder / "update.service")
        self.status = self.folder / "run" / "status.json"
        self.release: Release | CheckError = release or Release("v0.24.0", "0.24.0", days_ago(2))
        self.asked = 0
        self.began: float | None = None  # when it took the request: what it says after that began then
        if installed:
            for path in (self.helper, *self.units):
                path.write_text("x", encoding="utf-8")
        self.updates = Updates(self.ctx.data_dir, current=CURRENT, fetch=self._fetch, helper=self.helper, units=self.units, status=self.status, supported=True)
        self.ctx.updates = self.updates

    def _fetch(self) -> Release:
        self.asked += 1
        if isinstance(self.release, CheckError):
            raise self.release
        return self.release

    @property
    def request_file(self) -> Path:
        return self.ctx.data_dir / "update-request"

    def say(self, state: str, **fields: object) -> None:
        """What the updater writes to its status file (a whole file at once, as it does)."""
        self.status.parent.mkdir(exist_ok=True)
        partial = self.status.with_name("status.json.partial")
        started = self.began if self.began is not None else time.time() - 5
        partial.write_text(json.dumps({"format": 1, "state": state, "tag": "v0.24.0", "to": "0.24.0", "from": CURRENT, "updated": time.time(), "started": started, **fields}), encoding="utf-8")
        os.replace(partial, self.status)

    def take(self, **fields: object) -> None:
        """The updater takes the request (it is gone), and begins."""
        self.request_file.unlink()
        self.began = time.time()
        self.say("running", step_number=1, steps=8, step="Checking what is asked and what there is room for", **fields)

    def now_runs(self, version: str) -> None:
        """The server that answers now is the new one."""
        self.updates._current = version


@pytest.fixture
def updater(live, tmp_path: Path) -> Updater:
    return Updater(live, tmp_path)


def loaded_again(page, marker: str = "__the_old_page", seconds: float = 20.0) -> None:
    """Wait until the page has been replaced by a new load of itself (what was put on `window` is gone). A look that comes in the middle of the load fails, and is made again:
    a script handed to wait_for_function would be eval-ed, which the page's policy does not allow."""
    deadline = time.time() + seconds
    while time.time() < deadline:
        try:
            if page.evaluate(f"window.{marker} === undefined"):
                return
        except PlaywrightError:  # (the page is being loaded again: the next look is of the new one)
            pass
        time.sleep(0.1)
    raise AssertionError("the page was not loaded again")


def card_of(page):
    return page.locator("section.card-panel").filter(has=page.get_by_role("heading", name="Update this server"))


def open_card(page):
    page.evaluate("location.hash = '#/settings'")
    card = card_of(page)
    expect(card).to_be_visible()
    return card


# ============================================================================================================================== from the button to the new page


def test_a_newer_version_is_offered_and_one_press_follows_the_update_across_the_restart_and_the_page_is_loaded_again(page, live, updater: Updater) -> None:
    page.allowed_statuses.add(503)  # (what the address of the server says while the server is not there)
    card = open_card(page)
    expect(card).to_contain_text("Version 0.24.0 is available (this server has 0.23.0).")
    expect(card).to_contain_text("Released 2 days ago.")
    link = card.get_by_role("link", name="What is in it")
    expect(link).to_have_attribute("href", "https://github.com/CBlasingameLLC/custom-music-application/releases/tag/v0.24.0")
    expect(link).to_have_attribute("target", "_blank")  # (not in the window of the app, which would be left with nothing to go back to)
    expect(link).to_have_attribute("rel", "noopener noreferrer")

    card.get_by_role("button", name="Update to 0.24.0").click()

    expect(card).to_contain_text("Asked the server to update to 0.24.0. Waiting for the updater to start…")
    assert updater.request_file.read_bytes() == b"v0.24.0\n"
    assert card.get_by_role("button", name="Update to 0.24.0").count() == 0  # (one request at a time)

    updater.take()  # (the updater begins)
    expect(card).to_contain_text("Updating to 0.24.0: step 1 of 8")
    expect(card).to_contain_text("The music stops for about a minute. Do not switch the computer off.")
    bar = card.get_by_role("progressbar", name="How far the update is")
    expect(bar).to_have_attribute("aria-valuenow", "0.5")
    assert bar.locator("div").evaluate("element => element.style.width") == "6.25%"  # (half a step of eight)
    updater.say("running", step_number=4, steps=8, step="Keeping a copy of the version that runs now")
    expect(card).to_contain_text("Updating to 0.24.0: step 4 of 8")
    expect(card).to_contain_text("Keeping a copy of the version that runs now")
    expect(card.get_by_role("progressbar")).to_have_attribute("aria-valuenow", "3.5")
    assert bar.locator("div").evaluate("element => element.style.width") == "43.75%"  # (three and a half steps of eight)

    page.route("**/api/system/update", lambda route: route.fulfill(status=503, body=""))  # (the server is stopped: its address answers, and the server does not)
    updater.say("running", step_number=5, steps=8, step="Stopping the server (the music stops here)")
    expect(card).to_contain_text("Updating to 0.24.0: the server is restarting")
    expect(card).to_contain_text("shows how it ended as soon as the server answers")

    page.unroute("**/api/system/update")  # (the new version answers)
    updater.now_runs("0.24.0")
    updater.say("done", message="Updated from 0.23.0 to 0.24.0.", finished=time.time(), detail=[], notes=[], step_number=8, steps=8)
    page.evaluate("window.__the_old_page = true")
    expect(card).to_contain_text("Updated from 0.23.0 to 0.24.0 (just now).")
    expect(page.locator(".toast")).to_contain_text("Updated to 0.24.0. Loading the new version of this page…")

    loaded_again(page)
    expect(card_of(page)).to_contain_text("This server has the latest version (0.24.0).")
    expect(card_of(page)).to_contain_text("Updated from 0.23.0 to 0.24.0")


def test_a_page_that_is_opened_while_an_update_is_going_on_shows_it_and_is_loaded_again_when_it_is_done(page, live, updater: Updater) -> None:
    updater.say("running", step_number=7, steps=8, step="Installing version 0.24.0")
    card = open_card(page)
    expect(card).to_contain_text("Updating to 0.24.0: step 7 of 8")

    updater.now_runs("0.24.0")
    updater.say("done", message="Updated from 0.23.0 to 0.24.0.", finished=time.time(), detail=[], notes=[])
    page.evaluate("window.__the_old_page = true")

    loaded_again(page)
    expect(card_of(page)).to_contain_text("Updated from 0.23.0 to 0.24.0")


def test_a_page_that_is_opened_after_an_update_says_how_it_went_and_is_not_loaded_again(page, live, updater: Updater) -> None:
    updater.now_runs("0.24.0")
    updater.say("done", message="Updated from 0.23.0 to 0.24.0.", finished=time.time() - 3000, detail=[], notes=["musictoolkit-update could not be refreshed (Permission denied)."])
    page.evaluate("window.__the_old_page = true")

    card = open_card(page)

    expect(card).to_contain_text("Updated from 0.23.0 to 0.24.0 (50 min ago).")
    expect(card).to_contain_text("musictoolkit-update could not be refreshed (Permission denied).")
    page.wait_for_timeout(3000)
    assert page.evaluate("window.__the_old_page === true")  # (it was never loaded again: this is the page of the server that runs)


# ============================================================================================================================== a server that has no updater


def test_a_server_without_the_updater_says_so_and_shows_the_commands_that_put_it_there_and_copies_them(page, live, tmp_path: Path) -> None:
    Updater(live, tmp_path, installed=False)
    page.context.grant_permissions(["clipboard-read", "clipboard-write"], origin=live.base)
    card = open_card(page)

    expect(card).to_contain_text("This server cannot update itself yet.")
    expect(card).to_contain_text("Version 0.24.0 is out (this server has 0.23.0).")
    commands = card.locator("pre.line")
    expect(commands).to_contain_text("git fetch --tags && git checkout v0.23.0")
    expect(commands).to_contain_text("sudo systemctl daemon-reload && sudo systemctl enable --now musictoolkit-update.path")
    assert card.get_by_role("button", name="Update to 0.24.0").count() == 0

    card.get_by_role("button", name="Copy the commands").click()

    expect(page.locator(".toast")).to_contain_text("Commands copied")
    assert page.evaluate("navigator.clipboard.readText()") == commands.inner_text()


def test_the_commands_that_are_shown_are_the_commands_of_the_guide(page, live, tmp_path: Path) -> None:
    Updater(live, tmp_path, installed=False).now_runs(__version__)  # (a server that runs this program: the guide has the commands for the release it is of)
    guide = (Path(__file__).resolve().parents[2] / "packaging" / "linux" / "README.md").read_text(encoding="utf-8")

    card = open_card(page)

    assert card.locator("pre.line").inner_text().strip() in guide


# ============================================================================================================================== what each failure says


def test_an_update_that_did_not_happen_says_why_with_what_the_program_said_and_can_be_tried_again(page, live, updater: Updater) -> None:
    updater.say(
        "refused", message="What version 0.24.0 needs could not be got (is there a connection?). Nothing was changed.", finished=time.time() - 20,
        detail=["ERROR: Could not find a version that satisfies the requirement soxr>=0.5", "ERROR: No matching distribution found for soxr>=0.5"], notes=[],
    )
    card = open_card(page)

    expect(card).to_contain_text("The update did not happen.")
    expect(card).to_contain_text("What version 0.24.0 needs could not be got (is there a connection?). Nothing was changed.")
    expect(card).to_contain_text("ERROR: No matching distribution found for soxr>=0.5")
    expect(card.get_by_role("alert")).to_be_visible()
    expect(card).to_contain_text("Version 0.24.0 is available (this server has 0.23.0).")

    card.get_by_role("button", name="Update to 0.24.0").click()

    expect(card).to_contain_text("Asked the server to update to 0.24.0. Waiting for the updater to start…")
    assert updater.request_file.read_bytes() == b"v0.24.0\n"
    assert "The update did not happen." not in card.inner_text()  # (what the last one said is not what this one says)

    updater.request_file.unlink()  # (the updater has taken the request, and has not said a word yet: what it said of the update before is not an answer to this one)
    expect(card).to_contain_text("Asked the server to update to 0.24.0. The updater is starting…")
    assert "The update did not happen." not in card.inner_text()


def test_an_update_that_did_not_work_says_the_old_version_was_put_back_and_what_the_server_wrote(page, live, updater: Updater) -> None:
    updater.say(
        "rolled-back", message="Version 0.24.0 did not work, so version 0.23.0 was put back with the database as it was. The server did not answer as version 0.24.0 within 120 seconds (no answer).",
        finished=time.time() - 60, detail=["Cannot start the server: [server] port must be a whole number"], notes=[],
    )
    card = open_card(page)

    expect(card).to_contain_text("The update did not work, and the old version was put back.")
    expect(card).to_contain_text("Version 0.24.0 did not work, so version 0.23.0 was put back with the database as it was.")
    expect(card).to_contain_text("Cannot start the server: [server] port must be a whole number")


def test_an_update_that_left_the_server_broken_says_so_and_where_to_look(page, live, updater: Updater) -> None:
    updater.say("broken", message="Version 0.24.0 did not work. The previous version was put back, and it does not answer. Use a terminal (the guide, When something is wrong).", finished=time.time() - 60, detail=[], notes=[])
    card = open_card(page)

    expect(card).to_contain_text("The update failed, and the server may not be running.")
    expect(card).to_contain_text("Use a terminal (the guide, When something is wrong).")


def test_an_updater_that_has_gone_quiet_is_said_to_have_and_the_card_does_not_go_on_asking_every_two_seconds(page, live, updater: Updater) -> None:
    updater.say("running", step_number=7, steps=8, step="Installing version 0.24.0", updated=time.time() - 4000)
    seen: list[str] = []
    page.on("request", lambda request: seen.append(request.url) if request.url.endswith("/api/system/update") else None)

    card = open_card(page)

    expect(card).to_contain_text("The updater has said nothing for a long time.")
    expect(card).to_contain_text("The last thing it said: Installing version 0.24.0.")
    page.wait_for_timeout(5000)
    assert len(seen) <= 2, seen  # (the look when the page opened, and no more: nothing is going on that is worth looking at)


def test_a_request_that_the_updater_does_not_take_says_so_after_half_a_minute_and_can_be_taken_back(page, live, updater: Updater) -> None:
    card = open_card(page)
    card.get_by_role("button", name="Update to 0.24.0").click()
    expect(card).to_contain_text("Asked the server to update to 0.24.0. Waiting for the updater to start…")
    request = updater.request_file
    os.utime(request, (time.time() - 60, time.time() - 60))  # (it has waited a minute, and nothing has taken it)

    expect(card).to_contain_text("The updater has not started.")
    expect(card).to_contain_text("systemctl status musictoolkit-update.path")
    card.get_by_role("button", name="Take the request back").click()
    expect(card).to_contain_text("Version 0.24.0 is available (this server has 0.23.0).")
    assert not request.exists()
    assert "The updater is starting" not in card.inner_text() and "has not said anything" not in card.inner_text()  # (a request that was taken back is not waited for)


# ============================================================================================================================== when the app is busy, and when GitHub is not there


def test_the_button_is_off_while_a_job_is_running_and_says_why_and_comes_back_when_it_is_done(page, live, updater: Updater) -> None:
    release, started = threading.Event(), threading.Event()

    def long(handle) -> dict:  # noqa: ANN001
        started.set()
        release.wait(30)
        return {}

    job = live.ctx.jobs.submit("scan", "Refreshing library", long)
    assert started.wait(10)
    try:
        card = open_card(page)
        expect(card.get_by_role("button", name="Update to 0.24.0")).to_be_disabled()
        expect(card).to_contain_text("“Refreshing library” is still running, and an update would cut it off.")
    finally:
        release.set()
        live.ctx.jobs.wait(job.id, timeout=30)

    card.get_by_role("button", name="Check for updates").click()  # (the page looks again when asked)
    expect(card.get_by_role("button", name="Update to 0.24.0")).to_be_enabled()
    assert api(page, "/system/update")["busy"] is None


def test_a_look_that_fails_says_why_and_the_button_asks_again(page, live, tmp_path: Path) -> None:
    updater = Updater(live, tmp_path, release=CheckError("GitHub is busy right now. Try again in a little while."))
    card = open_card(page)

    expect(card).to_contain_text("Could not look for a new version.")
    expect(card).to_contain_text("GitHub is busy right now. Try again in a little while.")
    updater.release = Release("v0.24.0", "0.24.0", days_ago(2))
    updater.updates._looked -= 100  # (the second asking is not made twice in twenty seconds: this is later)
    card.get_by_role("button", name="Check for updates").click()

    expect(card).to_contain_text("Version 0.24.0 is available (this server has 0.23.0).")


def test_a_server_that_has_the_latest_version_says_so(page, live, tmp_path: Path) -> None:
    Updater(live, tmp_path, release=Release("v0.23.0", "0.23.0", days_ago(9)))
    card = open_card(page)

    expect(card).to_contain_text("This server has the latest version (0.23.0).")
    assert card.get_by_role("button", name="Update to 0.23.0").count() == 0
    expect(card.get_by_role("button", name="Check for updates")).to_be_enabled()


def test_a_look_that_is_answered_after_the_page_has_gone_to_another_view_is_dropped_without_a_sound_and_the_card_is_whole_when_it_comes_back(page, live, updater: Updater) -> None:
    held: list = []
    page.route("**/api/system/update", lambda route: held.append(route))  # (the server's answer is kept back)
    page.evaluate("location.hash = '#/settings'")
    for _ in range(100):
        if held:
            break
        page.wait_for_timeout(100)
    assert held, "the card did not ask"

    page.evaluate("location.hash = '#/songs'")  # (the card is gone from the page)
    expect(page.get_by_role("heading", name="Update this server")).to_have_count(0)
    held[0].continue_()  # (and now the answer comes: the page's own checks for a console error or an uncaught one are what this is for)
    page.wait_for_timeout(500)
    page.unroute("**/api/system/update")

    card = open_card(page)
    expect(card).to_contain_text("Version 0.24.0 is available (this server has 0.23.0).")


def test_pressing_the_button_for_a_version_that_is_no_longer_the_latest_is_refused_and_the_card_shows_the_new_one(page, live, updater: Updater) -> None:
    page.allowed_statuses.add(409)
    card = open_card(page)
    expect(card).to_contain_text("Version 0.24.0 is available")
    updater.release = Release("v0.25.0", "0.25.0", days_ago(0.1))
    updater.updates._looked -= 4000  # (an hour has gone by)
    updater.updates.look()  # (and the server looks again, as it does when the page asks)

    card.get_by_role("button", name="Update to 0.24.0").click()

    expect(page.locator(".toast")).to_contain_text("The latest version is now 0.25.0, which is not the one that was shown")
    expect(card).to_contain_text("Version 0.25.0 is available")
    assert not updater.request_file.exists()


# ============================================================================================================================== where it is not


def test_the_desktop_app_has_no_such_card_because_it_updates_itself(browser, live, tmp_path: Path) -> None:
    Updater(live, tmp_path)
    from tests.e2e.conftest import signed_in_page

    generator = signed_in_page(browser, live, SHELL % {"opened": "[]", "tray": "true"})
    page = next(generator)
    try:
        with page.expect_response(lambda response: response.url.endswith("/api/system/update")):  # (the card asks, and is told that there is an update: and is still not shown)
            page.evaluate("location.hash = '#/settings'")
        expect(page.get_by_role("heading", name="Window and tray")).to_be_visible()
        page.wait_for_timeout(500)
        assert page.get_by_role("heading", name="Update this server").count() == 0
    finally:
        for _ in generator:
            pass


# ============================================================================================================================== a phone, and the themes


LONG = "ERROR: " + "a-very-long-path/" * 12 + "and-a-file-name-that-does-not-break-anywhere.whl"


def at_a_phones_width(phone, live, tmp_path: Path, state: str) -> None:
    updater = Updater(live, tmp_path, installed=state != "none")
    if state == "rolled":
        updater.say("rolled-back", message="Version 0.24.0 did not work, so version 0.23.0 was put back with the database as it was. " + LONG, finished=time.time() - 60, detail=[LONG, LONG], notes=[LONG])
    elif state == "running":
        updater.say("running", step_number=7, steps=8, step="Installing version 0.24.0")
    phone.evaluate("location.hash = '#/settings'")
    expect(card_of(phone)).to_be_visible()
    expect(card_of(phone)).to_contain_text({"none": "cannot update itself", "available": "is available", "running": "step 7 of 8", "rolled": "put back"}[state])
    settled(phone)


@pytest.mark.parametrize("state", ["none", "available", "running", "rolled"])
def test_the_card_does_not_run_over_the_edge_of_a_phone(phone, live, tmp_path: Path, state: str) -> None:
    at_a_phones_width(phone, live, tmp_path, state)

    box = card_of(phone).bounding_box()
    assert box is not None
    assert phone.evaluate("document.documentElement.scrollWidth <= window.innerWidth + 1"), f"the page is wider than the phone with the card in the state {state!r}"
    assert box["x"] >= 0 and box["x"] + box["width"] <= 391
    for text in card_of(phone).locator(".update-line, .update-head").all():
        edge = text.bounding_box()
        assert edge is None or edge["x"] + edge["width"] <= 391, text.inner_text()


@pytest.mark.parametrize("theme", ["dark", "light"])
@pytest.mark.parametrize("state", ["none", "available", "pending", "running", "refused", "rolled-back", "done"])
def test_every_state_of_the_card_passes_axe_in_both_themes(page, live, tmp_path: Path, state: str, theme: str) -> None:
    page.emulate_media(reduced_motion="reduce")
    updater = Updater(live, tmp_path, installed=state != "none")
    if state == "pending":
        updater.updates._write("v0.24.0")
    elif state == "running":
        updater.say("running", step_number=5, steps=8, step="Stopping the server (the music stops here)")
    elif state == "refused":
        updater.say("refused", message="Not enough room on the disk of /opt/musictoolkit: 1,200 MB are needed to update and 300 MB are free. Nothing was changed.", finished=time.time() - 5, detail=["x"], notes=[])
    elif state == "rolled-back":
        updater.say("rolled-back", message="Version 0.24.0 did not work, so version 0.23.0 was put back with the database as it was.", finished=time.time() - 5, detail=["Cannot start"], notes=["a note"])
    elif state == "done":
        updater.now_runs("0.24.0")
        updater.say("done", message="Updated.", finished=time.time() - 5, detail=[], notes=[])
    page.evaluate("(theme) => import('/static/js/state.js').then((s) => s.setTheme(theme))", theme)
    open_card(page)
    settled(page)
    expect(card_of(page).locator(".update-block").first).to_be_visible()

    assert violations(page) == []

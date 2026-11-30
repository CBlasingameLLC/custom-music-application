"""Starting and ending a Jam for real: the guests' app on a port, Funnel pointed at it (a stand-in for the `tailscale` command) and taken away again, in the right order, whatever goes wrong."""

from __future__ import annotations

import socket
import sqlite3
import time
import urllib.error
import urllib.request
from contextlib import contextmanager
from pathlib import Path

import pytest

from musictoolkit.db.connection import connect
from musictoolkit.jam.funnel import FunnelError, Tailscale
from musictoolkit.jam.manager import JamManager
from musictoolkit.jam.store import JamError, JamStore
from tests.test_jam_funnel import STUB, Fake

HOST = "musicpi.tail1234.ts.net"


class Clock:
    def __init__(self) -> None:
        self.now = 1_800_000_000.0

    def __call__(self) -> float:
        return self.now


class Rig:
    def __init__(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, **state) -> None:
        self.fake = Fake(tmp_path, monkeypatch, **state)
        self.path = tmp_path / "library.db"
        connect(self.path).close()
        self.clock = Clock()
        self.marker = tmp_path / "jam-funnel.on"
        self.store = JamStore(clock=self.clock)
        self.manager = JamManager(store=self.store, tailscale=self.fake.tailscale, db=self.db, port=0, funnel_port=8443, marker=self.marker, watch_seconds=0.05)

    @contextmanager
    def db(self):
        conn = sqlite3.connect(self.path)
        conn.row_factory = sqlite3.Row
        try:
            yield conn
        finally:
            conn.close()

    def get(self, port: int, path: str = "/", host: str = HOST) -> tuple[int, str]:
        request = urllib.request.Request(f"http://127.0.0.1:{port}{path}", headers={"Host": host})
        try:
            with urllib.request.urlopen(request, timeout=5) as answer:
                return answer.status, answer.read().decode("utf-8", "replace")
        except urllib.error.HTTPError as error:
            return error.code, error.read().decode("utf-8", "replace")

    def closed(self, port: int) -> bool:
        with socket.socket() as probe:
            probe.settimeout(1)
            return probe.connect_ex(("127.0.0.1", port)) != 0


@pytest.fixture
def rig(tmp_path, monkeypatch):
    made = Rig(tmp_path, monkeypatch)
    yield made
    made.manager.shutdown()


# ------------------------------------------------------------------------------------------- starting


def test_a_jam_brings_up_the_guests_app_points_funnel_at_it_and_says_where_to_go(rig) -> None:
    view = rig.manager.start("ask", "Road trip")
    port = rig.manager._live_port
    assert view["name"] == "Road trip" and view["mode"] == "ask" and view["resumed"] is False
    assert view["url"] == f"https://{HOST}:8443/j/{view['code']}" and len(view["code"]) == 8
    assert rig.fake.calls[-1] == f"funnel --bg --https=8443 http://127.0.0.1:{port}" and rig.fake.state["on"] == [8443]
    status, page = rig.get(port, f"/j/{view['code']}")
    assert status == 200 and "guest.js" in page
    assert rig.get(port, "/", host="evil.example")[0] == 421, "it answers to the name it is published under, and to no other"
    assert rig.marker.exists(), "it is written down that Funnel was turned on"


def test_the_address_has_no_port_when_funnel_is_on_443(rig) -> None:
    rig.manager.funnel_port = 443
    assert rig.manager.start()["url"].startswith(f"https://{HOST}/j/")


def test_starting_a_jam_that_is_running_finds_it_and_changes_nothing(rig) -> None:
    first = rig.manager.start()
    again = rig.manager.start("ask", "Another name")
    assert again["resumed"] is True and again["code"] == first["code"] and again["name"] == first["name"]
    assert len([c for c in rig.fake.calls if c.startswith("funnel") and not c.endswith("off")]) == 1


def test_a_name_that_is_given_is_used_without_asking_tailscale_for_one(tmp_path, monkeypatch) -> None:
    rig = Rig(tmp_path, monkeypatch)
    rig.manager.public_name = "named.example.ts.net"
    try:
        assert rig.manager.start()["url"].startswith("https://named.example.ts.net:8443/")
        assert "status --json" not in rig.fake.calls
    finally:
        rig.manager.shutdown()


# ------------------------------------------------------------------------------------------- when it cannot be started


@pytest.mark.parametrize("mode, reason", [("not_enabled", "not_enabled"), ("denied", "operator"), ("no_https", "no_https"), ("fail", "failed")])
def test_a_funnel_that_will_not_turn_on_leaves_nothing_behind(rig, mode, reason) -> None:
    rig.fake.set(mode=mode)
    with pytest.raises(FunnelError) as caught:
        rig.manager.start()
    assert caught.value.reason == reason
    assert rig.store.active() is None and rig.manager._gateway is None and not rig.marker.exists() and rig.fake.state["on"] == []
    assert rig.manager.view() is None and rig.manager.allowed_hosts() == set()


def test_a_guests_app_that_was_started_is_stopped_again_when_funnel_will_not_turn_on(rig) -> None:
    rig.fake.set(mode="denied")
    ports = []
    original = rig.fake.tailscale.enable

    def watching(port, funnel_port):
        ports.append(port)
        original(port, funnel_port)

    rig.fake.tailscale.enable = watching
    with pytest.raises(FunnelError):
        rig.manager.start()
    assert len(ports) == 1 and rig.closed(ports[0]), "the page that was brought up is gone"


def test_a_tailscale_that_is_not_running_or_has_no_name_says_so_before_anything_is_brought_up(rig) -> None:
    rig.fake.set(status_fails=True)
    with pytest.raises(FunnelError) as caught:
        rig.manager.start()
    assert caught.value.reason == "not_running" and rig.manager._gateway is None
    rig.fake.set(status_fails=False, dns="")
    with pytest.raises(FunnelError) as named:
        rig.manager.start()
    assert named.value.reason == "no_https" and named.value.url == "https://login.tailscale.com/admin/dns" and rig.fake.state["on"] == []


def test_a_port_that_is_in_use_is_said_and_funnel_is_never_asked_to_publish_it(tmp_path, monkeypatch) -> None:
    rig = Rig(tmp_path, monkeypatch)
    with socket.socket() as taken:
        taken.bind(("127.0.0.1", 0))
        taken.listen(1)
        rig.manager.port = taken.getsockname()[1]
        with pytest.raises(FunnelError) as caught:
            rig.manager.start()
    assert caught.value.reason == "port_busy" and "[jam] port" in caught.value.fix
    assert not [c for c in rig.fake.calls if c.startswith("funnel")]


# ------------------------------------------------------------------------------------------- ending


def test_ending_a_jam_lets_every_guest_go_turns_funnel_off_and_closes_the_page(rig) -> None:
    view = rig.manager.start()
    port = rig.manager._live_port
    guest = rig.store.join(view["code"], "Mia")
    answer = rig.manager.end()
    assert answer == {"ended": True, "warning": None}
    assert rig.store.active() is None and rig.fake.state["on"] == [] and rig.fake.calls[-1].endswith(" off") and not rig.marker.exists()
    assert rig.closed(port) and rig.manager.view() is None
    with pytest.raises(JamError) as late:
        rig.store.guest(view["code"], guest[2])
    assert late.value.reason == "ended"
    assert rig.manager.end() == {"ended": True, "warning": None}, "ending a Jam that has ended is nothing"


def test_a_funnel_that_will_not_turn_off_is_said_but_the_jam_is_over_and_the_page_is_closed_all_the_same(rig) -> None:
    rig.manager.start()
    port = rig.manager._live_port
    rig.fake.set(off="fail")
    answer = rig.manager.end()
    assert answer["ended"] is True and answer["warning"]["reason"] == "still_on" and "tailscale funnel --https=8443 off" in answer["warning"]["fix"]
    assert rig.store.active() is None and rig.closed(port), "nobody can do anything more, whatever Funnel is still pointing at"
    assert rig.marker.exists(), "it stays written down that Funnel may still be on, so that the next start turns it off"


def test_a_jam_that_nobody_ended_is_taken_down_by_itself_when_its_time_is_up(rig) -> None:
    rig.manager.start()
    port = rig.manager._live_port
    rig.clock.now += 12 * 3600 + 1
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline and not (rig.closed(port) and rig.fake.state["on"] == []):
        time.sleep(0.05)
    assert rig.closed(port) and rig.fake.state["on"] == [] and not rig.marker.exists() and rig.manager.view() is None


def test_stopping_the_program_ends_a_jam_that_is_running_and_does_nothing_when_there_is_none(rig) -> None:
    rig.manager.shutdown()
    assert rig.fake.calls == []
    rig.manager.start()
    port = rig.manager._live_port
    rig.manager.shutdown()
    assert rig.store.active() is None and rig.closed(port) and rig.fake.state["on"] == []


# ------------------------------------------------------------------------------------------- trying it, and what an earlier run left


def test_trying_a_jam_does_everything_but_make_one_and_leaves_nothing(rig) -> None:
    answer = rig.manager.try_it()
    assert answer["ok"] is True and answer["warning"] is None and rig.store.active() is None
    assert [c for c in rig.fake.calls if c.startswith("funnel")][0].startswith("funnel --bg --https=8443 http://127.0.0.1:")
    assert rig.fake.state["on"] == [] and not rig.marker.exists() and rig.closed(answer["port"])


def test_trying_a_jam_that_cannot_start_says_why_in_the_answer(rig) -> None:
    rig.fake.set(mode="denied")
    answer = rig.manager.try_it()
    assert answer["ok"] is False and answer["error"]["reason"] == "operator" and "sudo tailscale set --operator=" in answer["error"]["fix"]
    rig.fake.set(mode="ok", off="fail")
    warned = rig.manager.try_it()
    assert warned["ok"] is False and warned["warning"]["reason"] == "still_on"


def test_trying_is_not_done_while_a_jam_is_running(rig) -> None:
    rig.manager.start()
    with pytest.raises(JamError) as caught:
        rig.manager.try_it()
    assert caught.value.status == 409 and caught.value.reason == "running"


def test_a_funnel_that_an_earlier_run_left_on_is_turned_off_when_the_program_starts(rig) -> None:
    rig.marker.write_text("left on", encoding="utf-8")
    rig.fake.set(on=[8443])
    assert rig.manager.reconcile() is True
    assert rig.fake.state["on"] == [] and not rig.marker.exists()


def test_nothing_is_touched_at_the_start_when_nothing_was_left(rig) -> None:
    assert rig.manager.reconcile() is False and rig.fake.calls == []


def test_a_funnel_that_cannot_be_turned_off_at_the_start_stays_written_down(rig) -> None:
    rig.marker.write_text("left on", encoding="utf-8")
    rig.fake.set(on=[8443], off="fail")
    assert rig.manager.reconcile() is True and rig.marker.exists() and rig.fake.state["on"] == [8443]


def test_a_manager_without_a_marker_file_still_works(tmp_path, monkeypatch) -> None:
    rig = Rig(tmp_path, monkeypatch)
    rig.manager.marker = None
    try:
        rig.manager.start()
        assert rig.manager.reconcile() is False
    finally:
        rig.manager.shutdown()


def test_the_status_for_settings_lists_what_is_known_and_whether_a_jam_runs(rig) -> None:
    before = rig.manager.status()
    assert before["available"] is True and before["running"] is False and before["funnel_port"] == 8443
    assert [c["id"] for c in before["checks"]] == ["installed", "running", "name", "funnel", "port", "operator"]
    rig.manager.start()
    assert rig.manager.status()["running"] is True


# ------------------------------------------------------------------------------------------- order, and what is left behind


def test_a_jam_that_cannot_be_made_after_funnel_is_on_takes_funnel_and_the_page_down_again(rig) -> None:
    with pytest.raises(JamError) as refusal:
        rig.manager.start("loud")  # (a mode there is not: the store says no, and the page is up by then)
    assert refusal.value.status == 422
    assert rig.fake.state["on"] == [] and not rig.marker.exists() and rig.closed(rig.manager._live_port) and rig.manager.view() is None
    assert rig.manager.start("auto")["code"], "and the next start is not in the way of it"


def test_funnel_is_turned_off_only_after_the_jam_is_gone_so_that_no_guest_can_do_anything_in_between(rig) -> None:
    seen = []
    turn_off = rig.manager.tailscale.disable

    def watching(port, funnel_port):
        seen.append(rig.store.active())
        return turn_off(port, funnel_port)

    rig.manager.tailscale.disable = watching
    rig.manager.start("auto")
    rig.manager.end()
    assert seen == [None]


def test_a_server_that_stops_after_a_jam_ran_out_takes_down_what_it_left(tmp_path, monkeypatch) -> None:
    rig = Rig(tmp_path, monkeypatch)
    rig.manager.watch_seconds = 1000  # (nobody has noticed yet)
    rig.manager.start("auto")
    port = rig.manager._live_port
    rig.clock.now += 13 * 3600
    assert rig.store.active() is None and rig.fake.state["on"] == [8443] and not rig.closed(port)
    rig.manager.shutdown()
    assert rig.fake.state["on"] == [] and rig.closed(port) and not rig.marker.exists()

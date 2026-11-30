"""Turning Funnel on for the guests' page and off again, against a stand-in for the `tailscale` command (tests/fake_tailscale.py): what is run, what a person is told when it will not work."""

from __future__ import annotations

import getpass
import json
import os
import sys
from pathlib import Path

import pytest

from musictoolkit.jam import funnel
from musictoolkit.jam.funnel import FunnelError, Tailscale

STUB = Path(__file__).with_name("fake_tailscale.py")
CAPS = {"https": None, "funnel": None, "https://tailscale.com/cap/funnel-ports?ports=443,8443,10000": None}  # (what a node that may use Funnel is said to be able to do: tailcfg/nodecap in Tailscale's source)


class Fake:
    """The stand-in, with its state in a file the test can change and its log in another."""

    def __init__(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, **state) -> None:
        self.state_path = tmp_path / "tailscale-state.json"
        self.log_path = tmp_path / "tailscale-log.txt"
        self.state_path.write_text(json.dumps({"backend": "Running", "dns": "musicpi.tail1234.ts.net.", "mode": "ok", "on": [], **state}), encoding="utf-8")
        self.log_path.write_text("", encoding="utf-8")
        monkeypatch.setenv("FAKE_TAILSCALE_STATE", str(self.state_path))
        monkeypatch.setenv("FAKE_TAILSCALE_LOG", str(self.log_path))
        self.tailscale = Tailscale([sys.executable, str(STUB)])

    def set(self, **state) -> None:
        self.state_path.write_text(json.dumps({**json.loads(self.state_path.read_text(encoding="utf-8")), **state}), encoding="utf-8")

    @property
    def state(self) -> dict:
        return json.loads(self.state_path.read_text(encoding="utf-8"))

    @property
    def calls(self) -> list[str]:
        return [line for line in self.log_path.read_text(encoding="utf-8").splitlines() if line]


@pytest.fixture
def fake(tmp_path, monkeypatch) -> Fake:
    return Fake(tmp_path, monkeypatch)


def refused(reason: str):
    """`with refused("operator") as why:` the block must raise a FunnelError for that reason."""
    class Check:
        error: FunnelError

        def __enter__(self):
            return self

        def __exit__(self, kind, error, trace):
            assert kind is FunnelError, f"expected a refusal, got {kind}: {error}"
            assert error.reason == reason, (error.reason, error.message)
            self.error = error
            return True

    return Check()


# ------------------------------------------------------------------------------------------- turning it on and off


def test_funnel_is_turned_on_with_the_command_the_documentation_gives(fake) -> None:
    fake.tailscale.enable(8765, 8443)
    assert fake.calls == ["funnel --bg --https=8443 http://127.0.0.1:8765"]
    assert fake.state["on"] == [8443]


def test_funnel_is_turned_off_with_the_same_command_and_off_on_the_end(fake) -> None:
    fake.tailscale.enable(8765, 8443)
    fake.tailscale.disable(8765, 8443)
    assert fake.calls[-1] == "funnel --bg --https=8443 http://127.0.0.1:8765 off" and fake.state["on"] == []


def test_off_is_tried_without_the_address_when_the_command_with_it_is_refused(fake) -> None:
    fake.set(off="needs_short")
    fake.tailscale.enable(8765, 8443)
    fake.tailscale.disable(8765, 8443)
    assert fake.calls[-2:] == ["funnel --bg --https=8443 http://127.0.0.1:8765 off", "funnel --https=8443 off"] and fake.state["on"] == []


def test_off_that_only_the_full_command_takes_is_done_with_the_first_try(fake) -> None:
    fake.set(off="needs_full")
    fake.tailscale.enable(8765, 8443)
    fake.tailscale.disable(8765, 8443)
    assert len([c for c in fake.calls if c.endswith(" off")]) == 1 and fake.state["on"] == []


def test_a_funnel_that_will_not_go_off_says_what_to_run_on_the_server(fake) -> None:
    fake.set(off="fail")
    fake.tailscale.enable(8765, 8443)
    with refused("still_on") as why:
        fake.tailscale.disable(8765, 8443)
    assert "tailscale funnel --https=8443 off" in why.error.fix and fake.state["on"] == [8443]


def test_only_the_ports_funnel_can_listen_on_are_used(fake) -> None:
    for port in (443, 8443, 10000):
        fake.tailscale.enable(8765, port)
    assert fake.state["on"] == [443, 8443, 10000]
    with refused("port") as why:
        fake.tailscale.enable(8765, 9000)
    assert "9000" in why.error.message and len(fake.calls) == 3, "nothing was run for a port that cannot be used"


# ------------------------------------------------------------------------------------------- when it will not work


def test_a_server_that_funnel_has_not_been_approved_for_says_where_to_approve_it(fake) -> None:
    fake.set(mode="not_enabled")
    with refused("not_enabled") as why:
        fake.tailscale.enable(8765, 8443)
    assert why.error.url == "https://login.tailscale.com/f/funnel?node=nTESTNODE1CNTRL" and "approve" in why.error.fix.lower() and fake.state["on"] == []


def test_a_command_that_waits_to_be_approved_is_let_go_of_and_what_it_printed_is_still_used(fake) -> None:
    fake.set(mode="hang")
    slow = Tailscale([sys.executable, str(STUB)], timeout=1.5)
    with refused("not_enabled") as why:
        slow.enable(8765, 8443)
    assert why.error.url.startswith("https://login.tailscale.com/f/funnel")


def test_an_app_that_is_not_the_operator_is_told_the_one_command_to_run_once(fake) -> None:
    fake.set(mode="denied")
    with refused("operator") as why:
        fake.tailscale.enable(8765, 8443)
    assert why.error.fix == f"Run this once on the server: sudo tailscale set --operator={getpass.getuser()}"


def test_a_tailnet_without_https_says_where_to_turn_it_on(fake) -> None:
    fake.set(mode="no_https")
    with refused("no_https") as why:
        fake.tailscale.enable(8765, 8443)
    assert why.error.url == "https://login.tailscale.com/admin/dns"


def test_anything_else_is_passed_on_as_it_was_said(fake) -> None:
    fake.set(mode="fail")
    with refused("failed") as why:
        fake.tailscale.enable(8765, 8443)
    assert why.error.message == "something went wrong"


def test_a_computer_without_tailscale_says_so_and_where_to_get_it(tmp_path) -> None:
    missing = Tailscale([str(tmp_path / "no-such-tailscale")])
    assert missing.installed() is None
    with refused("missing") as why:
        missing.enable(8765, 8443)
    assert why.error.url == "https://tailscale.com/download"


def test_what_is_explained_does_not_confuse_an_address_in_a_refusal_with_one_to_approve_at() -> None:
    for said in ("Access denied: serve config denied. See https://tailscale.com/kb/1224/ for the operator flag",
                 "Access denied: funnel is not enabled for you. To enable, visit https://tailscale.com/kb/1223/ and approve it",
                 "Permission denied: Funnel (approve at https://login.tailscale.com/f/funnel?node=nX)"):
        error = funnel._explain(said, 1)
        assert error.reason == "operator" and error.url == "", said


@pytest.mark.parametrize("mode, reason, url, said", [
    ("https_off", "no_https", "https://login.tailscale.com/admin/dns", "HTTPS is not turned on for this tailnet"),
    ("no_funnel_attribute", "not_enabled", "https://tailscale.com/s/no-funnel", "Funnel has not been approved for this server yet"),
    ("port_not_allowed", "port", "", "port 8443 is not allowed for funnel; allowed ports are: [443 10000]"),
    ("shields_up", "shields_up", "", "Tailscale's shields-up is on, and it does not allow Funnel"),
    ("taken", "port_taken", "", "Something else is already published on that port of this server"),
    ("busy", "busy", "", "Tailscale was busy with something else"),
    ("operator_real", "operator", "", "The app is not allowed to change Tailscale's settings"),
])
def test_what_tailscales_own_source_says_when_it_will_not_is_said_in_words_that_say_what_to_do(fake, mode, reason, url, said) -> None:
    fake.set(mode=mode)
    with refused(reason) as why:
        fake.tailscale.enable(8765, 8443)
    assert why.error.message == said and why.error.url == url and why.error.fix and fake.state["on"] == []


def test_the_fix_for_each_of_those_says_where_to_look_or_what_to_run(fake) -> None:
    fixes = {}
    for mode in ("port_not_allowed", "shields_up", "taken", "busy", "operator_real"):
        fake.set(mode=mode)
        try:
            fake.tailscale.enable(8765, 8443)
        except FunnelError as error:
            fixes[mode] = error.fix
    assert fixes["port_not_allowed"] == "Set [jam] funnel_port in config.toml to a port this server is allowed to use (Settings, Jam, lists them)"
    assert fixes["shields_up"] == "On the server, run: sudo tailscale set --shields-up=false"
    assert fixes["taken"] == "See what with `tailscale serve status`, or set [jam] funnel_port in config.toml to another port"
    assert fixes["busy"] == "Try again in a moment"
    assert fixes["operator_real"] == f"Run this once on the server: sudo tailscale set --operator={getpass.getuser()}"


@pytest.mark.parametrize("said, reason", [
    ("Funnel is not enabled on your tailnet.\nTo enable, visit:\n\n         https://login.tailscale.com/f/funnel?node=nABC", "not_enabled"),
    ("Funnel not available; HTTPS must be enabled. See https://tailscale.com/s/https.", "no_https"),
    ("Funnel not available; \"funnel\" node attribute not set. See https://tailscale.com/s/no-funnel.", "not_enabled"),
    ("Access denied: serve config denied\n\nUse 'sudo tailscale funnel 8443'.\nTo not require root, use 'sudo tailscale set --operator=$USER' once.", "operator"),
    ("failed to connect to local Tailscale service; is Tailscale running? Tailscale is not running", "not_running"),
    ("Tailscale is logged out", "not_running"),
    ("state: NeedsLogin", "not_running"),
    ("the backend is Stopped", "not_running"),
    ("HTTPS is not enabled for your tailnet; certificates cannot be provisioned", "no_https"),
    ("the HTTPS certificate for the name could not be provisioned", "no_https"),
    ("could not get a certificate for the name", "failed"),
    ("Unable to turn on Funnel while shields up is enabled", "shields_up"),
    ("cannot serve web; already serving TCP", "port_taken"),
    ("want to serve \"a\", but port 8443 is already serving \"b\"", "port_taken"),
    ("Access denied", "operator"),
    ("permission denied", "operator"),
    ("To not require root, use set --operator=$USER once", "operator"),
    ("Run this command with sudo.", "operator"),
    ("Serving a path or Unix socket requires root.", "operator"),
    ("foreground listener already exists for port 8443", "port_taken"),
    ("cannot serve TCP; already serving web on 8443 for musicpi", "port_taken"),
    ("something nobody has seen before", "failed"),
    ("", "failed"),
])
def test_each_thing_tailscale_says_is_told_apart(said, reason) -> None:
    assert funnel._explain(said, 1).reason == reason


def test_a_command_that_did_not_finish_and_said_nothing_to_go_on_is_a_timeout_and_the_words_win_over_it() -> None:
    assert funnel._explain("", None).reason == "timeout" and funnel._explain("", None).fix == "Try again in a moment"
    assert funnel._explain("To enable, visit https://login.tailscale.com/f/funnel?node=nX", None).reason == "not_enabled"
    assert funnel._explain("something nobody has seen before", None).reason == "timeout"


def test_the_message_of_one_that_will_not_say_why_is_its_first_line_and_the_address_loses_its_full_stop() -> None:
    error = funnel._explain("\n\n  first thing it said\nsecond thing", 1)
    assert error.message == "first thing it said" and error.reason == "failed"
    assert funnel._explain("To enable Funnel, visit https://login.tailscale.com/f/funnel?node=nX.", 1).url == "https://login.tailscale.com/f/funnel?node=nX"
    assert funnel._explain("To enable Funnel, visit (https://login.tailscale.com/f/funnel?node=nX)", 1).url == "https://login.tailscale.com/f/funnel?node=nX"


def test_a_funnel_that_is_refused_for_turning_off_says_so_for_the_reason_it_was_refused(fake) -> None:
    fake.tailscale.enable(8765, 8443)
    fake.set(off="denied")
    with refused("operator") as why:
        fake.tailscale.disable(8765, 8443)
    assert why.error.fix == f"Run this once on the server: sudo tailscale set --operator={getpass.getuser()}" and fake.state["on"] == [8443]
    fake.set(off="fail")
    with refused("still_on"):
        fake.tailscale.disable(8765, 8443)


def test_a_funnel_that_cannot_be_turned_off_because_tailscale_is_gone_says_that_and_not_still_on(tmp_path) -> None:
    missing = Tailscale([str(tmp_path / "no-such-tailscale")])
    with refused("missing"):
        missing.disable(8765, 8443)


def test_a_timeout_that_printed_nothing_is_reported_as_one(tmp_path) -> None:
    import subprocess

    def slow(command, **options):
        raise subprocess.TimeoutExpired(command, options["timeout"], output=b"", stderr=None)

    with refused("timeout"):
        Tailscale(["tailscale"], run=slow, timeout=1).enable(8765, 8443)


# ------------------------------------------------------------------------------------------- is the server ready


def by_id(checks) -> dict:
    return {c.id: c for c in checks}


def test_a_server_that_is_set_up_passes_every_check_that_can_be_made_beforehand(fake) -> None:
    fake.set(certs=["musicpi.tail1234.ts.net"], capmap={"funnel": None, "https": None})
    found = by_id(fake.tailscale.checks(8765, 8443))
    assert [c.ok for c in found.values()] == [True, True, True, True, True, found["operator"].ok]
    assert found["name"].detail == "musicpi.tail1234.ts.net" and list(found) == ["installed", "running", "name", "funnel", "port", "operator"]
    assert fake.calls == ["status --json"], "nothing is changed to find this out"


def test_a_tailscale_that_is_not_running_stops_the_checks_there(fake) -> None:
    fake.set(backend="NeedsLogin")
    found = by_id(fake.tailscale.checks(8765, 8443))
    assert found["running"].ok is False and "sign in" in found["running"].fix.lower()
    fake.set(status_fails=True)
    found = by_id(fake.tailscale.checks(8765, 8443))
    assert list(found) == ["installed", "running"] and found["running"].ok is False and "tailscaled" in found["running"].detail


def test_a_missing_command_is_the_only_thing_said(tmp_path) -> None:
    found = by_id(Tailscale([str(tmp_path / "nothing")]).checks(8765, 8443))
    assert list(found) == ["installed"] and found["installed"].ok is False


def test_a_server_with_no_https_name_is_told_to_turn_on_magicdns_and_https(fake) -> None:
    fake.set(dns="")
    assert by_id(fake.tailscale.checks(8765, 8443))["name"].ok is False
    fake.set(dns="musicpi.tail1234.ts.net.", certs=["another.ts.net"])
    found = by_id(fake.tailscale.checks(8765, 8443))["name"]
    assert found.ok is False and found.url == "https://login.tailscale.com/admin/dns"


def test_whether_funnel_is_allowed_is_known_only_when_tailscale_lists_it(fake) -> None:
    assert by_id(fake.tailscale.checks(8765, 8443))["funnel"].ok is None, "no list at all: not known"
    fake.set(capmap={"https": None})
    listed = by_id(fake.tailscale.checks(8765, 8443))["funnel"]
    assert listed.ok is None and "approve" in listed.detail and listed.url.endswith("/admin/acls/file"), "a list without funnel in it: it will ask"
    fake.set(capmap={"https": None, "https://tailscale.com/cap/funnel-ports?ports=443,8443,10000": None})
    assert by_id(fake.tailscale.checks(8765, 8443))["funnel"].ok is None, "the list of ports is not the permission itself"
    fake.set(capmap=CAPS)
    assert by_id(fake.tailscale.checks(8765, 8443))["funnel"].ok is True
    fake.set(capmap=None, capabilities=None)


def test_a_port_funnel_cannot_use_fails_its_check(fake) -> None:
    assert by_id(fake.tailscale.checks(8765, 9000))["port"].ok is False


@pytest.mark.skipif(not hasattr(os, "geteuid"), reason="no user ids here")
def test_an_app_that_is_not_root_is_told_what_to_do_if_a_jam_says_it_is_not_allowed(fake, monkeypatch) -> None:
    monkeypatch.setattr(os, "geteuid", lambda: 1000)
    check = by_id(fake.tailscale.checks(8765, 8443))["operator"]
    assert check.ok is None and f"sudo tailscale set --operator={getpass.getuser()}" in check.fix
    monkeypatch.setattr(os, "geteuid", lambda: 0)
    assert by_id(fake.tailscale.checks(8765, 8443))["operator"].ok is True


def test_an_answer_that_cannot_be_read_is_an_error_and_not_a_crash(tmp_path) -> None:
    def broken(command, **_):
        class Done:
            returncode, stdout, stderr = 0, "not json", ""

        return Done()

    with refused("failed"):
        Tailscale(["tailscale"], run=broken).status()


# ------------------------------------------------------------------------------------------- what the node is said to be able to do


def test_a_server_whose_tailnet_has_no_https_is_told_to_turn_it_on_even_if_it_has_a_name(fake) -> None:
    fake.set(capmap={"funnel": None}, certs=None)
    found = by_id(fake.tailscale.checks(8765, 8443))["name"]
    assert found.ok is False and found.url == "https://login.tailscale.com/admin/dns" and found.detail == "musicpi.tail1234.ts.net"
    fake.set(capmap={"https": None, "funnel": None})
    assert by_id(fake.tailscale.checks(8765, 8443))["name"].ok is True
    fake.set(capmap=None)
    assert by_id(fake.tailscale.checks(8765, 8443))["name"].ok is True, "a status that lists nothing says nothing against it"


@pytest.mark.parametrize("attribute, port, ok, listed", [
    ("https://tailscale.com/cap/funnel-ports?ports=443,8443,10000", 8443, True, "443, 8443, 10000"),
    ("https://tailscale.com/cap/funnel-ports?ports=443", 8443, False, "443"),
    ("https://tailscale.com/cap/funnel-ports?ports=8080-8082,10000", 8081, True, "8080, 8081, 8082, 10000"),
    ("https://tailscale.com/cap/funnel-ports?ports=8080-8082,10000", 9000, False, "8080, 8081, 8082, 10000"),
    ("https://tailscale.com/cap/funnel-ports?ports=8080-8082,10000", 10000, True, "8080, 8081, 8082, 10000"),
    ("https://tailscale.com/cap/funnel-ports?ports=", 8443, True, "443, 8443, 10000"),
    ("https://tailscale.com/cap/funnel-ports?ports=x,5-y,,-", 8443, True, "443, 8443, 10000"),
    ("https://tailscale.com/cap/funnel-ports", 8443, True, "443, 8443, 10000"),
    ("https://tailscale.com/cap/funnel-portsX?ports=443", 8443, True, "443, 8443, 10000"),
])
def test_the_ports_a_server_may_use_are_read_from_the_attribute_that_lists_them_and_the_usual_three_are_taken_where_none_is_listed(fake, attribute, port, ok, listed) -> None:
    fake.set(capmap={"https": None, "funnel": None, attribute: None})
    found = by_id(fake.tailscale.checks(8765, port))["port"]
    assert found.ok is ok and found.detail.startswith(listed) and (found.fix == "" if ok else "Set [jam] funnel_port in config.toml to one of those")
    assert found.label == f"Funnel port {port} is one this server can use"


def test_the_older_list_of_what_a_node_may_do_is_read_as_well_as_the_newer_map(fake) -> None:
    fake.set(capmap=None, capabilities=["https", "funnel"])
    found = by_id(fake.tailscale.checks(8765, 8443))
    assert found["funnel"].ok is True and found["name"].ok is True


def test_a_node_with_no_attributes_in_its_status_is_not_said_to_lack_any(fake) -> None:
    found = by_id(fake.tailscale.checks(8765, 8443))
    assert found["funnel"].ok is None and found["funnel"].detail == "Known when a Jam is started" and found["name"].ok is True and found["port"].ok is True

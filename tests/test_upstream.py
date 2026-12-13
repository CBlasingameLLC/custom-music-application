"""Joining another server as a speaker: the desktop app passes its reports on to the Pi and does what the Pi's remotes
ask. Two real apps: one stands for the Pi (with a token), the other for the desktop app; the desktop app's requests to
the Pi go to the Pi's app in this process instead of over a network."""

from __future__ import annotations

from types import SimpleNamespace
from urllib.parse import urlsplit

import pytest
import requests

from musictoolkit.config import RemoteConfig
from musictoolkit.web import upstream as upstream_module
from musictoolkit.web.upstream import PAUSE_AFTER_FAILURE, Upstream, server_address
from tests.conftest import build_web

PI = "https://pi.example.ts.net"
TOKEN = "pi-token-for-tests"
A = "desk-speaker-0001"


class Clock:
    def __init__(self) -> None:
        self.now = 500.0

    def __call__(self) -> float:
        return self.now


class ToPi:
    """Stands in for requests.Session: sends the request to the Pi's app, or fails like a network would."""

    def __init__(self, pi_client) -> None:
        self.pi = pi_client
        self.trust_env = True
        self.down = False
        self.sent: list[tuple[str, str, dict]] = []

    def request(self, method, url, json=None, timeout=None, allow_redirects=True, headers=None):
        parts = urlsplit(url)
        self.sent.append((method, url, dict(headers or {})))
        assert timeout == upstream_module.TIMEOUT and allow_redirects is False
        if self.down or f"{parts.scheme}://{parts.netloc}" != PI:
            raise requests.ConnectionError("no route to host")
        return self.pi.request(method, parts.path, json=json, headers=headers)


@pytest.fixture
def two(tmp_path, music_dir):
    """The Pi (signed in only with its token) and the desktop app, joined to it."""
    pi = build_web(tmp_path / "pi", None, token=TOKEN)
    desk = build_web(tmp_path / "desk", None)
    link = ToPi(pi.client)
    clock = Clock()
    desk.ctx.upstream = Upstream(lambda: desk.ctx.config.remote, clock=clock, session=link)
    desk.ctx.config.remote.server, desk.ctx.config.remote.token = PI, TOKEN
    return SimpleNamespace(pi=pi, desk=desk, link=link, clock=clock)


def report(client, speaker_id=A, controllable=True, **state):
    return client.put(f"/api/remote/speakers/{speaker_id}", json={"name": "Desk", "kind": "desktop-app", "controllable": controllable, "state": {"playing": True, **state}})


def pi_speakers(pi):
    return pi.client.get("/api/remote/speakers", headers={"X-MTK-Token": TOKEN}).json()["items"]


def command_on_pi(pi, speaker_id=A, **body):
    return pi.client.post(f"/api/remote/speakers/{speaker_id}/commands", json=body, headers={"X-MTK-Token": TOKEN})


# ------------------------------------------------------------------------------------------- the address


@pytest.mark.parametrize(("typed", "kept"), [
    ("https://pi.example.ts.net", "https://pi.example.ts.net"), ("https://pi.example.ts.net/", "https://pi.example.ts.net"),
    ("  pi.example.ts.net  ", "https://pi.example.ts.net"), ("http://100.64.1.2:8000", "http://100.64.1.2:8000"),
    ("http://[fd7a:115c::1]:8000/", "http://[fd7a:115c::1]:8000"), ("", ""), ("   ", ""),
])
def test_an_address_is_kept_as_scheme_and_host(typed, kept) -> None:
    assert server_address(typed) == kept


@pytest.mark.parametrize("typed", ["ftp://pi", "https://user:pw@pi", "https://pi/api", "https://pi/?token=x", "https://pi#here", "https://pi:99999", "https://"])
def test_an_address_that_is_not_just_a_server_is_refused(typed) -> None:
    with pytest.raises(ValueError):
        server_address(typed)


# ------------------------------------------------------------------------------------------- the link


def test_the_desktop_app_shows_up_on_the_pi_as_a_speaker(two) -> None:
    report(two.desk.client, item={"title": "Glacier", "track_id": 4})

    [there] = pi_speakers(two.pi)
    assert there["id"] == A and there["name"] == "Desk" and there["kind"] == "desktop-app" and there["state"]["item"]["title"] == "Glacier"
    assert len(two.desk.client.get("/api/remote/speakers").json()["items"]) == 1, "and on its own server, as before"


def test_the_token_goes_in_a_header_and_never_in_the_address(two) -> None:
    report(two.desk.client)

    method, url, headers = two.link.sent[0]
    assert (method, url) == ("PUT", f"{PI}/api/remote/speakers/{A}") and TOKEN not in url
    assert headers["X-MTK-Token"] == TOKEN and headers["User-Agent"].startswith("MusicToolkit/")
    assert two.desk.ctx.upstream._session.trust_env is False, "a proxy from the environment is not used"


def test_what_the_phone_asked_on_the_pi_comes_back_to_the_desktop_app(two) -> None:
    report(two.desk.client)
    sent = command_on_pi(two.pi, action="seek", position=42)
    assert sent.status_code == 202

    answer = report(two.desk.client).json()

    assert [{k: v for k, v in c.items() if k != "id"} for c in answer["commands"]] == [{"action": "seek", "position": 42}]
    assert report(two.desk.client).json()["commands"] == [], "given once"


def test_commands_from_both_servers_arrive_and_the_sooner_report_wins(two) -> None:
    report(two.desk.client)
    two.desk.client.post(f"/api/remote/speakers/{A}/commands", json={"action": "pause"})  # (another window of this computer)
    command_on_pi(two.pi, action="next")  # (the phone: listing the Pi's speakers made them report every second)

    answer = report(two.desk.client).json()

    assert [c["action"] for c in answer["commands"]] == ["pause", "next"]
    assert answer["every"] == 1.0


def test_a_desktop_app_that_does_not_take_orders_is_not_given_the_pis_either(two) -> None:
    report(two.desk.client, controllable=False)
    assert command_on_pi(two.pi, action="pause").status_code == 403

    assert report(two.desk.client, controllable=False).json()["commands"] == []


def test_closing_the_desktop_app_takes_it_off_the_pi(two) -> None:
    report(two.desk.client)
    two.desk.client.delete(f"/api/remote/speakers/{A}")

    assert pi_speakers(two.pi) == []


def test_a_pi_that_does_not_answer_does_not_stop_the_desktop_app_and_is_left_alone_for_a_while(two) -> None:
    two.link.down = True
    answer = report(two.desk.client)

    assert answer.status_code == 200 and answer.json()["commands"] == []
    assert two.desk.client.get("/api/remote/upstream").json()["state"] == "unreachable"
    asked = len(two.link.sent)
    report(two.desk.client)
    assert len(two.link.sent) == asked, "not asked again at once"

    two.link.down = False
    two.clock.now += PAUSE_AFTER_FAILURE - 0.1
    report(two.desk.client)
    assert len(two.link.sent) == asked
    two.clock.now += 0.2
    report(two.desk.client)
    assert len(two.link.sent) == asked + 1 and two.desk.client.get("/api/remote/upstream").json()["state"] == "ok"


def test_a_wrong_token_is_said_in_words_and_not_tried_at_every_report(two) -> None:
    two.desk.ctx.config.remote.token = "wrong"
    report(two.desk.client)

    status = two.desk.client.get("/api/remote/upstream").json()
    assert status["state"] == "refused" and "did not accept the token" in status["message"]
    asked = len(two.link.sent)
    report(two.desk.client)
    assert len(two.link.sent) == asked


def test_a_pi_that_is_too_old_for_the_remote_says_to_update_it(two, monkeypatch) -> None:
    class Old:
        status_code = 404

    monkeypatch.setattr(two.link, "request", lambda *a, **k: Old())
    report(two.desk.client)

    status = two.desk.client.get("/api/remote/upstream").json()
    assert status["state"] == "old" and "update it to 0.50" in status["message"]


@pytest.mark.parametrize("answer", [ValueError("not JSON"), {"commands": "nope"}, {"every": "soon"}])
def test_an_answer_that_is_not_understood_is_set_aside(two, monkeypatch, answer) -> None:
    class Odd:
        status_code = 200

        def json(self):
            if isinstance(answer, Exception):
                raise answer
            return answer

    monkeypatch.setattr(two.link, "request", lambda *a, **k: Odd())
    result = report(two.desk.client).json()

    assert result["commands"] == [] and two.desk.client.get("/api/remote/upstream").json()["state"] in ("error", "ok")


def test_with_nothing_set_the_desktop_app_asks_nobody(two) -> None:
    two.desk.ctx.config.remote.token = ""
    report(two.desk.client)

    assert two.link.sent == []
    assert two.desk.client.get("/api/remote/upstream").json()["on"] is False


# ------------------------------------------------------------------------------------------- Settings


def test_settings_keep_the_address_tidy_and_never_show_the_token(two) -> None:
    saved = two.desk.client.put("/api/settings", json={"remote": {"server": "pi.example.ts.net/", "token": TOKEN}})

    assert saved.status_code == 200
    assert saved.json()["remote"] == {"server": PI, "has_token": True}
    assert TOKEN not in saved.text and TOKEN not in two.desk.client.get("/api/settings").text
    assert two.desk.ctx.config.remote == RemoteConfig(server=PI, token=TOKEN)


def test_settings_refuse_an_address_that_is_not_a_server(two) -> None:
    refused = two.desk.client.put("/api/settings", json={"remote": {"server": "https://pi/api?token=1"}})

    assert refused.status_code == 422 and "nothing after it" in refused.json()["detail"]


def test_new_settings_are_tried_at_once_after_a_failure(two) -> None:
    two.link.down = True
    report(two.desk.client)
    two.link.down = False

    two.desk.client.put("/api/settings", json={"remote": {"token": TOKEN}})
    asked = len(two.link.sent)
    report(two.desk.client)

    assert len(two.link.sent) == asked + 1


def test_the_test_button_says_whether_the_pi_answers_and_takes_the_token(two) -> None:
    report(two.desk.client)  # (the desktop app is on the Pi)
    two.pi.client.put("/api/remote/speakers/phone-speaker-01", json={"name": "iPhone"}, headers={"X-MTK-Token": TOKEN})

    good = two.desk.client.post("/api/remote/upstream/test").json()
    assert good == {"ok": True, "message": f"Connected: this app shows up on {PI} as a speaker. Screens on it now: 2."}

    two.desk.ctx.config.remote.token = "wrong"
    bad = two.desk.client.post("/api/remote/upstream/test").json()
    assert bad == {"ok": False, "message": f"{PI} did not accept the token"}

    two.desk.ctx.config.remote.server = ""
    assert two.desk.client.post("/api/remote/upstream/test").json()["message"].startswith("Give the server's address")


def test_the_pause_after_a_failure_is_ten_seconds_and_ends_on_the_dot(two) -> None:
    assert PAUSE_AFTER_FAILURE == 10.0
    two.link.down = True
    report(two.desk.client)
    asked = len(two.link.sent)

    two.clock.now += PAUSE_AFTER_FAILURE
    report(two.desk.client)

    assert len(two.link.sent) == asked + 1


@pytest.mark.parametrize("status", [400, 403, 422, 500, 503])
def test_any_other_refusal_from_the_pi_is_said_with_its_number(two, monkeypatch, status) -> None:
    class No:
        status_code = status

    monkeypatch.setattr(two.link, "request", lambda *a, **k: No())
    assert report(two.desk.client).json()["commands"] == []

    said = two.desk.client.get("/api/remote/upstream").json()
    assert said["state"] == "error" and said["message"] == f"{PI} answered {status}"


def test_the_pi_asking_for_quick_reports_makes_the_desktop_app_report_quickly(two) -> None:
    assert report(two.desk.client).json()["every"] == 5.0, "nobody looking anywhere"
    pi_speakers(two.pi)  # (a phone opened Remote on the Pi; nobody looks at the computer's own server)

    assert report(two.desk.client).json()["every"] == 1.0


def test_a_desktop_app_that_does_not_take_orders_ignores_any_the_pi_sends_all_the_same(two, monkeypatch) -> None:
    monkeypatch.setattr(two.desk.ctx.upstream, "report", lambda *a, **k: {"commands": [{"id": 1, "action": "pause"}], "every": 1.0})

    assert report(two.desk.client, controllable=False).json()["commands"] == []
    assert [c["action"] for c in report(two.desk.client).json()["commands"]] == ["pause"]

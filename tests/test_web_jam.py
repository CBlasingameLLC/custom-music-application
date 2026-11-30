"""The host's side of a Jam in the app: what a server that can run one offers, starting and ending it, what the host's phone tells it and is told back, and what the app does with a Jam when it stops or starts."""

from __future__ import annotations

import io
import json
import socket
import time
import urllib.error
import urllib.request
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from musictoolkit.config import Config
from musictoolkit.web.app import create_app
from tests.conftest import build_web, ids_by_title, scan
from tests.test_jam_funnel import CAPS, Fake

HOST = "musicpi.tail1234.ts.net"


def make_served(tmp_path: Path, music_dir: Path, monkeypatch: pytest.MonkeyPatch, token: str | None = None, **state) -> SimpleNamespace:
    """An app that can run a Jam (a server, with a stand-in for the `tailscale` command), over a library. Its guests' page listens on any free port."""
    fake = Fake(tmp_path, monkeypatch, certs=[HOST], capmap=CAPS, **state)
    web = build_web(tmp_path, music_dir, token=token, with_jam=True)
    web.ctx.jam.tailscale = fake.tailscale
    web.ctx.jam.port = 0
    web.fake = fake
    return web


@pytest.fixture
def served(tmp_path, music_dir, monkeypatch):
    web = make_served(tmp_path, music_dir, monkeypatch)
    scan(web)
    yield web
    web.ctx.jam.shutdown()


def ask(web, method: str, path: str, body: dict | None = None, token: str = "") -> tuple[int, dict]:
    """What a guest's phone does: a request to the guests' page, by the name Funnel gives it (the only name it answers to besides its own)."""
    headers = {"Host": HOST, **({"X-Jam-Token": token} if token else {}), **({"Content-Type": "application/json"} if body is not None else {})}
    request = urllib.request.Request(f"http://127.0.0.1:{web.ctx.jam._live_port}{path}", data=json.dumps(body).encode() if body is not None else None, method=method, headers=headers)
    try:
        with urllib.request.urlopen(request, timeout=5) as answer:
            return answer.status, json.loads(answer.read() or b"{}")
    except urllib.error.HTTPError as error:
        return error.code, json.loads(error.read() or b"{}")


def closed(port: int) -> bool:
    with socket.socket() as probe:
        probe.settimeout(1)
        return probe.connect_ex(("127.0.0.1", port)) != 0


def start(web, **body) -> dict:
    answer = web.client.post("/api/jam", json=body)
    assert answer.status_code == 200, answer.text
    return answer.json()["jam"]


def join(web, code: str, name: str = "Mia") -> str:
    status, body = ask(web, "POST", f"/j/{code}/join", {"name": name})
    assert status == 200, body
    return body["token"]


def now(web, **fields) -> dict:
    """The host's phone says what is playing (and gets the Jam back)."""
    body = {"track_id": None, "title": "", "artist": "", "album": "", "duration": 0, "position": 0, "playing": False, "upcoming": [], **fields}
    answer = web.client.put("/api/jam/now", json=body)
    assert answer.status_code == 200, answer.text
    return answer.json()


# ------------------------------------------------------------------------------------------- where a Jam is offered


def test_an_app_that_is_not_a_server_offers_no_jam_and_says_so(web) -> None:
    assert web.ctx.jam is None
    assert web.client.get("/api/jam").json() == {"available": False, "jam": None}
    status = web.client.get("/api/jam/status").json()
    assert status["available"] is False and "mtk serve" in status["reason"]
    for call in (lambda: web.client.post("/api/jam", json={}), lambda: web.client.delete("/api/jam"), lambda: web.client.post("/api/jam/try"), lambda: web.client.get("/api/jam/qr.svg"),
                 lambda: web.client.put("/api/jam/mode", json={"mode": "ask"}), lambda: web.client.put("/api/jam/now", json={})):
        assert call().status_code == 404


def test_a_server_that_turned_jam_off_in_its_settings_offers_none(tmp_path) -> None:
    config = Config()
    config.database.path = str(tmp_path / "data" / "library.db")
    config.logging.dir = str(tmp_path / "logs")
    config.jam.enabled = False
    app = create_app(db_path=Path(config.database.path), config_path=tmp_path / "config.toml", config=config, with_jam=True)
    assert app.state.ctx.jam is None
    assert TestClient(app).get("/api/jam").json() == {"available": False, "jam": None}


def test_the_settings_in_the_config_are_what_the_jam_runs_with(tmp_path) -> None:
    config = Config()
    config.database.path = str(tmp_path / "data" / "library.db")
    config.logging.dir = str(tmp_path / "logs")
    config.jam.port, config.jam.funnel_port, config.jam.hours, config.jam.max_guests, config.jam.max_waiting, config.jam.tailscale = 9123, 10000, 3, 5, 2, "/opt/tailscale"
    jam = create_app(db_path=Path(config.database.path), config_path=tmp_path / "config.toml", config=config, with_jam=True).state.ctx.jam
    assert (jam.port, jam.funnel_port, jam.tailscale.command) == (9123, 10000, ["/opt/tailscale"])
    assert (jam.store.hours, jam.store.max_guests, jam.store.max_waiting) == (3, 5, 2)
    assert jam.marker == tmp_path / "jam-funnel.on", "written beside config.toml, where the app keeps its other state"


def test_every_jam_route_needs_the_host_to_be_signed_in(tmp_path, music_dir, monkeypatch) -> None:
    web = make_served(tmp_path, music_dir, monkeypatch, token="a-token")
    for method, path in (("get", "/api/jam"), ("post", "/api/jam"), ("delete", "/api/jam"), ("put", "/api/jam/now"), ("put", "/api/jam/mode"), ("post", "/api/jam/queued"),
                         ("post", "/api/jam/requests/1"), ("delete", "/api/jam/guests/abc"), ("post", "/api/jam/skip/ack"), ("get", "/api/jam/status"), ("post", "/api/jam/try"), ("get", "/api/jam/qr.svg")):
        assert getattr(web.client, method)(path).status_code == 401, (method, path)
    assert web.fake.calls == [], "nothing was run for somebody who is not signed in"


def test_the_status_says_what_is_known_beforehand(served) -> None:
    status = served.client.get("/api/jam/status").json()
    assert status["available"] is True and status["running"] is False and status["funnel_port"] == 8443
    assert [c["id"] for c in status["checks"]] == ["installed", "running", "name", "funnel", "port", "operator"]
    assert all(c["ok"] is not False for c in status["checks"]), status["checks"]
    assert served.fake.calls == ["status --json"], "only looked: nothing was switched"


def test_a_server_without_tailscale_says_what_to_install(served) -> None:
    served.ctx.jam.tailscale.command = ["/no/such/tailscale"]
    assert served.client.get("/api/jam/status").json()["checks"] == [
        {"id": "installed", "ok": False, "label": "Tailscale is installed", "detail": "The tailscale command was not found", "fix": "Install Tailscale on the server and sign in", "url": "https://tailscale.com/download"}
    ]
    answer = served.client.post("/api/jam", json={})
    assert answer.status_code == 409 and answer.json()["reason"] == "missing" and answer.json()["url"] == "https://tailscale.com/download"


# ------------------------------------------------------------------------------------------- starting, and why not


def test_starting_a_jam_gives_a_code_a_link_and_a_page_for_guests(served) -> None:
    jam = start(served, mode="ask", name="Road trip")
    assert jam["name"] == "Road trip" and jam["mode"] == "ask" and jam["url"] == f"https://{HOST}:8443/j/{jam['code']}" and jam["guests"] == [] and jam["queue"] == [] and jam["resumed"] is False
    assert served.client.get("/api/jam").json() == {"available": True, "jam": jam}
    assert served.fake.state["on"] == [8443] and served.ctx.jam.marker.exists()
    assert ask(served, "GET", f"/j/{jam['code']}/state")[0] == 401, "the guests' page is there, and wants a guest"


def test_starting_a_jam_that_is_running_finds_it_and_changes_nothing(served) -> None:
    first = start(served, mode="ask", name="Road trip")
    again = served.client.post("/api/jam", json={"mode": "auto", "name": "Other"}).json()["jam"]
    assert again["code"] == first["code"] and again["resumed"] is True and again["mode"] == "ask" and again["name"] == "Road trip"
    assert served.fake.calls.count(f"funnel --bg --https=8443 http://127.0.0.1:{served.ctx.jam._live_port}") == 1


@pytest.mark.parametrize("mode, reason, has_address", [("not_enabled", "not_enabled", True), ("denied", "operator", False), ("no_https", "no_https", True)])
def test_a_jam_that_cannot_start_says_why_and_what_to_do_about_it_and_leaves_nothing_behind(served, mode, reason, has_address) -> None:
    served.fake.set(mode=mode)
    answer = served.client.post("/api/jam", json={})
    assert answer.status_code == 409 and answer.json()["reason"] == reason and answer.json()["detail"] and answer.json()["fix"]
    assert (answer.json()["url"] != "") is has_address
    assert served.client.get("/api/jam").json()["jam"] is None and served.fake.state["on"] == [] and not served.ctx.jam.marker.exists()
    assert closed(served.ctx.jam._live_port), "the guests' page that was brought up was taken down again"
    served.fake.set(mode="ok")
    assert start(served)["code"], "and when what was missing is done, the same button works"


@pytest.mark.parametrize("body", [{"mode": "loud"}, {"name": "x" * 41}, {"mode": 1}])
def test_a_jam_that_asks_for_nothing_that_exists_is_a_422(served, body) -> None:
    assert served.client.post("/api/jam", json=body).status_code == 422
    assert served.fake.calls == []


def test_trying_it_runs_the_whole_round_and_leaves_nothing_on(served) -> None:
    answer = served.client.post("/api/jam/try").json()
    assert answer["ok"] is True and answer["warning"] is None and served.fake.state["on"] == [] and not served.ctx.jam.marker.exists()
    assert served.client.get("/api/jam").json()["jam"] is None and closed(answer["port"])
    assert any(call.startswith("funnel --bg --https=8443") and not call.endswith(" off") for call in served.fake.calls)


def test_trying_it_says_why_when_it_cannot_and_does_not_while_a_jam_runs(served) -> None:
    served.fake.set(mode="denied")
    failed = served.client.post("/api/jam/try").json()
    assert failed["ok"] is False and failed["error"]["reason"] == "operator" and "tailscale set --operator=" in failed["error"]["fix"]
    served.fake.set(mode="ok")
    start(served)
    busy = served.client.post("/api/jam/try")
    assert busy.status_code == 409 and busy.json()["reason"] == "running"
    assert served.fake.state["on"] == [8443], "a Jam that is running was not touched"


# ------------------------------------------------------------------------------------------- a Jam in progress


def test_the_host_tells_the_jam_what_is_playing_and_is_told_what_the_guests_asked_for(served) -> None:
    ids = ids_by_title(served.client)
    jam = start(served)
    token = join(served, jam["code"])
    status, asked = ask(served, "POST", f"/j/{jam['code']}/add", {"track_id": ids["Glacier"]}, token)
    assert status == 200 and asked["status"] == "approved"

    told = now(served, track_id=ids["Drift"], title="Drift", artist="Aurora Vale", duration=200, position=12, playing=True, upcoming=[{"title": "Glacier", "artist": "Aurora Vale", "by": "Mia"}])
    assert told["queue"] == [{"request_id": asked["id"], "track_id": ids["Glacier"], "by": "Mia"}]
    song = told["tracks"][str(ids["Glacier"])]
    assert song["title"] == "Glacier" and song["artist"] == "Aurora Vale" and song["album"] == "Northern Lights" and "file_path" not in song
    assert told["guests"] == [{"id": told["guests"][0]["id"], "name": "Mia", "here": True, "waiting": 1}] and told["now_fresh"] is True
    seen = ask(served, "GET", f"/j/{jam['code']}/state", token=token)[1]
    assert seen["now"]["title"] == "Drift" and seen["now"]["playing"] is True and seen["upcoming"] == [{"title": "Glacier", "artist": "Aurora Vale", "by": "Mia"}]

    assert served.client.post("/api/jam/queued", json={"request_ids": [asked["id"]]}).json() == {"ok": True}
    after = now(served, track_id=ids["Drift"], title="Drift")
    assert after["queue"] == [] and after["tracks"] == {}, "what has been taken into the queue is not offered again"


def test_a_song_that_a_guest_asked_for_that_has_started_is_no_longer_waiting(served) -> None:
    ids = ids_by_title(served.client)
    jam = start(served)
    token = join(served, jam["code"])
    ask(served, "POST", f"/j/{jam['code']}/add", {"track_id": ids["Glacier"]}, token)
    served.client.post("/api/jam/queued", json={"request_ids": [1]})
    assert now(served, track_id=ids["Drift"])["guests"][0]["waiting"] == 1
    assert now(served, track_id=ids["Glacier"])["guests"][0]["waiting"] == 0
    assert ask(served, "GET", f"/j/{jam['code']}/state", token=token)[1]["mine"] == [{"id": 1, "title": "Glacier", "artist": "Aurora Vale", "status": "playing"}]
    now(served, track_id=ids["Drift"])
    assert ask(served, "GET", f"/j/{jam['code']}/state", token=token)[1]["mine"] == [{"id": 1, "title": "Glacier", "artist": "Aurora Vale", "status": "played"}]


def test_in_ask_mode_the_host_says_yes_or_no_and_the_guest_is_told(served) -> None:
    ids = ids_by_title(served.client)
    jam = start(served, mode="ask")
    token = join(served, jam["code"], "Sam")
    _, yes = ask(served, "POST", f"/j/{jam['code']}/add", {"track_id": ids["Glacier"]}, token)
    _, no = ask(served, "POST", f"/j/{jam['code']}/add", {"track_id": ids["Drift"]}, token)
    assert yes["status"] == no["status"] == "pending"
    asked = now(served)
    assert [(p["title"], p["by"]) for p in asked["pending"]] == [("Glacier", "Sam"), ("Drift", "Sam")] and asked["queue"] == []
    assert served.client.post(f"/api/jam/requests/{yes['id']}", json={"approve": True}).json() == {"done": True}
    assert served.client.post(f"/api/jam/requests/{no['id']}", json={"approve": False}).json() == {"done": True}
    assert served.client.post(f"/api/jam/requests/{no['id']}", json={"approve": True}).json() == {"done": False}, "decided once"
    assert served.client.post("/api/jam/requests/999", json={"approve": True}).json() == {"done": False}
    after = now(served)
    assert [q["track_id"] for q in after["queue"]] == [ids["Glacier"]] and after["pending"] == []
    state = ask(served, "GET", f"/j/{jam['code']}/state", token=token)[1]
    assert [m["status"] for m in state["mine"]] == ["approved"] and [d["title"] for d in state["declined"]] == ["Drift"]


def test_switching_to_adding_straight_away_approves_what_was_waiting(served) -> None:
    ids = ids_by_title(served.client)
    jam = start(served, mode="ask")
    token = join(served, jam["code"])
    ask(served, "POST", f"/j/{jam['code']}/add", {"track_id": ids["Glacier"]}, token)
    assert served.client.put("/api/jam/mode", json={"mode": "auto"}).json() == {"mode": "auto"}
    after = now(served)
    assert [q["track_id"] for q in after["queue"]] == [ids["Glacier"]] and after["mode"] == "auto" and after["pending"] == []
    assert served.client.put("/api/jam/mode", json={"mode": "loud"}).status_code == 422
    assert served.client.put("/api/jam/mode", json={"mode": "ask"}).json() == {"mode": "ask"}


def test_taking_a_guest_out_is_said_to_the_guest_and_their_songs_do_not_play(served) -> None:
    ids = ids_by_title(served.client)
    jam = start(served, mode="ask")
    token = join(served, jam["code"])
    ask(served, "POST", f"/j/{jam['code']}/add", {"track_id": ids["Glacier"]}, token)
    guest_id = now(served)["guests"][0]["id"]
    assert served.client.delete(f"/api/jam/guests/{guest_id}").json() == {"removed": True}
    assert served.client.delete(f"/api/jam/guests/{guest_id}").json() == {"removed": False}
    assert served.client.delete("/api/jam/guests/nobody").json() == {"removed": False}
    status, said = ask(served, "GET", f"/j/{jam['code']}/state", token=token)
    assert status == 403 and said["reason"] == "removed"
    after = now(served)
    assert after["guests"] == [] and after["pending"] == [] and after["queue"] == []


def test_a_skip_the_guests_voted_for_is_said_to_the_host_and_clears_when_it_has_been_done(served) -> None:
    ids = ids_by_title(served.client)
    jam = start(served)
    token = join(served, jam["code"])
    now(served, track_id=ids["Drift"], title="Drift", playing=True)
    assert ask(served, "POST", f"/j/{jam['code']}/skip", {}, token)[1]["count"] == 1
    assert now(served, track_id=ids["Drift"], title="Drift", playing=True)["skip_due"] == ids["Drift"]
    assert served.client.post("/api/jam/skip/ack", json={"track_id": ids["Drift"]}).json() == {"ok": True}
    assert now(served, track_id=ids["Drift"], title="Drift", playing=True)["skip_due"] is None


@pytest.mark.parametrize("body", [{"title": "t" * 121}, {"artist": "a" * 121}, {"album": "a" * 121}, {"duration": -1}, {"duration": 90_000}, {"position": 90_000}, {"track_id": "x"}, {"upcoming": [{"title": "x"}] * 7},
                                  {"upcoming": [{"by": "b" * 41}]}, {"playing": "yes please"}])
def test_what_the_host_says_is_playing_is_kept_within_bounds(served, body) -> None:
    start(served)
    full = {"track_id": None, "title": "", "artist": "", "album": "", "duration": 0, "position": 0, "playing": False, "upcoming": [], **body}
    assert served.client.put("/api/jam/now", json=full).status_code == 422


def test_what_the_host_says_was_queued_or_decided_is_kept_within_bounds(served) -> None:
    start(served)
    assert served.client.post("/api/jam/queued", json={"request_ids": list(range(51))}).status_code == 422
    assert served.client.post("/api/jam/queued", json={"request_ids": ["a"]}).status_code == 422
    assert served.client.post("/api/jam/requests/1", json={"approve": "maybe"}).status_code == 422
    assert served.client.post("/api/jam/skip/ack", json={"track_id": "x"}).status_code == 422


def test_telling_or_asking_a_jam_that_is_not_there_says_so(served) -> None:
    for call in (lambda: served.client.put("/api/jam/now", json={"track_id": None}), lambda: served.client.put("/api/jam/mode", json={"mode": "ask"})):
        answer = call()
        assert answer.status_code == 404 and answer.json()["reason"] == "unknown"
    assert served.client.get("/api/jam/qr.svg").status_code == 404


def test_the_code_to_scan_is_a_picture_of_the_guests_address_and_only_while_a_jam_runs(served) -> None:
    import segno

    def drawn(address: str) -> str:
        out = io.BytesIO()
        segno.make(address, error="m").save(out, kind="svg", scale=8, border=2, dark="#111111", light="#ffffff", xmldecl=False, svgns=True, nl=False, title="Scan to join the Jam")
        return out.getvalue().decode("utf-8")

    jam = start(served)
    picture = served.client.get("/api/jam/qr.svg")
    assert picture.status_code == 200 and picture.headers["content-type"] == "image/svg+xml" and picture.headers["cache-control"] == "no-store"
    assert picture.text.startswith("<svg") and "<script" not in picture.text and "Scan to join the Jam" in picture.text
    assert picture.text == drawn(jam["url"]), "the picture is of the address a guest opens"
    assert picture.text != drawn(jam["url"].replace(jam["code"], "ZZZZZZZZ"))
    served.client.delete("/api/jam")
    assert served.client.get("/api/jam/qr.svg").status_code == 404


# ------------------------------------------------------------------------------------------- ending


def test_ending_a_jam_lets_the_guests_go_and_leaves_nothing_published(served) -> None:
    jam = start(served)
    token = join(served, jam["code"])
    port = served.ctx.jam._live_port
    assert not closed(port) and token
    answer = served.client.delete("/api/jam")
    assert answer.status_code == 200 and answer.json() == {"ended": True, "warning": None}
    assert served.client.get("/api/jam").json()["jam"] is None and served.fake.state["on"] == [] and not served.ctx.jam.marker.exists()
    assert closed(port)
    assert served.client.delete("/api/jam").json() == {"ended": True, "warning": None}, "ending a Jam that is over is not an error"


def test_a_funnel_that_will_not_turn_off_is_said_in_the_answer_and_stays_written_down(served) -> None:
    start(served)
    served.fake.set(off="fail")
    answer = served.client.delete("/api/jam").json()
    assert answer["ended"] is True and answer["warning"]["reason"] == "still_on" and "tailscale funnel --https=8443 off" in answer["warning"]["fix"]
    assert served.client.get("/api/jam").json()["jam"] is None and served.ctx.jam.marker.exists() and served.fake.state["on"] == [8443]


# ------------------------------------------------------------------------------------------- the app starting and stopping


def test_a_server_that_stops_ends_the_jam_and_turns_funnel_off(served) -> None:
    with TestClient(served.app) as client:
        client.post("/api/jam", json={})
        assert served.fake.state["on"] == [8443] and served.ctx.jam.store.active() is not None
        port = served.ctx.jam._live_port
    assert served.fake.state["on"] == [] and served.ctx.jam.store.active() is None and closed(port) and not served.ctx.jam.marker.exists()


def test_a_server_that_starts_turns_off_a_funnel_that_the_last_run_left_on(tmp_path, music_dir, monkeypatch) -> None:
    web = make_served(tmp_path, music_dir, monkeypatch, on=[8443])
    web.ctx.jam.marker.parent.mkdir(parents=True, exist_ok=True)
    web.ctx.jam.marker.write_text("left on", encoding="utf-8")
    with TestClient(web.app):
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline and (web.fake.state["on"] or web.ctx.jam.marker.exists()):
            time.sleep(0.05)
        assert web.fake.state["on"] == [] and not web.ctx.jam.marker.exists()


def test_a_server_with_nothing_left_over_does_not_run_tailscale_at_the_start_or_the_stop(tmp_path, music_dir, monkeypatch) -> None:
    web = make_served(tmp_path, music_dir, monkeypatch)
    with TestClient(web.app):
        time.sleep(0.3)
    assert web.fake.calls == []

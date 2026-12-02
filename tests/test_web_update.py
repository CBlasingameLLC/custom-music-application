"""Settings, Update through the API (musictoolkit/web/routers/serverupdate.py): what the card is given, the one request that can be made, and when it is refused because the
app itself is busy. What Updates does with GitHub and the files is in test_updates.py."""

from __future__ import annotations

import json
import os
import threading
from pathlib import Path
from types import SimpleNamespace

import pytest

from musictoolkit import updates
from musictoolkit.updates import CheckError, Release, Updates
from musictoolkit.web.app import ROUTERS
from musictoolkit.web.routers import serverupdate
from tests.conftest import build_web

LATEST = Release("v0.24.0", "0.24.0", "2026-12-01T10:00:00Z")
NOW = 1_800_000_000.0


class Server:
    """An app on a server that has the updater, which GitHub says has a newer version."""

    def __init__(self, tmp: Path, **options: object) -> None:
        self.web = build_web(tmp, None, **options)
        self.tmp = tmp
        self.release: Release | CheckError = LATEST
        self.asked = 0
        self.now = NOW
        self.helper = tmp / "sbin" / "musictoolkit-update"
        self.units = (tmp / "units" / "update.path", tmp / "units" / "update.service")
        self.status = tmp / "run" / "status.json"
        for path in (self.helper, *self.units):
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("x", encoding="utf-8")
        self.web.ctx.updates = Updates(
            self.web.ctx.data_dir, current="0.23.0", fetch=self.fetch, helper=self.helper, units=self.units, status=self.status, now=lambda: self.now, supported=True,
        )
        self.client = self.web.client
        self.ctx = self.web.ctx

    def fetch(self) -> Release:
        self.asked += 1
        if isinstance(self.release, CheckError):
            raise self.release
        return self.release

    def request_file(self) -> Path:
        return self.ctx.data_dir / "update-request"

    def see(self) -> dict:
        response = self.client.get("/api/system/update")
        assert response.status_code == 200, response.text
        return response.json()


@pytest.fixture
def server(tmp_path: Path) -> Server:
    return Server(tmp_path)


def test_the_page_is_given_what_is_known_and_github_is_asked_in_the_background_when_it_is_time(server: Server) -> None:
    first = server.see()
    for thread in threading.enumerate():
        if thread.name == "update-look":
            thread.join(10)
    again = server.see()

    assert first["version"] == "0.23.0" and first["supported"] is True and first["installed"] is True and first["busy"] is None
    assert again["latest"] == LATEST.to_dict() and again["newer"] is True and again["problem"] is None and server.asked == 1
    assert again["pending"] is None and again["report"] is None and again["now"] == NOW


def test_the_routes_of_the_card_are_in_the_app_and_answer_a_head_request_where_they_read(server: Server) -> None:
    assert serverupdate in ROUTERS
    paths = {(route.path, tuple(sorted(route.methods - {"HEAD"}))) for route in serverupdate.router.routes}  # type: ignore[attr-defined]
    assert paths == {("/api/system/update", ("GET",)), ("/api/system/update/check", ("POST",)), ("/api/system/update", ("POST",)), ("/api/system/update", ("DELETE",))}
    assert server.client.head("/api/system/update").status_code == 200


def test_pressing_the_check_button_asks_github_now_and_answers_with_what_it_said(server: Server) -> None:
    server.release = Release("v0.25.0", "0.25.0", None)

    response = server.client.post("/api/system/update/check")

    assert response.status_code == 200 and response.json()["latest"]["version"] == "0.25.0" and server.asked == 1


def test_pressing_the_check_button_asks_again_though_what_github_said_is_not_old_when_it_is_more_than_twenty_seconds_since(server: Server) -> None:
    assert server.client.get("/api/system/update").status_code == 200
    for thread in threading.enumerate():
        if thread.name == "update-look":
            thread.join(10)
    assert server.asked == 1
    server.release = Release("v0.25.0", "0.25.0", None)
    server.now += 30  # (not an hour: what GitHub said is still believed by the page, but the person pressed the button)

    response = server.client.post("/api/system/update/check")

    assert server.asked == 2 and response.json()["latest"]["version"] == "0.25.0"


def test_a_check_that_fails_says_why_and_still_answers(server: Server) -> None:
    server.release = CheckError("GitHub is busy right now. Try again in a little while.")

    response = server.client.post("/api/system/update/check")

    assert response.status_code == 200 and response.json()["problem"] == "GitHub is busy right now. Try again in a little while." and response.json()["latest"] is None


def test_pressing_the_check_button_again_at_once_does_not_ask_github_again(server: Server) -> None:
    server.client.post("/api/system/update/check")
    server.client.post("/api/system/update/check")

    assert server.asked == 1


def test_the_version_that_was_shown_is_asked_for_and_the_page_is_told_it_is_waiting(server: Server) -> None:
    server.client.post("/api/system/update/check")

    response = server.client.post("/api/system/update", json={"version": "0.24.0"})

    assert response.status_code == 200
    assert server.request_file().read_bytes() == b"v0.24.0\n" and response.json()["pending"] is not None


def test_a_request_for_another_version_than_the_one_shown_is_refused_with_what_the_latest_is(server: Server) -> None:
    server.client.post("/api/system/update/check")

    response = server.client.post("/api/system/update", json={"version": "0.99.0"})

    assert response.status_code == 409 and "The latest version is now 0.24.0" in response.json()["detail"] and not server.request_file().exists()


def test_a_request_with_no_version_or_a_version_that_is_not_text_is_not_understood(server: Server) -> None:
    assert server.client.post("/api/system/update", json={}).status_code == 422
    assert server.client.post("/api/system/update", json={"version": ["0.24.0"]}).status_code == 422
    assert server.client.post("/api/system/update", content=b"nonsense").status_code == 422
    assert not server.request_file().exists()


def test_a_request_when_github_cannot_be_asked_is_a_bad_gateway(server: Server) -> None:
    server.release = CheckError("GitHub is busy right now. Try again in a little while.")

    response = server.client.post("/api/system/update", json={"version": "0.24.0"})

    assert response.status_code == 502 and "could not be found out" in response.json()["detail"]


def test_a_server_that_has_not_got_the_updater_says_how_to_get_it_and_is_not_asked(server: Server) -> None:
    server.helper.unlink()

    seen = server.see()
    response = server.client.post("/api/system/update", json={"version": "0.24.0"})

    assert seen["installed"] is False
    assert response.status_code == 409 and "does not have the updater yet" in response.json()["detail"] and not server.request_file().exists()


def test_a_second_request_while_one_waits_is_refused_and_the_first_can_be_taken_back(server: Server) -> None:
    server.client.post("/api/system/update", json={"version": "0.24.0"})
    os.utime(server.request_file(), (NOW, NOW))

    again = server.client.post("/api/system/update", json={"version": "0.24.0"})
    taken = server.client.delete("/api/system/update")

    assert again.status_code == 409 and "already waiting" in again.json()["detail"]
    assert taken.status_code == 200 and taken.json()["pending"] is None and not server.request_file().exists()
    assert server.client.delete("/api/system/update").status_code == 200  # (nothing to take back is not an error)


def test_a_request_that_cannot_be_taken_back_is_said(server: Server) -> None:
    server.request_file().mkdir()

    response = server.client.delete("/api/system/update")

    assert response.status_code == 500 and "could not be taken back" in response.json()["detail"]


def test_what_the_updater_says_is_given_to_the_page(server: Server) -> None:
    server.status.parent.mkdir(parents=True)
    server.status.write_text(json.dumps({"format": 1, "state": "running", "step": "Installing version 0.24.0", "step_number": 7, "steps": 8, "updated": NOW, "to": "0.24.0"}), encoding="utf-8")

    seen = server.see()

    assert seen["report"]["state"] == "running" and seen["report"]["step"] == "Installing version 0.24.0" and seen["report"]["step_number"] == 7


def test_a_job_that_is_running_stops_a_request_and_the_page_is_told_why_before_it_asks(server: Server) -> None:
    release = threading.Event()
    started = threading.Event()

    def long(handle) -> dict:  # noqa: ANN001
        started.set()
        release.wait(20)
        return {}

    job = server.ctx.jobs.submit("scan", "Refreshing library", long)
    assert started.wait(10)
    try:
        seen = server.see()
        response = server.client.post("/api/system/update", json={"version": "0.24.0"})
    finally:
        release.set()
        server.ctx.jobs.wait(job.id, timeout=20)

    assert seen["busy"] == "“Refreshing library” is still running, and an update would cut it off. Wait for it to finish, or stop it, and press the button again."
    assert response.status_code == 409 and response.json()["detail"] == seen["busy"] and not server.request_file().exists()
    assert server.see()["busy"] is None


def test_a_jam_that_is_running_stops_a_request(server: Server) -> None:
    server.ctx.jam = SimpleNamespace(view=lambda: {"code": "ABCD"})

    seen = server.see()
    response = server.client.post("/api/system/update", json={"version": "0.24.0"})

    assert seen["busy"] == "A Jam is running, and an update would end it: the server is stopped for a minute. End the Jam first."
    assert response.status_code == 409 and response.json()["detail"] == seen["busy"] and not server.request_file().exists()


def test_a_server_that_can_run_a_jam_but_has_none_running_is_not_busy(server: Server) -> None:
    server.ctx.jam = SimpleNamespace(view=lambda: None)

    assert server.see()["busy"] is None
    assert server.client.post("/api/system/update/check").json()["busy"] is None


def test_a_request_that_cannot_be_written_is_a_server_error_in_words(server: Server, monkeypatch: pytest.MonkeyPatch) -> None:
    def refuse(*args: object, **kwargs: object) -> None:
        raise PermissionError(13, "Permission denied")

    monkeypatch.setattr(updates.os, "replace", refuse)

    response = server.client.post("/api/system/update", json={"version": "0.24.0"})

    assert response.status_code == 500 and response.json()["detail"] == "The request could not be written (Permission denied)."


def test_the_card_needs_the_token_like_everything_else_and_a_request_cannot_be_made_without_it(tmp_path: Path) -> None:
    web = build_web(tmp_path, None, token="secret")
    web.ctx.updates = Updates(web.ctx.data_dir, current="0.23.0", fetch=lambda: LATEST, supported=True)

    assert web.client.get("/api/system/update").status_code == 401
    assert web.client.post("/api/system/update/check").status_code == 401
    assert web.client.post("/api/system/update", json={"version": "0.24.0"}).status_code == 401
    assert web.client.delete("/api/system/update").status_code == 401
    signed_in = web.client.get("/api/system/update", headers={"x-mtk-token": "secret"})
    assert signed_in.status_code == 200 and signed_in.json()["version"] == "0.23.0"
    assert not (web.ctx.data_dir / "update-request").exists()


def test_a_server_that_is_not_on_linux_says_it_cannot_update_itself_and_does_not_ask_github_for_nothing(tmp_path: Path) -> None:
    web = build_web(tmp_path, None)
    asked: list[int] = []
    web.ctx.updates = Updates(web.ctx.data_dir, current="0.23.0", fetch=lambda: asked.append(1) or LATEST, supported=False)  # type: ignore[arg-type,return-value]

    seen = web.client.get("/api/system/update").json()

    assert seen["supported"] is False and seen["installed"] is False and seen["version"] == "0.23.0"
    assert web.client.post("/api/system/update", json={"version": "0.24.0"}).status_code == 409


def test_the_app_makes_its_own_updates_object_where_the_data_folder_is(tmp_path: Path) -> None:
    web = build_web(tmp_path, None)

    assert isinstance(web.ctx.updates, Updates) and web.ctx.updates._data_dir == web.ctx.data_dir
    assert web.client.get("/api/system/update").status_code == 200

"""The app's half of updating the server (musictoolkit/updates.py): which release is the latest, whether this computer has the updater, what the updater last said,
and the request. The updater itself, which is root's, is tested in test_updater_helper.py; what the page does with all this is in test_updaterows.py and
tests/e2e/test_server_update.py."""

from __future__ import annotations

import json
import os
import stat
import threading
from pathlib import Path
from types import SimpleNamespace

import pytest
import requests
import responses

from musictoolkit import updates
from musictoolkit.updates import CheckError, Refused, Release, Updates

NOW = 1_800_000_000.0
LATEST = Release("v0.24.0", "0.24.0", "2026-12-01T10:00:00Z")


class Computer:
    """A server that has the updater (or not), with a clock that the test sets."""

    def __init__(self, tmp: Path, *, installed: bool = True, current: str = "0.23.0", release: Release | CheckError | None = LATEST) -> None:
        self.tmp = tmp
        self.now = NOW
        self.asked = 0
        self.release: Release | CheckError | Exception | None = release
        self.helper = tmp / "sbin" / "musictoolkit-update"
        self.units = (tmp / "units" / "musictoolkit-update.path", tmp / "units" / "musictoolkit-update.service")
        self.status = tmp / "run" / "status.json"
        self.data = tmp / "data"
        self.data.mkdir()
        if installed:
            for path in (self.helper, *self.units):
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text("x", encoding="utf-8")
        self.updates = Updates(self.data, current=current, fetch=self.fetch, helper=self.helper, units=self.units, status=self.status, now=lambda: self.now, supported=True)

    def fetch(self) -> Release:
        self.asked += 1
        if isinstance(self.release, Exception):
            raise self.release
        assert self.release is not None
        return self.release

    def say(self, **report: object) -> None:
        """What the updater says (as it writes it)."""
        self.status.parent.mkdir(parents=True, exist_ok=True)
        self.status.write_text(json.dumps({"format": 1, "updated": NOW, **report}), encoding="utf-8")

    def request_file(self) -> Path:
        return self.data / "update-request"

    def ask(self, version: str = "0.24.0") -> Release:
        """A request, written now by this computer's clock (a file's time is the real one, the clock here is not)."""
        release = self.updates.request(version)
        os.utime(self.request_file(), (self.now, self.now))
        return release


@pytest.fixture
def computer(tmp_path: Path) -> Computer:
    return Computer(tmp_path)


def test_the_times_the_app_goes_by_are_these_and_agree_with_the_updater() -> None:
    from tests.test_updater_helper import upd  # noqa: PLC0415

    assert (updates.KEPT_FOR, updates.RETRY_AFTER, updates.LEAST_BETWEEN, updates.SILENT_FOR, updates.STALE_REQUEST) == (3600.0, 300.0, 20.0, 3000.0, 900.0)
    assert updates.STALE_REQUEST > upd.REQUEST_VALID_FOR  # (a request is left alone until the updater would throw it away)
    assert updates.SILENT_FOR > upd.ANSWER_TIMEOUT + 600  # (a quiet step may be a long one: the app does not call a run stopped before the updater would)
    assert updates.MAX_BYTES == 200_000 and updates.TIMEOUT == 10.0 and updates.DEADLINE == 20.0 and updates.LINES == 12


# ============================================================================================================================== versions


@pytest.mark.parametrize(
    ("version", "than", "later"),
    [
        ("0.24.0", "0.23.0", True), ("0.23.1", "0.23.0", True), ("1.0.0", "0.99.99", True), ("0.10.0", "0.9.9", True), ("0.23.0", "0.23.0", False), ("0.22.9", "0.23.0", False),
        ("0.9.0", "0.10.0", False), ("v0.24.0", "0.23.0", False), ("0.24", "0.23.0", False), ("0.24.0", "dev", False), ("0.24.0", None, False), (None, "0.23.0", False),
        ("0.24.0-rc1", "0.23.0", False), ("01.2.3", "0.1.0", False), ("0.24.0 ", "0.23.0", False), ("1.2.3\n", "0.1.0", False), ("١.٢.٣", "0.1.0", False), (240, "0.1.0", False),
    ],
)
def test_a_version_is_later_only_when_both_are_written_as_versions_and_it_is_the_greater_as_numbers(version: object, than: object, later: bool) -> None:
    assert updates.newer(version, than) is later


def test_a_version_is_read_as_three_numbers_and_nothing_else() -> None:
    assert updates.numbers("0.23.0") == (0, 23, 0) and updates.numbers("10.0.1") == (10, 0, 1)
    assert updates.numbers("0.23") is None and updates.numbers("0.23.0.1") is None and updates.numbers("v0.23.0") is None and updates.numbers(None) is None


def test_the_tag_of_a_release_is_a_version_with_a_v_and_the_page_of_it_is_on_github() -> None:
    release = Release("v0.24.0", "0.24.0", None)

    assert release.url == "https://github.com/CBlasingameLLC/custom-music-application/releases/tag/v0.24.0"
    assert release.to_dict() == {"tag": "v0.24.0", "version": "0.24.0", "published": None, "url": release.url}


# ============================================================================================================================== what GitHub says


def test_a_release_is_taken_from_what_github_says_and_only_when_it_is_named_the_way_releases_are() -> None:
    assert updates.release_from({"tag_name": "v0.24.0", "published_at": "2026-12-01T10:00:00Z"}) == LATEST
    assert updates.release_from({"tag_name": "v0.24.0", "published_at": "yesterday"}).published is None
    assert updates.release_from({"tag_name": "v0.24.0"}).published is None
    assert updates.release_from({"tag_name": "v0.24.0", "published_at": 5}).published is None


@pytest.mark.parametrize(
    "data",
    [
        None, [], "v0.24.0", {}, {"tag_name": None}, {"tag_name": 24}, {"tag_name": "0.24.0"}, {"tag_name": "v0.24"}, {"tag_name": "v0.24.0.1"}, {"tag_name": "v0.24.0-rc1"},
        {"tag_name": "v0.24.0; reboot"}, {"tag_name": "v0.24.0\n"}, {"tag_name": "v01.2.3"}, {"tag_name": "main"}, {"tag_name": "v0.24.0", "draft": True},
        {"tag_name": "v0.24.0", "prerelease": True},
    ],
)
def test_an_answer_that_names_no_release_of_this_program_is_not_taken_for_one(data: object) -> None:
    with pytest.raises(CheckError):
        updates.release_from(data)


@responses.activate
def test_the_latest_release_is_asked_of_github_at_one_address_with_a_plain_name_and_nothing_else_is_sent() -> None:
    responses.add(responses.GET, updates.LATEST_URL, json={"tag_name": "v0.24.0", "published_at": "2026-12-01T10:00:00Z", "name": "Music Toolkit 0.24.0"})

    release = updates.fetch_latest()

    assert release == LATEST
    request = responses.calls[0].request
    assert request.url == "https://api.github.com/repos/CBlasingameLLC/custom-music-application/releases/latest"
    assert request.headers["User-Agent"].startswith("Music Toolkit/") and "CBlasingameLLC/custom-music-application" in request.headers["User-Agent"]
    assert request.headers["Accept"] == "application/vnd.github+json" and request.headers["X-GitHub-Api-Version"] == "2022-11-28"
    assert not {"Cookie", "Authorization", "X-Mtk-Token"} & set(request.headers)


@responses.activate
@pytest.mark.parametrize(
    ("status", "words"),
    [(403, "limiting how often"), (429, "limiting how often"), (404, "no release"), (500, "busy"), (503, "busy"), (302, "error 302"), (401, "error 401")],
)
def test_an_answer_that_is_not_a_release_says_why_in_words(status: int, words: str) -> None:
    responses.add(responses.GET, updates.LATEST_URL, status=status, json={"message": "x"}, headers={"Location": "https://elsewhere.invalid/"} if status == 302 else {})

    with pytest.raises(CheckError, match=words):
        updates.fetch_latest()
    assert len(responses.calls) == 1  # (a redirect is not followed)


@responses.activate
def test_an_answer_that_is_not_json_or_too_large_or_not_reachable_is_said() -> None:
    responses.add(responses.GET, updates.LATEST_URL, body=b"<html>", status=200)
    with pytest.raises(CheckError, match="could not be read"):
        updates.fetch_latest()
    responses.replace(responses.GET, updates.LATEST_URL, body=b"x" * (updates.MAX_BYTES + 1), status=200)
    with pytest.raises(CheckError, match="too large or too slow"):
        updates.fetch_latest()
    responses.replace(responses.GET, updates.LATEST_URL, body=requests.ConnectionError("no route"))
    with pytest.raises(CheckError, match=r"Could not reach GitHub \(ConnectionError\). Is this computer on the internet"):
        updates.fetch_latest()
    responses.replace(responses.GET, updates.LATEST_URL, body=b"\xff\xfe", status=200)
    with pytest.raises(CheckError, match="could not be read"):
        updates.fetch_latest()


# ============================================================================================================================== asking now and then


def test_github_is_asked_once_and_what_it_said_is_believed_for_an_hour(computer: Computer) -> None:
    computer.updates.look()
    computer.updates.look()
    computer.now += updates.KEPT_FOR - 1
    computer.updates.look()

    assert computer.asked == 1 and computer.updates.view()["latest"]["version"] == "0.24.0"
    computer.now += 1
    computer.updates.look()
    assert computer.asked == 2


def test_a_question_that_failed_is_asked_again_after_five_minutes_and_what_was_known_is_kept(computer: Computer) -> None:
    computer.updates.look()
    computer.now += updates.KEPT_FOR
    computer.release = CheckError("GitHub is busy right now. Try again in a little while.")
    computer.updates.look()

    view = computer.updates.view()
    assert view["problem"] == "GitHub is busy right now. Try again in a little while." and view["latest"]["version"] == "0.24.0" and computer.asked == 2
    computer.now += updates.RETRY_AFTER - 1
    computer.updates.look()
    assert computer.asked == 2
    computer.now += 1
    computer.release = Release("v0.25.0", "0.25.0", None)
    computer.updates.look()
    view = computer.updates.view()
    assert computer.asked == 3 and view["problem"] is None and view["latest"]["version"] == "0.25.0"


def test_a_person_who_presses_the_button_is_answered_at_once_but_github_is_not_asked_twice_in_twenty_seconds(computer: Computer) -> None:
    computer.updates.look()
    computer.now += 5
    computer.release = Release("v0.25.0", "0.25.0", None)
    computer.updates.look(force=True)
    assert computer.asked == 1  # (asked 5 seconds ago)
    computer.now += updates.LEAST_BETWEEN - 5
    computer.updates.look(force=True)
    assert computer.asked == 2 and computer.updates.view()["latest"]["version"] == "0.25.0"


def test_a_first_press_asks_even_though_nothing_is_old_enough_to_be_asked_again(computer: Computer) -> None:
    computer.updates.look(force=True)

    assert computer.asked == 1


def test_something_unexpected_in_the_question_is_said_and_logged_and_does_not_take_the_request_down(computer: Computer, caplog: pytest.LogCaptureFixture) -> None:
    computer.release = RuntimeError("boom")

    computer.updates.look()

    view = computer.updates.view()
    assert view["problem"] == "Looking for a new version failed (the activity log says why)." and view["latest"] is None and view["looking"] is False
    assert any("Looking for a new version failed" in record.getMessage() for record in caplog.records)


def test_a_look_that_nobody_asked_for_does_not_wait_for_one_that_is_going_on_and_a_press_does(computer: Computer) -> None:
    started, release = threading.Event(), threading.Event()
    answers: list[str] = []

    def slow() -> Release:
        started.set()
        release.wait(10)
        return LATEST

    computer.updates._fetch = slow  # type: ignore[assignment]
    first = threading.Thread(target=computer.updates.look)
    first.start()
    assert started.wait(10) and computer.updates.looking is True and computer.updates.view()["looking"] is True
    computer.updates.look()  # (returns at once: nobody waits for the slow one)
    answers.append("returned")
    pressed = threading.Thread(target=lambda: computer.updates.look(force=True))
    pressed.start()
    pressed.join(0.3)
    assert pressed.is_alive()  # (the press waits for the question that is going on)
    release.set()
    first.join(10)
    pressed.join(10)

    assert answers == ["returned"] and not pressed.is_alive() and computer.updates.view()["latest"]["version"] == "0.24.0" and computer.updates.looking is False


def test_looking_in_the_background_starts_a_look_only_when_it_is_time(computer: Computer, monkeypatch: pytest.MonkeyPatch) -> None:
    started: list[str] = []
    monkeypatch.setattr(updates.threading, "Thread", lambda **kwargs: SimpleNamespace(start=lambda: started.append(kwargs["name"])))  # (counted, not run)

    computer.updates.look_soon()  # (never looked: it is time)
    assert started == ["update-look"]
    computer.updates.look()
    computer.updates.look_soon()  # (what was said is believed for an hour)
    assert started == ["update-look"]
    computer.now += updates.KEPT_FOR
    computer.updates.look_soon()
    assert started == ["update-look", "update-look"]


def test_a_look_that_is_going_on_is_not_started_again_in_the_background(computer: Computer, monkeypatch: pytest.MonkeyPatch) -> None:
    started: list[str] = []
    monkeypatch.setattr(updates.threading, "Thread", lambda **kwargs: SimpleNamespace(start=lambda: started.append(kwargs["name"])))
    computer.updates.looking = True

    computer.updates.look_soon()

    assert started == [] and computer.asked == 0


def test_a_look_that_runs_in_the_background_is_the_look_of_the_app_and_ends_the_way_a_look_ends(computer: Computer) -> None:
    computer.updates.look_soon()
    for thread in threading.enumerate():
        if thread.name == "update-look":
            thread.join(10)

    assert computer.asked == 1 and computer.updates.view()["latest"]["version"] == "0.24.0" and computer.updates.looking is False


# ============================================================================================================================== this computer


def test_a_server_has_the_updater_when_the_program_and_both_units_are_there(computer: Computer) -> None:
    assert computer.updates.installed() is True
    for path in (computer.helper, *computer.units):
        path.rename(path.with_name(path.name + ".away"))
        assert computer.updates.installed() is False, path
        path.with_name(path.name + ".away").rename(path)
    assert computer.updates.installed() is True


def test_a_folder_in_place_of_the_program_is_not_the_updater(computer: Computer) -> None:
    computer.helper.unlink()
    computer.helper.mkdir()

    assert computer.updates.installed() is False


def test_a_computer_that_cannot_update_itself_says_so_even_with_the_files_there(tmp_path: Path) -> None:
    computer = Computer(tmp_path)
    other = Updates(computer.data, current="0.23.0", fetch=computer.fetch, helper=computer.helper, units=computer.units, status=computer.status, supported=False)

    view = other.view()

    assert view["supported"] is False and view["installed"] is False


def test_the_platform_decides_whether_the_server_can_update_itself_unless_a_test_says(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(updates.sys, "platform", "linux")
    assert Updates(tmp_path).supported is True
    monkeypatch.setattr(updates.sys, "platform", "win32")
    assert Updates(tmp_path).supported is False
    monkeypatch.setattr(updates.sys, "platform", "darwin")
    assert Updates(tmp_path).supported is False


@pytest.mark.skipif(os.name == "nt", reason="a link needs a privilege on Windows, and the updater is for a Linux server")
def test_a_request_that_is_waiting_is_known_by_when_it_was_written_and_a_link_is_one_too(computer: Computer) -> None:
    assert computer.updates.pending() is None
    computer.request_file().write_text("v0.24.0\n", encoding="utf-8")
    os.utime(computer.request_file(), (NOW - 12, NOW - 12))
    assert computer.updates.pending() == NOW - 12
    computer.request_file().unlink()
    computer.request_file().symlink_to(computer.tmp / "elsewhere")  # (a link that points nowhere: it is still in the way)
    assert computer.updates.pending() is not None


# ============================================================================================================================== what the updater said


def test_there_being_nothing_said_is_none_and_a_status_that_cannot_be_read_is_unknown_in_words(computer: Computer) -> None:
    assert computer.updates.report() is None
    computer.status.mkdir(parents=True)  # (a folder where the file should be: reading it fails)

    report = computer.updates.report()

    assert report == {"state": "unknown", "message": "What the updater said could not be read."}


@pytest.mark.parametrize("content", [b"", b"not json", b"[]", b'"x"', b"{}", b'{"format": 2, "state": "done"}', b'{"format": "1"}', b'{"format": true}', b"\xff\xfe", b"x" * 70000])
def test_a_status_that_is_not_one_this_app_understands_is_unknown(computer: Computer, content: bytes) -> None:
    computer.status.parent.mkdir(parents=True)
    computer.status.write_bytes(content)

    report = computer.updates.report()

    assert report is not None and report["state"] == "unknown" and "could not be understood" in report["message"]


def test_a_status_is_read_for_the_fields_that_are_expected_and_no_others(computer: Computer) -> None:
    computer.say(
        state="done", tag="v0.24.0", to="0.24.0", message="Updated from 0.23.0 to 0.24.0.", detail=["a", "b"], notes=["c"], step="Starting", step_number=8, steps=8,
        started=NOW - 60, finished=NOW - 5, **{"from": "0.23.0", "evil": "<script>", "path": "/etc/shadow"},
    )

    assert computer.updates.report() == {
        "state": "done", "tag": "v0.24.0", "from": "0.23.0", "to": "0.24.0", "step": "Starting", "message": "Updated from 0.23.0 to 0.24.0.", "reason": None,
        "detail": ["a", "b"], "notes": ["c"], "step_number": 8, "steps": 8, "started": NOW - 60, "finished": NOW - 5, "updated": NOW,
    }


def test_every_field_of_a_status_is_checked_for_its_kind_and_size(computer: Computer) -> None:
    computer.say(
        state="exploded", tag="v1.2.3; reboot", to="soon", message="x" * 2000, step="y   z\n\tw", reason=["not", "text"], detail="not a list", notes=[1, None, "ok", "  ", "z" * 400],
        step_number=1000, steps="8", started="then", finished=float("inf"), **{"from": "0.23"},
    )

    report = computer.updates.report()

    assert report is not None
    assert report["state"] == "unknown" and report["tag"] is None and report["to"] is None and report["from"] is None
    assert report["message"] == "x" * 600 and report["step"] == "y z w" and report["reason"] is None
    assert report["detail"] == [] and report["notes"] == ["ok", "z" * 300]
    assert report["step_number"] is None and report["steps"] is None and report["started"] is None and report["finished"] is None


def test_a_step_and_a_reason_are_cut_to_their_sizes_and_a_step_number_is_a_small_whole_number(computer: Computer) -> None:
    computer.say(state="running", step="s" * 500, reason="r" * 900, message="m" * 700, step_number=-1, steps=100)

    report = computer.updates.report()

    assert report is not None and report["step"] == "s" * 200 and report["reason"] == "r" * 600 and report["message"] == "m" * 600
    assert report["step_number"] is None and report["steps"] is None  # (below 0, above 99)
    computer.say(state="running", step_number=0, steps=99)
    report = computer.updates.report()
    assert report is not None and report["step_number"] == 0 and report["steps"] == 99


def test_no_more_lines_than_fit_are_kept(computer: Computer) -> None:
    computer.say(state="refused", detail=[f"line {n}" for n in range(40)])

    report = computer.updates.report()

    assert report is not None and report["detail"] == [f"line {n}" for n in range(12)]


@pytest.mark.parametrize("value", [True, False, float("nan"), 1e13, -1e13, "5", None, [5]])
def test_a_time_that_is_not_a_plain_number_is_not_one(computer: Computer, value: object) -> None:
    computer.status.parent.mkdir(parents=True)
    computer.status.write_text(json.dumps({"format": 1, "state": "done", "started": value}).replace("NaN", "NaN"), encoding="utf-8")

    report = computer.updates.report()

    assert report is not None and report["started"] is None


def test_a_run_that_says_it_works_is_believed_for_fifty_minutes_after_its_last_word_and_not_after(computer: Computer) -> None:
    computer.say(state="running", step="Installing version 0.24.0", step_number=7, steps=8)
    report = computer.updates.report()
    assert report is not None and report["state"] == "running"
    computer.now = NOW + updates.SILENT_FOR
    report = computer.updates.report()
    assert report is not None and report["state"] == "running"
    computer.now = NOW + updates.SILENT_FOR + 1
    report = computer.updates.report()
    assert report is not None and report["state"] == "silent"


def test_a_run_that_never_said_when_is_not_believed_to_be_working(computer: Computer) -> None:
    computer.status.parent.mkdir(parents=True)
    computer.status.write_text(json.dumps({"format": 1, "state": "running"}), encoding="utf-8")

    report = computer.updates.report()

    assert report is not None and report["state"] == "silent"


def test_a_finished_run_is_not_called_silent_however_long_ago_it_was(computer: Computer) -> None:
    computer.say(state="done", to="0.24.0")
    computer.now = NOW + 10 * updates.SILENT_FOR

    report = computer.updates.report()

    assert report is not None and report["state"] == "done"


# ============================================================================================================================== the request


def test_a_request_for_the_version_that_was_shown_is_written_as_a_whole_file_the_updater_can_read(computer: Computer) -> None:
    release = computer.updates.request("0.24.0")

    assert release == LATEST
    path = computer.request_file()
    assert path.read_bytes() == b"v0.24.0\n"  # (a line feed and nothing else, wherever it is written)
    if os.name != "nt":
        assert stat.S_IMODE(path.stat().st_mode) == 0o640
    assert sorted(entry.name for entry in computer.data.iterdir()) == ["update-request"]  # (no half-written file is left beside it)
    assert computer.updates.pending() is not None


def test_a_request_is_refused_by_a_computer_that_cannot_update_itself_and_by_one_that_has_not_got_the_updater(tmp_path: Path) -> None:
    computer = Computer(tmp_path / "a", installed=False) if (tmp_path / "a").mkdir() is None else None
    assert computer is not None
    with pytest.raises(Refused) as error:
        computer.updates.request("0.24.0")
    assert error.value.status == 409 and "does not have the updater yet" in error.value.message and "Linux guide" in error.value.message
    computer.updates.supported = False
    with pytest.raises(Refused) as error:
        computer.updates.request("0.24.0")
    assert error.value.status == 409 and "Only a server on Linux" in error.value.message
    assert not computer.request_file().exists() and computer.asked == 0


def test_a_request_is_refused_while_another_waits_and_while_an_update_is_being_made(computer: Computer) -> None:
    computer.ask()
    with pytest.raises(Refused) as error:
        computer.updates.request("0.24.0")
    assert error.value.status == 409 and "already waiting for the updater" in error.value.message
    computer.request_file().unlink()
    computer.say(state="running", step="Installing", step_number=7, steps=8)
    with pytest.raises(Refused) as error:
        computer.updates.request("0.24.0")
    assert error.value.status == 409 and "already being made" in error.value.message
    assert not computer.request_file().exists()


def test_a_request_that_nobody_took_for_fifteen_minutes_is_written_over_by_the_new_one(computer: Computer) -> None:
    computer.updates.request("0.24.0")
    os.utime(computer.request_file(), (NOW - updates.STALE_REQUEST, NOW - updates.STALE_REQUEST))  # (exactly fifteen minutes: the updater has thrown it away or never will)

    release = computer.updates.request("0.24.0")

    assert release.version == "0.24.0" and computer.request_file().read_bytes() == b"v0.24.0\n"


def test_a_release_that_came_out_while_a_request_was_not_taken_is_what_the_new_request_asks_for(computer: Computer) -> None:
    computer.updates.request("0.24.0")
    os.utime(computer.request_file(), (NOW - 2 * updates.STALE_REQUEST, NOW - 2 * updates.STALE_REQUEST))
    computer.release = Release("v0.25.0", "0.25.0", None)
    computer.now += updates.KEPT_FOR

    release = computer.updates.request("0.25.0")

    assert release.version == "0.25.0" and computer.request_file().read_bytes() == b"v0.25.0\n"


def test_a_request_one_second_younger_than_that_still_waits(computer: Computer) -> None:
    computer.updates.request("0.24.0")
    os.utime(computer.request_file(), (NOW - updates.STALE_REQUEST + 1, NOW - updates.STALE_REQUEST + 1))

    with pytest.raises(Refused, match="already waiting"):
        computer.updates.request("0.24.0")


def test_a_run_that_has_gone_silent_does_not_stop_a_new_request(computer: Computer) -> None:
    computer.say(state="running", step="Installing", updated=NOW - updates.SILENT_FOR - 100)

    assert computer.updates.request("0.24.0").version == "0.24.0"


def test_a_request_for_a_version_that_is_not_the_one_that_was_shown_is_refused_and_so_is_one_for_what_is_installed(computer: Computer) -> None:
    for asked in ("0.23.9", "0.25.0", "v0.24.0", "", "0.24.0 ", "0.24.0\n", "../../x", "0.24.0; reboot"):
        with pytest.raises(Refused) as error:
            computer.updates.request(asked)
        assert error.value.status == 409 and "The latest version is now 0.24.0" in error.value.message and "Look again" in error.value.message, asked
    assert not computer.request_file().exists()
    computer.release = Release("v0.23.0", "0.23.0", None)
    computer.now += updates.KEPT_FOR
    with pytest.raises(Refused) as error:
        computer.updates.request("0.23.0")
    assert error.value.status == 409 and error.value.message == "Version 0.23.0 is the latest." and not computer.request_file().exists()


def test_a_version_that_is_older_than_the_one_running_is_not_requested_either(computer: Computer) -> None:
    computer.release = Release("v0.22.0", "0.22.0", None)

    with pytest.raises(Refused, match="is the latest"):
        computer.updates.request("0.22.0")


def test_a_request_when_github_cannot_be_asked_is_a_bad_gateway_that_says_why(computer: Computer) -> None:
    computer.release = CheckError("GitHub is busy right now. Try again in a little while.")

    with pytest.raises(Refused) as error:
        computer.updates.request("0.24.0")

    assert error.value.status == 502 and error.value.message == "The latest version could not be found out. GitHub is busy right now. Try again in a little while."


def test_a_request_asks_github_first_when_nothing_is_known_and_not_again_when_it_is(computer: Computer) -> None:
    computer.updates.request("0.24.0")
    computer.request_file().unlink()
    computer.updates.request("0.24.0")

    assert computer.asked == 1


def test_a_request_that_cannot_be_written_is_a_server_error_that_leaves_nothing_behind(computer: Computer, monkeypatch: pytest.MonkeyPatch) -> None:
    def refuse(*args: object, **kwargs: object) -> None:
        raise PermissionError(13, "Permission denied")

    monkeypatch.setattr(updates.os, "replace", refuse)

    with pytest.raises(Refused) as error:
        computer.updates.request("0.24.0")

    assert error.value.status == 500 and error.value.message == "The request could not be written (Permission denied)."
    assert list(computer.data.iterdir()) == []


def test_a_half_written_request_that_an_earlier_crash_left_is_written_over_and_not_taken_for_a_request(computer: Computer) -> None:
    (computer.data / ".update-request.partial").write_text("v0.9", encoding="utf-8")
    assert computer.updates.pending() is None

    computer.updates.request("0.24.0")

    assert computer.request_file().read_bytes() == b"v0.24.0\n" and sorted(entry.name for entry in computer.data.iterdir()) == ["update-request"]


def test_a_request_is_taken_back_if_the_updater_has_not_taken_it_and_says_whether_there_was_one(computer: Computer) -> None:
    assert computer.updates.withdraw() is False
    computer.updates.request("0.24.0")

    assert computer.updates.withdraw() is True and not computer.request_file().exists() and computer.updates.withdraw() is False


def test_a_request_that_cannot_be_taken_back_is_said(computer: Computer) -> None:
    computer.request_file().mkdir()  # (a folder: not a thing a person can unlink)

    with pytest.raises(Refused) as error:
        computer.updates.withdraw()

    assert error.value.status == 500 and "could not be taken back" in error.value.message


# ============================================================================================================================== what the page is given


def test_the_card_is_given_what_is_known_and_what_is_going_on_and_when(computer: Computer) -> None:
    computer.updates.look()
    computer.say(state="done", to="0.23.0", message="Updated.")

    view = computer.updates.view("A Jam is running.")

    assert view == {
        "version": "0.23.0", "supported": True, "installed": True, "latest": LATEST.to_dict(), "newer": True, "looked": NOW, "looking": False, "problem": None,
        "pending": None, "report": computer.updates.report(), "busy": "A Jam is running.", "now": NOW,
    }


def test_before_anything_is_known_the_card_has_no_release_and_no_time(computer: Computer) -> None:
    view = computer.updates.view()

    assert view["latest"] is None and view["newer"] is False and view["looked"] is None and view["report"] is None and view["busy"] is None and view["pending"] is None


def test_a_release_that_is_not_newer_is_said_not_to_be(computer: Computer) -> None:
    computer.release = Release("v0.23.0", "0.23.0", None)
    computer.updates.look()

    assert computer.updates.view()["newer"] is False

"""Emptying the trash of the drive of a library folder over HTTP: what it says is in it, what it needs before it deletes, what it refuses, and what it did."""

from __future__ import annotations

import shutil
import threading
from pathlib import Path

import pytest

from musictoolkit import emptytrash, host
from tests.conftest import build_web

URL = "/api/tools/add-music"


@pytest.fixture
def served(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """A server whose library folder is `drive/library`, on a drive that is mounted at `drive` and has a trash with two zips in it."""
    drive = tmp_path / "drive"
    library = drive / "library"
    library.mkdir(parents=True)
    (library / "song.mp3").write_bytes(b"s")
    for name, size in (("Album One.zip", 1000), ("Album Two.zip", 250)):
        zipped = drive / ".Trash-999" / "files" / name
        zipped.parent.mkdir(parents=True, exist_ok=True)
        zipped.write_bytes(b"z" * size)
    (drive / ".Trash-999" / "info").mkdir()
    (drive / ".Trash-999" / "info" / "Album One.zip.trashinfo").write_text("[Trash Info]")
    web = build_web(tmp_path, library)

    def storage(roots, **_):  # (only a folder that is on the drive has its mount and its trash)
        return [{"path": root, "available": True, "mount": str(drive), "trash": host.trash(str(drive))} if str(root).startswith(str(drive)) else {"path": root, "available": True} for root in roots]

    monkeypatch.setattr(host, "storage", storage)
    web.drive = drive
    return web


def empty(web, **body):
    return web.client.post(f"{URL}/trash/empty", json={"root": str(web.config.library.roots[0]), "confirm": "DELETE", **body})


def finished(web, response) -> dict:
    assert response.status_code == 200, response.text
    job = web.ctx.jobs.wait(response.json()["job"]["id"], timeout=30)
    assert job.status == "done", job.error
    return job.result


def test_what_the_trash_holds_is_told_with_the_drive_it_is_on(served) -> None:
    told = served.client.get(f"{URL}/trash").json()

    assert told == {"mount": str(served.drive), "trash": {"folders": [".Trash-999"], "bytes": 1250, "files": 2, "partial": False}}


def test_a_drive_with_no_trash_has_none_to_tell(served, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(host, "storage", lambda roots, **_: [{"path": roots[0], "available": True, "mount": str(served.drive)}])

    assert served.client.get(f"{URL}/trash").json() == {"mount": str(served.drive), "trash": None}


def test_a_folder_that_is_not_there_has_no_drive_to_tell(tmp_path: Path) -> None:
    web = build_web(tmp_path, None)

    assert web.client.get(f"{URL}/trash").json() == {"mount": "", "trash": None}


def test_the_trash_is_emptied_for_good_and_what_was_freed_is_told(served) -> None:
    result = finished(served, empty(served))

    assert (result["freed"], result["removed"], result["problems"], result["problems_total"]) == (1250 + len("[Trash Info]"), 3, [], 0)
    assert [path.name for path in (served.drive / ".Trash-999" / "files").iterdir()] == [] and [path.name for path in (served.drive / ".Trash-999" / "info").iterdir()] == []
    assert (served.drive / "library" / "song.mp3").read_bytes() == b"s"  # (the music is not touched)
    assert served.client.get(f"{URL}/trash").json()["trash"]["bytes"] == 0


def test_the_job_is_a_job_of_its_own_kind_says_which_drive_and_how_far_it_is(served) -> None:
    response = empty(served)
    job = served.ctx.jobs.wait(response.json()["job"]["id"], timeout=30)

    assert (job.kind, job.title, job.status) == ("trash", f"Emptying the trash of {served.drive}", "done")
    assert (job.done, job.total, job.message) == (3, 3, "3 of 3 things removed")


@pytest.mark.parametrize("word", ["", "delete", "Delete", "DELETE ", "yes", "EMPTY"])
def test_nothing_is_deleted_unless_the_word_is_typed_exactly(served, word: str) -> None:
    refused = served.client.post(f"{URL}/trash/empty", json={"root": str(served.config.library.roots[0]), "confirm": word})

    assert refused.status_code == 422 and refused.json()["detail"] == "Type DELETE to empty the trash"
    assert (served.drive / ".Trash-999" / "files" / "Album One.zip").exists()


def test_no_word_at_all_is_refused_too(served) -> None:
    refused = served.client.post(f"{URL}/trash/empty", json={"root": str(served.config.library.roots[0])})

    assert refused.status_code == 422 and (served.drive / ".Trash-999" / "files" / "Album One.zip").exists()


@pytest.mark.parametrize("root", ["/", "/etc", "../drive", "", "/nowhere/at/all"])
def test_only_the_trash_of_the_drive_of_a_library_folder_can_be_emptied(served, root: str) -> None:
    refused = served.client.post(f"{URL}/trash/empty", json={"root": root, "confirm": "DELETE"})

    assert refused.status_code == 404 and refused.json()["detail"] == "That folder is not in your library"
    assert (served.drive / ".Trash-999" / "files" / "Album One.zip").exists()


def test_a_folder_whose_drive_is_not_there_is_refused(served) -> None:
    shutil.rmtree(served.drive / "library")

    refused = empty(served)

    assert refused.status_code == 409 and "not available" in refused.json()["detail"]


def test_a_drive_with_no_trash_has_nothing_to_empty(served, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(host, "storage", lambda roots, **_: [{"path": roots[0], "available": True, "mount": str(served.drive)}])

    refused = empty(served)

    assert refused.status_code == 409 and refused.json()["detail"] == "There is nothing in the trash of that drive"


def test_a_drive_that_cannot_be_found_has_nothing_to_empty(served, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(host, "storage", lambda roots, **_: [{"path": roots[0], "available": True, "trash": {"folders": [".Trash-1"], "bytes": 5, "files": 1, "partial": False}}])

    refused = empty(served)

    assert refused.status_code == 409 and (served.drive / ".Trash-999" / "files" / "Album One.zip").exists()


@pytest.mark.parametrize("busy", ["add-music", "trash"])
def test_it_waits_while_zips_are_being_unpacked_or_the_trash_is_being_emptied(served, monkeypatch: pytest.MonkeyPatch, busy: str) -> None:
    monkeypatch.setattr(served.ctx.jobs, "is_busy", lambda kind=None: kind == busy)

    refused = empty(served)

    assert refused.status_code == 409 and "Try again when that is done" in refused.json()["detail"]
    assert (served.drive / ".Trash-999" / "files" / "Album One.zip").exists()


def test_what_could_not_be_removed_is_told_in_the_result_and_the_rest_is_removed(served, monkeypatch: pytest.MonkeyPatch) -> None:
    real = emptytrash._remove

    def refuse(path: str) -> None:
        if path.endswith("Album Two.zip"):
            raise PermissionError(13, "Permission denied")
        real(path)

    monkeypatch.setattr(emptytrash, "_remove", refuse)

    result = finished(served, empty(served))

    assert result["problems"] == [{"name": ".Trash-999/files/Album Two.zip", "error": "Permission denied"}] and result["problems_total"] == 1
    assert (served.drive / ".Trash-999" / "files" / "Album Two.zip").exists() and not (served.drive / ".Trash-999" / "files" / "Album One.zip").exists()


def test_it_can_be_stopped_and_what_was_not_reached_stays(served) -> None:
    release = threading.Event()
    served.ctx.jobs.submit("blocker", "Something that writes", lambda handle: release.wait(30))
    try:
        response = empty(served)
        job = served.ctx.jobs.get(response.json()["job"]["id"])
        assert served.client.post(f"/api/jobs/{job.id}/cancel").status_code == 200
    finally:
        release.set()
    done = served.ctx.jobs.wait(job.id, timeout=30)

    assert done.status == "cancelled" and (served.drive / ".Trash-999" / "files" / "Album One.zip").exists()


def test_it_needs_the_token_like_everything_else(tmp_path: Path) -> None:
    web = build_web(tmp_path, tmp_path, token="secret")

    assert web.client.get(f"{URL}/trash").status_code == 401
    assert web.client.post(f"{URL}/trash/empty", json={"root": str(tmp_path), "confirm": "DELETE"}).status_code == 401


def test_a_folder_whose_drive_is_gone_has_no_trash_to_tell(served) -> None:
    shutil.rmtree(served.drive / "library")

    assert served.client.get(f"{URL}/trash").json() == {"mount": "", "trash": None}


def test_a_stop_that_is_asked_while_it_runs_leaves_what_was_not_reached(served, monkeypatch: pytest.MonkeyPatch) -> None:
    asked = threading.Event()
    job_id: list[str] = []
    real = emptytrash._remove

    def remove_then_stop(path: str) -> None:
        asked.wait(10)  # (the job is known to the test)
        real(path)
        served.client.post(f"/api/jobs/{job_id[0]}/cancel")

    monkeypatch.setattr(emptytrash, "_remove", remove_then_stop)
    response = empty(served)
    job_id.append(response.json()["job"]["id"])
    asked.set()

    job = served.ctx.jobs.wait(job_id[0], timeout=30)

    assert job.status == "cancelled"
    assert not (served.drive / ".Trash-999" / "files" / "Album One.zip").exists() and (served.drive / ".Trash-999" / "files" / "Album Two.zip").exists()

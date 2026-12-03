"""Files that cannot be played over HTTP: the albums that have them, and moving their files to the trash (confirmed, one job, each file looked at again) so that the music can be added again."""

from __future__ import annotations

import shutil
import threading
import time
from pathlib import Path

import pytest

from musictoolkit.web.routers import unplayable
from tests.conftest import build_web, scan
from tests.test_unplayable import build_library

URL = "/api/tools/unplayable"


@pytest.fixture
def library(tmp_path: Path):
    files = build_library(tmp_path / "music")
    web = build_web(tmp_path, tmp_path / "music")
    scan(web)
    return web, files


@pytest.fixture
def fake_bin(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> list[str]:
    """Keep the tests off the real trash: 'moving to the trash' puts the file in a folder that a test can look in."""
    folder = tmp_path / "bin"
    folder.mkdir()
    thrown: list[str] = []

    def trash(path: str) -> None:
        thrown.append(Path(path).name)
        Path(path).rename(folder / f"{len(thrown)}-{Path(path).name}")

    monkeypatch.setattr("send2trash.send2trash", trash)
    return thrown


def finished(web, response) -> dict:
    assert response.status_code == 200, response.text
    job = web.ctx.jobs.wait(response.json()["job"]["id"], timeout=60)
    assert job.status == "done", job.error
    return job.result


def ids_of(web, *titles: str) -> list[int]:
    with web.ctx.db() as conn:
        return [row["id"] for title in titles for row in conn.execute("SELECT id FROM tracks WHERE title = ?", (title,)).fetchall()]


# ============================================================================================================================== what there is


def test_the_page_is_told_how_many_files_albums_and_bytes_there_are(library) -> None:
    web, files = library

    info = web.client.get(f"{URL}/info").json()

    assert info == {"has_folders": True, "files": 4, "albums": 2, "bytes": sum(files[t].stat().st_size for t in ("Adam and Eve", "Phobia", "Delicious", "Kelp"))}


def test_a_library_with_no_folder_says_so(tmp_path: Path) -> None:
    web = build_web(tmp_path, None)

    assert web.client.get(f"{URL}/info").json() == {"has_folders": False, "files": 0, "albums": 0, "bytes": 0}


def test_the_albums_are_listed_with_their_files(library) -> None:
    web, _ = library

    page = web.client.get(f"{URL}/albums").json()

    assert page["total"] == 2
    low, wheel = page["items"]
    assert (low["artist"], low["album"], low["songs"], low["total"], low["playable"], low["whole"]) == ("Aurora Vale", "Low Tide", 1, 3, 2, False)
    assert (wheel["artist"], wheel["album"], wheel["songs"], wheel["total"], wheel["playable"], wheel["whole"]) == ("Catherine Wheel", "Adam and Eve", 3, 3, 0, True)
    assert [row["file"] for row in wheel["rows"]] == ["01 - Adam and Eve.mp3", "02 - Phobia.mp3", "03 - Delicious.mp3"] and wheel["ids"] == [row["id"] for row in wheel["rows"]]


def test_the_list_is_cut_into_pages(library) -> None:
    web, _ = library

    first = web.client.get(f"{URL}/albums", params={"limit": 1}).json()
    rest = web.client.get(f"{URL}/albums", params={"offset": 1, "limit": 1}).json()
    nothing = web.client.get(f"{URL}/albums", params={"offset": 9}).json()

    assert (first["total"], [a["album"] for a in first["items"]], [a["album"] for a in rest["items"]], nothing) == (2, ["Low Tide"], ["Adam and Eve"], {"total": 2, "items": []})
    assert len(web.client.get(f"{URL}/albums", params={"limit": 0}).json()["items"]) == 1  # (at least one)
    assert web.client.get(f"{URL}/albums", params={"offset": -4, "limit": 1}).json()["items"][0]["album"] == "Low Tide"


def test_a_page_is_twenty_albums_and_the_biggest_is_a_hundred(library, monkeypatch: pytest.MonkeyPatch) -> None:
    web, _ = library
    assert (unplayable.PAGE, unplayable.MAX_PAGE) == (20, 100)
    monkeypatch.setattr(unplayable, "MAX_PAGE", 1)

    assert len(web.client.get(f"{URL}/albums", params={"limit": 50}).json()["items"]) == 1


def test_it_needs_the_token_like_everything_else(tmp_path: Path) -> None:
    web = build_web(tmp_path, None, token="secret")

    assert web.client.get(f"{URL}/info").status_code == 401 and web.client.get(f"{URL}/albums").status_code == 401
    assert web.client.post(f"{URL}/trash", json={"ids": [1], "confirm": True}).status_code == 401
    assert web.client.get(f"{URL}/info", headers={"x-mtk-token": "secret"}).status_code == 200


# ============================================================================================================================== moving them


def test_the_files_of_the_songs_that_are_chosen_go_to_the_trash_as_one_job_and_the_rest_stay(library, fake_bin) -> None:
    web, files = library
    chosen = ids_of(web, "Adam and Eve", "Phobia", "Delicious")

    response = web.client.post(f"{URL}/trash", json={"ids": chosen, "confirm": True})
    job = web.ctx.jobs.wait(response.json()["job"]["id"], timeout=60)

    assert (job.kind, job.title, job.status) == ("unplayable-trash", "Moving 3 files to the trash", "done")
    assert (job.result["moved"], job.result["skipped"], job.result["errors"], job.result["errors_total"], job.result["tidied_folders"]) == (3, 0, [], 0, 2)  # (the folder of the album, and the folder of the artist that it leaves empty)
    assert job.result["freed"] > 0
    assert sorted(name for name in fake_bin if name.endswith(".mp3")) == ["01 - Adam and Eve.mp3", "02 - Phobia.mp3", "03 - Delicious.mp3"] and "01 - Adam and Eve.lrc" in fake_bin
    assert files["Kelp"].exists() and files["Salt and Stone"].exists()
    assert web.client.get(f"{URL}/info").json()["albums"] == 1


def test_every_file_with_no_audio_can_be_chosen_at_once(library, fake_bin) -> None:
    web, files = library

    done = finished(web, web.client.post(f"{URL}/trash", json={"everything": True, "confirm": True}))

    assert (done["moved"], done["skipped"]) == (4, 0)
    assert web.client.get(f"{URL}/info").json()["files"] == 0 and files["Salt and Stone"].exists() and files["Gravel Dust"].exists()


def test_a_song_that_plays_is_refused_by_name_and_left(library, fake_bin) -> None:
    web, files = library

    done = finished(web, web.client.post(f"{URL}/trash", json={"ids": ids_of(web, "Salt and Stone"), "confirm": True}))

    assert (done["moved"], done["skipped"], done["errors"][0]["error"]) == (0, 1, "That song is not a file with no audio any more")
    assert files["Salt and Stone"].exists() and fake_bin == []


def test_a_song_asked_for_twice_is_moved_once(library, fake_bin) -> None:
    web, _ = library
    (kelp,) = ids_of(web, "Kelp")

    response = web.client.post(f"{URL}/trash", json={"ids": [kelp, kelp], "confirm": True})

    assert response.json()["job"]["title"] == "Moving 1 file to the trash", "the files that were asked for are counted once"
    job = web.ctx.jobs.wait(response.json()["job"]["id"], timeout=60)
    assert (job.result["moved"], job.result["skipped"]) == (1, 0)


def test_the_job_is_titled_by_the_files_that_were_asked_for_in_the_singular_too(library, fake_bin) -> None:
    web, _ = library

    response = web.client.post(f"{URL}/trash", json={"ids": ids_of(web, "Kelp"), "confirm": True})

    assert web.ctx.jobs.wait(response.json()["job"]["id"], timeout=60).title == "Moving 1 file to the trash"


def test_a_move_tells_how_far_it_has_got_and_a_stop_keeps_what_was_moved(library, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    web, files = library
    chosen = ids_of(web, "Adam and Eve", "Phobia", "Delicious")
    gate, thrown, folder = threading.Event(), [], tmp_path / "held"
    folder.mkdir()

    def slow(path: str) -> None:
        thrown.append(path)
        if len(thrown) == 3:  # (the third call, the second song, waits until the test lets it go: the first song has a lyrics file, which is the second call)
            gate.wait(timeout=30)
        shutil.move(path, folder / f"{len(thrown)}-{Path(path).name}")

    monkeypatch.setattr("send2trash.send2trash", slow)
    try:
        job_id = web.client.post(f"{URL}/trash", json={"ids": chosen, "confirm": True}).json()["job"]["id"]
        deadline = time.time() + 20
        while len(thrown) < 3 and time.time() < deadline:
            time.sleep(0.02)
        job = web.ctx.jobs.get(job_id)
        assert (job.status, job.done, job.total, job.message) == ("running", 1, 3, "1 of 3 files")
        assert web.client.post(f"/api/jobs/{job_id}/cancel").status_code == 200
    finally:
        gate.set()

    job = web.ctx.jobs.wait(job_id, timeout=30)
    assert job.status == "cancelled" and len(thrown) == 3, "the file that was being moved is moved, and the next one is never started"
    assert ids_of(web, "Adam and Eve") == [] and ids_of(web, "Phobia") == [], "the two that went are forgotten"
    assert ids_of(web, "Delicious") == [chosen[2]] and files["Delicious"].exists(), "the third was never touched"


def test_a_long_list_is_counted_with_commas_and_only_the_first_problems_are_kept(library) -> None:
    web, _ = library

    response = web.client.post(f"{URL}/trash", json={"ids": list(range(900_000, 901_200)), "confirm": True})

    assert response.json()["job"]["title"] == "Moving 1,200 files to the trash"
    job = web.ctx.jobs.wait(response.json()["job"]["id"], timeout=60)
    assert (job.result["skipped"], job.result["errors_total"], len(job.result["errors"])) == (1200, 1200, 20)
    assert job.result["errors"][0] == {"file": "A song", "error": "It is not in the library any more"}


# ============================================================================================================================== what is refused


def test_nothing_is_moved_unless_it_is_confirmed(library, fake_bin) -> None:
    web, files = library

    for body in ({"ids": ids_of(web, "Kelp")}, {"ids": ids_of(web, "Kelp"), "confirm": False}, {"everything": True}):
        refused = web.client.post(f"{URL}/trash", json=body)

        assert refused.status_code == 422 and refused.json()["detail"] == "Confirm that these files should be moved to the trash"
    assert files["Kelp"].exists() and fake_bin == []


@pytest.mark.parametrize("body", [{}, {"ids": [1], "everything": True}])
def test_a_choice_that_is_not_one_is_refused(library, fake_bin, body: dict) -> None:
    web, files = library

    refused = web.client.post(f"{URL}/trash", json={**body, "confirm": True})

    assert refused.status_code == 422 and refused.json()["detail"] == "Choose songs, or everything"
    assert files["Kelp"].exists() and fake_bin == []


def test_nothing_to_move_is_said(tmp_path: Path, fake_bin) -> None:
    from tests.conftest import make_track  # noqa: PLC0415

    make_track(tmp_path / "music" / "A" / "B", "01 - T.mp3", "tone_12s.mp3", title="T", artist="A", album="B", tracknumber=1)
    web = build_web(tmp_path, tmp_path / "music")
    scan(web)

    for body in ({"ids": [], "confirm": True}, {"everything": True, "confirm": True}):
        refused = web.client.post(f"{URL}/trash", json=body)

        assert refused.status_code == 422 and refused.json()["detail"] == "There is nothing to move"


def test_nothing_is_moved_while_the_library_is_being_read_or_written_to(library, fake_bin, monkeypatch: pytest.MonkeyPatch) -> None:
    web, files = library
    (kelp,) = ids_of(web, "Kelp")

    for kind in ("scan", "tags", "organize", "organize-undo", "dedupe", "dedupe-restore", "dedupe-purge", "unplayable-trash"):
        monkeypatch.setattr(web.ctx.jobs, "is_busy", lambda asked=None, busy=kind: asked == busy)
        refused = web.client.post(f"{URL}/trash", json={"ids": [kelp], "confirm": True})

        assert refused.status_code == 409, kind
        assert refused.json()["detail"] == "The library is being read or written to. Try again when that is done."
    assert files["Kelp"].exists() and fake_bin == []


def test_a_file_that_cannot_be_moved_is_told_in_the_result_and_its_song_stays(library, monkeypatch: pytest.MonkeyPatch) -> None:
    web, files = library

    def refuse(path: str) -> None:
        raise PermissionError("the trash is full")

    monkeypatch.setattr("send2trash.send2trash", refuse)

    done = finished(web, web.client.post(f"{URL}/trash", json={"ids": ids_of(web, "Kelp"), "confirm": True}))

    assert (done["moved"], done["skipped"]) == (0, 1) and done["errors"] == [{"file": "02 - Kelp.mp3", "error": "Could not move it to the trash (the trash is full)"}]
    assert files["Kelp"].exists() and ids_of(web, "Kelp")


def test_a_look_at_the_library_afterwards_has_the_album_gone_and_a_scan_does_not_bring_it_back(library, fake_bin) -> None:
    web, _ = library
    finished(web, web.client.post(f"{URL}/trash", json={"ids": ids_of(web, "Adam and Eve", "Phobia", "Delicious"), "confirm": True}))

    scan(web)

    assert [a["album"] for a in web.client.get(f"{URL}/albums").json()["items"]] == ["Low Tide"]
    with web.ctx.db() as conn:
        assert conn.execute("SELECT COUNT(*) AS n FROM tracks WHERE title IN ('Phobia', 'Delicious', 'Adam and Eve')").fetchone()["n"] == 0

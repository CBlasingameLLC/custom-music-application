"""The Add music API: the folder for new music inside a library folder, the unpacking of the zips in it as a job, the scan that follows, and what Organize files
then does with the songs (ingest/unpack.py, web/routers/addmusic.py)."""

from __future__ import annotations

import threading
import zipfile
from pathlib import Path

import pytest

from musictoolkit.ingest import unpack
from tests.conftest import build_web, make_track, scan, zip_album

SCHEME = "{album_artist}/{album}/{track:02d} - {title}.{ext}"
NORTHERN = [("01 Glacier.mp3", "Glacier", 1), ("02 Polar Night.mp3", "Polar Night", 2), ("03 Drift.mp3", "Drift", 3)]
STATIC = [("01 Wires.mp3", "Wires", 1), ("02 Neon Rain.mp3", "Neon Rain", 2)]


@pytest.fixture
def shelf(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """A library that is not empty, scanned, with its folder for new music made; the trash is a list, not this computer's."""
    root = tmp_path / "music"
    make_track(root / "Aurora Vale" / "Low Tide", "01 - Salt and Stone.mp3", title="Salt and Stone", artist="Aurora Vale", albumartist="Aurora Vale", album="Low Tide", tracknumber=1)
    web = build_web(tmp_path, root)
    scan(web)
    web.root = web.config.library.roots[0]
    web.new = Path(web.root) / "_new"
    web.trashed = []
    monkeypatch.setattr(unpack, "_to_trash", lambda path: (web.trashed.append(path.name), path.unlink())[1])
    assert web.client.post("/api/tools/add-music/folder", json={"root": web.root}).status_code == 200
    return web


def info(web, **params) -> dict:
    response = web.client.get("/api/tools/add-music/info", params=params)
    assert response.status_code == 200, response.text
    return response.json()


def start(web, **body):
    return web.client.post("/api/tools/add-music/unpack", json={"root": web.root, **body})


def finish(web, response, expect: str = "done"):
    assert response.status_code == 200, response.text
    job = web.ctx.jobs.wait(response.json()["job"]["id"], timeout=60)
    assert job.status == expect, job.error
    return job


def songs(web) -> list[str]:
    with web.ctx.db() as conn:
        return sorted(row["file_path"] for row in conn.execute("SELECT file_path FROM tracks WHERE is_missing = 0"))


# ------------------------------------------------------------------------------------------------------------------ the folder


def test_a_fresh_install_has_no_library_folder_and_so_no_folder_for_new_music(empty_web) -> None:
    assert info(empty_web) == {"roots": [], "root": "", "name": "_new", "kept": "_unpacked", "folder": None, "busy": False}
    assert empty_web.client.post("/api/tools/add-music/folder", json={"root": "/anywhere"}).status_code == 404


def test_the_folder_is_made_inside_a_library_folder_and_is_empty_at_first(tmp_path: Path) -> None:
    root = tmp_path / "music"
    root.mkdir()
    web = build_web(tmp_path, root)
    before = info(web)
    assert before["roots"] == [{"path": str(root), "available": True}] and before["root"] == str(root)
    assert before["folder"]["exists"] is False and before["folder"]["folder"] == str(root / "_new")

    made = web.client.post("/api/tools/add-music/folder", json={"root": str(root)})

    assert made.status_code == 200 and made.json()["folder"]["exists"] is True and (root / "_new").is_dir()
    assert info(web)["folder"] | {"free": 0, "total": 0} == {"folder": str(root / "_new"), "exists": True, "zips": [], "folders": [], "files": 0, "unfinished": 0, "free": 0, "total": 0}
    assert web.client.post("/api/tools/add-music/folder", json={"root": str(root)}).status_code == 200  # (twice is no trouble)


def test_what_is_waiting_in_the_folder_is_told_with_sizes_and_what_is_not_finished_is_left_out(shelf) -> None:
    zip_album(shelf.new, "Northern Lights", "Aurora Vale", NORTHERN)
    (shelf.new / "Half.zip.part").write_bytes(b"PK")
    (shelf.new / "Some Album").mkdir()
    (shelf.new / "notes.txt").write_text("hello")

    folder = info(shelf)["folder"]

    assert [(z["name"], z["size"]) for z in folder["zips"]] == [("Aurora Vale - Northern Lights.zip", (shelf.new / "Aurora Vale - Northern Lights.zip").stat().st_size)]
    assert folder["folders"] == ["Some Album"] and folder["files"] == 1 and folder["unfinished"] == 1 and folder["free"] > 0 and folder["total"] >= folder["free"]


def test_a_folder_that_was_not_asked_for_by_name_is_the_first_library_folder_that_is_there(shelf, tmp_path: Path) -> None:
    gone = tmp_path / "unplugged"
    shelf.config.library.roots = [str(gone), shelf.root]
    both = info(shelf)
    assert both["roots"] == [{"path": str(gone), "available": False}, {"path": shelf.root, "available": True}] and both["root"] == shelf.root
    assert info(shelf, root=str(gone))["folder"] is None  # (asked for, and its drive is not there: nothing to look at)
    assert info(shelf, root=str(tmp_path / "not-a-library-folder"))["root"] == shelf.root  # (not one of the library folders: the default is what is shown)
    assert shelf.client.post("/api/tools/add-music/folder", json={"root": str(gone)}).status_code == 409
    assert shelf.client.post("/api/tools/add-music/unpack", json={"root": str(gone)}).status_code == 409


def test_a_folder_that_cannot_be_made_says_why(shelf, monkeypatch: pytest.MonkeyPatch) -> None:
    def refuse(folder):
        raise PermissionError(13, "Permission denied")

    monkeypatch.setattr(unpack, "make_folder", refuse)

    answer = shelf.client.post("/api/tools/add-music/folder", json={"root": shelf.root})

    assert answer.status_code == 409 and answer.json()["detail"] == "The folder could not be made (Permission denied)."


def test_only_a_library_folder_itself_can_be_worked_in(shelf, tmp_path: Path) -> None:
    for not_a_root in (str(tmp_path), str(shelf.new), shelf.root + "/Aurora Vale", shelf.root + "/../music2"):
        assert shelf.client.post("/api/tools/add-music/folder", json={"root": not_a_root}).status_code == 404, not_a_root
        assert shelf.client.post("/api/tools/add-music/unpack", json={"root": not_a_root}).status_code == 404, not_a_root
    assert not (tmp_path / "_new").exists() and not (Path(shelf.root) / "Aurora Vale" / "_new").exists()


# ------------------------------------------------------------------------------------------------------------------ unpacking


def test_nothing_to_unpack_is_said_before_a_job_starts(shelf) -> None:
    empty = start(shelf)
    assert empty.status_code == 409 and "no zips" in empty.json()["detail"]
    (shelf.new.parent / "_new").rename(shelf.new.parent / "_old")
    gone = start(shelf)
    assert gone.status_code == 409 and "no folder for new music" in gone.json()["detail"]
    assert [j for j in shelf.client.get("/api/jobs").json()["jobs"] if j["kind"] == "add-music"] == []


def test_unpacking_opens_every_zip_finds_the_songs_and_puts_the_zips_in_the_trash(shelf) -> None:
    zip_album(shelf.new, "Northern Lights", "Aurora Vale", NORTHERN)
    zip_album(shelf.new, "Static Hearts", "Mara Quinn", STATIC)

    job = finish(shelf, start(shelf))

    result = job.result
    assert job.kind == "add-music" and job.title == "Unpacking 2 zips"
    assert [u["zip"] for u in result["unpacked"]] == ["Aurora Vale - Northern Lights.zip", "Mara Quinn - Static Hearts.zip"] and result["problems"] == []
    assert [u["folder"] for u in result["unpacked"]] == ["Aurora Vale - Northern Lights", "Mara Quinn - Static Hearts"]
    assert [u["files"] for u in result["unpacked"]] == [4, 3] and result["files"] == 7 and result["after"] == "trash" and result["root"] == shelf.root
    assert [u["zip_was"] for u in result["unpacked"]] == ["trashed", "trashed"] and shelf.trashed == ["Aurora Vale - Northern Lights.zip", "Mara Quinn - Static Hearts.zip"]
    assert job.done == job.total > 0 and job.message == "Done"
    assert sorted(p.name for p in shelf.new.iterdir()) == ["Aurora Vale - Northern Lights", "Mara Quinn - Static Hearts"]

    found = shelf.ctx.jobs.wait(result["scan"]["id"], timeout=60)  # (queued behind the unpacking: the songs were there by the time it looked)
    assert found.status == "done" and found.title == "Finding the new songs" and found.result["added"] == 5
    assert [Path(p).relative_to(shelf.root).as_posix() for p in songs(shelf)] == [
        "Aurora Vale/Low Tide/01 - Salt and Stone.mp3",
        "_new/Aurora Vale - Northern Lights/01 Glacier.mp3", "_new/Aurora Vale - Northern Lights/02 Polar Night.mp3", "_new/Aurora Vale - Northern Lights/03 Drift.mp3",
        "_new/Mara Quinn - Static Hearts/01 Wires.mp3", "_new/Mara Quinn - Static Hearts/02 Neon Rain.mp3",
    ]


def test_the_songs_are_not_looked_for_when_that_is_not_asked(shelf) -> None:
    zip_album(shelf.new, "Static Hearts", "Mara Quinn", STATIC)
    before = len(songs(shelf))

    job = finish(shelf, start(shelf, refresh=False))

    assert "scan" not in job.result and len(job.result["unpacked"]) == 1
    shelf.ctx.jobs.wait(shelf.ctx.jobs.list()[-1].id, timeout=30)
    assert len(songs(shelf)) == before and [j.kind for j in shelf.ctx.jobs.list() if j.kind == "scan"] == ["scan"]  # (only the first scan, the fixture's)


def test_no_scan_is_started_when_nothing_was_unpacked(shelf) -> None:
    (shelf.new / "Broken.zip").write_bytes(b"not a zip at all")

    job = finish(shelf, start(shelf))

    assert job.result["unpacked"] == [] and "scan" not in job.result
    assert [p["zip"] for p in job.result["problems"]] == ["Broken.zip"] and "not a whole zip file" in job.result["problems"][0]["reason"]
    assert (shelf.new / "Broken.zip").exists() and shelf.trashed == []


def test_a_zip_that_cannot_be_unpacked_is_left_with_its_reason_and_the_others_are_done(shelf) -> None:
    zip_album(shelf.new, "Static Hearts", "Mara Quinn", STATIC)
    (shelf.new / "Broken.zip").write_bytes(b"not a zip at all")
    with zipfile.ZipFile(shelf.new / "Evil.zip", "w") as archive:
        archive.writestr("../../escaped.mp3", b"x" * 100)
        archive.writestr("01 Fine.mp3", b"x" * 100)

    result = finish(shelf, start(shelf)).result

    assert [u["zip"] for u in result["unpacked"]] == ["Mara Quinn - Static Hearts.zip"]
    reasons = {p["zip"]: p["reason"] for p in result["problems"]}
    assert set(reasons) == {"Broken.zip", "Evil.zip"} and "points outside the folder" in reasons["Evil.zip"]
    assert not list(Path(shelf.root).parent.rglob("escaped.mp3")) and (shelf.new / "Evil.zip").exists() and not (shelf.new / "Evil").exists()
    assert shelf.ctx.jobs.wait(result["scan"]["id"], timeout=60).result["added"] == 2


@pytest.mark.parametrize(("after", "left", "kept"), [("delete", [], []), ("keep", [], ["Aurora Vale - Northern Lights.zip"])])
def test_the_zip_can_be_deleted_for_good_or_kept_instead_of_trashed(shelf, after: str, left: list[str], kept: list[str]) -> None:
    zip_album(shelf.new, "Northern Lights", "Aurora Vale", NORTHERN)

    result = finish(shelf, start(shelf, after=after)).result

    assert result["after"] == after and result["unpacked"][0]["zip_was"] == {"delete": "deleted", "keep": "kept"}[after]
    assert shelf.trashed == [] and [p.name for p in shelf.new.glob("*.zip")] == left
    assert sorted(p.name for p in (shelf.new / "_unpacked").glob("*")) == kept if kept else not (shelf.new / "_unpacked").exists()


def test_a_choice_that_is_not_one_of_the_three_is_refused(shelf) -> None:
    zip_album(shelf.new, "Static Hearts", "Mara Quinn", STATIC)
    assert start(shelf, after="burn").status_code == 422
    assert [j for j in shelf.client.get("/api/jobs").json()["jobs"] if j["kind"] == "add-music"] == [] and len(list(shelf.new.glob("*.zip"))) == 1


def test_a_second_unpacking_is_not_started_while_one_is_going_on(shelf) -> None:
    zip_album(shelf.new, "Static Hearts", "Mara Quinn", STATIC)
    gate = threading.Event()
    blocker = shelf.ctx.jobs.submit("add-music", "Pretend", lambda handle: gate.wait(10) and None)
    try:
        second = start(shelf)
        assert second.status_code == 409 and "already being unpacked" in second.json()["detail"] and info(shelf)["busy"] is True
    finally:
        gate.set()
        shelf.ctx.jobs.wait(blocker.id)
    assert info(shelf)["busy"] is False


def test_the_stop_button_stops_the_unpacking(shelf, monkeypatch: pytest.MonkeyPatch) -> None:
    zip_album(shelf.new, "Static Hearts", "Mara Quinn", STATIC)
    started, gate = threading.Event(), threading.Event()

    def slow(folder, *, after, progress, check, **_):
        started.set()
        gate.wait(10)
        check()  # (the job's own: it says so when stop was pressed)
        return unpack.Result()

    monkeypatch.setattr(unpack, "unpack_folder", slow)
    job_id = start(shelf).json()["job"]["id"]
    assert started.wait(10)
    assert shelf.client.post(f"/api/jobs/{job_id}/cancel").status_code == 200
    gate.set()

    assert shelf.ctx.jobs.wait(job_id, timeout=30).status == "cancelled"


# ------------------------------------------------------------------------------------------------------------------ and then Organize files


def test_organizing_puts_the_new_songs_in_place_and_leaves_the_folder_for_the_next_zips(shelf) -> None:
    zip_album(shelf.new, "Northern Lights", "Aurora Vale", NORTHERN)
    unpacked = finish(shelf, start(shelf)).result
    shelf.ctx.jobs.wait(unpacked["scan"]["id"], timeout=60)

    previewed = finish(shelf, shelf.client.post("/api/tools/organize/preview", json={"root": shelf.root, "scheme": SCHEME}))
    assert previewed.result["moves"] == 3
    moved = finish(shelf, shelf.client.post("/api/tools/organize/apply", json={"root": shelf.root, "scheme": SCHEME}))
    assert moved.result["moved"] == 3

    album = Path(shelf.root) / "Aurora Vale" / "Northern Lights"
    assert sorted(p.name for p in album.glob("*.mp3")) == ["01 - Glacier.mp3", "02 - Polar Night.mp3", "03 - Drift.mp3"]
    assert not (shelf.new / "Aurora Vale - Northern Lights").exists()  # (the folder of the zip was emptied, so it is removed ...)
    assert shelf.new.is_dir() and list(shelf.new.iterdir()) == []  # (... and the folder for new music is not: the share and the next zips need it)
    assert info(shelf)["folder"]["exists"] is True


def test_the_folder_for_new_music_is_also_kept_when_a_move_is_undone_and_redone(shelf) -> None:
    zip_album(shelf.new, "Northern Lights", "Aurora Vale", NORTHERN)
    shelf.ctx.jobs.wait(finish(shelf, start(shelf)).result["scan"]["id"], timeout=60)
    finish(shelf, shelf.client.post("/api/tools/organize/preview", json={"root": shelf.root, "scheme": SCHEME}))
    batch = finish(shelf, shelf.client.post("/api/tools/organize/apply", json={"root": shelf.root, "scheme": SCHEME})).result["batch_id"]

    undone = finish(shelf, shelf.client.post("/api/tools/organize/undo", json={"batch_id": batch}))

    assert undone.result["moved"] == 3 and len(list((shelf.new / "Aurora Vale - Northern Lights").glob("*.mp3"))) == 3  # (back where the unpacking put them)
    assert shelf.new.is_dir()

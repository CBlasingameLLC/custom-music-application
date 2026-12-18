"""One song at a time, by hand: taking songs out of the library (hidden, or to the trash), showing them again, moving songs to the album they belong to, and the fixes of
albums leaving those songs where they were put."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest
from mutagen.easyid3 import EasyID3

from musictoolkit.ingest import albumfix, byhand
from tests.conftest import build_web, make_track, scan

URL = "/api/byhand"


@pytest.fixture
def lib(tmp_path: Path) -> SimpleNamespace:
    """Three songs of one album, a song that went into the wrong album, and a song from outside the library folders."""
    music = tmp_path / "music"
    for number, title in enumerate(["Dawn Etude", "Noon Etude", "Dusk Etude"], start=1):
        make_track(music / "Etudes", f"{number}.mp3", title=title, artist="Ida Quill", albumartist="Ida Quill", album="Etudes", tracknumber=number)
    make_track(music / "Stray", "night.mp3", title="Night Etude", artist="Ida Quill", albumartist="Ida Quill", album="Night Etude", tracknumber=1)
    web = build_web(tmp_path, music)
    scan(web)
    web.music = music
    return web


def ids(web: SimpleNamespace) -> dict[str, int]:
    return {item["title"]: item["id"] for item in web.client.get("/api/tracks", params={"limit": 1000}).json()["items"]}


def done(web: SimpleNamespace, response) -> dict:
    assert response.status_code == 200, response.text
    job = web.ctx.jobs.wait(response.json()["job"]["id"], timeout=60)
    assert job.status == "done", job.error
    return job.result


def rescan(web: SimpleNamespace) -> dict:
    return scan(web)


# ============================================================================================================================== hidden


def test_a_hidden_song_leaves_the_library_and_its_file_stays(lib) -> None:
    song = ids(lib)["Night Etude"]

    response = lib.client.post(f"{URL}/remove", json={"ids": [song], "how": "hide", "confirm": True})

    assert response.json() == {"hidden": 1}
    assert "Night Etude" not in ids(lib)
    assert (lib.music / "Stray" / "night.mp3").is_file()
    hidden = lib.client.get(URL).json()["hidden"]
    assert [(h["label"], h["there"]) for h in hidden] == [("Night Etude - Ida Quill", True)]
    assert hidden[0]["path"].endswith("night.mp3")


def test_a_scan_leaves_a_hidden_song_out(lib) -> None:
    lib.client.post(f"{URL}/remove", json={"ids": [ids(lib)["Night Etude"]], "how": "hide", "confirm": True})

    result = rescan(lib)

    assert "Night Etude" not in ids(lib)
    assert result["added"] == 0 and result["updated"] == 0


def test_a_hidden_song_shown_again_is_back_at_once_and_after_a_scan(lib) -> None:
    lib.client.post(f"{URL}/remove", json={"ids": [ids(lib)["Night Etude"]], "how": "hide", "confirm": True})
    path = lib.client.get(URL).json()["hidden"][0]["path"]

    assert lib.client.post(f"{URL}/show", json={"path": path}).json() == {"shown": True}

    assert "Night Etude" in ids(lib)
    assert lib.client.get(URL).json()["hidden"] == []
    rescan(lib)
    assert "Night Etude" in ids(lib)


def test_showing_a_song_that_is_not_hidden_is_refused(lib) -> None:
    assert lib.client.post(f"{URL}/show", json={"path": "/no/such.mp3"}).status_code == 404


def test_a_song_opened_by_name_is_not_hidden_any_more(lib) -> None:
    lib.client.post(f"{URL}/remove", json={"ids": [ids(lib)["Night Etude"]], "how": "hide", "confirm": True})
    path = str((lib.music / "Stray" / "night.mp3").resolve())

    with lib.ctx.db() as conn:
        from musictoolkit.ingest import scanner

        scanner.add_files(conn, [path])

    assert "Night Etude" in ids(lib)
    assert lib.client.get(URL).json()["hidden"] == []


def test_a_song_hidden_already_is_not_hidden_twice(lib) -> None:
    song = ids(lib)["Night Etude"]
    lib.client.post(f"{URL}/remove", json={"ids": [song], "how": "hide", "confirm": True})

    assert lib.client.post(f"{URL}/remove", json={"ids": [song], "how": "hide", "confirm": True}).status_code == 404


def test_a_hidden_song_whose_file_is_gone_says_so_and_does_not_come_back(lib) -> None:
    lib.client.post(f"{URL}/remove", json={"ids": [ids(lib)["Night Etude"]], "how": "hide", "confirm": True})
    (lib.music / "Stray" / "night.mp3").unlink()

    hidden = lib.client.get(URL).json()["hidden"]
    assert hidden[0]["there"] is False
    assert lib.client.post(f"{URL}/show", json={"path": hidden[0]["path"]}).json() == {"shown": True}

    assert "Night Etude" not in ids(lib)
    assert lib.client.get(URL).json()["hidden"] == []


def test_taking_songs_out_needs_a_confirmation_and_songs_of_the_library(lib) -> None:
    song = ids(lib)["Night Etude"]

    assert lib.client.post(f"{URL}/remove", json={"ids": [song], "how": "hide"}).status_code == 422
    assert lib.client.post(f"{URL}/remove", json={"ids": [99999], "how": "hide", "confirm": True}).status_code == 404
    assert lib.client.post(f"{URL}/remove", json={"ids": [song], "how": "burn", "confirm": True}).status_code == 422
    assert lib.client.post(f"{URL}/remove", json={"ids": [], "how": "hide", "confirm": True}).status_code == 422
    assert "Night Etude" in ids(lib)


# ============================================================================================================================== to the trash


def test_a_song_to_the_trash_leaves_the_library_and_its_file_goes_to_the_trash(lib, monkeypatch) -> None:
    trashed: list[str] = []
    monkeypatch.setattr("send2trash.send2trash", lambda path: (trashed.append(path), Path(path).unlink()))
    song = ids(lib)["Night Etude"]

    result = done(lib, lib.client.post(f"{URL}/remove", json={"ids": [song], "how": "trash", "confirm": True}))

    assert result["moved"] == 1 and result["left"] == [] and result["freed"] > 0
    assert [Path(p).name for p in trashed] == ["night.mp3"]
    assert "Night Etude" not in ids(lib)
    rescan(lib)
    assert "Night Etude" not in ids(lib)


def test_a_file_that_cannot_go_to_the_trash_is_left_and_told(lib, monkeypatch) -> None:
    def refuse(path):
        raise OSError("the trash is full")

    monkeypatch.setattr("send2trash.send2trash", refuse)
    song = ids(lib)["Night Etude"]

    result = done(lib, lib.client.post(f"{URL}/remove", json={"ids": [song], "how": "trash", "confirm": True}))

    assert result["moved"] == 0
    assert result["left"] == [{"song": "Night Etude - Ida Quill", "why": "Could not move it to the trash (the trash is full)"}]
    assert "Night Etude" in ids(lib)


def test_a_file_outside_the_library_folders_is_not_moved(lib, tmp_path, monkeypatch) -> None:
    monkeypatch.setattr("send2trash.send2trash", lambda path: pytest.fail("nothing outside the folders goes to the trash"))
    outside = make_track(tmp_path / "elsewhere", "loose.mp3", title="Loose Etude", artist="Ida Quill")
    with lib.ctx.db() as conn:
        from musictoolkit.ingest import scanner

        scanner.add_files(conn, [str(outside)])

    result = done(lib, lib.client.post(f"{URL}/remove", json={"ids": [ids(lib)["Loose Etude"]], "how": "trash", "confirm": True}))

    assert result["moved"] == 0 and result["left"][0]["why"] == "Only songs inside a library folder can be moved to the trash here"


def test_a_file_that_is_not_there_any_more_is_left_and_told(lib, monkeypatch) -> None:
    monkeypatch.setattr("send2trash.send2trash", lambda path: pytest.fail("a file that is gone is not sent to the trash"))
    song = ids(lib)["Night Etude"]
    (lib.music / "Stray" / "night.mp3").unlink()

    result = done(lib, lib.client.post(f"{URL}/remove", json={"ids": [song], "how": "trash", "confirm": True}))

    assert result["moved"] == 0
    assert result["left"] == [{"song": "Night Etude - Ida Quill", "why": "The file is not there any more (the next scan forgets it)"}]


def test_the_lyrics_beside_a_song_go_to_the_trash_with_it(lib, monkeypatch) -> None:
    trashed: list[str] = []
    monkeypatch.setattr("send2trash.send2trash", lambda path: (trashed.append(Path(path).name), Path(path).unlink()))
    (lib.music / "Stray" / "night.lrc").write_text("[00:01.00]la", encoding="utf-8")

    done(lib, lib.client.post(f"{URL}/remove", json={"ids": [ids(lib)["Night Etude"]], "how": "trash", "confirm": True}))

    assert sorted(trashed) == ["night.lrc", "night.mp3"]


def test_a_stopped_trash_moves_nothing_more(lib) -> None:
    class Stop(Exception):
        pass

    def stop() -> None:
        raise Stop

    found = ids(lib)
    with lib.ctx.db() as conn, pytest.raises(Stop):
        byhand.trash(conn, [found["Night Etude"], found["Dawn Etude"]], [lib.music], to_trash=lambda path: pytest.fail("nothing after the stop"), check=stop)

    assert {"Night Etude", "Dawn Etude"} <= set(ids(lib))


@pytest.mark.parametrize("kind", ["tags", "scan"])
@pytest.mark.parametrize("how", ["trash", "move"])
def test_nothing_is_moved_while_songs_are_being_read_or_written(lib, kind, how) -> None:
    import threading

    gate = threading.Event()
    busy = lib.ctx.jobs.submit(kind, "busy", lambda handle: gate.wait(10) and None, lane="main")
    song = ids(lib)["Night Etude"]
    try:
        if how == "trash":
            response = lib.client.post(f"{URL}/remove", json={"ids": [song], "how": "trash", "confirm": True})
        else:
            response = lib.client.post(f"{URL}/move", json={"ids": [song], "album": "Etudes"})
        assert response.status_code == 409
    finally:
        gate.set()
        lib.ctx.jobs.wait(busy.id)


# ============================================================================================================================== moved to an album


def move(lib, titles: list[str], album: str, album_artist: str = "") -> dict:
    found = ids(lib)
    return done(lib, lib.client.post(f"{URL}/move", json={"ids": [found[t] for t in titles], "album": album, "album_artist": album_artist}))


def test_a_song_moved_to_its_album_has_it_in_its_file_and_in_the_library(lib) -> None:
    result = move(lib, ["Night Etude"], "Etudes", "Ida Quill")

    assert result["edited"] == 1 and result["placed"] == 1 and result["album"] == "Etudes"
    assert EasyID3(lib.music / "Stray" / "night.mp3")["album"] == ["Etudes"]
    album = next(a for a in lib.client.get("/api/albums", params={"limit": 100}).json()["items"] if a["album"] == "Etudes")
    assert album["tracks"] == 4
    placed = lib.client.get(URL).json()["placed"]
    assert [(p["label"], p["album"], p["album_artist"]) for p in placed] == [("Night Etude - Ida Quill", "Etudes", "Ida Quill")]


def test_a_song_already_in_that_album_is_marked_too(lib) -> None:
    result = move(lib, ["Dawn Etude"], "Etudes")

    assert result["edited"] == 0 and result["placed"] == 1


def test_undoing_the_move_puts_the_song_back_and_takes_the_mark_away(lib) -> None:
    result = move(lib, ["Night Etude"], "Etudes", "Ida Quill")

    undone = done(lib, lib.client.post("/api/tags/undo", json={"batch_id": result["batch_id"]}))

    assert undone["undo"] is True
    assert EasyID3(lib.music / "Stray" / "night.mp3")["album"] == ["Night Etude"]
    assert lib.client.get(URL).json()["placed"] == []


def test_a_placed_song_is_left_alone_by_the_fixes_of_albums(lib) -> None:
    move(lib, ["Night Etude"], "Night Etude Session", "Ida Quill")  # (a person's choice that a fix might think wrong)

    with lib.ctx.db() as conn:
        songs = albumfix.load(conn)
    night = next(s for s in songs if s.title == "Night Etude")

    assert night.placed is True and night.writable is False
    assert all(s.writable and not s.placed for s in songs if s.title != "Night Etude")


def test_a_placed_song_that_a_fix_would_write_is_counted_as_placed_by_hand_not_as_unwritable() -> None:
    report = albumfix.Report()
    report.note_unwritable(albumfix.Song(1, "/a.mp3", "A", "X", "X", "Al", 1, 0, False, placed=True))
    report.note_unwritable(albumfix.Song(2, "/b.wav", "B", "X", "X", "Al", 2, 0, False))
    report.note_unwritable(albumfix.Song(1, "/a.mp3", "A", "X", "X", "Al", 1, 0, False, placed=True))

    assert (report.by_hand, report.unwritable) == (1, 1)
    assert report.summary()["by_hand"] == 1


def test_the_fixes_may_change_a_song_again_once_its_mark_is_taken_away(lib) -> None:
    move(lib, ["Night Etude"], "Etudes", "Ida Quill")
    song = ids(lib)["Night Etude"]

    assert lib.client.delete(f"{URL}/placed/{song}").json() == {"unplaced": True}

    assert lib.client.get(URL).json()["placed"] == []
    with lib.ctx.db() as conn:
        assert next(s for s in albumfix.load(conn) if s.id == song).writable is True
    assert lib.client.delete(f"{URL}/placed/{song}").status_code == 404


def test_a_move_needs_an_album_name(lib) -> None:
    song = ids(lib)["Night Etude"]

    assert lib.client.post(f"{URL}/move", json={"ids": [song], "album": "   "}).status_code == 422
    assert lib.client.post(f"{URL}/move", json={"ids": [], "album": "Etudes"}).status_code == 422


def test_a_move_without_an_album_artist_keeps_the_one_the_song_has(lib) -> None:
    move(lib, ["Night Etude"], "Etudes")

    assert EasyID3(lib.music / "Stray" / "night.mp3")["albumartist"] == ["Ida Quill"]


def test_a_move_with_an_album_artist_writes_it(lib) -> None:
    move(lib, ["Night Etude"], "Etudes", "Quill Ensemble")

    assert EasyID3(lib.music / "Stray" / "night.mp3")["albumartist"] == ["Quill Ensemble"]


def test_a_song_marked_without_a_change_has_no_change_to_undo(lib) -> None:
    move(lib, ["Dawn Etude"], "Etudes")

    with lib.ctx.db() as conn:
        assert [row["batch_id"] for row in conn.execute("SELECT batch_id FROM placed_songs")] == [None]


def test_a_placed_song_that_is_hidden_is_not_listed_as_placed(lib) -> None:
    move(lib, ["Night Etude"], "Etudes", "Ida Quill")

    lib.client.post(f"{URL}/remove", json={"ids": [ids(lib)["Night Etude"]], "how": "hide", "confirm": True})

    assert lib.client.get(URL).json()["placed"] == []


def test_a_forgotten_song_loses_its_mark(lib, monkeypatch) -> None:
    monkeypatch.setattr("send2trash.send2trash", lambda path: Path(path).unlink())
    move(lib, ["Night Etude"], "Etudes", "Ida Quill")

    done(lib, lib.client.post(f"{URL}/remove", json={"ids": [ids(lib)["Night Etude"]], "how": "trash", "confirm": True}))

    with lib.ctx.db() as conn:
        assert byhand.placed_ids(conn) == set()

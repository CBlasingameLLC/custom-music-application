"""Files that cannot be played: which albums have songs whose file is only tags, and moving those files to the trash (and forgetting the songs) without touching anything else."""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest

from musictoolkit.db.connection import connect
from musictoolkit.ingest import unplayable
from musictoolkit.ingest.unplayable import Album, Result
from tests.conftest import build_web, make_stub, make_track, scan

BEFORE = "SELECT COUNT(*) AS n FROM tracks"


def build_library(root: Path) -> dict[str, Path]:
    """An album that is only tags (all three of its songs), an album of which one song is only tags (and two play), and an album that plays; a lyrics file goes with one of the first."""
    found: dict[str, Path] = {}
    for number, title in enumerate(["Adam and Eve", "Phobia", "Delicious"], start=1):
        found[title] = make_stub(root / "Catherine Wheel" / "Adam and Eve", f"{number:02d} - {title}.mp3", title=title, artist="Catherine Wheel", album="Adam and Eve", track=number)
    (root / "Catherine Wheel" / "Adam and Eve" / "01 - Adam and Eve.lrc").write_text("[00:01.00]Adam\n", encoding="utf-8")
    found["Salt and Stone"] = make_track(root / "Aurora Vale" / "Low Tide", "01 - Salt and Stone.mp3", "tone_12s.mp3", title="Salt and Stone", artist="Aurora Vale", album="Low Tide", tracknumber=1)
    found["Kelp"] = make_stub(root / "Aurora Vale" / "Low Tide", "02 - Kelp.mp3", title="Kelp", artist="Aurora Vale", album="Low Tide", track=2)
    found["Seaweed"] = make_track(root / "Aurora Vale" / "Low Tide", "03 - Seaweed.mp3", "tone_12s.mp3", title="Seaweed", artist="Aurora Vale", album="Low Tide", tracknumber=3)
    for number, title in enumerate(["Gravel Dust", "Porch Light"], start=1):
        found[title] = make_track(root / "The Fernwoods" / "Back Roads", f"{number:02d} - {title}.mp3", "tone_12s.mp3", title=title, artist="The Fernwoods", album="Back Roads", tracknumber=number)
    return found


@pytest.fixture
def library(tmp_path: Path):
    files = build_library(tmp_path / "music")
    web = build_web(tmp_path, tmp_path / "music")
    scan(web)
    return web, files, tmp_path


@pytest.fixture
def bin_dir(tmp_path: Path):
    """What is 'moved to the trash' goes into a folder that a test can look in (and nothing goes to the real trash)."""
    folder = tmp_path / "bin"
    folder.mkdir()
    thrown: list[Path] = []

    def to_trash(path: str) -> None:
        thrown.append(Path(path))
        shutil.move(path, folder / f"{len(thrown)}-{Path(path).name}")

    to_trash.thrown = thrown  # type: ignore[attr-defined]
    to_trash.folder = folder  # type: ignore[attr-defined]
    return to_trash


def ids_of(web, *titles: str) -> list[int]:
    """The ids of the songs that have these titles (none for a title that no song has any more)."""
    with web.ctx.db() as conn:
        return [row["id"] for title in titles for row in conn.execute("SELECT id FROM tracks WHERE title = ? ORDER BY id", (title,)).fetchall()]


def count(web) -> int:
    with web.ctx.db() as conn:
        return conn.execute(BEFORE).fetchone()["n"]


# ============================================================================================================================== which albums


def test_the_albums_that_have_files_with_no_audio_are_listed_by_artist_and_name_with_what_is_in_them(library) -> None:
    web, files, _ = library

    with web.ctx.db() as conn:
        found = unplayable.albums(conn)

    assert [(a.artist, a.album, a.songs, a.total, a.whole) for a in found] == [("Aurora Vale", "Low Tide", 1, 3, False), ("Catherine Wheel", "Adam and Eve", 3, 3, True)]
    wheel = found[1]
    assert [row["file"] for row in wheel.rows] == ["01 - Adam and Eve.mp3", "02 - Phobia.mp3", "03 - Delicious.mp3"]
    assert [row["track"] for row in wheel.rows] == [1, 2, 3] and wheel.rows[1]["title"] == "Phobia"
    assert wheel.bytes == sum(files[title].stat().st_size for title in ("Adam and Eve", "Phobia", "Delicious")) and wheel.ids == [row["id"] for row in wheel.rows]


def test_an_album_is_told_with_its_playable_songs_and_the_files_shown_are_the_first_few(library) -> None:
    web, _, _ = library
    with web.ctx.db() as conn:
        told = [a.to_dict() for a in unplayable.albums(conn)]

    assert (told[0]["songs"], told[0]["total"], told[0]["playable"], told[0]["whole"]) == (1, 3, 2, False)
    assert (told[1]["songs"], told[1]["total"], told[1]["playable"], told[1]["whole"]) == (3, 3, 0, True)
    assert set(told[1]) == {"artist", "album", "songs", "total", "playable", "whole", "bytes", "ids", "rows"}
    many = Album("A", "B", 20, 20, 1, list(range(20)), [{"id": n} for n in range(20)])
    assert len(many.to_dict()["rows"]) == unplayable.SHOWN_SONGS == 8 and len(many.to_dict()["ids"]) == 20


def test_songs_with_no_album_are_an_album_of_their_own_by_what_the_library_calls_it(tmp_path: Path) -> None:
    make_stub(tmp_path / "music" / "Loose", "a.mp3", title="Loose One", artist="", album="")
    web = build_web(tmp_path, tmp_path / "music")
    scan(web)

    with web.ctx.db() as conn:
        found = unplayable.albums(conn)

    assert [(a.artist, a.album) for a in found] == [("Unknown Artist", "Unknown Album")]


def test_songs_whose_files_cannot_be_found_and_songs_that_play_are_not_listed(library) -> None:
    web, files, _ = library
    with web.ctx.db() as conn:
        conn.execute("UPDATE tracks SET is_missing = 1 WHERE title = 'Kelp'")
        conn.commit()
        found = unplayable.albums(conn)
        figures = unplayable.summary(conn)

    assert [(a.album, a.songs) for a in found] == [("Adam and Eve", 3)]
    assert figures == {"files": 3, "albums": 1, "bytes": sum(files[t].stat().st_size for t in ("Adam and Eve", "Phobia", "Delicious"))}


def test_an_album_whose_songs_are_by_different_artists_but_one_album_artist_is_one_album_with_all_its_songs(tmp_path: Path) -> None:
    conn = connect(tmp_path / "library.db")
    for number, (artist, no_audio) in enumerate([("Guest A", 1), ("Guest B", 0), ("Guest C", 0), ("Guest D", 0)]):
        conn.execute("INSERT INTO tracks (file_path, title, artist, album_artist, album, no_audio, is_missing) VALUES (?, ?, ?, 'Host', 'The Wall', ?, 0)", (f"/m/{number}.mp3", f"S{number}", artist, no_audio))
    conn.commit()

    (album,) = unplayable.albums(conn)

    assert (album.artist, album.album, album.songs, album.total, album.whole) == ("Host", "The Wall", 1, 4, False)
    assert album.to_dict()["playable"] == 3


def test_the_summary_counts_the_files_the_albums_and_the_room_they_take(library) -> None:
    web, files, _ = library
    with web.ctx.db() as conn:
        figures = unplayable.summary(conn)

    assert figures == {"files": 4, "albums": 2, "bytes": sum(files[t].stat().st_size for t in ("Adam and Eve", "Phobia", "Delicious", "Kelp"))}


def test_a_library_with_files_that_all_play_has_nothing_to_list(tmp_path: Path) -> None:
    make_track(tmp_path / "music" / "A" / "B", "01 - T.mp3", "tone_12s.mp3", title="T", artist="A", album="B", tracknumber=1)
    web = build_web(tmp_path, tmp_path / "music")
    scan(web)

    with web.ctx.db() as conn:
        assert unplayable.albums(conn) == [] and unplayable.summary(conn) == {"files": 0, "albums": 0, "bytes": 0}


def test_albums_are_ordered_by_artist_and_name_without_regard_to_case(tmp_path: Path) -> None:
    for artist, album in [("Beta", "x"), ("alpha", "x"), ("same", "Beta album"), ("same", "alpha album")]:
        make_stub(tmp_path / "music" / artist / album, "01 - a.mp3", title="a", artist=artist, album=album, track=1)
    web = build_web(tmp_path, tmp_path / "music")
    scan(web)

    with web.ctx.db() as conn:
        found = unplayable.albums(conn)

    assert [(a.artist, a.album) for a in found] == [("alpha", "x"), ("Beta", "x"), ("same", "alpha album"), ("same", "Beta album")]


def test_the_files_of_an_album_are_in_the_order_of_the_album_not_of_their_names(tmp_path: Path) -> None:
    for name, title, track in [("z.mp3", "Zee", 1), ("a.mp3", "Aye", 2), ("m.mp3", "Em", 1)]:
        make_stub(tmp_path / "music" / "Band" / "Ordered", name, title=title, artist="Band", album="Ordered", track=track)
    web = build_web(tmp_path, tmp_path / "music")
    scan(web)
    with web.ctx.db() as conn:
        conn.execute("UPDATE tracks SET disc_number = 2 WHERE title = 'Em'")
        conn.execute("UPDATE tracks SET disc_number = 1 WHERE title <> 'Em'")
        conn.commit()
        (album,) = unplayable.albums(conn)

    assert [row["title"] for row in album.rows] == ["Zee", "Aye", "Em"], "disc one (track 1, track 2), then disc two"
    assert album.ids == [row["id"] for row in album.rows]


def test_an_album_whose_other_songs_are_gone_counts_only_the_songs_that_are_there(library) -> None:
    web, _, _ = library
    with web.ctx.db() as conn:
        conn.execute("UPDATE tracks SET is_missing = 1 WHERE title = 'Seaweed'")
        conn.commit()
        (low, _) = unplayable.albums(conn)

    assert (low.album, low.songs, low.total, low.to_dict()["playable"], low.whole) == ("Low Tide", 1, 2, 1, False)


def test_a_song_with_no_title_is_listed_by_the_name_of_its_file_and_one_with_no_number_as_zero(library) -> None:
    web, _, _ = library
    with web.ctx.db() as conn:
        conn.execute("UPDATE tracks SET title = NULL, track_number = NULL WHERE title = 'Kelp'")
        conn.commit()
        (low, _) = unplayable.albums(conn)

    assert [(row["title"], row["track"], row["file"]) for row in low.rows] == [("02 - Kelp", 0, "02 - Kelp.mp3")]


def test_albums_of_one_name_by_two_artists_are_two_albums(tmp_path: Path) -> None:
    for artist in ("Alpha Band", "Beta Band"):
        make_stub(tmp_path / "music" / artist / "Greatest Hits", "01 - Hit.mp3", title="Hit", artist=artist, album="Greatest Hits", track=1)
    web = build_web(tmp_path, tmp_path / "music")
    scan(web)

    with web.ctx.db() as conn:
        figures = unplayable.summary(conn)
        found = unplayable.albums(conn)

    assert (figures["files"], figures["albums"], len(found)) == (2, 2, 2)


# ============================================================================================================================== moving them to the trash


def test_the_files_go_to_the_trash_and_their_songs_are_forgotten_and_nothing_else_is_touched(library, bin_dir) -> None:
    web, files, tmp = library
    chosen = ids_of(web, "Adam and Eve", "Phobia", "Delicious")
    before = count(web)
    sizes = sum(files[title].stat().st_size for title in ("Adam and Eve", "Phobia", "Delicious"))

    with web.ctx.db() as conn:
        result = unplayable.trash(conn, chosen, [tmp / "music"], to_trash=bin_dir)

    assert (result.moved, result.skipped, result.errors, result.errors_total) == (3, 0, [], 0)
    assert result.freed == sizes > 0
    assert count(web) == before - 3
    assert sorted(path.name for path in bin_dir.thrown if path.suffix == ".mp3") == ["01 - Adam and Eve.mp3", "02 - Phobia.mp3", "03 - Delicious.mp3"]
    assert files["Salt and Stone"].exists() and files["Kelp"].exists() and files["Gravel Dust"].exists(), "other songs, other albums, other files stay"


def test_the_lyrics_file_of_a_song_goes_with_it_and_a_folder_that_is_then_empty_is_tidied_away(library, bin_dir) -> None:
    web, files, tmp = library
    folder = tmp / "music" / "Catherine Wheel" / "Adam and Eve"

    with web.ctx.db() as conn:
        result = unplayable.trash(conn, ids_of(web, "Adam and Eve", "Phobia", "Delicious"), [tmp / "music"], to_trash=bin_dir)

    assert sorted(path.name for path in bin_dir.thrown) == ["01 - Adam and Eve.lrc", "01 - Adam and Eve.mp3", "02 - Phobia.mp3", "03 - Delicious.mp3"]
    assert not folder.exists() and (tmp / "music" / "Aurora Vale").exists(), "the empty folder of the album goes, and no other"
    assert result.tidied_folders >= 1


def test_what_is_forgotten_takes_the_playlist_entries_with_it_and_leaves_the_history(library, bin_dir) -> None:
    web, _, tmp = library
    (wheel,) = ids_of(web, "Phobia")
    with web.ctx.db() as conn:
        conn.execute("INSERT INTO playlists (name) VALUES ('Mine')")
        playlist = conn.execute("SELECT id FROM playlists WHERE name = 'Mine'").fetchone()["id"]
        conn.execute("INSERT INTO playlist_tracks (playlist_id, track_id, position) VALUES (?, ?, 0)", (playlist, wheel))
        conn.execute("INSERT INTO play_history (track_id, source, played_at_epoch, ms_played, raw_artist_name, raw_track_name) VALUES (?, 'future_scrobble', 1700000000, 1000, 'a', 't')", (wheel,))
        conn.commit()

        unplayable.trash(conn, [wheel], [tmp / "music"], to_trash=bin_dir)

        assert conn.execute("SELECT COUNT(*) AS n FROM playlist_tracks WHERE playlist_id = ?", (playlist,)).fetchone()["n"] == 0
        assert conn.execute("SELECT track_id FROM play_history").fetchone()["track_id"] is None


def test_a_song_that_plays_is_never_moved(library, bin_dir) -> None:
    web, files, tmp = library
    (playing,) = ids_of(web, "Salt and Stone")

    with web.ctx.db() as conn:
        result = unplayable.trash(conn, [playing], [tmp / "music"], to_trash=bin_dir)

    assert (result.moved, result.skipped) == (0, 1) and result.errors == [{"file": "01 - Salt and Stone.mp3", "error": "That song is not a file with no audio any more"}]
    assert files["Salt and Stone"].exists() and bin_dir.thrown == []


def test_a_song_that_a_scan_could_not_find_is_left_alone_and_told_by_the_name_of_its_file(library, bin_dir) -> None:
    web, files, tmp = library
    (kelp,) = ids_of(web, "Kelp")
    with web.ctx.db() as conn:
        conn.execute("UPDATE tracks SET is_missing = 1 WHERE id = ?", (kelp,))
        conn.commit()
        result = unplayable.trash(conn, [kelp], [tmp / "music"], to_trash=bin_dir)

    assert (result.moved, result.skipped, result.errors) == (0, 1, [{"file": "02 - Kelp.mp3", "error": "That song is not a file with no audio any more"}])
    assert files["Kelp"].exists() and bin_dir.thrown == []


def test_a_song_that_is_not_in_the_library_is_told_and_nothing_else_happens(library, bin_dir) -> None:
    web, _, tmp = library

    with web.ctx.db() as conn:
        result = unplayable.trash(conn, [999_999], [tmp / "music"], to_trash=bin_dir)

    assert (result.moved, result.skipped, result.errors) == (0, 1, [{"file": "A song", "error": "It is not in the library any more"}])


def test_a_file_outside_the_library_folders_is_never_moved(library, bin_dir) -> None:
    web, files, tmp = library
    (kelp,) = ids_of(web, "Kelp")

    with web.ctx.db() as conn:
        result = unplayable.trash(conn, [kelp], [tmp / "elsewhere"], to_trash=bin_dir)

    assert (result.moved, result.skipped, result.errors) == (0, 1, [{"file": "02 - Kelp.mp3", "error": "Only files inside a library folder can be moved to the trash here"}])
    assert files["Kelp"].exists() and bin_dir.thrown == []


def test_a_file_that_is_gone_is_told_and_its_song_stays_for_the_next_scan_to_find(library, bin_dir) -> None:
    web, files, tmp = library
    (kelp,) = ids_of(web, "Kelp")
    files["Kelp"].unlink()

    with web.ctx.db() as conn:
        result = unplayable.trash(conn, [kelp], [tmp / "music"], to_trash=bin_dir)

    assert (result.moved, result.skipped) == (0, 1) and "not there any more" in result.errors[0]["error"]
    assert ids_of(web, "Kelp") == [kelp]


def test_a_file_that_has_audio_in_it_now_is_left_alone(library, bin_dir) -> None:
    web, files, tmp = library
    (kelp,) = ids_of(web, "Kelp")
    files["Kelp"].unlink()
    make_track(files["Kelp"].parent, files["Kelp"].name, "tone_12s.mp3", title="Kelp", artist="Aurora Vale", album="Low Tide", tracknumber=2)  # (the music was put there after the look)

    with web.ctx.db() as conn:
        result = unplayable.trash(conn, [kelp], [tmp / "music"], to_trash=bin_dir)

    assert (result.moved, result.skipped, result.errors[0]["error"]) == (0, 1, "This file has audio in it now, so it was left alone")
    assert files["Kelp"].exists() and bin_dir.thrown == []


def test_a_file_that_cannot_be_moved_is_told_and_kept_and_the_rest_are_moved(library, bin_dir) -> None:
    web, files, tmp = library
    chosen = ids_of(web, "Adam and Eve", "Phobia", "Delicious")

    def refuse_one(path: str) -> None:
        if path.endswith("02 - Phobia.mp3"):
            raise PermissionError("in use")
        bin_dir(path)

    with web.ctx.db() as conn:
        result = unplayable.trash(conn, chosen, [tmp / "music"], to_trash=refuse_one)

    assert (result.moved, result.skipped) == (2, 1) and result.errors == [{"file": "02 - Phobia.mp3", "error": "Could not move it to the trash (in use)"}]
    assert files["Phobia"].exists() and ids_of(web, "Phobia") == [chosen[1]], "the file stays, and so does its song"
    assert ids_of(web, "Adam and Eve") == [] and ids_of(web, "Delicious") == []


def test_a_trash_that_fails_in_a_way_that_is_not_an_os_error_is_told_too_and_the_rest_go(library, bin_dir) -> None:
    web, files, tmp = library
    chosen = ids_of(web, "Adam and Eve", "Phobia", "Delicious")

    def explode_on_one(path: str) -> None:
        if path.endswith("02 - Phobia.mp3"):
            raise RuntimeError("boom")
        bin_dir(path)

    with web.ctx.db() as conn:
        result = unplayable.trash(conn, chosen, [tmp / "music"], to_trash=explode_on_one)

    assert (result.moved, result.skipped, result.errors) == (2, 1, [{"file": "02 - Phobia.mp3", "error": "Could not move it to the trash (boom)"}])
    assert files["Phobia"].exists() and ids_of(web, "Phobia") == [chosen[1]]


def test_a_folder_that_is_left_with_only_its_cover_is_tidied_away_with_the_folder_of_the_artist(library, bin_dir) -> None:
    web, _, tmp = library
    folder = tmp / "music" / "Catherine Wheel" / "Adam and Eve"
    (folder / "cover.jpg").write_bytes(b"not really a picture")

    with web.ctx.db() as conn:
        result = unplayable.trash(conn, ids_of(web, "Adam and Eve", "Phobia", "Delicious"), [tmp / "music"], to_trash=bin_dir)

    assert not folder.exists() and not folder.parent.exists() and result.tidied_folders == 2


def test_a_folder_that_still_holds_a_song_that_plays_is_not_tidied_away(library, bin_dir) -> None:
    web, files, tmp = library

    with web.ctx.db() as conn:
        result = unplayable.trash(conn, ids_of(web, "Kelp"), [tmp / "music"], to_trash=bin_dir)

    assert files["Salt and Stone"].parent.exists() and result.tidied_folders == 0


def test_a_lyrics_file_that_cannot_be_moved_does_not_stop_its_song_from_going(library, bin_dir) -> None:
    web, files, tmp = library

    def refuse_lyrics(path: str) -> None:
        if path.endswith(".lrc"):
            raise PermissionError("in use")
        bin_dir(path)

    with web.ctx.db() as conn:
        result = unplayable.trash(conn, ids_of(web, "Adam and Eve"), [tmp / "music"], to_trash=refuse_lyrics)

    assert (result.moved, result.skipped) == (1, 0) and ids_of(web, "Adam and Eve") == []


def test_a_song_asked_for_twice_is_moved_once(library, bin_dir) -> None:
    web, _, tmp = library
    (kelp,) = ids_of(web, "Kelp")

    with web.ctx.db() as conn:
        result = unplayable.trash(conn, [kelp, kelp, kelp], [tmp / "music"], to_trash=bin_dir)

    assert (result.moved, result.skipped) == (1, 0) and [path.name for path in bin_dir.thrown] == ["02 - Kelp.mp3"]


def test_progress_is_told_for_every_file_and_at_the_end(library, bin_dir) -> None:
    web, _, tmp = library
    seen: list[tuple[int, int]] = []

    with web.ctx.db() as conn:
        unplayable.trash(conn, ids_of(web, "Adam and Eve", "Phobia", "Delicious"), [tmp / "music"], on_progress=lambda done, total: seen.append((done, total)), to_trash=bin_dir)

    assert seen == [(0, 3), (1, 3), (2, 3), (3, 3)]


def test_a_stop_that_comes_half_way_keeps_what_was_moved_forgotten(library, bin_dir) -> None:
    web, files, tmp = library
    chosen = ids_of(web, "Adam and Eve", "Phobia", "Delicious")
    calls = []

    def stop_at_the_third() -> None:
        calls.append(1)
        if len(calls) == 3:
            raise RuntimeError("stopped")

    with web.ctx.db() as conn, pytest.raises(RuntimeError):
        unplayable.trash(conn, chosen, [tmp / "music"], check=stop_at_the_third, to_trash=bin_dir)

    assert ids_of(web, "Adam and Eve") == [] and ids_of(web, "Phobia") == [] and ids_of(web, "Delicious") == [chosen[2]], "the two that went are forgotten, the third is as it was"
    assert files["Delicious"].exists()


def test_the_problems_that_are_told_are_the_first_twenty_and_all_are_counted(library, bin_dir) -> None:
    web, _, tmp = library

    with web.ctx.db() as conn:
        result = unplayable.trash(conn, list(range(900_000, 900_030)), [tmp / "music"], to_trash=bin_dir)

    assert (result.skipped, result.errors_total, len(result.errors)) == (30, 30, unplayable.SHOWN_ERRORS) and unplayable.SHOWN_ERRORS == 20


def test_a_result_is_told_as_a_plain_dictionary() -> None:
    result = Result(moved=2, skipped=1, freed=1000, tidied_folders=1, errors=[{"file": "a", "error": "b"}], errors_total=1)

    assert result.to_dict() == {"moved": 2, "skipped": 1, "freed": 1000, "tidied_folders": 1, "errors": [{"file": "a", "error": "b"}], "errors_total": 1}


def test_what_is_freed_is_the_size_of_the_files_that_went(library, bin_dir) -> None:
    web, files, tmp = library
    size = files["Kelp"].stat().st_size

    with web.ctx.db() as conn:
        result = unplayable.trash(conn, ids_of(web, "Kelp"), [tmp / "music"], to_trash=bin_dir)

    assert result.freed == size > 0

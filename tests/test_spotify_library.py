"""What Spotify's account data says is in a person's library (YourLibrary.json): how it is found in an export, read, and kept."""

from __future__ import annotations

import json
import zipfile
from pathlib import Path

import pytest

from musictoolkit.db.connection import connect
from musictoolkit.history import spotify_import
from musictoolkit.recommend import planner


def write(path: Path, data: object) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data), encoding="utf-8")
    return path


def test_the_library_is_read_under_the_names_spotify_has_used_for_its_fields(tmp_path: Path) -> None:
    library = write(tmp_path / "YourLibrary.json", {
        "tracks": [{"artist": "A", "album": "X", "track": "One"}, {"artistName": "B", "albumName": "Y", "trackName": "Two"}, {"artist": "C", "title": "Three"}],
        "albums": [{"artist": "A", "album": "X"}, {"artistName": "B", "name": "Y"}],
        "artists": [{"name": "A"}, {"artist": "B"}, {"artistName": "C"}],
        "shows": [{"name": "A Podcast"}], "episodes": [{"name": "An Episode"}], "bannedTracks": [{"artist": "Z", "track": "No"}], "bannedArtists": [{"name": "Z"}], "other": [],
    })
    rows = spotify_import.read_library(library)
    assert sorted(rows) == sorted([
        ("song", "A", "X", "One"), ("song", "B", "Y", "Two"), ("song", "C", "", "Three"),
        ("album", "A", "X", ""), ("album", "B", "Y", ""),
        ("artist", "A", "", ""), ("artist", "B", "", ""), ("artist", "C", "", ""),
    ])  # (podcasts and what was banned are left out)


def test_the_older_name_for_the_list_of_songs_is_read_too(tmp_path: Path) -> None:
    assert spotify_import.read_library(write(tmp_path / "YourLibrary.json", {"songs": [{"artist": "A", "track": "One"}]})) == [("song", "A", "", "One")]


def test_a_library_member_named_to_climb_out_is_unpacked_and_read_inside_the_work_folder(tmp_path: Path) -> None:
    conn = connect(tmp_path / "test.db")
    zip_path = tmp_path / "odd.zip"
    with zipfile.ZipFile(zip_path, "w") as archive:
        archive.writestr("../../../elsewhere/YourLibrary.json", json.dumps({"albums": [{"artist": "A", "album": "X"}]}))
    work = tmp_path / "a" / "b" / "work"

    summary = spotify_import.import_history(conn, zip_path, work)

    assert (summary.library_found, summary.saved_albums, summary.music_rows) == (True, 1, 0)
    assert not (tmp_path / "elsewhere").exists(), "nothing was written, or looked for, outside the work folder"
    assert [p.name for p in work.rglob("*.json")] == ["YourLibrary.json"]
    assert planner.saved_counts(conn) == {"albums": 1, "songs": 0, "artists": 0}
    conn.close()


def test_the_file_is_found_wherever_the_folder_it_is_in_is_and_whatever_its_case(tmp_path: Path) -> None:
    folder = tmp_path / "export" / "Spotify Account Data"
    write(folder / "yourlibrary.JSON", {"artists": [{"name": "A"}]})
    summary = spotify_import.preview(tmp_path / "export", tmp_path / "work")
    assert (summary.library_found, summary.followed_artists, summary.total_rows_seen) == (True, 1, 0)


def test_looking_at_an_export_keeps_nothing_and_importing_one_keeps_what_it_says(tmp_path: Path) -> None:
    conn = connect(tmp_path / "test.db")
    export = tmp_path / "export"
    write(export / "YourLibrary.json", {"tracks": [{"artist": "A", "album": "X", "track": "One"}], "albums": [{"artist": "A", "album": "X"}], "artists": [{"name": "A"}]})

    preview = spotify_import.preview(export, tmp_path / "work1")
    assert (preview.saved_songs, preview.saved_albums, preview.followed_artists) == (1, 1, 1)
    assert planner.saved_counts(conn) == {"albums": 0, "songs": 0, "artists": 0}

    summary = spotify_import.import_history(conn, export, tmp_path / "work2")
    assert (summary.saved_songs, summary.saved_albums, summary.followed_artists, summary.inserted) == (1, 1, 1, 0)
    assert planner.saved_counts(conn) == {"albums": 1, "songs": 1, "artists": 1}
    conn.close()


def test_an_export_with_neither_kind_of_file_says_what_to_ask_spotify_for(tmp_path: Path) -> None:
    (tmp_path / "empty").mkdir()
    with pytest.raises(ValueError, match="Extended streaming history") as error:
        spotify_import.preview(tmp_path / "empty", tmp_path / "work")
    assert "YourLibrary.json" in str(error.value) and "Account data" in str(error.value)

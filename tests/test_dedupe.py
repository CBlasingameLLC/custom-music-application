from pathlib import Path

from musictoolkit.db.connection import connect
from musictoolkit.ingest import dedupe


def _insert_track(conn, file_path: str, **overrides) -> int:
    fields = {
        "artist": None, "title": None, "duration_seconds": None,
        "musicbrainz_recording_id": None, "bitrate": None, "is_missing": 0,
    }
    fields.update(overrides)
    columns = ", ".join(["file_path"] + list(fields.keys()))
    placeholders = ", ".join(["?"] * (len(fields) + 1))
    conn.execute(f"INSERT INTO tracks ({columns}) VALUES ({placeholders})", [file_path] + list(fields.values()))
    conn.commit()
    return conn.execute("SELECT id FROM tracks WHERE file_path = ?", (file_path,)).fetchone()["id"]


def test_finds_duplicates_by_musicbrainz_id(tmp_path: Path) -> None:
    conn = connect(tmp_path / "test.db")
    library = tmp_path / "library"
    library.mkdir()
    for name in ("a.mp3", "b.mp3"):
        (library / name).write_bytes(b"x")
        _insert_track(conn, str((library / name).resolve()), musicbrainz_recording_id="mb-1", bitrate=128)

    groups = dedupe.find_duplicate_groups(conn, library)
    assert len(groups) == 1
    assert groups[0].reason == "musicbrainz_recording_id"
    assert len(groups[0].track_ids) == 2
    conn.close()


def test_finds_duplicates_by_normalized_artist_title_duration(tmp_path: Path) -> None:
    conn = connect(tmp_path / "test.db")
    library = tmp_path / "library"
    library.mkdir()
    (library / "a.mp3").write_bytes(b"x")
    (library / "b.mp3").write_bytes(b"y")
    _insert_track(
        conn, str((library / "a.mp3").resolve()),
        artist="The Band", title="A Song!", duration_seconds=180.0, bitrate=128,
    )
    _insert_track(
        conn, str((library / "b.mp3").resolve()),
        artist="the band", title="a song", duration_seconds=180.9, bitrate=320,
    )

    groups = dedupe.find_duplicate_groups(conn, library)
    assert len(groups) == 1
    assert groups[0].reason == "normalized_artist_title_duration"
    conn.close()


def _groups(tmp_path: Path, *songs: dict) -> list:
    """The groups of duplicates among these songs, each call in a library of its own."""
    number = len(list(tmp_path.glob("library*")))
    conn = connect(tmp_path / f"test{number}.db")
    library = tmp_path / f"library{number}"
    library.mkdir()
    for number, fields in enumerate(songs):
        file = library / f"{number}.mp3"
        file.write_bytes(b"x")
        _insert_track(conn, str(file.resolve()), **fields)
    try:
        return dedupe.find_duplicate_groups(conn, library)
    finally:
        conn.close()


def test_a_title_that_starts_with_the_songs_own_number_is_the_song_without_it(tmp_path: Path) -> None:
    groups = _groups(
        tmp_path,
        {"artist": "Kanye West", "title": "01 - Intro", "track_number": 1, "duration_seconds": 19.226},
        {"artist": "Kanye West", "title": "Intro", "track_number": None, "duration_seconds": 19.174},
    )

    assert len(groups) == 1 and groups[0].reason == "normalized_artist_title_duration" and len(groups[0].track_ids) == 2


def test_a_number_in_the_title_that_is_not_the_songs_own_is_part_of_the_title(tmp_path: Path) -> None:
    assert _groups(
        tmp_path,
        {"artist": "A", "title": "07 - Intro", "track_number": 1, "duration_seconds": 100.0},
        {"artist": "A", "title": "Intro", "track_number": 1, "duration_seconds": 100.0},
    ) == []
    assert _groups(
        tmp_path,
        {"artist": "A", "title": "99 Problems", "track_number": 99, "duration_seconds": 100.0},
        {"artist": "A", "title": "Problems", "track_number": 1, "duration_seconds": 100.0},
    ) == []


def test_the_artist_of_a_song_is_the_one_before_its_guests(tmp_path: Path) -> None:
    groups = _groups(
        tmp_path,
        {"artist": "Kanye West Feat. Syleena Johnson", "title": "All Falls Down", "duration_seconds": 223.713},
        {"artist": "Kanye West/Syleena Johnson", "title": "All Falls Down", "duration_seconds": 223.687},
        {"artist": "Kanye West", "title": "All Falls Down", "duration_seconds": 223.7},
    )

    assert len(groups) == 1 and len(groups[0].track_ids) == 3


def test_songs_of_two_artists_or_of_two_lengths_are_not_the_same_song_whatever_their_guests_and_numbers(tmp_path: Path) -> None:
    assert _groups(
        tmp_path,
        {"artist": "Kanye West feat. Jay-Z", "title": "01 - Intro", "track_number": 1, "duration_seconds": 100.0},
        {"artist": "Jay-Z", "title": "Intro", "duration_seconds": 100.0},
        {"artist": "Kanye West", "title": "Intro", "duration_seconds": 190.0},
    ) == []


def test_no_false_positive_for_distinct_tracks(tmp_path: Path) -> None:
    conn = connect(tmp_path / "test.db")
    library = tmp_path / "library"
    library.mkdir()
    (library / "a.mp3").write_bytes(b"x")
    (library / "b.mp3").write_bytes(b"y")
    _insert_track(conn, str((library / "a.mp3").resolve()), artist="Artist One", title="Song One", duration_seconds=180, bitrate=128)
    _insert_track(conn, str((library / "b.mp3").resolve()), artist="Artist Two", title="Song Two", duration_seconds=200, bitrate=128)

    groups = dedupe.find_duplicate_groups(conn, library)
    assert len(groups) == 0
    conn.close()


def test_apply_quarantine_keeps_highest_bitrate(tmp_path: Path) -> None:
    conn = connect(tmp_path / "test.db")
    library = tmp_path / "library"
    library.mkdir()
    low_path = library / "low.mp3"
    high_path = library / "high.mp3"
    low_path.write_bytes(b"x")
    high_path.write_bytes(b"y")
    low_id = _insert_track(conn, str(low_path.resolve()), musicbrainz_recording_id="mb-1", bitrate=128)
    high_id = _insert_track(conn, str(high_path.resolve()), musicbrainz_recording_id="mb-1", bitrate=320)

    groups = dedupe.find_duplicate_groups(conn, library)
    moved = dedupe.apply_quarantine(conn, groups, library)

    assert moved == 1
    assert high_path.exists()
    assert not low_path.exists()

    quarantined = list((library / "_duplicates_review").iterdir())
    assert len(quarantined) == 1

    low_row = conn.execute("SELECT file_path FROM tracks WHERE id = ?", (low_id,)).fetchone()
    assert "_duplicates_review" in low_row["file_path"]
    high_row = conn.execute("SELECT file_path FROM tracks WHERE id = ?", (high_id,)).fetchone()
    assert high_row["file_path"] == str(high_path.resolve())
    conn.close()

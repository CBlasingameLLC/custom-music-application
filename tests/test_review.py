"""Year in review: the headline facts of one calendar year, and the songs kept for its playlist."""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path

import pytest

from musictoolkit.db.connection import connect
from musictoolkit.history import review, stats

NOW = datetime(2026, 6, 1, tzinfo=timezone.utc)


def epoch(year: int, month: int, day: int, hour: int = 12) -> int:
    return int(datetime(year, month, day, hour, tzinfo=timezone.utc).timestamp())


@pytest.fixture
def conn(tmp_path: Path):
    connection = connect(tmp_path / "review.db")
    yield connection
    connection.close()


def add_track(conn, title: str, artist: str, genre: str | None = None, missing: int = 0, no_audio: int = 0) -> int:
    cursor = conn.execute(
        "INSERT INTO tracks (file_path, title, artist, album, genre, is_missing, no_audio) VALUES (?, ?, ?, 'Album', ?, ?, ?)",
        (f"/music/{artist}/{title}.mp3", title, artist, genre, missing, no_audio),
    )
    conn.commit()
    return cursor.lastrowid


def play(conn, at: int, artist: str, title: str, ms: int = 180_000, track_id: int | None = None) -> None:
    conn.execute(
        "INSERT INTO play_history (track_id, source, played_at_epoch, ms_played, raw_artist_name, raw_track_name) VALUES (?, 'future_scrobble', ?, ?, ?, ?)",
        (track_id, at, ms, artist, title),
    )
    conn.commit()


def test_a_year_without_plays_has_no_review(conn) -> None:
    play(conn, epoch(2024, 5, 1), "Aurora Vale", "Glacier")

    assert review.review(conn, 2025, 0, NOW) is None


@pytest.mark.parametrize("year", [1969, 9999])
def test_a_year_outside_the_calendar_is_refused(conn, year) -> None:
    with pytest.raises(stats.BadRange):
        review.review(conn, year, 0, NOW)


def test_the_first_and_last_possible_years_are_asked_about(conn) -> None:
    assert review.review(conn, review.FIRST_YEAR, 0, NOW) is None
    assert review.review(conn, review.LAST_YEAR, 0, NOW) is None


def test_the_top_artist_and_the_share_of_plays_they_took(conn) -> None:
    for day in range(1, 4):
        play(conn, epoch(2025, 3, day), "Aurora Vale", "Glacier")
    play(conn, epoch(2025, 3, 9), "The Fernwoods", "Gravel Dust")

    result = review.review(conn, 2025, 0, NOW)

    assert result["year"] == 2025 and result["in_progress"] is False
    assert result["top_artist"]["name"] == "Aurora Vale" and result["top_artist"]["plays"] == 3
    assert result["top_artist"]["share"] == 75
    assert [a["name"] for a in result["top_artists"]] == ["Aurora Vale", "The Fernwoods"]
    assert [t["title"] for t in result["top_tracks"]] == ["Glacier", "Gravel Dust"]
    assert result["totals"]["plays"] == 4


def test_the_share_is_rounded_to_a_whole_percent(conn) -> None:
    play(conn, epoch(2025, 3, 1), "Aurora Vale", "Glacier")
    play(conn, epoch(2025, 3, 2), "The Fernwoods", "Gravel Dust")
    play(conn, epoch(2025, 3, 3), "Pale Harbor", "Low Tide")

    assert review.review(conn, 2025, 0, NOW)["top_artist"]["share"] == 33


def test_only_five_artists_and_songs_are_shown(conn) -> None:
    for i in range(7):
        for n in range(7 - i):
            play(conn, epoch(2025, 2, 1 + n), f"Artist {i}", f"Song {i}")

    result = review.review(conn, 2025, 0, NOW)

    assert [a["name"] for a in result["top_artists"]] == [f"Artist {i}" for i in range(5)]
    assert [t["title"] for t in result["top_tracks"]] == [f"Song {i}" for i in range(5)]


def test_the_year_is_compared_with_the_one_before(conn) -> None:
    play(conn, epoch(2024, 6, 1), "Aurora Vale", "Glacier", ms=600_000)  # 10 minutes in 2024
    play(conn, epoch(2023, 6, 1), "Aurora Vale", "Glacier", ms=6_000_000)  # two years back does not count
    play(conn, epoch(2025, 6, 1), "Aurora Vale", "Glacier", ms=900_000)  # 15 minutes in 2025

    assert review.review(conn, 2025, 0, NOW)["change"] == {"previous_minutes": 10, "percent": 50}


def test_less_listening_than_the_year_before_is_a_fall(conn) -> None:
    play(conn, epoch(2024, 6, 1), "Aurora Vale", "Glacier", ms=1_200_000)
    play(conn, epoch(2025, 6, 1), "Aurora Vale", "Glacier", ms=300_000)

    assert review.review(conn, 2025, 0, NOW)["change"] == {"previous_minutes": 20, "percent": -75}


def test_there_is_nothing_to_compare_with_a_year_without_minutes(conn) -> None:
    play(conn, epoch(2025, 6, 1), "Aurora Vale", "Glacier")
    assert review.review(conn, 2025, 0, NOW)["change"] is None

    play(conn, epoch(2024, 6, 1), "Aurora Vale", "Glacier", ms=0)  # a play with no time is still nothing to compare
    assert review.review(conn, 2025, 0, NOW)["change"] is None


def test_the_year_before_is_cut_in_the_viewers_time_zone(conn) -> None:
    play(conn, epoch(2024, 12, 31, 20), "Aurora Vale", "Glacier", ms=600_000)  # 2025-01-01 05:00 nine hours east
    play(conn, epoch(2023, 12, 31, 20), "Aurora Vale", "Glacier", ms=1_200_000)  # 2024-01-01 05:00 there
    play(conn, epoch(2025, 6, 1), "Aurora Vale", "Glacier", ms=1_200_000)

    assert review.review(conn, 2025, 9 * 60, NOW)["change"] == {"previous_minutes": 20, "percent": 50}  # 30 against 20
    assert review.review(conn, 2025, 0, NOW)["change"] == {"previous_minutes": 10, "percent": 100}  # 20 against 10


def test_when_the_music_was_on(conn) -> None:
    play(conn, epoch(2025, 1, 6, 8), "Aurora Vale", "Glacier")  # a Monday
    for day in (8, 15, 22):  # Wednesdays in October, at nine at night
        play(conn, epoch(2025, 10, day, 21), "Aurora Vale", "Glacier")

    result = review.review(conn, 2025, 0, NOW)

    assert result["busiest_month"]["month"] == "2025-10" and result["busiest_month"]["plays"] == 3
    assert result["busiest_weekday"] == 2
    assert result["favourite_hour"] == 21
    assert result["streak"]["days"] == 1


def test_the_busiest_month_on_equal_plays_is_the_one_with_more_minutes(conn) -> None:
    play(conn, epoch(2025, 1, 6), "Aurora Vale", "Glacier", ms=60_000)
    play(conn, epoch(2025, 2, 6), "Aurora Vale", "Glacier", ms=600_000)
    play(conn, epoch(2025, 3, 6), "Aurora Vale", "Glacier", ms=60_000)

    assert review.review(conn, 2025, 0, NOW)["busiest_month"]["month"] == "2025-02"


def test_the_top_genre_comes_from_the_songs_in_the_library(conn) -> None:
    song = add_track(conn, "Glacier", "Aurora Vale", genre="Ambient")
    play(conn, epoch(2025, 1, 6), "Aurora Vale", "Glacier", track_id=song)
    play(conn, epoch(2025, 1, 7), "The Fernwoods", "Gravel Dust")

    assert review.review(conn, 2025, 0, NOW)["top_genre"] == {"genre": "Ambient", "plays": 1}


def test_without_genres_there_is_no_top_genre(conn) -> None:
    play(conn, epoch(2025, 1, 6), "Aurora Vale", "Glacier")

    assert review.review(conn, 2025, 0, NOW)["top_genre"] is None


def test_the_first_song_of_the_year(conn) -> None:
    play(conn, epoch(2024, 12, 31, 23), "The Fernwoods", "Last Of The Old")
    play(conn, epoch(2025, 1, 2), "Aurora Vale", "Glacier")
    play(conn, epoch(2025, 1, 1, 3), "Pale Harbor", "Low Tide")

    first = review.review(conn, 2025, 0, NOW)["first_song"]

    assert first["title"] == "Low Tide" and first["artist"] == "Pale Harbor" and first["played_at"] == epoch(2025, 1, 1, 3)


def test_the_first_song_follows_the_viewers_new_year(conn) -> None:
    play(conn, epoch(2024, 12, 31, 23), "The Fernwoods", "Midnight Somewhere")  # already 2025 two hours east
    play(conn, epoch(2025, 1, 2), "Aurora Vale", "Glacier")

    assert review.review(conn, 2025, 120, NOW)["first_song"]["title"] == "Midnight Somewhere"
    assert review.review(conn, 2025, 0, NOW)["first_song"]["title"] == "Glacier"


def test_new_artists_are_counted_and_the_top_five_named(conn) -> None:
    play(conn, epoch(2024, 1, 1), "Aurora Vale", "Old Favourite")
    play(conn, epoch(2025, 1, 2), "Aurora Vale", "Glacier")
    for i in range(7):
        play(conn, epoch(2025, 2, 1 + i), f"Newcomer {i}", "Debut")

    found = review.review(conn, 2025, 0, NOW)["discoveries"]

    assert found["count"] == 7 and len(found["items"]) == 5
    assert "Aurora Vale" not in [a["name"] for a in found["items"]]


def test_the_year_so_far_is_marked_as_in_progress(conn) -> None:
    play(conn, epoch(2026, 2, 1), "Aurora Vale", "Glacier")

    assert review.review(conn, 2026, 0, NOW)["in_progress"] is True
    # New Year's Eve in UTC is already the next year eleven hours east
    assert review.review(conn, 2026, 11 * 60, datetime(2025, 12, 31, 14, tzinfo=timezone.utc))["in_progress"] is True
    assert review.review(conn, 2026, 0, datetime(2025, 12, 31, 14, tzinfo=timezone.utc))["in_progress"] is False


def test_the_playlist_keeps_the_years_top_songs_that_can_still_be_played(conn) -> None:
    kept = add_track(conn, "Glacier", "Aurora Vale")
    gone = add_track(conn, "Gravel Dust", "The Fernwoods", missing=1)
    silent = add_track(conn, "Static", "Pale Harbor", no_audio=1)
    second = add_track(conn, "Low Tide", "Pale Harbor")
    for n, song, artist, title in [(4, kept, "Aurora Vale", "Glacier"), (3, gone, "The Fernwoods", "Gravel Dust"), (2, silent, "Pale Harbor", "Static"), (1, second, "Pale Harbor", "Low Tide")]:
        for day in range(n):
            play(conn, epoch(2025, 5, 1 + day), artist, title, track_id=song)
    play(conn, epoch(2025, 5, 9), "Nobody Here", "Not In The Library")

    result = review.review(conn, 2025, 0, NOW)

    assert result["playlist"] == {"name": "Your Top Songs 2025", "track_ids": [kept, second]}


def test_the_playlist_holds_fifty_songs_at_most(conn) -> None:
    ids = []
    for i in range(55):
        ids.append(add_track(conn, f"Song {i:02d}", "Aurora Vale"))
        for day in range(60 - i):
            play(conn, epoch(2025, 1, 1) + day * 86400 + i, "Aurora Vale", f"Song {i:02d}", track_id=ids[-1])

    track_ids = review.review(conn, 2025, 0, NOW)["playlist"]["track_ids"]

    assert track_ids == ids[:50]


def test_a_song_counted_twice_appears_once_in_the_playlist(conn) -> None:
    first = add_track(conn, "Glacier", "Aurora Vale")
    second = add_track(conn, "Low Tide", "Pale Harbor")

    assert review._in_library(conn, [second, None, first, second]) == [second, first]
    assert review._in_library(conn, [None]) == []

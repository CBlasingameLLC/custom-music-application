"""How much variety a run of songs has, counted: the spread (artists, genres and decades in twenty songs in a row), the shape (a song after one by the same artist, or after the one before it on its album) and the
sets (how many, of how many kinds, and whether two of one kind came one after the other)."""

from __future__ import annotations

import pytest

from musictoolkit.recommend.variety import WINDOW, Entry, Variety, measure, sets_of


def song(artist: str = "A", album: str = "X", track: int = 1, *, disc: int = 0, genre: str = "Rock", year: int | None = 1999, kind: str = "familiar", set_type: str = "", set_key: str = "") -> Entry:
    return Entry(artist, album, disc, track, genre, year, kind, set_type, set_key)


def test_nothing_played_has_no_variety_to_count() -> None:
    assert measure([]) == Variety(0, 0.0, 0.0, 0.0, 0, 0.0, 0.0, 0, 0, 0)


def test_a_run_shorter_than_a_window_is_counted_whole() -> None:
    run = [song("A", genre="Rock", year=1991), song("B", genre="Jazz", year=2003), song("a", genre="rock", year=1999)]

    found = measure(run)

    assert (found.songs, found.artists_per_window, found.genres_per_window, found.decades_per_window) == (3, 2, 2, 2)  # (an artist and a genre are the same whatever the case)


def test_the_spread_is_the_average_over_every_window_of_twenty_songs_in_a_row() -> None:
    run = [song(f"A{number // 2}") for number in range(WINDOW)] + [song(f"B{number}") for number in range(10)]  # (ten artists of two songs, then ten of one)

    found = measure(run)

    assert found.songs == 30
    counts = [10, 11, 11, 12, 12, 13, 13, 14, 14, 15, 15]  # (the eleven windows: each step takes one song off the front and puts one on the back, and a pair is one artist until its first song goes)
    assert [len({e.artist for e in run[i:i + WINDOW]}) for i in range(11)] == counts
    assert found.artists_per_window == pytest.approx(sum(counts) / len(counts))


def test_a_genre_or_a_year_that_is_not_known_is_not_a_value() -> None:
    run = [song("A", genre="", year=None), song("B", genre="", year=None), song("C", genre="Rock", year=1999)]

    found = measure(run)

    assert (found.genres_per_window, found.decades_per_window) == (1, 1)


def test_the_longest_run_of_one_artist_and_how_often_a_song_follows_the_same_artist() -> None:
    run = [song("A"), song("a"), song("A"), song("B"), song("C"), song("C")]

    found = measure(run)

    assert found.longest_artist_run == 3
    assert found.same_artist_next == pytest.approx(3 / 5)


def test_a_song_after_the_one_before_it_on_its_album_is_counted_and_a_song_after_a_later_one_or_another_album_is_not() -> None:
    run = [song("A", "X", 1), song("A", "X", 2), song("A", "X", 5), song("A", "X", 4), song("A", "Y", 6), song("B", "Y", 7), song("B", "Y", 8)]

    found = measure(run)

    assert found.album_in_order == pytest.approx(3 / 6)  # (1→2, 2→5 and 7→8; not 5→4, not another album, not another artist's album of the same name)


def test_the_disc_comes_before_the_track_on_an_album() -> None:
    run = [song("A", "X", 9, disc=1), song("A", "X", 1, disc=2), song("A", "X", 2, disc=1)]

    assert measure(run).album_in_order == pytest.approx(1 / 2)
    assert measure([song("A", "X", 9, disc=1), song("A", "X", 1, disc=2)]).album_in_order == 1.0, "the first track of the second disc comes after the last of the first"
    assert measure([song("A", "X", 1, disc=2), song("A", "X", 9, disc=1)]).album_in_order == 0.0, "and the last track of the first disc does not come after the first of the second"


def test_the_same_track_twice_in_a_row_is_not_going_forward() -> None:
    assert measure([song("A", "X", 3), song("A", "X", 3)]).album_in_order == 0.0
    assert measure([song("A", "X", 3, disc=2), song("A", "X", 3, disc=2)]).album_in_order == 0.0


def test_the_sets_are_counted_by_their_type_and_their_theme_and_a_song_in_none_is_left_out() -> None:
    run = [
        song(set_type="album", set_key="a"), song(set_type="album", set_key="a"), song(), song(set_type="album", set_key="a"),  # (one set of an album, a song with none, the same set again: still one set)
        song(set_type="artist", set_key="b"), song(set_type="artist", set_key="b"), song(set_type="single"),
        song(set_type="era", set_key="1990"), song(set_type="artist", set_key="c"),
    ]

    found = measure(run)

    assert sets_of(run) == [("album", "a"), ("artist", "b"), ("era", "1990"), ("artist", "c")]
    assert (found.sets, found.set_types, found.repeated_types) == (4, 3, 0)


def test_a_set_is_told_by_its_type_and_its_theme_together() -> None:
    run = [song(set_type="album", set_key="x"), song(set_type="artist", set_key="x"), song(set_type="artist", set_key="x"), song(set_type="album", set_key="y")]

    assert sets_of(run) == [("album", "x"), ("artist", "x"), ("album", "y")]
    assert measure(run).sets == 3


def test_two_sets_of_one_type_one_after_the_other_are_counted_even_with_a_song_between_them() -> None:
    run = [song(set_type="album", set_key="a"), song(), song(set_type="album", set_key="b"), song(set_type="artist", set_key="c"), song(set_type="artist", set_key="d")]

    assert measure(run).repeated_types == 2


def test_the_shares_of_the_kinds_of_song() -> None:
    run = [song(kind="familiar"), song(kind="familiar"), song(kind="new"), song(kind="rediscover")]

    assert measure(run).shares == {"familiar": 0.5, "rediscover": 0.25, "new": 0.25}
    assert measure([song(kind="")]).shares == {"familiar": 0.0, "rediscover": 0.0, "new": 0.0}
    assert measure([song(kind="familiar"), song(kind="")]).shares == {"familiar": 0.5, "rediscover": 0.0, "new": 0.0}, "(of all the songs: a song that has no kind is none of them)"

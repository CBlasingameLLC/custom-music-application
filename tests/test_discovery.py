"""Finding more of what a person likes: "This Is <artist>", the songs that go with a playlist, and the artists that go with an artist."""

from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from musictoolkit.db.connection import connect
from musictoolkit.web import discovery, mixes

NOW = datetime(2025, 6, 15, 12, tzinfo=timezone.utc)
SEED = 20_000


def ago(days: float) -> int:
    return int((NOW - timedelta(days=days)).timestamp())


@pytest.fixture
def conn(tmp_path: Path):
    connection = connect(tmp_path / "discovery.db")
    yield connection
    connection.close()


def add(conn, title: str, artist: str = "Artist", genre: str | None = "Rock", year: int | None = 2005, favorite: int = 0, rating: int | None = None, album: str = "Album",
        album_artist: str | None = None, missing: int = 0, no_audio: int = 0) -> int:
    cursor = conn.execute(
        "INSERT INTO tracks (file_path, title, artist, album_artist, album, genre, year, favorite, rating, date_added, is_missing, no_audio) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (f"/music/{artist}/{album}/{title}.mp3", title, artist, album_artist, album, genre, year, favorite, rating, "2024-01-01 00:00:00", missing, no_audio),
    )
    conn.commit()
    return cursor.lastrowid


def play(conn, track_id: int, days_ago: float, times: int = 1, minutes_apart: int = 10) -> None:
    for n in range(times):
        conn.execute(
            "INSERT INTO play_history (track_id, source, played_at_epoch, ms_played, raw_artist_name, raw_track_name) VALUES (?, 'future_scrobble', ?, 180000, 'a', 't')",
            (track_id, ago(days_ago) - n * minutes_apart * 60),
        )
    conn.commit()


def titles(tracks) -> list[str]:
    return [track["title"] for track in tracks]


# ------------------------------------------------------------------------------------------- This Is <artist>


@pytest.mark.parametrize("artist", ["Beat Maker", "Björk", "AC/DC", "Sigur Rós ✶", "a b", "?", "100% Pure", ">>>", "???"])  # (the last two are spelled with a plus and with a slash by the plain alphabet)
def test_the_id_of_a_this_is_is_safe_in_an_address_and_tells_the_artist_back(artist: str) -> None:
    mix_id = mixes.this_is_id(artist)

    assert re.fullmatch(r"this-is-[A-Za-z0-9_-]+", mix_id)
    assert mixes.this_is_of(mix_id) == artist


@pytest.mark.parametrize("mix_id", ["on-repeat", "family-rock", "genre-QmVhdA", "this-is", "this-is-", "this-is-!!!", "this-is-%%", "this-is-_w", "this-is-QUJD!!", "abcdefghQmVhdA", ""])
def test_any_other_id_is_the_id_of_no_artist(mix_id: str) -> None:
    assert mixes.this_is_of(mix_id) is None


def test_the_id_of_a_genre_still_tells_its_genre_back() -> None:
    assert mixes.genre_of(mixes.genre_id("Hip-Hop & Rap")) == "Hip-Hop & Rap"
    assert mixes.genre_of(mixes.this_is_id("Hip-Hop")) is None
    assert mixes.genre_of("genre-!!!") is None
    assert mixes.genre_of("genre-QUJD!!") is None
    assert mixes.genre_of("genre-") is None
    assert mixes.genre_of("abcdefQmVhdA") is None


def test_the_songs_you_starred_come_first_then_the_most_played_then_the_best_rated(conn) -> None:
    quiet = add(conn, "Quiet", favorite=0)
    starred = add(conn, "Starred", favorite=1)
    often = add(conn, "Often")
    twice_loved = add(conn, "Twice Loved", rating=5)
    twice = add(conn, "Twice", rating=3)
    loved_not_played = add(conn, "Rated Only", rating=4)
    for song, times in ((often, 9), (twice_loved, 2), (twice, 2)):
        play(conn, song, 3, times)

    made = mixes.this_is(conn, "Artist", seed=SEED)

    assert [t["id"] for t in made["tracks"]] == [starred, often, twice_loved, twice, loved_not_played, quiet]
    assert made["ordered"] is True
    assert made["id"] == mixes.this_is_id("Artist")
    assert made["title"] == "This Is Artist"


def test_the_songs_of_a_day_that_nothing_separates_come_in_an_order_that_changes_with_the_day_and_not_within_it(conn) -> None:
    for number in range(12):
        add(conn, f"Song {number:02d}")

    one = titles(mixes.this_is(conn, "Artist", seed=SEED)["tracks"])
    again = titles(mixes.this_is(conn, "Artist", seed=SEED)["tracks"])
    tomorrow = titles(mixes.this_is(conn, "Artist", seed=SEED + 1)["tracks"])

    assert one == again
    assert one != tomorrow
    assert sorted(one) == sorted(tomorrow)


def test_the_day_is_the_day_of_the_clock_unless_a_seed_is_asked_for(conn) -> None:
    for number in range(12):
        add(conn, f"Song {number:02d}")
    today = mixes.daily_seed(NOW)

    assert titles(mixes.this_is(conn, "Artist", now=NOW)["tracks"]) == titles(mixes.this_is(conn, "Artist", seed=today)["tracks"])
    assert titles(mixes.this_is(conn, "Artist", now=NOW + timedelta(days=1))["tracks"]) == titles(mixes.this_is(conn, "Artist", seed=today + 1)["tracks"])
    assert titles(mixes.this_is(conn, "Artist", seed=0)["tracks"]) != titles(mixes.this_is(conn, "Artist", seed=1)["tracks"])


def test_a_song_that_is_on_more_than_one_album_or_in_more_than_one_version_is_in_it_once_the_one_you_play_most(conn) -> None:
    studio = add(conn, "Hello", album="Studio")
    remaster = add(conn, "Hello (Remastered 2011)", album="Best Of")
    radio = add(conn, "Hello - Radio Edit", album="Singles")
    for number in range(5):
        add(conn, f"Other {number}")
    play(conn, studio, 2, 2)
    play(conn, remaster, 2, 7)
    play(conn, radio, 2, 3)

    made = mixes.this_is(conn, "Artist", seed=SEED)

    ids = [t["id"] for t in made["tracks"]]
    assert ids.count(remaster) == 1 and studio not in ids and radio not in ids
    assert ids[0] == remaster
    assert len(ids) == 6


def test_a_live_version_is_another_song_and_so_is_one_with_another_name(conn) -> None:
    studio = add(conn, "Hello", album="Studio")
    live = add(conn, "Hello (Live at the Hall)", album="Live")
    other = add(conn, "Hello Again", album="Studio")
    for number in range(3):
        add(conn, f"Other {number}")

    ids = [t["id"] for t in mixes.this_is(conn, "Artist", seed=SEED)["tracks"]]

    assert {studio, live, other} <= set(ids) and len(ids) == 6


def test_the_songs_of_the_albums_of_an_artist_are_its_songs_too_and_nobody_elses_are(conn) -> None:
    mine = [add(conn, f"Mine {n}", artist="Artist") for n in range(3)]
    guest = [add(conn, f"With A Guest {n}", artist="Artist/Guest", album_artist="Artist") for n in range(2)]
    compilation = add(conn, "On A Compilation", artist="Artist", album_artist="Various Artists", album="Hits")
    add(conn, "Not Mine", artist="Somebody Else")
    add(conn, "Not Mine Either", artist="Somebody Else", album_artist="Somebody Else")

    made = mixes.this_is(conn, "Artist", seed=SEED)

    assert sorted(t["id"] for t in made["tracks"]) == sorted([*mine, *guest, compilation])


def test_songs_that_are_gone_or_cannot_be_played_are_not_in_it_and_do_not_count(conn) -> None:
    for number in range(4):
        add(conn, f"Here {number}")
    add(conn, "Gone", missing=1)
    add(conn, "Silent", no_audio=1)

    assert mixes.this_is(conn, "Artist", seed=SEED) is None
    assert mixes.this_is_count(conn, "Artist") == 0
    add(conn, "Here 4")
    assert mixes.this_is_count(conn, "Artist") == 5
    assert "Gone" not in titles(mixes.this_is(conn, "Artist", seed=SEED)["tracks"])


def test_five_different_songs_make_one_and_four_do_not(conn) -> None:
    for number in range(4):
        add(conn, f"Song {number}")
    assert mixes.this_is(conn, "Artist", seed=SEED) is None
    assert mixes.this_is_count(conn, "Artist") == 0

    add(conn, "Song 4")

    assert len(mixes.this_is(conn, "Artist", seed=SEED)["tracks"]) == 5
    assert mixes.this_is_count(conn, "Artist") == 5


def test_five_versions_of_one_song_are_one_song_and_make_nothing(conn) -> None:
    for number, title in enumerate(["Hello", "Hello (Mono)", "Hello (Remastered)", "Hello - Radio Edit", "Hello (feat. Guest)", "Hello (Explicit)"]):
        add(conn, title, album=f"Album {number}")

    assert mixes.this_is(conn, "Artist", seed=SEED) is None


def test_an_artist_that_is_not_there_has_none(conn) -> None:
    add(conn, "Song")

    assert mixes.this_is(conn, "Nobody", seed=SEED) is None
    assert mixes.this_is_count(conn, "Nobody") == 0


def test_it_holds_fifty_songs_at_the_most_unless_fewer_or_more_are_asked_for(conn) -> None:
    for number in range(80):
        add(conn, f"Song {number:02d}")

    assert len(mixes.this_is(conn, "Artist", seed=SEED)["tracks"]) == 50
    assert len(mixes.this_is(conn, "Artist", size=7, seed=SEED)["tracks"]) == 7
    assert len(mixes.this_is(conn, "Artist", size=0, seed=SEED)["tracks"]) == 1
    assert len(mixes.this_is(conn, "Artist", size=70, seed=SEED)["tracks"]) == 70
    assert len(mixes.this_is(conn, "Artist", size=5000, seed=SEED)["tracks"]) == 80


def test_it_never_holds_more_than_the_most_a_list_may_hold(conn) -> None:
    for number in range(210):
        add(conn, f"Song {number:03d}")

    assert len(mixes.this_is(conn, "Artist", size=5000, seed=SEED)["tracks"]) == mixes.MAX_SIZE == 200


def test_it_says_what_it_is_made_of(conn) -> None:
    starred = add(conn, "Starred", favorite=1)
    played = add(conn, "Played")
    for number in range(4):
        add(conn, f"Other {number}")
    play(conn, played, 2, 3)
    play(conn, starred, 2, 1)

    why = mixes.this_is(conn, "Artist", seed=SEED)["why"]

    assert why == "6 songs of Artist, 1 that you starred first and 2 that you have played, the most played first. A song that is on more than one album, or in more than one version (a remaster, an edit), is in it once."


def test_it_says_so_when_nothing_has_been_starred_or_played(conn) -> None:
    for number in range(5):
        add(conn, f"Song {number}")

    made = mixes.this_is(conn, "Artist", seed=SEED)

    assert made["why"] == "5 songs of Artist. You have not starred or played any of them yet, so they come in an order that changes every day. A song that is on more than one album, or in more than one version (a remaster, an edit), is in it once."
    assert made["subtitle"] == "The songs of Artist you care for most"


def test_one_song_is_one_song_in_what_it_is_made_of(conn) -> None:
    only = add(conn, "Only", favorite=1)
    for number in range(4):
        add(conn, f"Other {number}")

    assert mixes.this_is(conn, "Artist", size=1, seed=SEED)["why"].startswith("1 song of Artist, 1 that you starred first.")
    assert [t["id"] for t in mixes.this_is(conn, "Artist", size=1, seed=SEED)["tracks"]] == [only]


def test_the_mix_is_opened_by_its_id_like_any_other(conn) -> None:
    for number in range(6):
        add(conn, f"Song {number}")

    opened = mixes.build(conn, mixes.this_is_id("Artist"), NOW)

    assert opened is not None and opened["title"] == "This Is Artist" and len(opened["tracks"]) == 6
    assert titles(opened["tracks"]) == titles(mixes.this_is(conn, "Artist", now=NOW)["tracks"])
    assert titles(mixes.build(conn, mixes.this_is_id("Artist"), NOW, size=3)["tracks"]) == titles(opened["tracks"])[:3]
    assert titles(mixes.build(conn, mixes.this_is_id("Artist"), NOW, seed=2)["tracks"]) == titles(mixes.this_is(conn, "Artist", seed=2)["tracks"]) != titles(opened["tracks"])
    assert mixes.build(conn, mixes.this_is_id("Nobody"), NOW) is None


# ------------------------------------------------------------------------------------------- the songs that go with a playlist


def library(conn) -> dict[str, list[int]]:
    """A playlist's worth of rock of 2005, other rock of the same time, jazz of 1960, and a pop song that was played in the same sittings as the playlist's songs."""
    found = {
        "playlist": [add(conn, f"Mine {n}", artist="Mine", genre="Rock", year=2005, album="Mine") for n in range(4)],
        "rock": [add(conn, f"Rock {n}", artist="Rock Band", genre="Rock", year=2006, album="Rock") for n in range(6)],
        "same_artist": [add(conn, f"More Mine {n}", artist="Mine", genre="Rock", year=2005, album="More") for n in range(2)],
        "jazz": [add(conn, f"Jazz {n}", artist="Jazz Band", genre="Jazz", year=1960, album="Jazz") for n in range(6)],
        "pop": [add(conn, "Pop Friend", artist="Pop Star", genre="Pop", year=2005, album="Pop")],
    }
    return found


def test_a_playlist_asks_for_songs_that_are_of_its_kind_and_time_and_not_in_it(conn) -> None:
    found = library(conn)

    songs = discovery.recommend(conn, found["playlist"], size=10, seed=1)

    ids = {t["id"] for t in songs}
    assert not ids & set(found["playlist"])
    assert not ids & set(found["jazz"]) and not ids & set(found["pop"])
    assert set(found["same_artist"]) <= ids
    assert len(ids & set(found["rock"])) == 3  # (no artist has more than a third of the list: a band with six songs has three)
    assert len(songs) == 5


def test_a_song_played_in_the_same_sittings_comes_first_even_when_it_is_of_another_kind(conn) -> None:
    found = library(conn)
    pop = found["pop"][0]
    for n, song in enumerate(found["playlist"]):
        play(conn, song, 3 + n)
        play(conn, pop, 3 + n - 2 / 1440)  # (two minutes later)

    songs = discovery.recommend(conn, found["playlist"], size=10, seed=1)

    assert songs[0]["id"] == pop


def test_the_same_seed_gives_the_same_list_and_another_seed_another_one(conn) -> None:
    found = library(conn)
    add_more = [add(conn, f"Extra {n}", artist=f"Artist {n}", genre="Rock", year=2005, album=f"Extra {n}") for n in range(30)]
    assert add_more

    one = [t["id"] for t in discovery.recommend(conn, found["playlist"], size=8, seed=1)]
    again = [t["id"] for t in discovery.recommend(conn, found["playlist"], size=8, seed=1)]
    other = [t["id"] for t in discovery.recommend(conn, found["playlist"], size=8, seed=2)]

    assert one == again
    assert len(one) == 8
    assert one != other


def test_no_artist_has_more_than_a_third_of_the_list_or_two_places_in_a_row(conn) -> None:
    found = library(conn)
    for n in range(10):
        add(conn, f"Rock Extra {n}", artist="Rock Band", genre="Rock", year=2006, album="Rock")
    for n in range(4):
        add(conn, f"Other Rock {n}", artist="Other Rock", genre="Rock", year=2006, album="Other")
    for n in range(6):
        add(conn, f"Solo {n}", artist=f"Solo {n}", genre="Rock", year=2006, album=f"Solo {n}")

    songs = discovery.recommend(conn, found["playlist"], size=9, seed=1)

    artists = [t["artist"] for t in songs]
    assert len(songs) == 9
    assert max(artists.count(name) for name in set(artists)) <= 3
    assert all(a != b for a, b in zip(artists, artists[1:]))


def test_an_empty_playlist_asks_for_nothing_and_so_does_one_whose_songs_are_gone(conn) -> None:
    gone = add(conn, "Gone", missing=1)
    for n in range(6):
        add(conn, f"Rock {n}")

    assert discovery.recommend(conn, [], seed=1) == []
    assert discovery.recommend(conn, [gone], seed=1) == []
    assert discovery.recommend(conn, [999_999], seed=1) == []


def test_the_size_is_what_was_asked_for_between_one_and_the_most_a_list_may_hold(conn) -> None:
    found = library(conn)
    for n in range(40):
        add(conn, f"Extra {n}", artist=f"Artist {n}", genre="Rock", year=2005, album=f"Extra {n}")

    assert len(discovery.recommend(conn, found["playlist"], size=0, seed=1)) == 1
    assert len(discovery.recommend(conn, found["playlist"], size=3, seed=1)) == 3
    assert len(discovery.recommend(conn, found["playlist"], seed=1)) == 20


def test_the_songs_of_a_playlist_are_asked_in_the_order_you_care_for_them_six_at_most(conn) -> None:
    rock = [add(conn, f"Rock {n}", artist=f"Rock {n}", genre="Rock", year=2005, album=f"R{n}") for n in range(8)]
    jazz = [add(conn, f"Jazz {n}", artist=f"Jazz {n}", genre="Jazz", year=1960, album=f"J{n}") for n in range(8)]
    friend = add(conn, "Friend Of The Sixth", artist="Friend", genre="Pop", year=1990, album="F")
    # the six songs of the playlist that you care for are rock: three starred, then three played (the last of them the sixth); the two of jazz in it are not asked
    playlist = rock[:6] + jazz[:2]
    for song in rock[:3]:
        conn.execute("UPDATE tracks SET favorite = 1 WHERE id = ?", (song,))
    conn.commit()
    for number, song in enumerate(rock[3:6]):
        play(conn, song, 5 + number * 5, 4 - number)
    play(conn, friend, 5 + 2 * 5 - 2 / 1440)  # (played two minutes after the sixth song, and with no other)

    songs = discovery.recommend(conn, playlist, size=12, seed=1)

    ids = {t["id"] for t in songs}
    assert friend in ids, "the sixth song is asked"
    assert not ids & set(jazz), "the seventh is not"
    assert set(rock[6:]) <= ids


def test_a_song_that_goes_with_several_songs_of_the_playlist_is_before_one_that_goes_with_one_a_little_better(conn) -> None:
    mine = [add(conn, f"Mine {n}", artist=f"Mine {n}", genre="Rock", year=2005, album=f"M{n}") for n in range(4)]
    for number, song in enumerate(mine):
        play(conn, song, 3 + number * 2, 1)
    steady = add(conn, "Steady", artist="Steady", genre="Rock", year=2005, album="S")
    once = add(conn, "Once", artist="Once", genre="Rock", year=2005, album="O")
    for number, song in enumerate(mine):
        play(conn, steady, 3 + number * 2 - 3 / 1440)  # (with each of the four a little)
    for number in range(4):
        play(conn, once, 3 - 1 / 1440, 1)  # (four times with the first, which counts as much as ... the first)

    songs = discovery.recommend(conn, mine, size=5, seed=1)

    assert [t["id"] for t in songs][:2] == [steady, once]


def test_one_artist_alone_is_a_third_of_the_list_but_never_fewer_than_two_songs(conn) -> None:
    mine = [add(conn, f"Mine {n}", artist="Mine", genre="Rock", year=2005, album="Mine") for n in range(4)]
    for n in range(8):
        add(conn, f"Alone {n}", artist="Alone", genre="Rock", year=2005, album="Alone")

    assert len(discovery.recommend(conn, mine, size=12, seed=1)) == 4
    assert len(discovery.recommend(conn, mine, size=9, seed=1)) == 3
    assert len(discovery.recommend(conn, mine, size=3, seed=1)) == 2
    assert len(discovery.recommend(conn, mine, size=1, seed=1)) == 1


def test_the_best_of_a_list_does_not_depend_on_the_chance_that_orders_what_is_level(conn) -> None:
    found = library(conn)
    pop = found["pop"][0]
    for n, song in enumerate(found["playlist"]):
        play(conn, song, 3 + n)
        play(conn, pop, 3 + n - 2 / 1440)

    assert all(discovery.recommend(conn, found["playlist"], size=10, seed=seed)[0]["id"] == pop for seed in range(1, 25))


def test_a_radio_does_not_begin_with_the_artist_of_its_seed_again_and_holds_a_third_of_one_artist_at_the_most(conn) -> None:
    seed_song = add(conn, "Seed", artist="Seed Artist", genre="Rock", year=2005, album="Seed")
    for n in range(8):
        add(conn, f"Same {n}", artist="Seed Artist", genre="Rock", year=2005, album="Seed")
    for n in range(10):
        add(conn, f"Other {n}", artist=f"Other {n}", genre="Rock", year=2005, album="Other")

    songs = mixes.radio(conn, seed_song, size=9, seed=1)

    assert songs[0]["id"] == seed_song and len(songs) == 9
    assert songs[1]["artist"] != "Seed Artist"
    assert [t["artist"] for t in songs[1:]].count("Seed Artist") == 3


# ------------------------------------------------------------------------------------------- the artists that go with an artist


def artists(conn) -> dict[str, list[int]]:
    """Artist X (rock, 2005; three of its songs played), Y and V (rock too), Z (jazz, but played in the same sittings as X) and W (jazz, nothing to do with X)."""
    found = {
        "x": [add(conn, f"X {n}", artist="Artist X", genre="Rock", year=2005, album="X Album") for n in range(6)],
        "y": [add(conn, f"Y {n}", artist="Artist Y", genre="Rock", year=2006, album="Y Album") for n in range(6)],
        "v": [add(conn, f"V {n}", artist="Artist V", genre="Rock", year=2004, album="V Album") for n in range(2)],
        "z": [add(conn, f"Z {n}", artist="Artist Z", genre="Jazz", year=1960, album="Z Album") for n in range(6)],
        "w": [add(conn, f"W {n}", artist="Artist W", genre="Jazz", year=1960, album="W Album") for n in range(6)],
    }
    for n in range(3):
        play(conn, found["x"][n], 3 + n)
        play(conn, found["z"][n], 3 + n - 2 / 1440)
    return found


def test_the_artists_that_go_with_an_artist_are_those_played_in_the_same_sittings_then_those_of_the_same_kind(conn) -> None:
    artists(conn)

    found = discovery.similar_artists(conn, "Artist X")

    assert [(card["name"], card["why"]) for card in found] == [
        ("Artist Z", "Played in the same sittings"),
        ("Artist V", "Of the same kind of music"),
        ("Artist Y", "Of the same kind of music"),
    ]


def test_an_artist_that_is_both_says_both_and_is_before_one_that_is_only_one(conn) -> None:
    found = artists(conn)
    for n in range(3):
        play(conn, found["y"][n], 3 + n - 1 / 1440)

    cards = discovery.similar_artists(conn, "Artist X")

    assert [card["name"] for card in cards] == ["Artist Y", "Artist Z", "Artist V"]
    assert cards[0]["why"] == "Played in the same sittings and of the same kind of music"


def test_the_more_that_is_played_together_the_higher_it_is_and_a_weak_sitting_does_not_outweigh_the_same_kind(conn) -> None:
    found = artists(conn)
    for n in range(3):
        play(conn, found["w"][n], 3 + n - 3 / 1440)  # (twice as many songs of W as of Z were played with the songs of X)
        play(conn, found["w"][n + 3], 3 + n - 4 / 1440)

    cards = discovery.similar_artists(conn, "Artist X")

    assert [card["name"] for card in cards] == ["Artist W", "Artist V", "Artist Y", "Artist Z"]
    assert cards[0]["why"] == "Played in the same sittings" and cards[-1]["why"] == "Played in the same sittings"


def test_an_artist_with_nothing_played_goes_with_those_of_its_kind_only(conn) -> None:
    found = artists(conn)
    conn.execute("DELETE FROM play_history")
    conn.commit()

    cards = discovery.similar_artists(conn, "Artist X")

    assert [card["name"] for card in cards] == ["Artist V", "Artist Y"]
    assert found


def test_an_artist_whose_kind_is_not_known_goes_with_what_was_played_with_it_only(conn) -> None:
    unknown = [add(conn, f"U {n}", artist="Artist U", genre=None, year=None, album="U Album") for n in range(6)]
    found = artists(conn)
    play(conn, unknown[0], 2)
    play(conn, found["z"][5], 2 - 2 / 1440)

    assert [card["name"] for card in discovery.similar_artists(conn, "Artist U")] == ["Artist Z"]


def test_an_artist_that_is_not_in_the_library_has_nothing_that_goes_with_it(conn) -> None:
    artists(conn)

    assert discovery.similar_artists(conn, "Nobody") == []


def test_an_artist_alone_in_its_kind_and_never_played_has_nothing_that_goes_with_it(conn) -> None:
    for n in range(6):
        add(conn, f"Only {n}", artist="Only One", genre="Folk", year=1990, album="Only")
    add(conn, "Elsewhere", artist="Else", genre="Jazz", year=1960)

    assert discovery.similar_artists(conn, "Only One") == []


def test_the_limit_is_how_many_come_back_between_one_and_fifty(conn) -> None:
    artists(conn)
    for n in range(60):
        for song in range(3):
            add(conn, f"Rocker {n} {song}", artist=f"Rocker {n:02d}", genre="Rock", year=2005, album=f"R{n}")

    assert [card["name"] for card in discovery.similar_artists(conn, "Artist X", limit=1)] == ["Artist Z"]
    assert len(discovery.similar_artists(conn, "Artist X", limit=0)) == 1
    assert len(discovery.similar_artists(conn, "Artist X", limit=5)) == 5
    assert len(discovery.similar_artists(conn, "Artist X")) == 12
    assert len(discovery.similar_artists(conn, "Artist X", limit=500)) == 50


def test_each_card_says_how_many_songs_and_albums_the_artist_has_and_where_to_take_a_cover_from(conn) -> None:
    found = artists(conn)
    add(conn, "Z Bonus", artist="Artist Z", genre="Jazz", year=1960, album="Z Other Album")

    card = next(card for card in discovery.similar_artists(conn, "Artist X") if card["name"] == "Artist Z")

    assert (card["tracks"], card["albums"], card["cover_track_id"]) == (7, 2, found["z"][0])


def test_songs_that_are_gone_are_not_the_artist_and_are_not_counted(conn) -> None:
    found = artists(conn)
    for song in found["z"]:
        conn.execute("UPDATE tracks SET is_missing = 1 WHERE id = ?", (song,))
    conn.commit()

    assert "Artist Z" not in [card["name"] for card in discovery.similar_artists(conn, "Artist X")]


def test_an_artist_is_found_by_the_name_of_its_albums_artist_and_a_guest_does_not_make_another(conn) -> None:
    for n in range(6):
        add(conn, f"Duet {n}", artist="Artist X/Guest", album_artist="Artist X", genre="Rock", year=2005, album="Duets")
    for n in range(6):
        add(conn, f"Mine {n}", artist="Artist M", genre="Rock", year=2005, album="M")

    names = [card["name"] for card in discovery.similar_artists(conn, "Artist X")]

    assert names == ["Artist M"]


def test_the_fourteen_songs_that_are_played_most_are_not_all_asked_the_twelve_most_are(conn) -> None:
    mine = [add(conn, f"Mine {n}", artist="Artist X", genre="Rock", year=2005, album="X") for n in range(14)]
    for number, song in enumerate(mine):  # (the first is played most: fourteen times, the last once)
        play(conn, song, 3 + number, 14 - number, minutes_apart=1)
        partner = add(conn, f"Partner {number}", artist=f"Partner {number}", genre="Jazz", year=1960, album=f"P{number}")
        play(conn, partner, 3 + number - 2 / 1440)

    names = {card["name"] for card in discovery.similar_artists(conn, "Artist X", limit=50)}

    assert {f"Partner {n}" for n in range(12)} <= names
    assert not names & {"Partner 12", "Partner 13"}


def test_an_artist_is_of_a_kind_when_half_its_songs_are_and_not_when_two_in_five_are(conn) -> None:
    for kind, count in (("Rock", 2), ("Jazz", 2)):
        for n in range(count):
            add(conn, f"X {kind} {n}", artist="Artist X", genre=kind, year=2000, album="X")
    for kind, count in (("Rock", 1), ("Jazz", 1)):
        add(conn, f"Q {kind}", artist="Artist Q", genre=kind, year=2000, album="Q")
    for kind, count in (("Rock", 2), ("Jazz", 2), ("Pop", 1)):  # (no kind has the six in ten of the songs that would make it the artist's own, so each song is of its own kind)
        for n in range(count):
            add(conn, f"R {kind} {n}", artist="Artist R", genre=kind, year=2000, album="R")

    assert [card["name"] for card in discovery.similar_artists(conn, "Artist X")] == ["Artist Q"]


def test_a_song_of_the_artist_on_a_compilation_is_not_another_artist(conn) -> None:
    mine = [add(conn, f"Mine {n}", artist="Artist X", genre="Rock", year=2005, album="X") for n in range(5)]
    compilation = add(conn, "Mine On A Compilation", artist="Artist X", album_artist="Various Artists", genre="Rock", year=2005, album="Hits")
    for number, song in enumerate(mine):
        play(conn, song, 3 + number)
        play(conn, compilation, 3 + number - 1 / 1440)

    assert "Various Artists" not in [card["name"] for card in discovery.similar_artists(conn, "Artist X")]


def test_what_counts_is_how_often_songs_were_played_together_and_not_how_many_songs(conn) -> None:
    mine = [add(conn, f"Mine {n}", artist="Artist X", genre="Rock", year=2005, album="X") for n in range(3)]
    often = add(conn, "Often", artist="Often", genre="Jazz", year=1960, album="O")
    several = [add(conn, f"Several {n}", artist="Several", genre="Jazz", year=1960, album="S") for n in range(3)]
    play(conn, mine[0], 3, 5, minutes_apart=1)
    play(conn, often, 3 - 2 / 1440)  # (five plays of the one, two minutes before the last of them: together five times)
    for number, song in enumerate(several):
        play(conn, mine[number], 10 + number)  # (the three songs of Several, each once with a song of X: three in all)
        play(conn, song, 10 + number - 2 / 1440)

    assert [card["name"] for card in discovery.similar_artists(conn, "Artist X")] == ["Often", "Several"]


def test_an_artist_whose_songs_are_of_four_kinds_equally_is_of_none(conn) -> None:
    for kind in ("Rock", "Jazz", "Pop", "Classical"):
        add(conn, f"X {kind}", artist="Artist X", genre=kind, year=2000, album="X")
    for n in range(3):
        add(conn, f"Rocker {n}", artist="Artist Rocker", genre="Rock", year=2000, album="R")

    assert discovery.similar_artists(conn, "Artist X") == []


def test_a_song_with_no_kind_is_not_a_kind_of_the_artist_whose_other_song_is_rock(conn) -> None:
    add(conn, "X Unknown", artist="Artist X", genre=None, year=None, album="X")  # (the first of its songs, and its kind is not known)
    add(conn, "X Rock", artist="Artist X", genre="Rock", year=2000, album="X")
    for n in range(3):
        add(conn, f"Rocker {n}", artist="Artist Rocker", genre="Rock", year=2000, album="R")

    assert [card["name"] for card in discovery.similar_artists(conn, "Artist X")] == ["Artist Rocker"]


def library_of_extras(conn, count: int) -> tuple[list[int], list[int]]:
    """`count` songs of different artists (all rock of 2005) with a second song of each artist."""
    firsts = [add(conn, f"First {n}", artist=f"Artist {n}", genre="Rock", year=2005, album=f"A{n}") for n in range(count)]
    seconds = [add(conn, f"Second {n}", artist=f"Artist {n}", genre="Rock", year=2005, album=f"A{n}") for n in range(count)]
    return firsts, seconds


def test_the_songs_asked_are_the_starred_then_the_most_played_then_the_best_rated(conn) -> None:
    firsts, seconds = library_of_extras(conn, 8)
    for song in firsts[:2]:
        conn.execute("UPDATE tracks SET favorite = 1 WHERE id = ?", (song,))
    play(conn, firsts[2], 5, 3)
    play(conn, firsts[3], 9, 2)
    for song in firsts[6:]:
        conn.execute("UPDATE tracks SET rating = 5 WHERE id = ?", (song,))
    conn.commit()

    for seed in range(1, 9):  # (whichever way the rest is put in order)
        songs = discovery.recommend(conn, firsts, size=6, seed=seed)

        assert {t["id"] for t in songs} == {seconds[0], seconds[1], seconds[2], seconds[3], seconds[6], seconds[7]}, f"seed {seed}"


def test_which_of_the_songs_of_a_playlist_that_are_level_are_asked_changes_with_the_day(conn) -> None:
    firsts, seconds = library_of_extras(conn, 12)
    asked = []
    for seed in range(1, 31):
        songs = discovery.recommend(conn, firsts, size=6, seed=seed)
        assert len({t["id"] for t in songs} & set(seconds)) == 6
        asked.append({t["id"] for t in songs} & set(seconds))

    assert len(set().union(*asked)) > 6, "another day, other songs of the playlist are asked"
    assert len({frozenset(found) for found in asked}) > 1


def test_what_each_song_is_asked_changes_with_the_day_too(conn) -> None:
    mine = add(conn, "Mine", artist="Mine", genre="Rock", year=2005, album="Mine")
    for n in range(60):
        add(conn, f"Rock {n}", artist=f"Rocker {n}", genre="Rock", year=2005, album=f"R{n}")

    found = {discovery.recommend(conn, [mine], size=1, seed=seed)[0]["id"] for seed in range(1, 41)}

    assert len(found) > 12, "a song is asked for twelve candidates in a list of one, and which twelve depends on the day"


def test_a_song_played_together_with_the_seed_more_often_is_before_one_played_together_once(conn) -> None:
    seed_song = add(conn, "Seed", artist="Seed Artist", genre="Rock", year=2005, album="Seed")
    often = add(conn, "Often", artist="Often", genre="Jazz", year=1960, album="O")
    once = add(conn, "Once", artist="Once", genre="Jazz", year=1960, album="O")
    for n in range(3):
        play(conn, seed_song, 3 + n * 2)
        play(conn, often, 3 + n * 2 - 2 / 1440)
    play(conn, once, 3 - 3 / 1440)
    for n in range(2):
        add(conn, f"Rock {n}", artist=f"Rocker {n}", genre="Rock", year=2005, album=f"R{n}")

    for seed in range(1, 11):
        ids = [t["id"] for t in mixes.radio(conn, seed_song, size=6, seed=seed)]

        assert ids.index(often) < ids.index(once), f"seed {seed}"


def test_a_radio_of_four_holds_two_songs_of_an_artist_at_the_most_and_so_is_a_seed_and_two(conn) -> None:
    seed_song = add(conn, "Seed", artist="Only Artist", genre="Rock", year=2005, album="Seed")
    for n in range(8):
        add(conn, f"Same {n}", artist="Only Artist", genre="Rock", year=2005, album="Seed")

    assert len(mixes.radio(conn, seed_song, size=4, seed=1)) == 3


def test_a_list_of_nothing_is_a_list_of_one_even_when_only_the_kind_of_a_song_goes_with_it(conn) -> None:
    mine = add(conn, "Mine", artist="Mine", genre="Rock", year=2005, album="Mine")
    for n in range(5):
        add(conn, f"Rock {n}", artist=f"Rocker {n}", genre="Rock", year=2005, album=f"R{n}")

    assert len(discovery.recommend(conn, [mine], size=0, seed=1)) == 1
    assert len(discovery.recommend(conn, [mine], size=-3, seed=1)) == 1


def test_a_list_is_never_longer_than_the_most_a_list_may_hold(conn) -> None:
    mine = add(conn, "Mine", artist="Mine", genre="Rock", year=2005, album="Mine")
    for n in range(250):
        add(conn, f"Rock {n}", artist=f"Rocker {n}", genre="Rock", year=2005, album=f"R{n}")

    assert len(discovery.recommend(conn, [mine], size=5000, seed=1)) == mixes.MAX_SIZE == 200


def test_songs_that_are_gone_are_not_counted_for_the_artists_that_go_with_an_artist(conn) -> None:
    for n in range(4):
        add(conn, f"X {n}", artist="Artist X", genre="Rock", year=2005, album="X")
    for n in range(2):
        add(conn, f"K {n}", artist="Artist K", genre="Rock", year=2005, album="K")
    for n in range(4):
        add(conn, f"K Jazz {n}", artist="Artist K", genre="Jazz", year=2005, album="K", missing=1)  # (gone: they do not make Artist K an artist of jazz)
    card = discovery.similar_artists(conn, "Artist X")

    assert [(c["name"], c["tracks"]) for c in card] == [("Artist K", 2)]


def test_the_artist_that_goes_with_an_artist_is_named_as_the_library_names_it(conn) -> None:
    mine = [add(conn, f"X {n}", artist="Artist X", genre="Rock", year=2005, album="X") for n in range(3)]
    duet = [add(conn, f"M {n}", artist="Artist M/Guest", album_artist="Artist M", genre="Jazz", year=1960, album="M") for n in range(3)]
    for number, song in enumerate(mine):
        play(conn, song, 3 + number)
        play(conn, duet[number], 3 + number - 2 / 1440)

    assert [card["name"] for card in discovery.similar_artists(conn, "Artist X")] == ["Artist M"]


def test_artists_that_are_level_come_in_the_order_of_their_names_whatever_the_case(conn) -> None:
    for n in range(3):
        add(conn, f"X {n}", artist="Artist X", genre="Rock", year=2005, album="X")
    for name in ("zeta", "Alpha", "beta", "Gamma", "delta", "Epsilon", "eta", "Theta"):
        for n in range(3):
            add(conn, f"{name} {n}", artist=name, genre="Rock", year=2005, album=name)

    assert [card["name"] for card in discovery.similar_artists(conn, "Artist X")] == ["Alpha", "beta", "delta", "Epsilon", "eta", "Gamma", "Theta", "zeta"]


# ------------------------------------------------------------------------------------------- how often the library is looked at


def counting_index(monkeypatch) -> list[int]:
    """Notes each time the library's songs, placed, are asked for: each ask looks whether they are still the library's (all its songs are read), which takes about as long as the radio of one song
    does at a hundred thousand songs, so a list of recommendations asked it a dozen times and took a second."""
    asked: list[int] = []
    real = discovery.mixfacts.index
    monkeypatch.setattr(discovery.mixfacts, "index", lambda connection: asked.append(1) or real(connection))
    return asked


def test_a_list_for_a_playlist_looks_at_the_library_once_whatever_the_number_of_songs_it_asks_about(conn, monkeypatch) -> None:
    mine = [add(conn, f"Mine {n}", artist=f"Mine {n}") for n in range(8)]
    for n in range(10):
        add(conn, f"Other {n}", artist=f"Other {n}")
    asked = counting_index(monkeypatch)

    assert discovery.recommend(conn, mine, 10, seed=3)

    assert asked == [1]


def test_the_artists_that_go_with_an_artist_are_found_by_looking_at_the_library_once(conn, monkeypatch) -> None:
    for n in range(3):
        add(conn, f"X {n}", artist="Artist X", genre="Rock", year=2005, album="X")
        add(conn, f"K {n}", artist="Artist K", genre="Rock", year=2005, album="K")
    asked = counting_index(monkeypatch)

    assert [card["name"] for card in discovery.similar_artists(conn, "Artist X")] == ["Artist K"]

    assert asked == [1]


def test_a_radio_looks_at_the_library_once(conn, monkeypatch) -> None:
    ids = [add(conn, f"Song {n}", artist=f"Artist {n}") for n in range(6)]
    asked = counting_index(monkeypatch)

    assert mixes.radio(conn, ids[0], 4, seed=1)

    assert asked == [1]

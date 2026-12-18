"""Smart Shuffle (a playlist shuffled with songs that go with it mixed in) and the shelf of "This Is" (the artists you play most)."""

from __future__ import annotations

import pytest

from musictoolkit.web import discovery, mixes
from tests.test_discovery import add, conn, play  # noqa: F401 - `conn` is the fixture

# ------------------------------------------------------------------------------------------- Smart Shuffle


def library(conn, mine: int = 9) -> dict[str, list[int]]:
    """A playlist of rock of 2005 (`mine` songs), other rock of that time that goes with it, and jazz that does not."""
    return {
        "playlist": [add(conn, f"Mine {n}", artist="Mine", genre="Rock", year=2005, album="Mine") for n in range(mine)],
        "rock": [add(conn, f"Rock {n}", artist=f"Rock Band {n % 3}", genre="Rock", year=2006, album=f"Rock {n % 3}") for n in range(9)],
        "jazz": [add(conn, f"Jazz {n}", artist="Jazz Band", genre="Jazz", year=1960, album="Jazz") for n in range(6)],
    }


def shape(tracks) -> str:
    return "".join("+" if track.get("smart") else "." for track in tracks)


def test_a_recommended_song_comes_after_every_three_songs_of_the_playlist(conn) -> None:
    found = library(conn)

    tracks = discovery.smart_shuffle(conn, found["playlist"], seed=1)

    assert shape(tracks) == "...+...+...+"
    mine = [track["id"] for track in tracks if not track.get("smart")]
    assert sorted(mine) == sorted(found["playlist"])  # (every song of the playlist, each once)
    added = {track["id"] for track in tracks if track.get("smart")}
    assert added <= set(found["rock"]) and len(added) == 3  # (songs that go with it, and none of the playlist's or of another kind)


def test_the_recommended_songs_are_the_best_first(conn) -> None:
    found = library(conn)

    tracks = discovery.smart_shuffle(conn, found["playlist"], seed=1)

    assert [track["id"] for track in tracks if track.get("smart")] == [track["id"] for track in discovery.recommend(conn, found["playlist"], size=3, seed=1)]


def test_the_songs_left_over_come_at_the_end(conn) -> None:
    found = library(conn, mine=4)

    tracks = discovery.smart_shuffle(conn, found["playlist"], seed=1)

    assert shape(tracks) == "...+.+"  # (four songs ask for two: one after the third, and the other after the last)


def test_the_same_seed_gives_the_same_order_and_other_seeds_other_ones(conn) -> None:
    found = library(conn)

    def mine(seed: int) -> tuple[int, ...]:
        return tuple(track["id"] for track in discovery.smart_shuffle(conn, found["playlist"], seed=seed) if not track.get("smart"))

    assert [track["id"] for track in discovery.smart_shuffle(conn, found["playlist"], seed=1)] == [track["id"] for track in discovery.smart_shuffle(conn, found["playlist"], seed=1)]
    orders = {mine(seed) for seed in range(1, 6)}
    assert len(orders) > 1 and orders != {tuple(found["playlist"])}


def test_a_song_that_is_twice_in_the_playlist_plays_once_and_songs_that_cannot_be_played_not_at_all(conn) -> None:
    found = library(conn, mine=3)
    gone = add(conn, "Gone", artist="Mine", genre="Rock", year=2005, album="Mine", missing=1)
    silent = add(conn, "Silent", artist="Mine", genre="Rock", year=2005, album="Mine", no_audio=1)

    tracks = discovery.smart_shuffle(conn, [*found["playlist"], found["playlist"][0], gone, silent], seed=1)

    assert sorted(track["id"] for track in tracks if not track.get("smart")) == sorted(found["playlist"])
    assert shape(tracks) == "...+"


def test_a_playlist_with_nothing_that_goes_with_it_plays_shuffled_on_its_own(conn) -> None:
    alone = [add(conn, f"Gospel {n}", artist="Choir", genre="Gospel", year=1950, album="Choir") for n in range(5)]

    tracks = discovery.smart_shuffle(conn, alone, seed=1)

    assert shape(tracks) == "....."
    assert sorted(track["id"] for track in tracks) == sorted(alone)


def test_an_empty_playlist_or_one_whose_songs_are_gone_has_nothing_and_asks_for_nothing(conn, monkeypatch) -> None:
    gone = add(conn, "Gone", missing=1)
    monkeypatch.setattr(discovery, "recommend", lambda *args, **kwargs: pytest.fail("nothing to go with: nothing is asked"))

    assert discovery.smart_shuffle(conn, [], seed=1) == []
    assert discovery.smart_shuffle(conn, [gone, 999], seed=1) == []


# ------------------------------------------------------------------------------------------- the shelf of "This Is"


def band(conn, artist: str, songs: int = 5, **extra) -> list[int]:
    return [add(conn, f"{artist} {n}", artist=artist, album=f"{artist} Album", **extra) for n in range(songs)]


def test_the_artists_you_play_most_come_first_then_the_ones_you_starred_most(conn) -> None:
    least = band(conn, "Least Played")
    most = band(conn, "Most Played")
    band(conn, "Starred Two", favorite=1)
    starred = band(conn, "Starred Once")
    conn.execute("UPDATE tracks SET favorite = 1 WHERE id = ?", (starred[0],))
    conn.commit()
    play(conn, least[0], 2)
    play(conn, most[1], 2, times=3)

    cards = mixes.this_is_shelf(conn)

    assert [card["artist"] for card in cards] == ["Most Played", "Least Played", "Starred Two", "Starred Once"]


def test_an_artist_you_have_neither_played_nor_starred_has_no_card(conn) -> None:
    band(conn, "Never Heard")
    played = band(conn, "Heard")
    play(conn, played[0], 1)

    assert [card["artist"] for card in mixes.this_is_shelf(conn)] == ["Heard"]


def test_an_artist_with_fewer_than_five_different_songs_is_passed_over(conn) -> None:
    few = band(conn, "Four Songs", songs=4)
    many = band(conn, "Five Songs")
    for song in few:
        play(conn, song, 1, times=4)
    play(conn, many[0], 1)

    assert [card["artist"] for card in mixes.this_is_shelf(conn)] == ["Five Songs"]


def test_the_plays_of_songs_that_are_gone_do_not_count(conn) -> None:
    band(conn, "Gone Fan")
    gone = add(conn, "Gone Fan Old", artist="Gone Fan", album="Gone Fan Album", missing=1)
    silent = add(conn, "Gone Fan Silent", artist="Gone Fan", album="Gone Fan Album", no_audio=1)
    play(conn, gone, 1, times=5)
    play(conn, silent, 1, times=5)
    present = band(conn, "Present")
    play(conn, present[0], 1)

    assert [card["artist"] for card in mixes.this_is_shelf(conn)] == ["Present"]


def test_the_unknown_artist_has_no_card(conn) -> None:
    for n in range(6):
        song = add(conn, f"Nameless {n}", artist="", album="")
        play(conn, song, 1)

    assert mixes.this_is_shelf(conn) == []


def test_a_card_is_a_mix_that_opens_with_its_best_song_on_the_cover(conn) -> None:
    songs = band(conn, "The Band", songs=7)
    play(conn, songs[3], 1, times=5)
    play(conn, songs[5], 1, times=2)

    (card,) = mixes.this_is_shelf(conn)

    assert card == {
        "id": mixes.this_is_id("The Band"), "title": "This Is The Band", "subtitle": "The songs of The Band you care for most", "artist": "The Band", "count": 7, "cover_track_id": songs[3],
    }
    assert mixes.build(conn, card["id"])["tracks"][0]["id"] == songs[3]


def test_a_card_counts_fifty_songs_at_the_most(conn) -> None:
    songs = band(conn, "The Prolific", songs=mixes.THIS_IS_SIZE + 3)
    play(conn, songs[0], 1)

    assert mixes.this_is_shelf(conn)[0]["count"] == mixes.THIS_IS_SIZE


@pytest.mark.parametrize("limit", [1, 3])
def test_the_shelf_holds_as_many_as_asked_for_eight_when_nothing_is_said(conn, limit) -> None:
    for n in range(10):
        songs = band(conn, f"Band {n:02d}")
        play(conn, songs[0], 1, times=10 - n)

    assert [card["artist"] for card in mixes.this_is_shelf(conn, limit)] == [f"Band {n:02d}" for n in range(limit)]
    assert len(mixes.this_is_shelf(conn)) == mixes.THIS_IS_SHELF == 8


def test_only_the_most_played_artists_are_looked_at(conn, monkeypatch) -> None:
    monkeypatch.setattr(mixes, "THIS_IS_LOOK", 2)
    for n in range(3):
        songs = band(conn, f"Band {n}", songs=5 if n != 0 else 3)  # (the most played has too few songs)
        play(conn, songs[0], 1, times=10 - n)

    assert [card["artist"] for card in mixes.this_is_shelf(conn)] == ["Band 1"]

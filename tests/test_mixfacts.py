"""What the mixes know of every song, read from the library and from what was asked of MusicBrainz, and what is still to ask (ingest/mixfacts.py)."""

from __future__ import annotations

from datetime import date, timedelta
from pathlib import Path

import pytest

from musictoolkit.db.connection import connect
from musictoolkit.ingest import artistgenres, mixfacts, originalyear


@pytest.fixture
def conn(tmp_path: Path):
    mixfacts.forget()
    db = connect(tmp_path / "library.db")
    yield db
    db.close()


def add(conn, title: str, artist: str = "Band", genre: str | None = None, year: int | None = None, album: str = "Album", seconds: float = 200.0, missing: int = 0, no_audio: int = 0) -> int:
    cursor = conn.execute(
        "INSERT INTO tracks (file_path, title, artist, album, genre, year, duration_seconds, is_missing, no_audio) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (f"/music/{artist}/{album}/{title}.mp3", title, artist, album, genre, year, seconds, missing, no_audio),
    )
    conn.commit()
    return cursor.lastrowid


def test_every_song_that_can_be_played_is_placed_by_its_genre_and_its_year(conn) -> None:
    rap, rock, old = add(conn, "A", "Rapper", "General Hip-Hop/Rap", 2012), add(conn, "B", "Rocker", "Alternative Rock", 1994), add(conn, "C", "Nobody", None, 1970)
    gone, silent = add(conn, "D", "Rapper", "Rap", 2012, missing=1), add(conn, "E", "Rapper", "Rap", 2012, no_audio=1)

    placed = mixfacts.index(conn)

    assert (placed.facets[rap].family, placed.facets[rap].decade) == ("hip-hop", 2010)
    assert (placed.facets[rock].family, placed.facets[rock].decade) == ("rock", 1990)
    assert (placed.facets[old].family, placed.facets[old].year) == ("", 0)  # (the placeholder is no year)
    assert gone not in placed.facets and silent not in placed.facets  # (a file that is gone, or that has no audio, is in no mix)


def test_what_was_placed_is_kept_while_nothing_changed_and_worked_out_again_when_a_song_does(conn) -> None:
    first = add(conn, "A", "Band", "Rock", 1994)
    one = mixfacts.index(conn)

    assert mixfacts.index(conn) is one  # (nothing changed: not read again)
    conn.execute("UPDATE tracks SET genre = 'Jazz' WHERE id = ?", (first,))
    conn.commit()
    two = mixfacts.index(conn)
    assert two is not one and two.facets[first].family == "jazz"
    conn.execute("UPDATE tracks SET year = 1984 WHERE id = ?", (first,))
    conn.commit()
    assert mixfacts.index(conn).facets[first].decade == 1980
    add(conn, "B", "Band", "Jazz", 1990)
    assert len(mixfacts.index(conn).facets) == 2


def test_what_musicbrainz_said_of_the_artist_places_the_songs_that_have_no_genre_and_is_noticed_at_once(conn) -> None:
    plain = add(conn, "A", "Nirvana")
    assert mixfacts.index(conn).facets[plain].family == ""

    artistgenres.save(conn, "Nirvana", [("grunge", 30), ("seen live", 5)])
    conn.commit()

    assert (mixfacts.index(conn).facets[plain].family, mixfacts.index(conn).facets[plain].family_source) == ("rock", "musicbrainz")


def test_what_musicbrainz_said_of_the_song_gives_the_year_and_the_length_of_the_file_picks_the_recording(conn) -> None:
    short, long = add(conn, "Aero", "Nirvana", year=1970, seconds=100), add(conn, "Aero", "Nirvana", year=1970, seconds=100, album="Another")
    originalyear.save(conn, "Nirvana", "Aero", [{"id": "a", "ms": 100_000, "dates": ["1992-12-14", "1993"]}, {"id": "b", "ms": 300_000, "dates": ["1980"]}])
    conn.commit()

    placed = mixfacts.index(conn)

    assert (placed.facets[short].year, placed.facets[short].year_source) == (1992, "original") and placed.facets[long].year == 1992
    assert placed.by_decade[1990] == [short, long] and 1970 not in placed.by_decade


def test_what_is_left_to_ask_is_kept_while_nothing_changed_and_worked_out_again_when_it_does_and_every_day(conn, monkeypatch) -> None:
    add(conn, "Unknown Year", "Band", "Rock", None)
    first = mixfacts.plan(conn)

    assert mixfacts.plan(conn) is first, "nothing changed"
    add(conn, "Another", "Band", "Rock", None)
    second = mixfacts.plan(conn)
    assert second is not first and second.songs == [("Band", "Unknown Year"), ("Band", "Another")]
    originalyear.save(conn, "Band", "Another", [])
    assert mixfacts.plan(conn).songs == [("Band", "Unknown Year")], "an answer is a change"

    kept = mixfacts.plan(conn)
    assert mixfacts.plan(conn) is kept

    class Tomorrow:
        @staticmethod
        def today() -> date:
            return date.today() + timedelta(days=1)

    monkeypatch.setattr(mixfacts, "date", Tomorrow)
    assert mixfacts.plan(conn) is not kept, "what was not found a month ago is asked again, and no row of the library says it"


def test_a_library_in_memory_has_nothing_kept_under_a_name_it_does_not_have() -> None:
    mixfacts.forget()
    one, two = connect(":memory:"), connect(":memory:")
    add(one, "Song", "Band", "Rock", 1994)
    add(two, "Song", "Other Band", "Jazz", 1971)
    add(two, "Another", "Other Band", "Jazz", 1972)

    assert len(mixfacts.index(one).facets) == 1 and len(mixfacts.index(two).facets) == 2
    assert mixfacts.plan(one).questions == 0 and mixfacts.plan(two).questions == 0 and not mixfacts._kept and not mixfacts._asked


def test_what_musicbrainz_said_of_a_song_is_noticed_at_once_by_what_was_placed_before(conn) -> None:
    add(conn, "Reissued", "Band", "Rock", 2011, album="Remaster")
    assert mixfacts.index(conn).by_decade == {2010: [1]}

    originalyear.save(conn, "Band", "Reissued", [{"id": "r", "ms": 0, "dates": ["1975-01-01"]}])

    placed = mixfacts.index(conn)
    assert placed.by_decade == {1970: [1]} and placed.facets[1].year_source == "original"


def test_the_length_of_the_first_song_of_a_title_picks_the_recording_for_all_of_them(conn) -> None:
    short = add(conn, "Same Title", "Band", "Rock", None, seconds=200)
    long = add(conn, "Same Title", "Band", "Rock", None, seconds=400, album="Other")
    originalyear.save(conn, "Band", "Same Title", [{"id": "a", "ms": 200_000, "dates": ["1980"]}, {"id": "b", "ms": 400_000, "dates": ["1990"]}])

    placed = mixfacts.index(conn)

    assert (placed.facets[short].year, placed.facets[long].year) == (1980, 1980)


def test_the_year_of_a_song_that_has_one_that_can_be_right_is_not_asked_for(conn) -> None:
    add(conn, "Fine", "Band", "Rock", 1994)
    add(conn, "Unknown Year", "Band", "Rock", 1970)
    add(conn, "Blank", "Band", "Rock", None)
    add(conn, "Collection Song", "Band", "Rock", 2009, album="The Band Collection")

    todo = mixfacts.plan(conn)

    assert todo.songs == [("Band", "Unknown Year"), ("Band", "Blank"), ("Band", "Collection Song")]


def test_a_song_with_no_title_or_no_artist_is_not_asked_about(conn) -> None:
    add(conn, "", "Band", "Rock", None)
    add(conn, "   ", "Band", "Rock", None)
    add(conn, "Nobody's", "", "Rock", None)
    add(conn, "Asked", "Band", "Rock", None)

    todo = mixfacts.plan(conn)

    assert todo.songs == [("Band", "Asked")] and todo.artists == []


def test_the_year_of_a_song_on_a_reissue_is_asked_for_though_the_tags_have_one_that_can_be_right(conn) -> None:
    add(conn, "Plain", "Band", "Rock", 1994, album="Album")
    add(conn, "Remastered", "Band", "Rock", 2011, album="Album (2011 Remaster)")
    add(conn, "Deluxe", "Band", "Rock", 2015, album="Another (Deluxe Edition)")
    add(conn, "Title Says It - 2009 Remastered", "Band", "Rock", 2009, album="Plain Album")

    todo = mixfacts.plan(conn)

    assert todo.songs == [("Band", "Remastered"), ("Band", "Deluxe"), ("Band", "Title Says It - 2009 Remastered")]
    placed = mixfacts.index(conn)
    assert {placed.facets[song.id].year for song in mixfacts.songs_of(conn)[0] if song.title == "Remastered"} == {2011}, "until MusicBrainz says otherwise the tag is the year"


def test_the_artists_to_ask_are_those_with_a_song_that_no_genre_places_each_once_and_not_those_asked_about(conn) -> None:
    add(conn, "A", "Nirvana")
    add(conn, "B", "Nirvana")
    add(conn, "C", "Chevelle feat. Someone")
    add(conn, "D", "Radiohead", "Alternative Rock")
    add(conn, "E", "Radiohead", "Alternative Rock")
    add(conn, "F", "Done")
    artistgenres.save(conn, "Done", None)
    conn.commit()

    todo = mixfacts.plan(conn)

    assert todo.artists == ["Nirvana", "Chevelle"] and todo.questions == len(todo.artists) + len(todo.songs)


def test_what_is_asked_is_not_asked_again_and_the_plan_follows_the_answers(conn) -> None:
    add(conn, "A", "Nirvana", None, 1970)
    assert (mixfacts.plan(conn).artists, mixfacts.plan(conn).songs) == (["Nirvana"], [("Nirvana", "A")])

    artistgenres.save(conn, "Nirvana", [("grunge", 30)])
    originalyear.save(conn, "Nirvana", "A", [{"id": "a", "ms": 200_000, "dates": ["1991"]}])
    conn.commit()

    assert (mixfacts.plan(conn).artists, mixfacts.plan(conn).songs) == ([], [])


def test_the_status_says_what_is_known_what_was_asked_and_what_is_left(conn) -> None:
    add(conn, "A", "Rapper", "Rap", 2012)
    add(conn, "B", "Nirvana", None, 1970)
    artistgenres.save(conn, "Other", [("jazz", 9)])
    conn.commit()

    answer = mixfacts.status(conn)

    assert answer["coverage"] == {
        "songs": 2, "family": 1, "family_tag": 1, "family_artist": 0, "family_musicbrainz": 0, "family_mark": 0, "decade": 1, "decade_original": 0, "decade_mark": 0,
    }
    assert answer["artists"] == {"asked": 1, "found": 1, "none": 0, "to_ask": 1} and answer["songs"] == {"asked": 0, "found": 0, "none": 0, "to_ask": 1}

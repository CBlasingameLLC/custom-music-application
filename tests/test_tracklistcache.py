"""The tracklists that were found, kept: which albums are to be asked about, what is kept of one, how much of it the library has, and the order its songs are put in."""

from __future__ import annotations

import sqlite3
from collections.abc import Iterator
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from musictoolkit.db.connection import connect
from musictoolkit.ingest import tracklistcache as C
from musictoolkit.ingest import tracklists as T
from musictoolkit.ingest.tracklists import Found, Have, Match, Track, Tracklist

WALL = ["In the Flesh?", "The Thin Ice", "Another Brick in the Wall, Part 1", "The Happiest Days of Our Lives", "Mother"]
NOW = datetime(2026, 12, 3, 12, 0, tzinfo=timezone.utc)


@pytest.fixture
def conn(tmp_path: Path) -> Iterator[sqlite3.Connection]:
    db = connect(tmp_path / "library.db")
    yield db
    db.close()


def add(conn: sqlite3.Connection, title: str | None, *, artist: str | None = "Pink Floyd", album: str | None = "The Wall", album_artist: str | None = None, track: int | None = None, disc: int | None = None, missing: int = 0, path: str | None = None, duration: float | None = None, no_audio: int = 0) -> int:
    where = path or f"/music/{artist}/{album}/{title or 'untitled'}-{track}-{disc}-{missing}-{duration}.mp3"
    cursor = conn.execute(
        "INSERT INTO tracks (file_path, title, artist, album_artist, album, track_number, disc_number, is_missing, duration_seconds, no_audio) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (where, title, artist, album_artist, album, track, disc, missing, duration, no_audio),
    )
    return int(cursor.lastrowid)  # type: ignore[arg-type]


def tracklist(*titles: str, release: str = "r1", group: str = "g1", title: str = "The Wall", year: int | None = 1979) -> Tracklist:
    return Tracklist(release, group, "Pink Floyd", title, year, [Track(1, number, name, 1000 * number, f"rec{number}") for number, name in enumerate(titles, start=1)])


def found(*titles: str) -> Found:
    return Found(tracklist(*titles), Match())


# ============================================================================================================================== the albums of the library


def test_the_albums_with_at_least_two_songs_are_listed_the_biggest_first(conn: sqlite3.Connection) -> None:
    for title in WALL:
        add(conn, title)
    for title in ("A", "B"):
        add(conn, title, artist="Other", album="Pair")
    add(conn, "Single", artist="Other", album="Alone")

    assert C.library_albums(conn) == [("Pink Floyd", "The Wall", 5), ("Other", "Pair", 2)]


def test_a_smaller_album_can_be_asked_for(conn: sqlite3.Connection) -> None:
    add(conn, "Single", artist="Other", album="Alone")

    assert C.library_albums(conn, 1) == [("Other", "Alone", 1)]
    assert C.library_albums(conn, 0) == [("Other", "Alone", 1)]  # (an album has a song at least)
    assert C.library_albums(conn, 2) == []


def test_songs_that_are_gone_are_not_the_album(conn: sqlite3.Connection) -> None:
    add(conn, "A")
    add(conn, "B", missing=1)

    assert C.library_albums(conn) == []
    assert [song.title for song in C.songs_of(conn, "Pink Floyd", "The Wall")] == ["A"]


def test_songs_with_no_album_are_not_asked_about(conn: sqlite3.Connection) -> None:
    add(conn, "A", album=None)
    add(conn, "B", album="")
    add(conn, "C", album="Unknown Album")

    assert C.library_albums(conn) == []


def test_an_album_is_by_its_album_artist_and_by_the_artist_when_it_has_none(conn: sqlite3.Connection) -> None:
    add(conn, "A", artist="Guest", album_artist="Host")
    add(conn, "B", artist="Other Guest", album_artist="Host")
    add(conn, "C", artist="Solo", album_artist="")
    add(conn, "D", artist="Solo", album_artist=None)
    add(conn, "E", artist=None, album_artist=None, album="Orphans")
    add(conn, "F", artist="", album_artist="", album="Orphans")

    assert C.library_albums(conn) == [("Host", "The Wall", 2), ("Solo", "The Wall", 2), ("Unknown Artist", "Orphans", 2)]


def test_the_songs_of_an_album_are_those_of_that_artist_and_that_name_only(conn: sqlite3.Connection) -> None:
    mine = add(conn, "A", track=2, disc=1)
    add(conn, "B", artist="Other")
    add(conn, "C", album="Other Album")

    assert C.songs_of(conn, "Pink Floyd", "The Wall") == [Have(mine, "A", 1, 2)]


def test_a_song_with_no_title_is_named_by_its_file_and_a_song_with_no_numbers_has_none(conn: sqlite3.Connection) -> None:
    blank = add(conn, None, path="/music/x/02 - The Thin Ice.mp3")
    spaces = add(conn, "   ", path="/music/x/Mother.flac")

    assert C.songs_of(conn, "Pink Floyd", "The Wall") == [Have(blank, "02 - The Thin Ice", 0, 0), Have(spaces, "Mother", 0, 0)]


def test_the_songs_of_an_album_with_no_album_artist_are_found_by_its_artist(conn: sqlite3.Connection) -> None:
    mine = add(conn, "A", artist="Solo", album_artist="")

    assert [song.id for song in C.songs_of(conn, "Solo", "The Wall")] == [mine]


# ============================================================================================================================== what is kept


def test_nothing_is_kept_of_an_album_that_was_never_asked_about(conn: sqlite3.Connection) -> None:
    assert C.read(conn, "Pink Floyd", "The Wall") is None


def test_what_was_found_is_kept_with_its_tracks_in_order(conn: sqlite3.Connection) -> None:
    C.save(conn, "Pink Floyd", "The Wall", found(*WALL), 3, "2026-12-03T10:00:00+00:00")

    cached = C.read(conn, "Pink Floyd", "The Wall")

    assert cached is not None and cached.status == "found" and cached.songs == 3 and cached.fetched_at == "2026-12-03T10:00:00+00:00"
    assert cached.tracklist == tracklist(*WALL)


def test_that_nothing_was_found_is_kept_too(conn: sqlite3.Connection) -> None:
    C.save(conn, "Pink Floyd", "The Wall", None, 3, "2026-12-03T10:00:00+00:00")

    cached = C.read(conn, "Pink Floyd", "The Wall")

    assert cached is not None and cached.status == "none" and cached.tracklist is None and cached.songs == 3


def test_what_is_kept_is_replaced_by_what_is_found_next_with_none_of_the_old_tracks_left(conn: sqlite3.Connection) -> None:
    C.save(conn, "Pink Floyd", "The Wall", found(*WALL), 3)
    C.save(conn, "Pink Floyd", "The Wall", found("Only", "Two"), 2)

    cached = C.read(conn, "Pink Floyd", "The Wall")

    assert cached is not None and [t.title for t in cached.tracklist.tracks] == ["Only", "Two"]  # type: ignore[union-attr]
    assert conn.execute("SELECT COUNT(*) FROM tracklists").fetchone()[0] == 1
    assert conn.execute("SELECT COUNT(*) FROM tracklist_tracks").fetchone()[0] == 2


def test_an_album_spelt_a_little_differently_is_the_same_row(conn: sqlite3.Connection) -> None:
    C.save(conn, "Pink Floyd", "The Wall", found(*WALL), 3)

    assert C.read(conn, "the pink floyd", "THE WALL!") is not None
    assert C.read(conn, "Pink Floyd", "The Wall (2011 Remaster)") is not None  # (a remaster has the songs of the album)
    assert C.read(conn, "Pink Floyd", "The Wall - Remastered") is not None
    assert C.read(conn, "Pink Floyd", "Animals") is None
    assert C.read(conn, "Genesis", "The Wall") is None
    C.save(conn, "pink floyd", "the wall", None, 1)
    assert conn.execute("SELECT COUNT(*) FROM tracklists").fetchone()[0] == 1


def test_an_edition_with_more_songs_has_a_tracklist_of_its_own(conn: sqlite3.Connection) -> None:
    C.save(conn, "Pink Floyd", "The Wall", found(*WALL), 3)
    C.save(conn, "Pink Floyd", "The Wall (Deluxe Edition)", found(*WALL, "Hey You", "Comfortably Numb"), 8)

    plain, deluxe = C.read(conn, "Pink Floyd", "The Wall"), C.read(conn, "Pink Floyd", "The Wall [Deluxe]")

    assert plain is not None and len(plain.tracklist.tracks) == len(WALL)  # type: ignore[union-attr]
    assert deluxe is not None and len(deluxe.tracklist.tracks) == len(WALL) + 2  # type: ignore[union-attr]
    assert conn.execute("SELECT COUNT(*) FROM tracklists").fetchone()[0] == 2


def test_an_album_can_be_forgotten_with_its_tracks(conn: sqlite3.Connection) -> None:
    C.save(conn, "Pink Floyd", "The Wall", found(*WALL), 3)
    C.save(conn, "Other", "Album", found("A"), 1)

    C.forget(conn, "Pink Floyd", "The Wall")

    assert C.read(conn, "Pink Floyd", "The Wall") is None and C.read(conn, "Other", "Album") is not None
    assert conn.execute("SELECT COUNT(*) FROM tracklist_tracks").fetchone()[0] == 1


def test_the_tracks_of_an_album_are_kept_with_their_length_and_recording(conn: sqlite3.Connection) -> None:
    C.save(conn, "Pink Floyd", "The Wall", found("A", "B"), 2)

    row = conn.execute("SELECT * FROM tracklist_tracks ORDER BY position").fetchall()[1]

    assert (row["disc"], row["position"], row["title"], row["length_ms"], row["recording"]) == (1, 2, "B", 2000, "rec2")


def test_a_tracklist_found_keeps_where_it_is_from(conn: sqlite3.Connection) -> None:
    C.save(conn, "Pink Floyd", "The Wall", Found(tracklist("A", release="rel-9", group="grp-9", title="The Wall (1979)", year=1979), Match()), 1)

    cached = C.read(conn, "Pink Floyd", "The Wall")

    assert cached is not None and cached.tracklist is not None
    assert (cached.tracklist.release, cached.tracklist.group, cached.tracklist.title, cached.tracklist.year, cached.tracklist.artist) == ("rel-9", "grp-9", "The Wall (1979)", 1979, "Pink Floyd")


def test_the_year_may_be_unknown(conn: sqlite3.Connection) -> None:
    C.save(conn, "Pink Floyd", "The Wall", Found(tracklist("A", year=None), Match()), 1)

    assert C.read(conn, "Pink Floyd", "The Wall").tracklist.year is None  # type: ignore[union-attr]


def test_what_is_kept_goes_with_the_database_not_with_a_forgotten_song(conn: sqlite3.Connection) -> None:
    song = add(conn, "A")
    conn.execute("INSERT INTO track_order (track_id, disc, position) VALUES (?, 1, 1)", (song,))

    conn.execute("DELETE FROM tracks WHERE id = ?", (song,))

    assert conn.execute("SELECT COUNT(*) FROM track_order").fetchone()[0] == 0


# ============================================================================================================================== which albums are to be asked about


def test_an_album_that_was_never_asked_about_is_due_and_one_that_was_found_is_not(conn: sqlite3.Connection) -> None:
    C.save(conn, "Pink Floyd", "The Wall", found(*WALL), 3, NOW.isoformat())
    albums = [("Pink Floyd", "The Wall", 3), ("Other", "Pair", 2)]

    assert C.due(conn, albums, at=NOW) == [("Other", "Pair", 2)]


def test_an_album_with_nothing_found_is_asked_about_again_after_a_month(conn: sqlite3.Connection) -> None:
    albums = [("Pink Floyd", "The Wall", 3)]
    C.save(conn, "Pink Floyd", "The Wall", None, 3, (NOW - timedelta(days=29)).isoformat())
    assert C.due(conn, albums, at=NOW) == []
    C.save(conn, "Pink Floyd", "The Wall", None, 3, (NOW - timedelta(days=30)).isoformat())
    assert C.due(conn, albums, at=NOW) == albums


def test_a_time_that_cannot_be_read_is_old_and_one_with_no_zone_is_utc(conn: sqlite3.Connection) -> None:
    albums = [("Pink Floyd", "The Wall", 3)]
    C.save(conn, "Pink Floyd", "The Wall", None, 3, "yesterday")
    assert C.due(conn, albums, at=NOW) == albums
    C.save(conn, "Pink Floyd", "The Wall", None, 3, "2026-12-03T11:00:00")
    assert C.due(conn, albums, at=NOW) == []


def test_every_album_is_due_when_the_person_asks_for_all_of_them(conn: sqlite3.Connection) -> None:
    C.save(conn, "Pink Floyd", "The Wall", found(*WALL), 3, NOW.isoformat())
    albums = [("Pink Floyd", "The Wall", 3), ("Other", "Pair", 2)]

    assert C.due(conn, albums, force=True, at=NOW) == albums


def test_a_time_is_older_than_a_span_when_it_is_that_far_back() -> None:
    assert C._older("2026-12-01T00:00:00+00:00", NOW, timedelta(days=1)) is True
    assert C._older("2026-12-03T00:00:00+00:00", NOW, timedelta(days=1)) is False


# ============================================================================================================================== how much of an album the library has


def test_nothing_is_known_of_an_album_with_no_tracklist(conn: sqlite3.Connection) -> None:
    add(conn, "A")

    assert C.standing(conn, "Pink Floyd", "The Wall") is None
    C.save(conn, "Pink Floyd", "The Wall", None, 1)
    assert C.standing(conn, "Pink Floyd", "The Wall") is None


def test_how_much_of_an_album_the_library_has_is_by_the_tracklist(conn: sqlite3.Connection) -> None:
    for title in WALL[:3]:
        add(conn, title)
    C.save(conn, "Pink Floyd", "The Wall", found(*WALL), 3)

    standing = C.standing(conn, "Pink Floyd", "The Wall")

    assert standing is not None and (standing.have, standing.total, standing.missing) == (3, 5, 2)
    assert standing.outline.ordered is True


def test_the_songs_can_be_given_instead_of_asked_for(conn: sqlite3.Connection) -> None:
    C.save(conn, "Pink Floyd", "The Wall", found(*WALL), 3)

    standing = C.standing(conn, "Pink Floyd", "The Wall", [Have(1, "Mother")])

    assert standing is not None and (standing.have, standing.missing) == (1, 4)


# ============================================================================================================================== a song that is on more than one album


def second(n: int) -> float:
    """The length that the nth track of `tracklist` has (a track is as many seconds long as its number)."""
    return float(n)


def test_a_song_of_another_album_by_the_artist_is_a_track_of_this_one_as_well(conn: sqlite3.Connection) -> None:
    for n, title in enumerate(WALL[:3], start=1):
        add(conn, title, duration=second(n))
    add(conn, WALL[3], album="The Best Of", duration=second(4) + 0.4)
    C.save(conn, "Pink Floyd", "The Wall", found(*WALL), 3)

    standing = C.standing(conn, "Pink Floyd", "The Wall")

    assert standing is not None and (standing.have, standing.own, standing.elsewhere, standing.total, standing.missing) == (4, 3, 1, 5, 1)
    row = standing.outline.rows[3]
    assert row.song is None and row.also is not None and (row.also.title, row.also.album) == (WALL[3], "The Best Of")
    assert standing.trusted is True


def test_songs_that_cannot_be_the_track_are_not_taken_for_it(conn: sqlite3.Connection) -> None:
    for n, title in enumerate(WALL[:3], start=1):
        add(conn, title, duration=second(n))
    add(conn, WALL[3], album="Other Band's", artist="Another Band", duration=second(4))  # (another artist's song of the same name)
    add(conn, WALL[3], album="Compilation", duration=second(4), no_audio=1)  # (a file with no audio in it)
    add(conn, WALL[3], album="Gone", duration=second(4), missing=1)  # (a file that is gone)
    add(conn, WALL[3], album="Live", duration=second(4) + 30)  # (another recording)
    C.save(conn, "Pink Floyd", "The Wall", found(*WALL), 3)

    standing = C.standing(conn, "Pink Floyd", "The Wall")

    assert standing is not None and (standing.have, standing.elsewhere, standing.missing) == (3, 0, 2)


def test_the_instrumentals_of_an_album_are_not_its_songs_and_lend_it_nothing(conn: sqlite3.Connection) -> None:
    for n, title in enumerate(WALL[:3], start=1):
        add(conn, title, duration=second(n))
    add(conn, WALL[3], album="The Wall Instrumentals", duration=second(4))  # (the same name and length: another recording)
    add(conn, WALL[4], album="The Wall - Piano Mix", duration=second(5))
    C.save(conn, "Pink Floyd", "The Wall", found(*WALL), 3)

    standing = C.standing(conn, "Pink Floyd", "The Wall")

    assert standing is not None and (standing.elsewhere, standing.missing) == (0, 2)


def test_an_album_of_other_recordings_takes_no_song_of_another_album(conn: sqlite3.Connection) -> None:
    for n, title in enumerate(WALL[:3], start=1):
        add(conn, title, album="The Wall (Live)", duration=second(n))
    add(conn, WALL[3], album="The Best Of", duration=second(4))
    C.save(conn, "Pink Floyd", "The Wall (Live)", found(*WALL), 3)

    standing = C.standing(conn, "Pink Floyd", "The Wall (Live)")

    assert standing is not None and (standing.elsewhere, standing.missing) == (0, 2)
    assert C.standing(conn, "Pink Floyd", "The Wall (Live)", others=[T.Other(99, WALL[3], "The Best Of", second(4))]).elsewhere == 0  # (nor are songs given to it)


def test_a_copy_inside_the_album_is_not_a_song_of_another_album(conn: sqlite3.Connection) -> None:
    for n, title in enumerate(WALL[:3], start=1):
        add(conn, title, duration=second(n))
    add(conn, WALL[3], duration=second(4))  # (the song is on the album: it is a track of it, not one that is borrowed)
    C.save(conn, "Pink Floyd", "The Wall", found(*WALL), 3)

    standing = C.standing(conn, "Pink Floyd", "The Wall")

    assert standing is not None and (standing.own, standing.elsewhere) == (4, 0)


def test_a_song_is_found_by_the_artist_it_is_filed_under_and_by_its_artist(conn: sqlite3.Connection) -> None:
    for n, title in enumerate(WALL[:2], start=1):
        add(conn, title, duration=second(n))
    add(conn, WALL[2], artist="Pink Floyd", album_artist="Various Artists", album="Now That's Music", duration=second(3))  # (on a compilation, by the artist)
    add(conn, WALL[3], artist="Pink Floyd feat. Guest", album_artist="Pink Floyd", album="Live", duration=second(4))  # (filed under the artist, with a guest)
    C.save(conn, "Pink Floyd", "The Wall", found(*WALL), 2)

    standing = C.standing(conn, "Pink Floyd", "The Wall")

    assert standing is not None and (standing.own, standing.elsewhere) == (2, 2)
    assert sorted(row.also.album for row in standing.outline.rows if row.also) == ["Live", "Now That's Music"]


def test_an_album_by_many_artists_takes_no_song_of_another_album(conn: sqlite3.Connection) -> None:
    for n, title in enumerate(WALL[:2], start=1):
        add(conn, title, artist="Various Artists", album="Hits", duration=second(n))
    add(conn, WALL[2], artist="Various Artists", album="More Hits", duration=second(3))
    C.save(conn, "Various Artists", "Hits", found(*WALL), 2)

    standing = C.standing(conn, "Various Artists", "Hits")

    assert standing is not None and standing.elsewhere == 0


def test_the_songs_of_other_albums_are_not_looked_for_when_none_is_missing(conn: sqlite3.Connection) -> None:
    for n, title in enumerate(WALL, start=1):
        add(conn, title, duration=second(n))
    C.save(conn, "Pink Floyd", "The Wall", found(*WALL), 5)

    standing = C.standing(conn, "Pink Floyd", "The Wall", others=[T.Other(99, "boom", "x")])

    assert standing is not None and (standing.have, standing.elsewhere, standing.missing) == (5, 0, 0)


def test_the_songs_to_borrow_can_be_given_instead_of_asked_for(conn: sqlite3.Connection) -> None:
    add(conn, WALL[0], duration=second(1))
    C.save(conn, "Pink Floyd", "The Wall", found(*WALL), 1)
    elsewhere = T.Other(77, WALL[1], "Somewhere", second(2))

    given = C.standing(conn, "Pink Floyd", "The Wall", others=[elsewhere])
    none = C.standing(conn, "Pink Floyd", "The Wall", others=[])
    off = C.standing(conn, "Pink Floyd", "The Wall", borrow=False)

    assert given is not None and given.elsewhere == 1 and given.outline.rows[1].also == elsewhere
    assert none is not None and none.elsewhere == 0
    assert off is not None and off.elsewhere == 0 and off.have == 1


def test_the_index_of_all_songs_finds_what_asking_for_one_album_finds(conn: sqlite3.Connection) -> None:
    for n, title in enumerate(WALL, start=1):
        add(conn, title, album="The Wall" if n < 3 else "The Best Of", duration=second(n))
    add(conn, "Other", artist="Other Band", album="Own", duration=1.0)
    add(conn, "Compiled", artist="Pink Floyd", album_artist="Various Artists", album="Hits", duration=1.0)
    add(conn, "No Audio", album="Broken", no_audio=1)
    index = C.others_index(conn)

    for artist, album in (("Pink Floyd", "The Wall"), ("Pink Floyd", "The Best Of"), ("Other Band", "Own"), ("Various Artists", "Hits"), ("Nobody", "Nothing")):
        assert sorted(one.id for one in index.of(artist, album)) == sorted(one.id for one in C.others_of(conn, artist, album)), (artist, album)
    assert {one.title for one in index.of("Pink Floyd", "The Wall")} == {*WALL[2:], "Compiled"}


def test_the_albums_that_are_in_part_do_not_miss_what_the_library_has_on_another_album(conn: sqlite3.Connection) -> None:
    for n, title in enumerate(WALL, start=1):
        add(conn, title, album="Whole", duration=second(n))
    for n, title in enumerate(WALL[:2], start=1):
        add(conn, title, album="Part", duration=second(n))
    C.save(conn, "Pink Floyd", "Whole", found(*WALL), 5)
    C.save(conn, "Pink Floyd", "Part", found(*WALL), 2)

    assert C.incomplete(conn) == []  # (the three songs that Part lacks are on Whole)
    assert C.progress(conn, [("Pink Floyd", "Part"), ("Pink Floyd", "Whole")]) == {("Pink Floyd", "Part"): (5, 5), ("Pink Floyd", "Whole"): (5, 5)}


def test_an_album_still_misses_the_songs_that_are_on_no_album_of_the_library(conn: sqlite3.Connection) -> None:
    for n, title in enumerate(WALL[:2], start=1):
        add(conn, title, duration=second(n))
    add(conn, WALL[2], album="Elsewhere", duration=second(3))
    C.save(conn, "Pink Floyd", "The Wall", found(*WALL), 2)

    [part] = [one for one in C.incomplete(conn) if one.album == "The Wall"]

    assert (part.have, part.total, part.missing) == (3, 5, 2)


def test_the_copies_of_a_song_that_carry_its_number_in_their_titles_are_held_by_the_tracklist_as_copies(conn: sqlite3.Connection) -> None:
    for title, track in (("Intro", 1), ("Mother", 5), ("03 - Intro", 3), ("09 - Mother", 9), ("10 - Mother", 10)):  # (an album that was downloaded twice, the second time with the numbers in the titles)
        add(conn, title, track=track, duration=second(track))
    C.save(conn, "Pink Floyd", "The Wall", found("Intro", "A", "B", "C", "Mother"), 5)

    standing = C.standing(conn, "Pink Floyd", "The Wall")

    assert standing is not None and standing.own == 2 and standing.trusted is True and standing.outline.ordered is True  # (three of the five songs are copies, and a copy is held)


def test_a_song_of_another_album_that_carries_its_number_in_its_title_is_a_track_of_this_one(conn: sqlite3.Connection) -> None:
    for n, title in enumerate(WALL[:3], start=1):
        add(conn, title, duration=second(n))
    lent = add(conn, f"04 - {WALL[3]}", album="The Best Of", track=4, duration=second(4))
    C.save(conn, "Pink Floyd", "The Wall", found(*WALL), 3)

    standing = C.standing(conn, "Pink Floyd", "The Wall")

    assert standing is not None and standing.elsewhere == 1 and standing.outline.rows[3].also is not None and standing.outline.rows[3].also.id == lent


def test_arranging_the_albums_never_looks_at_the_songs_of_other_albums(conn: sqlite3.Connection, monkeypatch: pytest.MonkeyPatch) -> None:
    for n, title in enumerate(WALL[:2], start=1):
        add(conn, title, duration=second(n))
    C.save(conn, "Pink Floyd", "The Wall", found(*WALL), 2)
    asked: list[tuple] = []
    monkeypatch.setattr(C, "others_of", lambda *args: asked.append(args) or [])
    monkeypatch.setattr(C, "others_index", lambda *args: asked.append(args) or C.OtherIndex())

    C.rearrange(conn)

    assert asked == []  # (the order of an album is made of its own songs: the library is not read once for every album)


def test_the_order_of_an_album_is_made_of_its_own_songs_and_never_moves_a_song_of_another_album(conn: sqlite3.Connection) -> None:
    ids = [add(conn, title, album="The Wall", duration=second(n)) for n, title in enumerate(WALL[:2], start=1)]
    lent = add(conn, WALL[2], album="The Best Of", duration=second(3))
    conn.execute("INSERT INTO track_order (track_id, disc, position) VALUES (?, 2, 9)", (lent,))  # (its place on its own album)
    C.save(conn, "Pink Floyd", "The Wall", found(*WALL), 2)

    C.rearrange(conn)

    assert order(conn)[lent] == (2, 9) and {i: order(conn)[i] for i in ids} == {ids[0]: (1, 1), ids[1]: (1, 2)}


def test_an_edition_with_more_songs_has_the_songs_of_the_plain_album_too_and_the_plain_album_has_none_of_the_extras(conn: sqlite3.Connection) -> None:
    for n, title in enumerate(WALL[:3], start=1):
        add(conn, title, album="The Wall", duration=second(n))
    deluxe = [*WALL, "Hey You", "Comfortably Numb"]
    for n, title in ((6, "Hey You"), (7, "Comfortably Numb")):
        add(conn, title, album="The Wall (Deluxe Edition)", duration=second(n))
    C.save(conn, "Pink Floyd", "The Wall", found(*WALL), 3)
    C.save(conn, "Pink Floyd", "The Wall (Deluxe Edition)", found(*deluxe), 2)

    plain = C.standing(conn, "Pink Floyd", "The Wall")
    big = C.standing(conn, "Pink Floyd", "The Wall (Deluxe Edition)")

    assert plain is not None and (plain.own, plain.elsewhere, plain.total) == (3, 0, 5)  # (the extras are not on the plain album)
    assert big is not None and (big.own, big.elsewhere, big.total, big.missing) == (2, 3, 7, 2)  # (what the plain album has is on the deluxe one as well)
    assert [row.also.album for row in big.outline.rows if row.also] == ["The Wall"] * 3


# ============================================================================================================================== the order of the songs


def laid_out(*titles: str, ids: list[int] | None = None) -> tuple[list[Have], T.Outline]:
    songs = [Have(n, title) for n, title in zip(ids or range(1, len(titles) + 1), titles, strict=True)]
    return songs, T.outline(songs, tracklist(*WALL))


def order(conn: sqlite3.Connection) -> dict[int, tuple[int, int]]:
    return {row["track_id"]: (row["disc"], row["position"]) for row in conn.execute("SELECT * FROM track_order").fetchall()}


def test_the_songs_are_put_in_the_order_of_the_tracklist(conn: sqlite3.Connection) -> None:
    ids = [add(conn, title) for title in ("Mother", "The Thin Ice", "In the Flesh?")]
    songs, layout = laid_out("Mother", "The Thin Ice", "In the Flesh?", ids=ids)

    assert C.arrange(conn, songs, layout) is True
    assert order(conn) == {ids[0]: (1, 5), ids[1]: (1, 2), ids[2]: (1, 1)}


def test_nothing_changes_when_the_order_is_already_what_it_is(conn: sqlite3.Connection) -> None:
    ids = [add(conn, title) for title in ("Mother", "The Thin Ice")]
    songs, layout = laid_out("Mother", "The Thin Ice", ids=ids)
    C.arrange(conn, songs, layout)

    assert C.arrange(conn, songs, layout) is False


def test_a_change_in_the_order_replaces_the_old_one(conn: sqlite3.Connection) -> None:
    ids = [add(conn, title) for title in ("Mother", "The Thin Ice")]
    songs, layout = laid_out("Mother", "The Thin Ice", ids=ids)
    C.arrange(conn, songs, layout)
    other = T.outline(songs, tracklist("The Thin Ice", "Mother"))

    assert C.arrange(conn, songs, other) is True
    assert order(conn) == {ids[0]: (1, 2), ids[1]: (1, 1)}


def test_the_order_is_taken_away_when_there_is_no_tracklist_or_it_does_not_hold_enough_of_the_songs(conn: sqlite3.Connection) -> None:
    ids = [add(conn, title) for title in ("Mother", "The Thin Ice", "Nope", "Nada", "Nothing")]
    songs, layout = laid_out("Mother", "The Thin Ice", "Nope", "Nada", "Nothing", ids=ids)
    assert layout.ordered is False
    conn.execute("INSERT INTO track_order (track_id, disc, position) VALUES (?, 1, 9)", (ids[0],))

    assert C.arrange(conn, songs, layout) is True
    assert order(conn) == {}
    conn.execute("INSERT INTO track_order (track_id, disc, position) VALUES (?, 1, 9)", (ids[0],))
    assert C.arrange(conn, songs, None) is True
    assert order(conn) == {}


def test_the_order_of_another_album_is_left_alone(conn: sqlite3.Connection) -> None:
    mine = add(conn, "Mother")
    other = add(conn, "Mother", artist="Other", album="Other Album")
    conn.execute("INSERT INTO track_order (track_id, disc, position) VALUES (?, 1, 4)", (other,))
    songs, layout = laid_out("Mother", ids=[mine])

    C.arrange(conn, songs, layout)

    assert order(conn) == {mine: (1, 5), other: (1, 4)}


def test_an_album_with_no_songs_has_no_order_to_make(conn: sqlite3.Connection) -> None:
    assert C.arrange(conn, [], T.outline([], tracklist(*WALL))) is False


def test_a_song_that_is_no_track_has_no_place(conn: sqlite3.Connection) -> None:
    ids = [add(conn, title) for title in ("Mother", "The Thin Ice", "In the Flesh?", "Another Brick in the Wall, Part 1", "Not On It")]
    songs, layout = laid_out("Mother", "The Thin Ice", "In the Flesh?", "Another Brick in the Wall, Part 1", "Not On It", ids=ids)
    assert layout.ordered is True

    C.arrange(conn, songs, layout)

    assert ids[4] not in order(conn) and len(order(conn)) == 4


# ============================================================================================================================== which albums are in part


def test_a_tracklist_that_holds_enough_of_the_songs_is_trusted_and_one_that_does_not_is_not(conn: sqlite3.Connection) -> None:
    for title in WALL[:3]:
        add(conn, title)
    C.save(conn, "Pink Floyd", "The Wall", found(*WALL), 3)
    assert C.standing(conn, "Pink Floyd", "The Wall").trusted is True  # type: ignore[union-attr]
    add(conn, "Alpha")
    add(conn, "Beta")
    add(conn, "Gamma")

    assert C.standing(conn, "Pink Floyd", "The Wall").trusted is False  # type: ignore[union-attr]


def test_how_much_of_each_album_the_library_has_is_told_for_the_albums_that_have_a_tracklist_that_fits(conn: sqlite3.Connection) -> None:
    for title in WALL[:3]:
        add(conn, title)
    add(conn, "Dogs", album="Animals")
    add(conn, "Sheep", album="Animals")
    for title in ("Alpha", "Beta", "Gamma"):
        add(conn, title, album="Odd")
    C.save(conn, "Pink Floyd", "The Wall", found(*WALL), 3)
    C.save(conn, "Pink Floyd", "Odd", found(*WALL), 3)

    figures = C.progress(conn, [("Pink Floyd", "The Wall"), ("Pink Floyd", "Animals"), ("Pink Floyd", "Odd"), ("Nobody", "Nothing")])

    assert figures == {("Pink Floyd", "The Wall"): (3, 5)}


def test_the_albums_that_are_in_part_are_listed_those_that_miss_the_most_first(conn: sqlite3.Connection) -> None:
    for title in WALL[:4]:
        add(conn, title)
    for title in WALL[:2]:
        add(conn, title, album="Short", artist="Beta Band")
        add(conn, title, album="Short Too", artist="Alpha Band")
    for title in WALL:
        add(conn, title, album="Whole")
    for album, artist in (("The Wall", "Pink Floyd"), ("Short", "Beta Band"), ("Short Too", "Alpha Band"), ("Whole", "Pink Floyd")):
        C.save(conn, artist, album, found(*WALL), 2)

    listed = C.incomplete(conn)

    assert [(one.artist, one.album, one.have, one.total, one.missing) for one in listed] == [
        ("Alpha Band", "Short Too", 2, 5, 3), ("Beta Band", "Short", 2, 5, 3), ("Pink Floyd", "The Wall", 4, 5, 1),
    ]
    assert listed[0].year == 1979


def test_albums_that_miss_as_many_songs_are_listed_by_their_names_as_a_person_reads_them_and_not_capitals_first(conn: sqlite3.Connection) -> None:
    for artist, album in (("Zed", "Short"), ("abba", "Short"), ("Same", "beta"), ("Same", "Alpha"), ("Same", "alpha too")):
        for title in WALL[:2]:
            add(conn, title, album=album, artist=artist)
        C.save(conn, artist, album, found(*WALL), 2)

    listed = [(one.artist, one.album) for one in C.incomplete(conn)]

    assert listed == [("abba", "Short"), ("Same", "Alpha"), ("Same", "alpha too"), ("Same", "beta"), ("Zed", "Short")]


def test_an_album_that_has_no_tracklist_or_whose_tracklist_does_not_fit_is_not_in_part(conn: sqlite3.Connection) -> None:
    add(conn, "Alpha")
    add(conn, "Beta")
    add(conn, "Mother", album="Odd")
    add(conn, "Beta", album="Odd")
    C.save(conn, "Pink Floyd", "Odd", found(*WALL), 2)
    C.save(conn, "Pink Floyd", "Nothing Found", None, 2)

    assert C.incomplete(conn) == []


def test_the_songs_are_put_in_the_order_again_when_songs_came_since(conn: sqlite3.Connection) -> None:
    first = add(conn, "The Thin Ice")
    second = add(conn, "In the Flesh?")
    C.save(conn, "Pink Floyd", "The Wall", found(*WALL), 2)
    assert C.rearrange(conn) == 1
    assert order(conn) == {first: (1, 2), second: (1, 1)}
    late = add(conn, "Mother")

    assert C.rearrange(conn) == 1
    assert order(conn)[late] == (1, 5)
    assert C.rearrange(conn) == 0


def test_only_an_album_that_has_a_tracklist_is_looked_at_when_the_order_is_made_again(conn: sqlite3.Connection, monkeypatch: pytest.MonkeyPatch) -> None:
    for album in ("The Wall", "Nothing Found", "Never Asked"):
        for title in WALL[:2]:
            add(conn, title, album=album)
    C.save(conn, "Pink Floyd", "The Wall", found(*WALL), 2)
    C.save(conn, "Pink Floyd", "Nothing Found", None, 2)
    looked: list[str] = []
    real = C.standing
    monkeypatch.setattr(C, "standing", lambda conn, artist, album, songs=None, **kwargs: (looked.append(album), real(conn, artist, album, songs, **kwargs))[1])

    C.rearrange(conn)

    assert looked == ["The Wall"]  # (a scan of a library of thousands of albums goes through this: the ones that nothing is kept for are not read)


def test_albums_without_a_tracklist_are_left_alone_by_the_new_order(conn: sqlite3.Connection) -> None:
    add(conn, "Mother")
    add(conn, "Beta")
    C.save(conn, "Pink Floyd", "The Wall", None, 2)

    assert C.rearrange(conn) == 0 and order(conn) == {}


# ============================================================================================================================== the figures


def test_the_figures_say_how_many_albums_were_asked_about_and_how_many_are_due(conn: sqlite3.Connection) -> None:
    for title in WALL:
        add(conn, title)
    for title in ("A", "B"):
        add(conn, title, artist="Other", album="Pair")
    for title in ("C", "D"):
        add(conn, title, artist="Third", album="Trio")
    add(conn, "Lonely", artist="Fourth", album="Single")  # (an album of one song is not asked about, so it is not one of the albums)
    C.save(conn, "Pink Floyd", "The Wall", found(*WALL), 5, "2026-12-03T10:00:00+00:00")
    C.save(conn, "Other", "Pair", None, 2, "2026-12-03T11:00:00+00:00")

    figures = C.summary(conn)

    assert figures["albums"] == 3 and figures["found"] == 1 and figures["none"] == 1 and figures["last"] == "2026-12-03T11:00:00+00:00"
    assert figures["due"] == 1


def test_the_figures_of_an_empty_library_are_zero(conn: sqlite3.Connection) -> None:
    assert C.summary(conn) == {"albums": 0, "found": 0, "none": 0, "due": 0, "last": None}


def test_the_time_is_told_to_the_second_in_utc() -> None:
    stamp = C.now()

    assert datetime.fromisoformat(stamp).utcoffset() == timedelta(0)
    assert "." not in stamp

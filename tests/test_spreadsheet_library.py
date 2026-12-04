"""The library as tables: which albums, songs and artists there are, what each row says, in what order, what is left out, how the same tables are written as CSV and as a workbook."""

from __future__ import annotations

import csv
import datetime as dt
import io
import sqlite3
import time
from pathlib import Path

import pytest

from musictoolkit.ingest import tracklistcache
from musictoolkit.ingest.tracklists import Found, Match, Track, Tracklist
from musictoolkit.spreadsheet import library, xlsx
from musictoolkit.web import queries
from tests import xlsx_support
from tests.conftest import build_web

DAY = dt.datetime(2024, 5, 1, 10, 0, 0)


def add(conn: sqlite3.Connection, title: str | None, artist: str = "", album: str = "", *, album_artist: str = "", track: int | None = None, disc: int | None = None, year: int | None = None,
        genre: str | None = None, seconds: float | None = 180.0, fmt: str | None = "mp3", bitrate: int | None = 192_000, size: int | None = 4 * 1024 * 1024, rating: int | None = None, favorite: int = 0,
        added: str | None = "2024-05-01T10:00:00", path: str | None = None, no_audio: int = 0, missing: int = 0) -> int:
    path = path or f"/music/{artist or 'Nobody'}/{album or 'Nothing'}/{title or 'untitled'}.{fmt or 'mp3'}"
    cursor = conn.execute(
        "INSERT INTO tracks (file_path, title, artist, album_artist, album, track_number, disc_number, year, genre, duration_seconds, format, bitrate, file_size, rating, favorite, date_added, no_audio, is_missing) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (path, title, artist, album_artist, album, track, disc, year, genre, seconds, fmt, bitrate, size, rating, favorite, added, no_audio, missing),
    )
    conn.commit()
    return cursor.lastrowid


def play(conn: sqlite3.Connection, track_id: int, at: int, times: int = 1) -> None:
    for number in range(times):
        conn.execute(
            "INSERT INTO play_history (track_id, source, played_at_epoch, ms_played, raw_artist_name, raw_track_name) VALUES (?, 'future_scrobble', ?, 1000, 'a', 't')", (track_id, at + number)
        )
    conn.commit()


@pytest.fixture
def conn(tmp_path: Path):
    web = build_web(tmp_path, None)
    with web.ctx.db() as connection:
        yield connection


def rows(conn: sqlite3.Connection, name: str, where: bool = True) -> list[list]:
    return list(next(table for table in library.tables(conn, where) if table.name == name).rows())


def column(name: str, where: bool = True, table: str = "Songs") -> int:
    return [item.title for item in {"Songs": library.SONG_COLUMNS + (library.WHERE_COLUMNS if where else ()), "Albums": library.ALBUM_COLUMNS + library.WHERE_COLUMNS[:1], "Artists": library.ARTIST_COLUMNS}[table]].index(name)


# ============================================================================================================================== what there is


def test_the_counts_are_songs_albums_artists_and_files_with_no_audio(conn) -> None:
    add(conn, "One", "Alpha", "X")
    add(conn, "Two", "Alpha", "X", no_audio=1)
    add(conn, "Three", "Beta", "X")
    add(conn, "Gone", "Alpha", "Y", missing=1)

    assert library.counts(conn) == {"songs": 3, "albums": 2, "artists": 2, "without_audio": 1}


def test_an_empty_library_has_three_tables_with_nothing_in_them(conn) -> None:
    assert library.counts(conn) == {"songs": 0, "albums": 0, "artists": 0, "without_audio": 0}
    assert [(table.name, table.total, list(table.rows())) for table in library.tables(conn)] == [("Albums", 0, []), ("Songs", 0, []), ("Artists", 0, [])]


def test_the_tables_are_the_albums_then_the_songs_then_the_artists_and_say_how_many_rows_they_have(conn) -> None:
    add(conn, "One", "Alpha", "X")
    add(conn, "Two", "Alpha", "Y")

    found = library.tables(conn)

    assert [(table.name, table.total) for table in found] == [("Albums", 2), ("Songs", 2), ("Artists", 1)]
    assert all(len(table.columns) + 0 == len(next(iter(table.rows()))) for table in found)


def test_the_columns_have_a_title_a_kind_and_a_width_each() -> None:
    for columns in (library.ALBUM_COLUMNS, library.SONG_COLUMNS, library.ARTIST_COLUMNS, library.WHERE_COLUMNS):
        assert all(item.title and item.kind in xlsx.KINDS and item.width > 0 for item in columns)
        assert len({item.title for item in columns}) == len(columns)


def test_albums_and_artists_are_named_as_the_albums_and_artists_pages_name_them() -> None:
    assert library.ALBUM_ARTIST == queries.ALBUM_ARTIST_SQL.replace("t.", "")
    assert library.ALBUM == queries.ALBUM_SQL.replace("t.", "")


# ============================================================================================================================== the albums


def test_an_album_is_its_name_and_artist_with_what_its_songs_add_up_to(conn) -> None:
    one = add(conn, "One", "Alpha", "First", album_artist="Alpha", year=2001, genre="Rock", seconds=100.0, size=2 * 1024 * 1024, added="2024-05-01T10:00:00", path="/music/Alpha/First/1.mp3")
    two = add(conn, "Two", "Alpha feat. Guest", "First", album_artist="Alpha", year=1999, genre="Pop", seconds=50.5, size=3 * 1024 * 1024, added="2024-06-02T09:00:00", path="/music/Alpha/First/2.mp3", fmt="flac")
    add(conn, "Three", "Alpha", "First", album_artist="Alpha", year=None, genre=None, seconds=None, size=None, added=None, path="/music/Alpha/First/3.mp3")
    play(conn, one, 1_700_000_000, times=3)
    play(conn, two, 1_710_000_000, times=2)

    (row,) = rows(conn, "Albums", where=False)

    assert row == [
        "Alpha", "First", 1999, 3, None, None, None, None, 150.5, 5.0, "FLAC, MP3", "Pop, Rock", 5, dt.datetime(2024, 3, 9, 16, 0, 1), dt.datetime(2024, 6, 2, 9, 0),  # (the second song was played at 16:00:00 and again a second later)
    ]


def test_an_album_has_the_artist_of_the_albums_page_and_unknown_when_a_song_has_none(conn) -> None:
    add(conn, "One", "Solo", "Record")
    add(conn, "Two", "", "Loose")
    add(conn, "Three", "", "")
    add(conn, "Four", "Band", "", album_artist="Group")

    found = [(row[0], row[1]) for row in rows(conn, "Albums", where=False)]

    assert found == [("Group", "Unknown Album"), ("Solo", "Record"), ("Unknown Artist", "Loose"), ("Unknown Artist", "Unknown Album")]


def test_albums_are_in_the_order_of_their_artists_and_names_without_regard_to_case(conn) -> None:
    for artist, album in [("Zed", "b"), ("alpha", "b"), ("Beta", "a"), ("alpha", "A"), ("Alpha", "c"), ("alpha", "a2"), ("alpha", "B")]:
        add(conn, "Song", artist, album)

    assert [(row[0], row[1]) for row in rows(conn, "Albums", where=False)] == [
        ("Alpha", "c"), ("alpha", "A"), ("alpha", "a2"), ("alpha", "B"), ("alpha", "b"), ("Beta", "a"), ("Zed", "b"),
    ]


def test_the_same_names_in_another_case_are_albums_of_their_own_as_on_the_albums_page(conn) -> None:
    add(conn, "One", "Abba", "Gold")
    add(conn, "Two", "ABBA", "Gold")
    add(conn, "Three", "Abba", "Gold")

    found = rows(conn, "Albums", where=False)

    assert [(row[0], row[1], row[3]) for row in found] == [("ABBA", "Gold", 1), ("Abba", "Gold", 2)]


def test_the_songs_of_an_album_that_have_no_audio_are_counted_and_a_whole_album_of_them_says_so(conn) -> None:
    for title in ("Adam and Eve", "Phobia", "Delicious"):
        add(conn, title, "Catherine Wheel", "Adam and Eve", no_audio=1)
    add(conn, "Plays", "Other", "Mixed")
    add(conn, "Silent", "Other", "Mixed", no_audio=1)

    found = {row[1]: row[column("Without audio", False, "Albums")] for row in rows(conn, "Albums", where=False)}

    assert found == {"Adam and Eve": 3, "Mixed": 1}
    add(conn, "Fine", "Fine Artist", "Fine Album")
    assert {row[1]: row[column("Without audio", False, "Albums")] for row in rows(conn, "Albums", where=False)}["Fine Album"] is None, "no files without audio is an empty cell, not a nought"


def test_a_year_of_nought_is_no_year(conn) -> None:
    add(conn, "One", "Band", "Dated", year=0)
    add(conn, "Two", "Band", "Dated", year=1999)
    add(conn, "Three", "Band", "Dated", year=2005)
    add(conn, "Four", "Band", "Undated", year=0)

    found = {row[1]: row[2] for row in rows(conn, "Albums", where=False)}

    assert found == {"Dated": 1999, "Undated": None}


def test_an_album_of_songs_with_no_length_and_no_size_has_empty_cells_for_them(conn) -> None:
    add(conn, "One", "Band", "Blank", seconds=None, size=None)
    add(conn, "Two", "Band", "Blank", seconds=0.0, size=0)

    (row,) = rows(conn, "Albums", where=False)

    assert (row[column("Length", False, "Albums")], row[column("Size (MB)", False, "Albums")]) == (None, None)


def test_the_genres_of_an_album_are_the_three_that_most_of_its_songs_have(conn) -> None:
    for genre in ["Rock", "rock", "Pop", "Jazz", "Folk", None, ""]:
        add(conn, f"s{genre}", "Band", "Mixed", genre=genre)

    (row,) = rows(conn, "Albums", where=False)

    assert row[library.ALBUM_COLUMNS.index(next(item for item in library.ALBUM_COLUMNS if item.title == "Genres"))] == "Rock, Folk, Jazz"


def test_an_album_with_no_genre_has_an_empty_cell_for_it(conn) -> None:
    add(conn, "One", "Band", "Plain", genre=None)

    (row,) = rows(conn, "Albums", where=False)

    assert row[column("Genres", False, "Albums")] is None


def keep_tracklist(conn: sqlite3.Connection, artist: str, album: str, *titles: str) -> None:
    tracks = [Track(1, number, title) for number, title in enumerate(titles, start=1)]
    tracklistcache.save(conn, artist, album, Found(Tracklist("rel", "grp", artist, album, 1979, tracks), Match()), len(titles))
    conn.commit()


def test_an_album_with_a_tracklist_says_how_many_songs_it_has_on_the_whole_and_how_many_the_library_lacks(conn) -> None:
    for title in ("A", "B", "C"):
        add(conn, title, "Band", "Gold")
    keep_tracklist(conn, "Band", "Gold", "A", "B", "C", "D", "E")

    (row,) = rows(conn, "Albums", where=False)

    assert (row[column("Songs", False, "Albums")], row[column("Songs on the album", False, "Albums")], row[column("Songs missing", False, "Albums")]) == (3, 5, 2)


def test_a_whole_album_has_a_nought_for_the_songs_it_lacks_and_an_empty_cell_when_there_is_no_tracklist(conn) -> None:
    for title in ("A", "B"):
        add(conn, title, "Band", "Whole")
    add(conn, "X", "Band", "Unasked")
    add(conn, "Y", "Band", "Unasked")
    keep_tracklist(conn, "Band", "Whole", "A", "B")

    found = {row[1]: (row[column("Songs on the album", False, "Albums")], row[column("Songs missing", False, "Albums")]) for row in rows(conn, "Albums", where=False)}

    assert found == {"Whole": (2, 0), "Unasked": (None, None)}


def test_a_song_that_is_on_another_album_is_a_track_of_this_one_and_is_not_missing_from_it(conn) -> None:
    for title in ("Song Alpha", "Song Beta"):
        add(conn, title, "Band", "Part")
    for title in ("Song Alpha", "Song Beta", "Song Gamma"):
        add(conn, title, "Band", "Whole")
    keep_tracklist(conn, "Band", "Part", "Song Alpha", "Song Beta", "Song Gamma")
    keep_tracklist(conn, "Band", "Whole", "Song Alpha", "Song Beta", "Song Gamma")

    by_album = {row[column("Album", False, "Albums")]: row for row in rows(conn, "Albums", where=False)}

    part, whole = by_album["Part"], by_album["Whole"]
    assert [part[column(name, False, "Albums")] for name in ("Songs", "Songs on the album", "Songs missing", "Songs on other albums")] == [2, 3, 0, 1]
    assert [whole[column(name, False, "Albums")] for name in ("Songs", "Songs on the album", "Songs missing", "Songs on other albums")] == [3, 3, 0, None]  # (none: no number is not a zero)


def test_a_song_says_the_other_albums_that_have_it_as_a_track(conn) -> None:
    add(conn, "Song Alpha", "Band", "Zebra Part")
    add(conn, "Song Delta", "Band", "Zebra Part")  # (the bigger album comes first in the library's own order: not the order of the cell)
    add(conn, "Song Alpha", "Band", "apple Part")
    add(conn, "Song Beta", "Band", "Whole")
    add(conn, "Song Gamma", "Band", "Whole")
    keep_tracklist(conn, "Band", "Zebra Part", "Song Alpha", "Song Beta", "Song Delta")
    keep_tracklist(conn, "Band", "apple Part", "Song Alpha", "Song Beta")
    keep_tracklist(conn, "Band", "Whole", "Song Beta", "Song Gamma")

    also = {(row[column("Album")], row[column("Title")]): row[column("Also on albums")] for row in rows(conn, "Songs")}

    assert also[("Whole", "Song Beta")] == "apple Part; Zebra Part"  # (in the order a person reads them)
    assert also[("Whole", "Song Gamma")] is None and also[("Zebra Part", "Song Alpha")] is None


def test_the_two_tables_ask_the_tracklists_once_between_them(conn, monkeypatch: pytest.MonkeyPatch) -> None:
    for title in ("Song Alpha", "Song Beta"):
        add(conn, title, "Band", "Whole")
    keep_tracklist(conn, "Band", "Whole", "Song Alpha", "Song Beta")
    asked: list[str] = []
    real = tracklistcache.standing
    monkeypatch.setattr(tracklistcache, "standing", lambda conn, artist, album, songs=None, **kwargs: (asked.append(album), real(conn, artist, album, songs, **kwargs))[1])

    for table in library.tables(conn, False)[:2]:
        list(table.rows())

    assert asked == ["Whole"]


def test_only_an_album_that_has_a_tracklist_is_looked_at_for_the_songs_it_lacks(conn, monkeypatch: pytest.MonkeyPatch) -> None:
    for album in ("Whole", "Unasked", "Nothing"):
        for title in ("A", "B"):
            add(conn, title, "Band", album)
    keep_tracklist(conn, "Band", "Whole", "A", "B")
    tracklistcache.save(conn, "Band", "Nothing", None, 2)
    conn.commit()
    looked: list[str] = []
    real = tracklistcache.standing
    monkeypatch.setattr(tracklistcache, "standing", lambda conn, artist, album, songs=None, **kwargs: (looked.append(album), real(conn, artist, album, songs, **kwargs))[1])

    rows(conn, "Albums", where=False)

    assert looked == ["Whole"]  # (a library of thousands of albums is not asked about each of them)


def test_a_tracklist_that_does_not_fit_the_songs_says_nothing(conn) -> None:
    for title in ("Alpha", "Beta", "Gamma"):
        add(conn, title, "Band", "Odd")
    keep_tracklist(conn, "Band", "Odd", "A", "B", "C", "D")

    (row,) = rows(conn, "Albums", where=False)

    assert (row[column("Songs on the album", False, "Albums")], row[column("Songs missing", False, "Albums")]) == (None, None)


def test_where_an_album_is_is_its_folder_or_that_it_is_in_several(conn) -> None:
    add(conn, "One", "Band", "Whole", path="/music/Band/Whole/1.mp3")
    add(conn, "Two", "Band", "Whole", path="/music/Band/Whole/2.mp3")
    add(conn, "Three", "Band", "Split", path="/music/Band/Split/1.mp3")
    add(conn, "Four", "Band", "Split", path="/music/Band/Split (2)/2.mp3")

    found = {row[1]: row[library.ALBUM_COLUMNS.__len__()] for row in rows(conn, "Albums")}

    assert found == {"Split": "Several folders", "Whole": "/music/Band/Whole"}


def test_the_albums_table_without_where_has_no_folder(conn) -> None:
    add(conn, "One", "Band", "Whole")

    assert len(rows(conn, "Albums", where=False)[0]) == len(library.ALBUM_COLUMNS) and len(rows(conn, "Albums")[0]) == len(library.ALBUM_COLUMNS) + 1
    assert [item.title for item in next(iter(library.tables(conn, False))).columns] == [item.title for item in library.ALBUM_COLUMNS]
    assert next(iter(library.tables(conn, True))).columns[-1].title == "Folder"


# ============================================================================================================================== the songs


def test_a_song_is_its_tags_as_they_are_and_what_the_library_knows_of_it(conn) -> None:
    song = add(conn, "Phobia", "Catherine Wheel", "Adam and Eve", album_artist="Catherine Wheel", track=2, disc=1, year=1997, genre="Alternative", seconds=240.4, fmt="mp3", bitrate=256_000,
               size=int(5.5 * 1024 * 1024), rating=4, favorite=1, added="2024-05-01T10:00:00", path="/music/Catherine Wheel/Adam and Eve/02 - Phobia.mp3")
    play(conn, song, 1_700_000_000, times=2)

    (row,) = rows(conn, "Songs")

    assert dict(zip([item.title for item in library.SONG_COLUMNS + library.WHERE_COLUMNS], row)) == {
        "Artist": "Catherine Wheel", "Album artist": "Catherine Wheel", "Album": "Adam and Eve", "Disc": 1, "Track": 2, "Title": "Phobia", "Year": 1997, "Genre": "Alternative",
        "Length": 240.4, "Format": "MP3", "Bitrate (kbps)": 256, "Size (MB)": 5.5, "Rating": 4, "Favorite": "Yes", "Plays": 2, "Last played": dt.datetime(2023, 11, 14, 22, 13, 21),
        "Added": DAY, "Audio": "Yes", "Also on albums": None, "Folder": "/music/Catherine Wheel/Adam and Eve", "File": "02 - Phobia.mp3",
    }


def test_a_tag_that_a_song_does_not_have_is_an_empty_cell_so_that_a_filter_can_find_it(conn) -> None:
    add(conn, "", "", "", track=0, disc=0, year=0, genre="", seconds=None, fmt=None, bitrate=None, size=None, rating=0, favorite=0, added=None, path="/music/mystery.bin")

    (row,) = rows(conn, "Songs")

    names = [item.title for item in library.SONG_COLUMNS + library.WHERE_COLUMNS]
    assert dict(zip(names, row)) == {
        "Artist": None, "Album artist": None, "Album": None, "Disc": None, "Track": None, "Title": None, "Year": None, "Genre": None, "Length": None, "Format": None,
        "Bitrate (kbps)": None, "Size (MB)": None, "Rating": None, "Favorite": None, "Plays": 0, "Last played": None, "Added": None, "Audio": "Yes", "Also on albums": None, "Folder": "/music",
        "File": "mystery.bin",
    }


def test_a_file_that_is_only_tags_says_so_in_the_audio_column(conn) -> None:
    add(conn, "Hollow", "Band", "Album", no_audio=1)
    add(conn, "Solid", "Band", "Album")

    found = {row[column("Title")]: row[column("Audio")] for row in rows(conn, "Songs")}

    assert found == {"Hollow": "No audio", "Solid": "Yes"}


def test_songs_are_in_the_order_of_their_albums_discs_numbers_and_titles(conn) -> None:
    add(conn, "b", "Band", "Two", track=1)
    add(conn, "z", "Band", "One", track=2, disc=1)
    add(conn, "y", "Band", "One", track=1, disc=2)
    add(conn, "a", "Band", "One", track=1, disc=1)
    add(conn, "C", "Band", "One")
    add(conn, "b", "Band", "One")
    add(conn, "Late", "alpha", "Zzz", track=9)

    order = [(row[column("Album")], row[column("Title")]) for row in rows(conn, "Songs")]

    assert order == [("Zzz", "Late"), ("One", "b"), ("One", "C"), ("One", "a"), ("One", "z"), ("One", "y"), ("Two", "b")]


def test_songs_are_in_the_order_of_their_albums_without_regard_to_case(conn) -> None:
    for album in ["b", "a", "C", "B", "A"]:
        add(conn, f"in {album}", "Band", album)

    assert [row[column("Title")] for row in rows(conn, "Songs")] == ["in a", "in A", "in b", "in B", "in C"]


def test_a_song_is_in_the_order_of_the_album_artist_the_albums_page_uses(conn) -> None:
    add(conn, "Song", "Guest", "Joint", album_artist="Aaa")
    add(conn, "Song", "Bbb", "Solo")

    assert [row[column("Artist")] for row in rows(conn, "Songs")] == ["Guest", "Bbb"]


def test_the_songs_table_without_where_has_no_folder_and_no_file(conn) -> None:
    add(conn, "One", "Band", "Album")

    assert len(rows(conn, "Songs", where=False)[0]) == len(library.SONG_COLUMNS) and len(rows(conn, "Songs")[0]) == len(library.SONG_COLUMNS) + 2


def test_a_length_a_size_and_a_bitrate_are_in_the_units_of_their_columns(conn) -> None:
    add(conn, "Song", "Band", "Album", seconds=61.5, size=1_572_864, bitrate=128_400)

    (row,) = rows(conn, "Songs")

    assert (row[column("Length")], row[column("Size (MB)")], row[column("Bitrate (kbps)")]) == (61.5, 1.5, 128)


def test_a_file_of_no_size_has_no_size_and_a_tiny_one_has_a_tenth_of_a_megabyte_at_least(conn) -> None:
    add(conn, "Zero", "Band", "Album", size=0)
    add(conn, "Tiny", "Band", "Album", size=1100)
    add(conn, "Small", "Band", "Album", size=110_000)

    found = {row[column("Title")]: row[column("Size (MB)")] for row in rows(conn, "Songs")}

    assert found == {"Zero": None, "Tiny": 0.0, "Small": 0.1}


def test_a_file_in_the_top_of_a_drive_has_no_folder_name_to_show_that_is_empty(conn) -> None:
    add(conn, "Root", "Band", "Album", path="file-without-folder.mp3")

    (row,) = rows(conn, "Songs")

    assert (row[column("Folder")], row[column("File")]) == (None, "file-without-folder.mp3")


# ============================================================================================================================== the artists


def test_an_artist_is_what_its_albums_and_songs_add_up_to(conn) -> None:
    one = add(conn, "One", "Band", "First", album_artist="Band", seconds=100.0, size=2 * 1024 * 1024, added="2024-05-01T10:00:00")
    two = add(conn, "Two", "Band feat. X", "Second", album_artist="Band", seconds=60.0, size=1024 * 1024, added="2023-01-02T10:00:00")
    add(conn, "Three", "Band", "Second", album_artist="Band", seconds=None, size=None, added=None)
    add(conn, "Other", "Solo", "Single")
    play(conn, one, 1_700_000_000, times=2)
    play(conn, two, 1_710_000_000)

    found = rows(conn, "Artists")

    assert found == [
        ["Band", 2, 3, 160.0, 3.0, 3, dt.datetime(2024, 3, 9, 16, 0), dt.datetime(2023, 1, 2, 10, 0)],
        ["Solo", 1, 1, 180.0, 4.0, 0, None, DAY],
    ]


def test_artists_are_in_alphabetical_order_without_regard_to_case_and_unknown_is_one_of_them(conn) -> None:
    for artist in ["zed", "Alpha", "beta", ""]:
        add(conn, "Song", artist, "Album")

    assert [row[0] for row in rows(conn, "Artists")] == ["Alpha", "beta", "Unknown Artist", "zed"]


# ============================================================================================================================== what is left out


def test_songs_whose_files_cannot_be_found_are_in_none_of_the_tables(conn) -> None:
    add(conn, "Here", "Band", "Album")
    add(conn, "Gone", "Band", "Lost", missing=1)
    add(conn, "Gone Too", "Vanished", "Lost", missing=1)

    assert [len(rows(conn, name)) for name in ("Albums", "Songs", "Artists")] == [1, 1, 1]
    assert [row[column("Title")] for row in rows(conn, "Songs")] == ["Here"]


# ============================================================================================================================== times and sizes


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (0, dt.datetime(1970, 1, 1)),
        (1_700_000_000, dt.datetime(2023, 11, 14, 22, 13, 20)),
        (1_700_000_000.5, dt.datetime(2023, 11, 14, 22, 13, 20, 500_000)),
        ("2024-05-01T10:00:00", dt.datetime(2024, 5, 1, 10)),
        ("2024-05-01 10:00:00", dt.datetime(2024, 5, 1, 10)),
        ("2024-05-01", dt.datetime(2024, 5, 1)),
        ("2024-05-01T10:00:00+02:00", dt.datetime(2024, 5, 1, 8)),
        ("2024-05-01T10:00:00Z", dt.datetime(2024, 5, 1, 10)),
        ("  2024-05-01T10:00:00  ", dt.datetime(2024, 5, 1, 10)),
        (None, None),
        ("", None),
        ("last tuesday", None),
        (10**18, None),
        (-(10**18), None),
        (float("inf"), None),
        (float("nan"), None),
        (True, dt.datetime(1970, 1, 1, 0, 0, 1)),
    ],
)
def test_a_time_the_library_kept_is_read_whichever_way_it_was_kept(value, expected) -> None:
    assert library.moment(value) == expected


@pytest.mark.skipif(not hasattr(time, "tzset"), reason="this system cannot change its time zone")
def test_a_play_is_the_same_time_in_whatever_zone_the_computer_is(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("TZ", "Pacific/Auckland")
    time.tzset()
    try:
        assert library.moment(1_700_000_000) == dt.datetime(2023, 11, 14, 22, 13, 20)
    finally:
        monkeypatch.undo()
        time.tzset()


@pytest.mark.parametrize(("size", "expected"), [(None, None), (0, None), (1024 * 1024, 1.0), (1_572_864, 1.5), (1100, 0.0), (52_428, 0.0), (52_429, 0.1), (5 * 1024**3, 5120.0)])
def test_a_size_is_in_megabytes_to_a_tenth(size, expected) -> None:
    assert library.megabytes(size) == expected


# ============================================================================================================================== CSV


def read_csv(table: library.Table) -> tuple[bytes, list[list[str]]]:
    out = io.BytesIO()
    library.write_csv(out, table)
    raw = out.getvalue()
    return raw, list(csv.reader(io.StringIO(raw.decode("utf-8-sig"), newline="")))


def test_a_csv_file_is_utf8_with_the_mark_excel_looks_for_and_the_lines_excel_ends_with(conn) -> None:
    add(conn, "Café ☃", "Björk", "Homogenic")

    raw, table = read_csv(library.tables(conn)[1])

    assert raw.startswith(b"\xef\xbb\xbfArtist,Album artist,Album,") and raw.count(b"\r\n") == 2 and b"\n" not in raw.replace(b"\r\n", b"")
    assert table[0][:3] == ["Artist", "Album artist", "Album"] and table[1][0] == "Björk" and table[1][5] == "Café ☃"


def test_a_csv_cell_is_text_as_it_looks_on_a_screen(conn) -> None:
    add(conn, "Song", "Band", "Album", seconds=3725.0, size=1_572_864, year=1999, track=3, added="2024-05-01T13:30:00", bitrate=128_000)
    add(conn, "Short", "Band", "Album", seconds=61.0, track=4)

    _, table = read_csv(library.tables(conn)[1])

    first, second = table[1], table[2]
    assert first[column("Length")] == "1:02:05" and second[column("Length")] == "1:01"
    assert first[column("Size (MB)")] == "1.5" and first[column("Year")] == "1999" and first[column("Track")] == "3"
    assert first[column("Added")] == "2024-05-01" and first[column("Last played")] == "" and first[column("Plays")] == "0"
    assert first[column("Bitrate (kbps)")] == "128" and first[column("Favorite")] == ""


def test_a_csv_cell_that_looks_like_a_formula_is_made_text_and_a_lone_sign_is_a_name(conn) -> None:
    for number, title in enumerate(["=1+1", "+44", "-Enigma-", "@home", "\t=x", "\r=x", "+", "=", "-", "a=b", "(+1)"]):
        add(conn, title, "Band", "Album", track=number + 1)

    _, table = read_csv(library.tables(conn)[1])

    titles = [row[column("Title")] for row in table[1:]]
    assert titles == ["'=1+1", "'+44", "'-Enigma-", "'@home", "'\t=x", "'\r=x", "+", "=", "-", "a=b", "(+1)"]


def test_commas_quotes_and_new_lines_in_a_cell_are_quoted_and_come_back_as_they_were(conn) -> None:
    add(conn, 'He said "hi", then\nleft', "Earth, Wind & Fire", "A, B")

    raw, table = read_csv(library.tables(conn)[1])

    assert table[1][column("Title")] == 'He said "hi", then\nleft' and table[1][0] == "Earth, Wind & Fire"
    assert b'"He said ""hi"", then\nleft"' in raw


def test_a_csv_file_says_how_many_rows_it_has(conn) -> None:
    for number in range(7):
        add(conn, f"Song {number}", "Band", "Album")
    out = io.BytesIO()

    assert library.write_csv(out, library.tables(conn)[1]) == 7


def test_writing_a_csv_file_leaves_the_stream_open_for_the_caller(conn) -> None:
    add(conn, "One", "Band", "Album")
    out = io.BytesIO()

    library.write_csv(out, library.tables(conn)[0])

    assert not out.closed and out.getvalue().startswith(b"\xef\xbb\xbf")


@pytest.mark.parametrize(
    ("value", "text"),
    [(0, "0:00"), (59.4, "0:59"), (59.6, "1:00"), (60, "1:00"), (3599.4, "59:59"), (3600, "1:00:00"), (3725, "1:02:05"), (86400, "24:00:00")],
)
def test_a_length_in_a_csv_file_is_minutes_and_seconds_and_hours_when_there_are_any(value, text) -> None:
    assert library.length_text(value) == text


def test_a_csv_cell_of_each_kind(conn) -> None:
    kinds = {name: next(item for item in library.SONG_COLUMNS if item.kind == name) for name in ("text", "plain", "count", "decimal", "date", "length")}

    assert library.csv_cell(kinds["text"], "abc") == "abc" and library.csv_cell(kinds["text"], None) == ""
    assert library.csv_cell(kinds["plain"], 1999) == "1999" and library.csv_cell(kinds["count"], 1234567) == "1234567"
    assert library.csv_cell(kinds["decimal"], 12.0) == "12.0" and library.csv_cell(kinds["decimal"], 0.0) == "0.0"
    assert library.csv_cell(kinds["date"], dt.datetime(2024, 5, 1, 13, 30)) == "2024-05-01" and library.csv_cell(kinds["date"], dt.date(2024, 5, 1)) == "2024-05-01"
    assert library.csv_cell(kinds["length"], 225) == "3:45" and library.csv_cell(kinds["length"], 0) == "0:00"


# ============================================================================================================================== the files


def test_a_download_is_named_for_what_it_is_and_the_day() -> None:
    day = dt.date(2026, 12, 3)

    assert [library.file_name(kind, day) for kind in ("workbook", "albums", "songs", "artists")] == [
        "music-library-2026-12-03.xlsx", "music-library-albums-2026-12-03.csv", "music-library-songs-2026-12-03.csv", "music-library-artists-2026-12-03.csv",
    ]


# ============================================================================================================================== the workbook


def test_the_workbook_has_a_sheet_for_each_table_with_the_rows_of_the_table(conn, tmp_path: Path) -> None:
    add(conn, "One", "Alpha", "X", track=1, added="2024-05-01T10:00:00")
    add(conn, "Two", "Alpha", "Y", track=1, no_audio=1)
    add(conn, "Three", "Beta", "X")
    where = tmp_path / "library.xlsx"

    done = library.write_workbook(where, conn)

    assert [(item.name, item.rows) for item in done] == [("Albums", 3), ("Songs", 3), ("Artists", 2)]
    book = xlsx_support.read(where.read_bytes())
    assert [sheet.name for sheet in book.sheets] == ["Albums", "Songs", "Artists"]
    assert [sheet.rows[0][0].value for sheet in book.sheets] == ["Artist", "Artist", "Artist"]
    songs = book.sheet("Songs")
    assert songs.values()[0] == [item.title for item in library.SONG_COLUMNS + library.WHERE_COLUMNS]
    grid = songs.grid()
    assert [row[column("Title")].value for row in grid[1:]] == ["One", "Two", "Three"]
    assert songs.filter == "A1:U4" and songs.freeze == "A2"
    added = grid[1][column("Added")]
    assert (added.value, added.format) == (45413 + 10 / 24, "yyyy\\-mm\\-dd")
    assert grid[2][column("Audio")].value == "No audio" and grid[1][column("Last played")] is None


def test_the_workbook_without_where_has_no_folder_columns(conn, tmp_path: Path) -> None:
    add(conn, "One", "Alpha", "X")
    where = tmp_path / "library.xlsx"

    library.write_workbook(where, conn, where=False)

    book = xlsx_support.read(where.read_bytes())
    assert [len(sheet.rows[0]) for sheet in book.sheets] == [len(library.ALBUM_COLUMNS), len(library.SONG_COLUMNS), len(library.ARTIST_COLUMNS)]


def test_the_workbook_is_written_to_a_stream_too(conn) -> None:
    add(conn, "One", "Alpha", "X")
    out = io.BytesIO()

    library.write_workbook(out, conn)

    assert [sheet.name for sheet in xlsx_support.read(out.getvalue()).sheets] == ["Albums", "Songs", "Artists"]


def test_another_program_reads_the_library_workbook_the_same_way(conn, tmp_path: Path) -> None:
    openpyxl = pytest.importorskip("openpyxl")
    add(conn, "=1+1", "Band", "Album", track=1, year=1999, seconds=225.0, size=1_572_864, added="2024-05-01T10:00:00")
    where = tmp_path / "library.xlsx"
    library.write_workbook(where, conn)

    book = openpyxl.load_workbook(where)

    assert book.sheetnames == ["Albums", "Songs", "Artists"]
    songs = book["Songs"]
    values = {cell.value: cell for cell in songs[2]}
    assert values["=1+1"].data_type == "s" and values[1999].number_format == "0" and values[1.5].number_format == "0.0"
    assert values[dt.timedelta(seconds=225)].number_format == "[h]:mm:ss" and songs.freeze_panes == "A2" and songs.auto_filter.ref == "A1:U2"

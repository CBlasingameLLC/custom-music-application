"""Fix albums against the library itself: the songs as the database holds them, the albums as the library's own query groups them, and real files that are written to and put back."""

from __future__ import annotations

import random
from pathlib import Path

import mutagen
import pytest

from musictoolkit.db.connection import connect
from musictoolkit.ingest import albumfix, albumnames, tagedit
from musictoolkit.web.queries import ALBUM_ARTIST_SQL, ALBUM_SQL
from tests.conftest import build_web, make_track, scan

VARIOUS = albumfix.VARIOUS
GROUPING = f"SELECT COUNT(*) AS albums, COALESCE(SUM(n = 1), 0) AS singles FROM (SELECT COUNT(*) AS n FROM tracks t WHERE t.is_missing = 0 GROUP BY {ALBUM_ARTIST_SQL}, {ALBUM_SQL})"


def library_albums(conn) -> tuple[int, int]:
    row = conn.execute(GROUPING).fetchone()
    return row["albums"], row["singles"]


@pytest.fixture
def conn(tmp_path: Path):
    connection = connect(tmp_path / "library.db")
    yield connection
    connection.close()


def add(conn, n: int, **columns) -> int:
    values = {"file_path": f"/music/{n:05d}.mp3", "is_missing": 0, **columns}
    cursor = conn.execute(f"INSERT INTO tracks ({', '.join(values)}) VALUES ({', '.join('?' * len(values))})", list(values.values()))
    conn.commit()
    return cursor.lastrowid


# ============================================================================================================================== reading the library


def test_the_songs_are_read_as_the_albums_list_sees_them(conn) -> None:
    first = add(conn, 1, title="One", artist="A", album_artist="B", album="C", track_number=3, disc_number=2)
    second = add(conn, 2, title=None, artist=None, album_artist=None, album=None, track_number=None, disc_number=None)
    add(conn, 3, title="Gone", artist="A", album="C", is_missing=1)
    third = add(conn, 4, file_path="/music/x/song.wma", title="W", artist="A", album="C")

    songs = albumfix.load(conn)

    assert [song.id for song in songs] == [first, second, third]
    assert songs[0] == albumfix.Song(first, "/music/00001.mp3", "One", "A", "B", "C", 3, 2, True)
    assert songs[1] == albumfix.Song(second, "/music/00002.mp3", "", "", "", "", 0, 0, True)
    assert songs[2].writable is False and songs[2].path == "/music/x/song.wma"


@pytest.mark.parametrize("ext", ["mp3", "flac", "m4a", "mp4", "ogg", "oga", "opus", "MP3"])
def test_the_formats_that_can_be_written_are_told(conn, ext: str) -> None:
    add(conn, 1, file_path=f"/music/one.{ext}", title="T", artist="A", album="B")

    assert albumfix.load(conn)[0].writable is True


@pytest.mark.parametrize("ext", ["wma", "wav", "aiff", "ape"])
def test_the_formats_that_cannot_be_written_are_told(conn, ext: str) -> None:
    add(conn, 1, file_path=f"/music/one.{ext}", title="T", artist="A", album="B")

    assert albumfix.load(conn)[0].writable is False


# ============================================================================================================================== the library's own grouping


ARTISTS = ["Kanye West", "Queen", "ABBA", "Pink Floyd", "Dead Kennedys", "Björk", "Tyler, The Creator", "Jay-Z", "Adele", "Drake", "Nirvana", "Beyoncé"]
ALBUM_NAMES = ["Graduation", "Greatest Hits", "The Wall", "Now 54", "Homogénic", "Flower Boy", "Nevermind", "Lemonade", "Singles", "Live"]


def random_library(conn, seed: int, albums: int = 60) -> None:
    """Albums with the mess a library has: guests in the artist, no album artist, spellings, editions in the name, an artist written with a mark after it, years that cannot be right, discs in the name, compilations of many artists, singles that are named after
    themselves, songs with no album, empty strings and NULLs. Each album has its own folder and its own track numbers."""
    rng = random.Random(seed)
    row = 0
    for number in range(albums):
        kind = rng.choice(["guests", "guests", "spelling", "editions", "stray", "years", "discs", "compilation", "compilation", "clean", "single", "noalbum"])
        artist = rng.choice(ARTISTS)
        name = rng.choice(ALBUM_NAMES) + (f" {number}" if rng.random() < 0.5 else "")
        folder = f"/music/{number:03d}"
        real, pattern = (rng.randint(1960, 2025), rng.choice(["mostly", "mostly", "placeholders", "spread"])) if kind == "years" else (0, "")  # (the year of the album, and how its songs say it)
        for track in range(1, rng.randint(3, 9) + 1):
            row += 1
            columns = {"file_path": f"{folder}/{track:02d}.mp3", "title": f"Song {number}-{track}", "track_number": track, "artist": artist, "album_artist": None, "album": name}
            if kind == "guests":
                columns["artist"] = artist + rng.choice(["", "", " feat. Someone", ", Another", " & Third", " (with Fourth)"])
            elif kind == "spelling":
                columns.update(album_artist=artist, album=rng.choice([name, name, name.upper(), name.lower(), name + " ", " " + name]))
            elif kind == "editions":
                columns.update(album_artist=artist, album=rng.choice([name, name, name + " (Remastered)", name + " (Deluxe Edition)", name + " - 2011 Remaster", name.upper() + " [Expanded]"]))
            elif kind == "stray":
                columns.update(artist=artist + rng.choice(["", "", "\U0001f918", " ", "\u2122"]), album_artist=rng.choice([None, None, artist]))
            elif kind == "years":
                year = {"mostly": rng.choice([real] * 7 + [1970, 1970, 0, None, 1899, 2099]), "placeholders": rng.choice([1970, 1970, 0]), "spread": rng.choice([1970, rng.randint(1960, 2025)])}[pattern]
                columns.update(album_artist=artist, year=year)
            elif kind == "discs":
                disc = rng.randint(1, 2)
                columns.update(album_artist=artist, album=f"{name} [Disc {disc}]", track_number=track if disc == 1 else track + 100, file_path=f"{folder}/d{disc}-{track:02d}.mp3")
            elif kind == "compilation":
                columns["artist"] = rng.choice(ARTISTS + ["Unknown", ""])
                columns["album_artist"] = rng.choice([None, None, None, "Various Artists", "VA", ""])
            elif kind == "clean":
                columns["album_artist"] = artist
            elif kind == "single":
                columns.update(album=columns["title"], track_number=None)
            else:
                columns.update(album=rng.choice([None, "", "   "]), artist=rng.choice(ARTISTS + [None, ""]), disc_number=rng.choice([None, 0, 1]))
            if row % 13 == 0 and columns["track_number"]:  # (what a program that names files by number leaves in the title: from no random number, so that the libraries the other tests look at stay what they were)
                columns["title"] = f"{columns['track_number']:02d} - {columns['title']}"
            add(conn, row, **columns)


@pytest.mark.parametrize("seed", [1, 2, 3, 4, 5])
def test_the_albums_that_are_counted_are_the_ones_the_library_makes(conn, seed: int) -> None:
    random_library(conn, seed)

    report = albumfix.analyze(albumfix.load(conn))

    assert (report.albums_before, report.one_song_before) == library_albums(conn)


@pytest.mark.parametrize("seed", [1, 2, 3, 4, 5])
def test_the_albums_that_are_told_for_after_are_the_ones_the_library_makes_once_the_edits_are_written(conn, seed: int) -> None:
    random_library(conn, seed)
    report = albumfix.analyze(albumfix.load(conn))
    assert report.fixes, "the invented library must have something to fix"

    for fix in report.fixes:
        for song_id, changes in fix.edits:
            conn.execute("UPDATE tracks SET " + ", ".join(f"{column} = ?" for column in changes) + " WHERE id = ?", [*changes.values(), song_id])
    conn.commit()

    assert (report.albums_after, report.one_song_after) == library_albums(conn)
    assert report.albums_after < report.albums_before


@pytest.mark.parametrize("seed", [1, 2, 3])
def test_a_second_look_after_the_edits_has_nothing_more_to_join(conn, seed: int) -> None:
    random_library(conn, seed)
    report = albumfix.analyze(albumfix.load(conn))
    for fix in report.fixes:
        for song_id, changes in fix.edits:
            conn.execute("UPDATE tracks SET " + ", ".join(f"{column} = ?" for column in changes) + " WHERE id = ?", [*changes.values(), song_id])
    conn.commit()

    again = albumfix.analyze(albumfix.load(conn))

    assert again.fixes == [] and again.albums_before == report.albums_after


def test_no_song_is_in_two_fixes_and_a_fix_never_writes_what_is_already_there(conn) -> None:
    random_library(conn, 7)
    songs = {song.id: song for song in albumfix.load(conn)}

    report = albumfix.analyze(songs.values())

    written = [song_id for fix in report.fixes for song_id, _ in fix.edits]
    assert len(set(written)) == report.edited_songs
    kinds = {song_id: [fix.kind for fix in report.fixes if any(one == song_id for one, _ in fix.edits)] for song_id in set(written)}
    assert all(len(here) == len(set(here)) and sum(kind in ("join", "compilation", "names") for kind in here) <= 1 for here in kinds.values()), "a song is in two fixes only when they write other things (its artist, its album, its year, its title)"
    assert any("titles" in here for here in kinds.values()), "the invented library must have a title that starts with its song's number"
    for fix in report.fixes:
        for song_id, changes in fix.edits:
            song = songs[song_id]
            now = {"title": song.title, "artist": song.artist, "album_artist": song.album_artist, "album": song.album, "disc_number": song.disc, "year": song.year}
            assert changes and all(now[column] != value for column, value in changes.items()), (song, changes)


def test_songs_with_no_artist_or_no_album_are_in_the_albums_the_library_calls_unknown(conn) -> None:
    add(conn, 1, title="a", artist="Unknown Artist", album="Mix")
    add(conn, 2, title="b", artist=None, album="Mix")
    add(conn, 3, title="c", artist="A", album="Unknown Album")
    add(conn, 4, title="d", artist="A", album=None)
    add(conn, 5, title="e", artist="B", album="")

    report = albumfix.analyze(albumfix.load(conn))

    assert (report.albums_before, report.one_song_before) == library_albums(conn) == (3, 1)


# ============================================================================================================================== real files


FORBIDDEN_IN_A_FILE_NAME = '\\/:*?"<>|'  # (what Windows does not allow: a title such as "In the Flesh?" is the song's, and not what its file is called)


def file_name(number: int, title: str) -> str:
    return f"{number:02d} - {''.join(ch for ch in title if ch not in FORBIDDEN_IN_A_FILE_NAME)}.mp3"


def build_library(root: Path) -> dict[str, Path]:
    found: dict[str, Path] = {}
    here = root / "Kanye West" / "Late Registration"
    # (guests after a comma: the library files "Kanye West feat. Adam Levine" under Kanye West as it reads the file, so only a comma is left to join)
    for number, (title, artist) in enumerate([("Wake Up Mr. West", "Kanye West"), ("Heard 'Em Say", "Kanye West, Adam Levine"), ("Touch the Sky", "Kanye West, Lupe Fiasco"),
                                               ("Gold Digger", "Kanye West, Jamie Foxx")], start=1):
        found[title] = make_track(here, file_name(number, title), title=title, artist=artist, album="Late Registration", tracknumber=number)
    wall = root / "Pink Floyd" / "The Wall"
    for disc, titles in ((1, ["In the Flesh?", "The Thin Ice"]), (2, ["Hey You", "Comfortably Numb"])):
        for number, title in enumerate(titles, start=1):
            found[title] = make_track(wall / f"Disc {disc}", file_name(number, title), title=title, artist="Pink Floyd", albumartist="Pink Floyd", album=f"The Wall [Disc {disc}]",
                                      tracknumber=number)
    now = root / "Now 54"
    for number, (title, artist) in enumerate([("Song A", "Ed Sheeran"), ("Song B", "Adele"), ("Song C", "Dua Lipa")], start=1):
        found[title] = make_track(now, file_name(number, title), title=title, artist=artist, album="Now 54", tracknumber=number)
    kennedys = root / "Dead Kennedys"
    for number, title in enumerate(["Kill the Poor", "Too Drunk to Fuck"], start=1):
        found[title] = make_track(kennedys / "Give Me Convenience or Give Me Death", file_name(number, title), title=title, artist="Dead Kennedys", albumartist="Dead Kennedys",
                                  album="Give Me Convenience or Give Me Death", tracknumber=number)
    found["Life Sentence"] = make_track(kennedys / "Singles", "Life Sentence.mp3", title="Life Sentence", artist="Dead Kennedys", album="Life Sentence", tracknumber=1)
    found["Untouched"] = make_track(root / "Mara Quinn", "01 - Untouched.mp3", title="Untouched", artist="Mara Quinn", albumartist="Mara Quinn", album="Static Hearts", tracknumber=1)
    return found


def test_no_file_of_the_test_library_has_a_name_that_a_system_does_not_allow(tmp_path: Path) -> None:
    """The library of these tests is made of real files, and they are also made on Windows (a title with a question mark broke 31 tests there, in 0.25.0's first run of CI)."""
    files = build_library(tmp_path / "music")

    assert files["In the Flesh?"].name == "01 - In the Flesh.mp3"
    assert [path for path in (tmp_path / "music").rglob("*") if set(path.name) & set(FORBIDDEN_IN_A_FILE_NAME)] == []


def tags(path: Path) -> dict[str, str]:
    audio = mutagen.File(path, easy=True)
    return {key: audio.tags[key][0] for key in audio.tags.keys()}


@pytest.fixture
def library(tmp_path: Path):
    files = build_library(tmp_path / "music")
    web = build_web(tmp_path, tmp_path / "music")
    scan(web)
    with web.ctx.db() as conn:
        conn.execute(
            "INSERT INTO play_history (track_id, source, played_at_epoch, ms_played, raw_artist_name, raw_track_name, raw_album_name) VALUES (NULL, 'spotify_import', 1700000000, 200000, "
            "'Dead Kennedys', 'Life Sentence', 'Give Me Convenience or Give Me Death')"
        )
        conn.commit()
    return web, files


def plan_of(web):
    with web.ctx.db() as conn:
        songs = albumfix.load(conn)
        return albumfix.analyze(songs, albumnames.propose(songs, albumnames.read_history(conn)))


def test_the_plan_for_a_library_of_real_files(library) -> None:
    web, _ = library

    report = plan_of(web)

    assert [(fix.kind, fix.album, fix.artist, fix.songs, fix.changed) for fix in report.fixes] == [
        ("join", "The Wall", "Pink Floyd", 4, 4),
        ("join", "Late Registration", "Kanye West", 4, 3),
        ("compilation", "Now 54", VARIOUS, 3, 3),
        ("names", "Give Me Convenience or Give Me Death", "Dead Kennedys", 3, 1),
    ]
    assert report.left == [] and report.unwritable == 0
    assert (report.albums_before, report.albums_after) == (12, 5)


def test_the_fixes_are_written_into_the_files_and_the_library_has_the_albums_it_was_told(library) -> None:
    web, files = library
    report = plan_of(web)
    plan = [edit for fix in report.fixes for edit in fix.edits]

    with web.ctx.db() as conn:
        result = tagedit.edit_each(conn, plan)
        after = library_albums(conn)

    assert result.errors == [] and result.edited == report.edited_songs == len(plan) == 11
    assert after == (report.albums_after, report.one_song_after)
    assert tags(files["Heard 'Em Say"])["albumartist"] == "Kanye West"
    assert tags(files["Gold Digger"])["albumartist"] == "Kanye West" and tags(files["Gold Digger"])["artist"] == "Kanye West, Jamie Foxx"
    assert "albumartist" not in tags(files["Wake Up Mr. West"])  # (it already named the artist: it is not written to)
    assert {key: tags(files["Hey You"])[key] for key in ("album", "discnumber")} == {"album": "The Wall", "discnumber": "2"}
    assert {key: tags(files["The Thin Ice"])[key] for key in ("album", "discnumber")} == {"album": "The Wall", "discnumber": "1"}
    assert tags(files["Song B"])["albumartist"] == "Various Artists"
    assert tags(files["Life Sentence"])["album"] == "Give Me Convenience or Give Me Death" and "albumartist" not in tags(files["Life Sentence"])
    assert tags(files["Untouched"]) == {"title": "Untouched", "artist": "Mara Quinn", "albumartist": "Mara Quinn", "album": "Static Hearts", "tracknumber": "1"}


def test_the_whole_batch_is_one_undo_that_puts_every_file_back(library) -> None:
    web, files = library
    before = {title: tags(path) for title, path in files.items()}
    report = plan_of(web)

    with web.ctx.db() as conn:
        batch = tagedit.edit_each(conn, [edit for fix in report.fixes for edit in fix.edits]).batch_id
        assert library_albums(conn)[0] == report.albums_after
        undone = tagedit.undo_batch(conn, batch)
        restored = library_albums(conn)

    assert undone.errors == [] and restored == (report.albums_before, report.one_song_before)
    assert {title: tags(path) for title, path in files.items()} == before


def test_what_was_fixed_has_nothing_left_to_fix(library) -> None:
    web, _ = library
    with web.ctx.db() as conn:
        tagedit.edit_each(conn, [edit for fix in plan_of(web).fixes for edit in fix.edits])

    again = plan_of(web)

    assert again.fixes == [] and again.left == [] and again.albums_before == 5

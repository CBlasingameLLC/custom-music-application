"""The library as tables: one row for each album, each song and each artist, with what a person wants to look at when they have lost track of what they own (how many songs an album has here, which
files have no audio, how long and how big, what was played, when it was added, where it is). The same tables are written as an Excel workbook (one sheet each) and as CSV files.

The albums and artists are the library's own (an album is a Name by an Album artist, or by the Artist when there is none, as the Albums page groups them), and only songs whose files can be found
are in them. Names in the Songs table are the tags as they are, so that a song with no tag is an empty cell that a filter can find."""

from __future__ import annotations

import csv
import datetime as dt
import io
import itertools
import os
import sqlite3
from collections import Counter
from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import IO, Any

from musictoolkit.ingest import tracklistcache
from musictoolkit.spreadsheet import xlsx
from musictoolkit.spreadsheet.xlsx import Column

# How the Albums and Artists pages name an album and who it is by (web/queries.py has the same two names, with the table's name in front: a test holds them together).
ALBUM_ARTIST = "COALESCE(NULLIF(album_artist, ''), NULLIF(artist, ''), 'Unknown Artist')"
ALBUM = "COALESCE(NULLIF(album, ''), 'Unknown Album')"
MEGABYTE = 1024 * 1024
GENRES_SHOWN = 3
SEVERAL_FOLDERS = "Several folders"
NO_AUDIO = "No audio"
FORMULA_STARTS = "=+-@\t\r"  # (a cell that starts like this is a formula to a spreadsheet that opens a CSV file)
FILES = {"workbook": "xlsx", "albums": "csv", "songs": "csv", "artists": "csv"}

ALBUM_COLUMNS = (
    Column("Artist", "text", 26), Column("Album", "text", 34), Column("Year", "plain", 7), Column("Songs", "count", 8), Column("Songs on the album", "count", 10), Column("Songs missing", "count", 9),
    Column("Songs on other albums", "count", 11), Column("Without audio", "count", 9), Column("Length", "length", 11),
    Column("Size (MB)", "decimal", 10), Column("Formats", "text", 10), Column("Genres", "text", 24), Column("Plays", "count", 8), Column("Last played", "date", 12), Column("Added", "date", 12),
)
SONG_COLUMNS = (
    Column("Artist", "text", 24), Column("Album artist", "text", 24), Column("Album", "text", 30), Column("Disc", "plain", 6), Column("Track", "plain", 7), Column("Title", "text", 34),
    Column("Year", "plain", 7), Column("Genre", "text", 16), Column("Length", "length", 9), Column("Format", "text", 8), Column("Bitrate (kbps)", "plain", 9), Column("Size (MB)", "decimal", 10),
    Column("Rating", "plain", 7), Column("Favorite", "text", 9), Column("Plays", "count", 8), Column("Last played", "date", 12), Column("Added", "date", 12), Column("Audio", "text", 10),
    Column("Also on albums", "text", 30),
)
ARTIST_COLUMNS = (
    Column("Artist", "text", 30), Column("Albums", "count", 8), Column("Songs", "count", 8), Column("Length", "length", 11), Column("Size (MB)", "decimal", 10), Column("Plays", "count", 8),
    Column("Last played", "date", 12), Column("First added", "date", 12),
)
WHERE_COLUMNS = (Column("Folder", "text", 56), Column("File", "text", 40))  # (at the end of the Albums and Songs tables, unless the person asks for them to be left out)

PLAYS = "LEFT JOIN track_plays h ON h.track_id = t.id"


@dataclass
class Table:
    """One sheet or one CSV file: its name, its columns, how many rows it will have, and a way to get the rows (they are made as they are asked for)."""

    name: str
    columns: Sequence[Column]
    total: int
    rows: Callable[[], Iterator[list[Any]]]

    def sheet(self) -> xlsx.Sheet:
        return xlsx.Sheet(self.name, self.columns, self.rows())


def moment(value: Any) -> dt.datetime | None:
    """A time that the library has kept: the seconds since 1970 (a play), or the text of a date (a song added). None when there is none, or it makes no sense."""
    try:
        if isinstance(value, (int, float)):
            return dt.datetime.fromtimestamp(value, dt.timezone.utc).replace(tzinfo=None)
        parsed = dt.datetime.fromisoformat(str(value).strip())
        return parsed.astimezone(dt.timezone.utc).replace(tzinfo=None) if parsed.tzinfo else parsed
    except (ValueError, OverflowError, OSError):
        return None


def megabytes(size: int | float | None) -> float | None:
    return round(size / MEGABYTE, 1) if size else None


def _place(path: str) -> tuple[str | None, str | None]:
    """The folder a file is in, and its name (None for a file that is in no folder)."""
    folder, name = os.path.split(path)
    return folder or None, name or None


def _count(conn: sqlite3.Connection, sql: str) -> int:
    return conn.execute(sql).fetchone()[0]


def counts(conn: sqlite3.Connection) -> dict[str, int]:
    """How many songs, albums and artists the tables will have, and how many songs are files with no audio."""
    return {
        "songs": _count(conn, "SELECT COUNT(*) FROM tracks WHERE is_missing = 0"),
        "albums": _count(conn, f"SELECT COUNT(*) FROM (SELECT 1 FROM tracks WHERE is_missing = 0 GROUP BY {ALBUM_ARTIST}, {ALBUM})"),
        "artists": _count(conn, f"SELECT COUNT(*) FROM (SELECT 1 FROM tracks WHERE is_missing = 0 GROUP BY {ALBUM_ARTIST})"),
        "without_audio": _count(conn, "SELECT COUNT(*) FROM tracks WHERE is_missing = 0 AND no_audio = 1"),
    }


# ============================================================================================================================== the tables


class Lent:
    """What the tracklists say of the songs that are on more than one album: for each album that has a tracklist that fits it, how much of it the library has (`state`), and for each song, the
    other albums that have it as a track (`albums_of`). Found when first asked for, once for the Albums table and the Songs table."""

    def __init__(self, conn: sqlite3.Connection) -> None:
        self.conn = conn
        self._states: dict[tuple[str, str], tracklistcache.Standing] | None = None
        self._songs: dict[int, list[str]] = {}

    def _load(self) -> dict[tuple[str, str], tracklistcache.Standing]:
        if self._states is None:
            self._states = {}
            kept = tracklistcache.found_keys(self.conn)  # (the albums that have a tracklist kept)
            index = None
            for artist, album, _songs in tracklistcache.library_albums(self.conn, 1):
                if tracklistcache.keys(artist, album) not in kept:
                    continue
                index = index or tracklistcache.others_index(self.conn)
                state = tracklistcache.standing(self.conn, artist, album, others=index)
                if state is None or not state.trusted:
                    continue
                self._states[(artist, album)] = state
                for row in state.outline.rows:
                    if row.also is not None:
                        self._songs.setdefault(row.also.id, []).append(album)
        return self._states

    def state(self, artist: str, album: str) -> tracklistcache.Standing | None:
        return self._load().get((artist, album))

    def albums_of(self, song_id: int) -> str | None:
        self._load()
        return "; ".join(sorted(set(self._songs.get(song_id, ())), key=str.casefold)) or None


def song_rows(conn: sqlite3.Connection, where: bool, lent: Lent | None = None) -> Iterator[list[Any]]:
    lent = lent or Lent(conn)
    cursor = conn.execute(
        "SELECT t.id, t.title, t.artist, t.album_artist, t.album, t.disc_number, t.track_number, t.year, t.genre, t.duration_seconds, t.format, t.bitrate, t.file_size, t.rating, t.favorite, "
        "t.date_added, t.file_path, t.no_audio, COALESCE(h.plays, 0) AS plays, h.last_played "
        f"FROM tracks t {PLAYS} WHERE t.is_missing = 0 "
        f"ORDER BY {ALBUM_ARTIST} COLLATE NOCASE, {ALBUM} COLLATE NOCASE, COALESCE(t.disc_number, 0), COALESCE(t.track_number, 0), COALESCE(t.title, '') COLLATE NOCASE, t.id"
    )
    for row in cursor:
        folder, name = _place(row["file_path"])
        line = [
            row["artist"] or None, row["album_artist"] or None, row["album"] or None, row["disc_number"] or None, row["track_number"] or None, row["title"] or None, row["year"] or None,
            row["genre"] or None, row["duration_seconds"] or None, (row["format"] or "").upper() or None, round(row["bitrate"] / 1000) if row["bitrate"] else None,
            megabytes(row["file_size"]), row["rating"] or None, "Yes" if row["favorite"] else None, row["plays"], moment(row["last_played"]), moment(row["date_added"]),
            NO_AUDIO if row["no_audio"] else "Yes", lent.albums_of(row["id"]),
        ]
        yield line + [folder, name] if where else line


def _genres(genres: list[str]) -> str | None:
    """The genres of an album, most songs first (the first spelling of one, whatever the case), at most three."""
    spellings: dict[str, str] = {}
    for genre in genres:
        spellings.setdefault(genre.casefold(), genre)
    ranked = Counter(genre.casefold() for genre in genres).most_common()
    ranked.sort(key=lambda item: (-item[1], item[0]))
    return ", ".join(spellings[key] for key, _ in ranked[:GENRES_SHOWN]) or None


def album_rows(conn: sqlite3.Connection, where: bool, lent: Lent | None = None) -> Iterator[list[Any]]:
    lent = lent or Lent(conn)  # (the albums that have a tracklist kept: how many songs they have on the whole, how many of those the library lacks, and how many it has on another album)
    cursor = conn.execute(
        f"SELECT {ALBUM_ARTIST} AS aa, {ALBUM} AS al, t.year, t.duration_seconds, t.file_size, t.format, t.genre, t.no_audio, t.date_added, t.file_path, COALESCE(h.plays, 0) AS plays, h.last_played "
        f"FROM tracks t {PLAYS} WHERE t.is_missing = 0 ORDER BY aa COLLATE NOCASE, aa, al COLLATE NOCASE, al, t.id"
    )
    for (artist, album), group in itertools.groupby(cursor, key=lambda row: (row["aa"], row["al"])):
        songs = list(group)
        years = [song["year"] for song in songs if song["year"]]
        folders = {_place(song["file_path"])[0] for song in songs}
        played = [song["last_played"] for song in songs if song["last_played"]]
        added = [moment(song["date_added"]) for song in songs]
        whole = lent.state(artist, album)
        line = [
            artist, album, min(years) if years else None, len(songs), whole.total if whole else None, whole.missing if whole else None, (whole.elsewhere or None) if whole else None,
            sum(1 for song in songs if song["no_audio"]) or None, sum(song["duration_seconds"] or 0 for song in songs) or None,
            megabytes(sum(song["file_size"] or 0 for song in songs)), ", ".join(sorted({song["format"].upper() for song in songs if song["format"]})) or None,
            _genres([song["genre"] for song in songs if song["genre"]]), sum(song["plays"] for song in songs), moment(max(played)) if played else None,
            max((day for day in added if day), default=None),
        ]
        yield line + [next(iter(folders)) if len(folders) == 1 else SEVERAL_FOLDERS] if where else line


def artist_rows(conn: sqlite3.Connection) -> Iterator[list[Any]]:
    cursor = conn.execute(
        f"SELECT aa, COUNT(DISTINCT al) AS albums, COUNT(*) AS songs, SUM(dur) AS dur, SUM(size) AS size, SUM(plays) AS plays, MAX(last) AS last, MIN(added) AS added FROM ("
        f"SELECT {ALBUM_ARTIST} AS aa, {ALBUM} AS al, t.duration_seconds AS dur, t.file_size AS size, COALESCE(h.plays, 0) AS plays, h.last_played AS last, t.date_added AS added "
        f"FROM tracks t {PLAYS} WHERE t.is_missing = 0) GROUP BY aa ORDER BY aa COLLATE NOCASE, aa"
    )
    for row in cursor:
        yield [row["aa"], row["albums"], row["songs"], row["dur"] or None, megabytes(row["size"]), row["plays"], moment(row["last"]), moment(row["added"])]


def tables(conn: sqlite3.Connection, where: bool = True) -> list[Table]:
    """The tables of the library, the albums first. With `where`, the albums and the songs say which folder their files are in, and the songs the name of the file."""
    figures = counts(conn)
    albums = ALBUM_COLUMNS + (WHERE_COLUMNS[:1] if where else ())
    songs = SONG_COLUMNS + (WHERE_COLUMNS if where else ())
    lent = Lent(conn)  # (found once, for whichever of the two tables is made first)
    return [
        Table("Albums", albums, figures["albums"], lambda: album_rows(conn, where, lent)),
        Table("Songs", songs, figures["songs"], lambda: song_rows(conn, where, lent)),
        Table("Artists", ARTIST_COLUMNS, figures["artists"], lambda: artist_rows(conn)),
    ]


# ============================================================================================================================== files


def file_name(kind: str, day: dt.date) -> str:
    """The name a download is saved as: music-library-2026-12-03.xlsx, music-library-albums-2026-12-03.csv."""
    middle = "" if kind == "workbook" else f"-{kind}"
    return f"music-library{middle}-{day.isoformat()}.{FILES[kind]}"


def length_text(seconds: float) -> str:
    whole = int(round(seconds))
    hours, rest = divmod(whole, 3600)
    minutes, secs = divmod(rest, 60)
    return f"{hours}:{minutes:02d}:{secs:02d}" if hours else f"{minutes}:{secs:02d}"


def csv_cell(column: Column, value: Any) -> str:
    """A value as the text of a CSV cell. Text that starts like a formula gets a ' in front (a lone + or = is a name, and stays as it is), so opening the file runs nothing."""
    if value is None:
        return ""
    if isinstance(value, (dt.date, dt.datetime)):
        return value.date().isoformat() if isinstance(value, dt.datetime) else value.isoformat()
    if column.kind == "length" and isinstance(value, (int, float)):
        return length_text(value)
    if column.kind == "decimal" and isinstance(value, (int, float)):
        return f"{value:.1f}"
    text = str(value)
    return "'" + text if len(text) > 1 and text[0] in FORMULA_STARTS else text


def write_csv(target: IO[bytes], table: Table) -> int:
    """Write a table as CSV (UTF-8 with the mark at the start that tells Excel so, and the lines that Excel ends with). Returns how many rows."""
    text = io.TextIOWrapper(target, encoding="utf-8-sig", newline="", write_through=True)
    try:
        writer = csv.writer(text)  # (its lines end as Excel's do: with a carriage return and a line feed)
        writer.writerow([column.title for column in table.columns])
        rows = 0
        for row in table.rows():
            writer.writerow([csv_cell(column, value) for column, value in zip(table.columns, row)])
            rows += 1
        text.flush()
    finally:
        text.detach()
    return rows


def write_workbook(target: str | Path | IO[bytes], conn: sqlite3.Connection, where: bool = True) -> list[xlsx.Written]:
    """The whole library as one Excel workbook: a sheet each for the albums, the songs and the artists."""
    return xlsx.write_workbook(target, [table.sheet() for table in tables(conn, where)])

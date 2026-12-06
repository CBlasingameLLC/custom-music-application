"""What the mixes know of every song (`recommend/facets.py`), read from the library and from what was asked of MusicBrainz, and what is still to ask.

The facets of a library are worked out once and kept while nothing they depend on has changed (the songs, their genres and years, the answers of MusicBrainz, the marks of the person): a shelf of mixes,
a mix and a song radio may each ask for them within a second, and a library of a hundred thousand songs is not read again for each.
"""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass, field
from datetime import date
from typing import Any

from musictoolkit.ingest import artistgenres, marks, originalyear
from musictoolkit.ingest import years as yearsmod
from musictoolkit.recommend import facets
from musictoolkit.recommend.planner import title_key

SONGS = "SELECT id, artist, album_artist, album, title, genre, year, duration_seconds FROM tracks WHERE is_missing = 0 AND no_audio = 0 ORDER BY id"
# What the facets depend on, as numbers that change when any of it does: the songs there are, and for each song (weighted by its id, so that two songs swapping genres is a change too) the year and the first
# letters and the length of its genre, artist and album, and when its file was last changed.
SIGNATURE = (
    "SELECT (SELECT COUNT(*) FROM tracks WHERE is_missing = 0 AND no_audio = 0) AS songs, (SELECT COALESCE(MAX(id), 0) FROM tracks) AS last_song, "
    "(SELECT COALESCE(SUM((id % 10007 + 1) * (COALESCE(year, 0) * 131 + LENGTH(COALESCE(genre, '')) * 31 + COALESCE(unicode(genre), 0) * 7 + COALESCE(unicode(substr(genre, 2, 1)), 0) * 3"
    "  + LENGTH(COALESCE(artist, '')) * 11 + LENGTH(COALESCE(album, '')) * 13 + COALESCE(unicode(artist), 0) + COALESCE(unicode(album), 0))), 0) FROM tracks "
    " WHERE is_missing = 0 AND no_audio = 0) AS tags, (SELECT COALESCE(SUM(file_mtime), 0) FROM tracks WHERE is_missing = 0 AND no_audio = 0) AS changed, "
    "(SELECT COUNT(*) || ':' || COALESCE(MAX(fetched_at), '') FROM artist_genres) AS artists, (SELECT COUNT(*) || ':' || COALESCE(MAX(fetched_at), '') FROM song_years) AS song_years, "
    "(SELECT COUNT(*) || ':' || COALESCE(SUM(id * 31 + LENGTH(key) * 5 + LENGTH(value) * 7 + COALESCE(unicode(value), 0) * 3), 0) || ':' || COALESCE(MAX(created_at), '') FROM marks) AS marks"
)
_kept: dict[str, tuple[tuple[Any, ...], facets.Index]] = {}
_asked: dict[str, tuple[tuple[Any, ...], "Plan"]] = {}


def _database(conn: sqlite3.Connection) -> str:
    """The file of the database, or "" for one that is in memory (which has no name to keep what was worked out under)."""
    row = conn.execute("PRAGMA database_list").fetchone()
    return str(row[2]) if row and row[2] else ""


def songs_of(conn: sqlite3.Connection) -> tuple[list[facets.Song], dict[int, float]]:
    """The songs of the library that can be played, and the length of each."""
    songs: list[facets.Song] = []
    lengths: dict[int, float] = {}
    for row in conn.execute(SONGS):
        songs.append(facets.Song(row["id"], row["artist"] or "", row["album_artist"] or "", row["album"] or "", row["title"] or "", row["genre"] or "", int(row["year"] or 0)))
        lengths[row["id"]] = float(row["duration_seconds"] or 0)
    return songs, lengths


def load(conn: sqlite3.Connection, overrides: dict[int, dict[str, Any]] | None = None) -> facets.Index:
    """Place every song of the library (see `recommend/facets.py`), with what a person said of its artist, album or song (see `ingest/marks.py`) above all of it."""
    last = yearsmod.last_year()
    songs, lengths = songs_of(conn)
    first_length: dict[tuple[str, str], float] = {}
    for song in songs:
        first_length.setdefault((song.artist_key, title_key(song.title)), lengths.get(song.id, 0.0))
    original: dict[tuple[str, str], int] = {}
    for key, recordings in originalyear.read_all(conn).items():
        year = originalyear.choose(recordings, first_length.get(key, 0.0), last)
        if year:
            original[key] = year
    said = overrides if overrides is not None else marks.overrides(conn, songs)
    return facets.build(songs, asked_artists=artistgenres.read_all(conn), original_years=original, overrides=said, last=last, title_key=title_key)


def index(conn: sqlite3.Connection) -> facets.Index:
    """`load`, kept while the songs and what was asked of MusicBrainz have not changed."""
    state = tuple(conn.execute(SIGNATURE).fetchone())
    where = _database(conn)
    held = _kept.get(where) if where else None
    if held is not None and held[0] == state:
        return held[1]
    found = load(conn)
    if where:
        _kept[where] = (state, found)
    return found


def forget() -> None:
    """For the tests, and for a change that the signature cannot see."""
    _kept.clear()
    _asked.clear()


@dataclass
class Plan:
    """What is still to ask of MusicBrainz so that more songs have a family and a decade."""

    artists: list[str] = field(default_factory=list)  # the artists, as the library names them, that have a song with no family
    songs: list[tuple[str, str]] = field(default_factory=list)  # (artist, title) of the songs with no year that can be right, or whose year may be that of a reissue

    @property
    def questions(self) -> int:
        return len(self.artists) + len(self.songs)


def plan(conn: sqlite3.Connection) -> Plan:
    """What is left to ask (`_plan`), kept while the songs and the answers have not changed, and for the day: what MusicBrainz had nothing for is asked again after a month, which no row says."""
    state = (tuple(conn.execute(SIGNATURE).fetchone()), date.today().toordinal())
    where = _database(conn)
    held = _asked.get(where) if where else None
    if held is not None and held[0] == state:
        return held[1]
    found = _plan(conn)
    if where:
        _asked[where] = (state, found)
    return found


def _plan(conn: sqlite3.Connection) -> Plan:
    """The artists with a song that no genre places and that were not asked about, and the songs that were not asked about whose year is not known or may be that of a reissue."""
    songs, _ = songs_of(conn)
    placed = index(conn)
    lacking = [song for song in songs if not placed.facets[song.id].family]
    old = [song for song in songs if not placed.facets[song.id].year or facets.is_reissue(song.album, song.title)]  # (a song with no title or no artist is left out by `unknown`)
    return Plan(
        artists=artistgenres.unknown((song.lead for song in lacking), artistgenres.answered(conn)),
        songs=originalyear.unknown(((song.lead, song.title) for song in old), originalyear.read_all(conn)),
    )


def status(conn: sqlite3.Connection) -> dict[str, Any]:
    """What the mixes can tell of the library today, what was asked of MusicBrainz for them, and what is left to ask."""
    todo = plan(conn)
    return {
        "coverage": index(conn).coverage(),
        "artists": {**artistgenres.summary(conn), "to_ask": len(todo.artists)},
        "songs": {**originalyear.summary(conn), "to_ask": len(todo.songs)},
    }

"""The tracklists that were found, kept (tables `tracklists`, `tracklist_tracks`, `track_order`): which albums of the library are to be asked about, what an album's tracklist is, how much of it the library has,
and where each song of the album is on it.

`ingest/tracklists.py` does the matching and needs nothing else; this is the part that reads and writes the library's database. An album is found again by its folded names (`keys`), so that the row of
"The Wall" is the album of "The Wall [Disc 1]" after the tags have been fixed, and of "the wall" before."""

from __future__ import annotations

import sqlite3
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from musictoolkit.ingest.tracklists import Found, Have, Outline, Track, Tracklist, outline
from musictoolkit.recommend.planner import album_key, artist_key

MIN_SONGS = 2  # an album of one song is mostly a song that lost its album (Fix albums joins those): there is no tracklist to look for
ASK_AGAIN_DAYS = 30  # an album that MusicBrainz had nothing for is asked about again after this long
UNKNOWN_ALBUM = "Unknown Album"

# (the two names of an album as the albums list has them, for grouping; and spelt as idx_tracks_album_key spells them, for finding the songs of one album)
ALBUM_ARTIST = "COALESCE(NULLIF(album_artist, ''), NULLIF(artist, ''), 'Unknown Artist')"
ALBUM = "COALESCE(NULLIF(album, ''), 'Unknown Album')"
ALBUM_ARTIST_FIND = "IFNULL(NULLIF(album_artist, ''), IFNULL(NULLIF(artist, ''), 'Unknown Artist'))"
ALBUM_FIND = "IFNULL(NULLIF(album, ''), 'Unknown Album')"


@dataclass
class Cached:
    status: str  # "found", or "none" (MusicBrainz was asked and had nothing that fits)
    fetched_at: str
    songs: int  # (how many songs the library had of the album then)
    tracklist: Tracklist | None


@dataclass
class Standing:
    """How much of an album the library has, by its tracklist."""

    have: int
    total: int
    outline: Outline
    songs: list[Have]
    cached: Cached

    @property
    def missing(self) -> int:
        return self.total - self.have

    @property
    def trusted(self) -> bool:
        """Does the tracklist hold enough of the songs of the library for it to be this album's? (If it holds only some, it is not used: not for the order, not for what is missing.)"""
        return self.outline.ordered


@dataclass(frozen=True)
class Incomplete:
    """An album that the library has in part."""

    artist: str
    album: str
    have: int
    total: int
    year: int | None

    @property
    def missing(self) -> int:
        return self.total - self.have


def keys(artist: str, album: str) -> tuple[str, str]:
    return artist_key(artist), album_key(album)


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


# ------------------------------------------------------------ the library's albums and their songs


def library_albums(conn: sqlite3.Connection, min_songs: int = MIN_SONGS) -> list[tuple[str, str, int]]:
    """The albums of the library that have at least this many songs (and are named), the biggest first: (album artist, album, songs)."""
    # (`aa` and `al`, and not `artist` and `album`: a name that a column has too means the column in a GROUP BY, which would count the songs of an album for each artist they are by and not for the album)
    rows = conn.execute(
        f"SELECT {ALBUM_ARTIST} AS aa, {ALBUM} AS al, COUNT(*) AS n FROM tracks WHERE is_missing = 0 GROUP BY aa, al HAVING n >= ? AND al <> ? "
        "ORDER BY n DESC, aa COLLATE NOCASE, al COLLATE NOCASE",
        (min_songs, UNKNOWN_ALBUM),
    ).fetchall()
    return [(row["aa"], row["al"], row["n"]) for row in rows]


def songs_of(conn: sqlite3.Connection, artist: str, album: str) -> list[Have]:
    """The songs of an album as the matching wants them (a song with no title is named by its file)."""
    rows = conn.execute(
        f"SELECT id, title, file_path, disc_number, track_number FROM tracks WHERE is_missing = 0 AND {ALBUM_ARTIST_FIND} = ? AND {ALBUM_FIND} = ? ORDER BY id", (artist, album)
    ).fetchall()
    return [Have(row["id"], (row["title"] or "").strip() or Path(row["file_path"]).stem, row["disc_number"] or 0, row["track_number"] or 0) for row in rows]


# ------------------------------------------------------------ what is kept


def read(conn: sqlite3.Connection, artist: str, album: str) -> Cached | None:
    """What is kept of an album (None: it was never asked about)."""
    a_key, b_key = keys(artist, album)
    row = conn.execute("SELECT * FROM tracklists WHERE artist_key = ? AND album_key = ?", (a_key, b_key)).fetchone()
    if row is None:
        return None
    if row["status"] != "found":
        return Cached(row["status"], row["fetched_at"], row["songs"], None)
    tracks = [
        Track(t["disc"], t["position"], t["title"], t["length_ms"], t["recording"])
        for t in conn.execute("SELECT * FROM tracklist_tracks WHERE tracklist_id = ? ORDER BY disc, position", (row["id"],)).fetchall()
    ]
    return Cached("found", row["fetched_at"], row["songs"], Tracklist(row["release_mbid"], row["group_mbid"], row["artist"], row["title"], row["year"], tracks))


def save(conn: sqlite3.Connection, artist: str, album: str, found: Found | None, songs: int, when: str | None = None) -> None:
    """Keep what was found of an album (or that nothing was), instead of what was kept before. The caller commits."""
    a_key, b_key = keys(artist, album)
    conn.execute("DELETE FROM tracklists WHERE artist_key = ? AND album_key = ?", (a_key, b_key))
    tracklist = found.tracklist if found else None
    cursor = conn.execute(
        "INSERT INTO tracklists (artist_key, album_key, artist, album, status, release_mbid, group_mbid, title, year, songs, fetched_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (
            a_key, b_key, artist, album, "found" if tracklist else "none", tracklist.release if tracklist else "", tracklist.group if tracklist else "",
            tracklist.title if tracklist else "", tracklist.year if tracklist else None, songs, when or now(),
        ),
    )
    if tracklist:
        conn.executemany(
            "INSERT OR REPLACE INTO tracklist_tracks (tracklist_id, disc, position, title, length_ms, recording) VALUES (?, ?, ?, ?, ?, ?)",
            [(cursor.lastrowid, t.disc, t.position, t.title, t.length_ms, t.recording) for t in tracklist.tracks],
        )


def forget(conn: sqlite3.Connection, artist: str, album: str) -> None:
    a_key, b_key = keys(artist, album)
    conn.execute("DELETE FROM tracklists WHERE artist_key = ? AND album_key = ?", (a_key, b_key))


def due(conn: sqlite3.Connection, albums: Iterable[tuple[str, str, int]], *, force: bool = False, at: datetime | None = None) -> list[tuple[str, str, int]]:
    """Of these albums, those to ask MusicBrainz about: never asked, or asked and answered "nothing" a month ago (all of them when `force`; a tracklist that was found is kept)."""
    at = at or datetime.now(timezone.utc)
    kept = {(row["artist_key"], row["album_key"]): (row["status"], row["fetched_at"]) for row in conn.execute("SELECT artist_key, album_key, status, fetched_at FROM tracklists").fetchall()}
    out = []
    for artist, album, n in albums:
        state = kept.get(keys(artist, album))
        if force or state is None:
            out.append((artist, album, n))
        elif state[0] == "none" and _older(state[1], at, timedelta(days=ASK_AGAIN_DAYS)):
            out.append((artist, album, n))
    return out


def _older(stamp: str, at: datetime, span: timedelta) -> bool:
    try:
        then = datetime.fromisoformat(stamp)
    except ValueError:
        return True
    if then.tzinfo is None:
        then = then.replace(tzinfo=timezone.utc)
    return at - then >= span


# ------------------------------------------------------------ how much of an album the library has, and in what order


def standing(conn: sqlite3.Connection, artist: str, album: str, songs: Sequence[Have] | None = None) -> Standing | None:
    """How much of an album the library has, by its kept tracklist (None: there is none)."""
    cached = read(conn, artist, album)
    if cached is None or cached.tracklist is None:
        return None
    have = list(songs) if songs is not None else songs_of(conn, artist, album)
    layout = outline(have, cached.tracklist)
    return Standing(layout.have, layout.total, layout, have, cached)


def arrange(conn: sqlite3.Connection, songs: Sequence[Have], layout: Outline | None) -> bool:
    """Put the songs of an album in the order of its tracklist (the disc and number each is on it), or take that order away when there is no tracklist for them, or it does not hold enough of them to
    be trusted. Says whether anything changed. The caller commits."""
    wanted: dict[int, tuple[int, int]] = {}
    if layout is not None and layout.ordered:
        wanted = {row.song: row.track.place for row in layout.rows if row.song is not None}
    ids = [song.id for song in songs]
    marks = ",".join("?" * len(ids))
    held = {row["track_id"]: (row["disc"], row["position"]) for row in conn.execute(f"SELECT track_id, disc, position FROM track_order WHERE track_id IN ({marks})", ids).fetchall()}
    if held == wanted:
        return False
    conn.execute(f"DELETE FROM track_order WHERE track_id IN ({marks})", ids)
    conn.executemany("INSERT INTO track_order (track_id, disc, position) VALUES (?, ?, ?)", [(song, disc, position) for song, (disc, position) in wanted.items()])
    return True


def found_keys(conn: sqlite3.Connection) -> set[tuple[str, str]]:
    """The folded names of the albums that have a tracklist kept."""
    return {(row["artist_key"], row["album_key"]) for row in conn.execute("SELECT artist_key, album_key FROM tracklists WHERE status = 'found'").fetchall()}


def progress(conn: sqlite3.Connection, albums: Iterable[tuple[str, str]]) -> dict[tuple[str, str], tuple[int, int]]:
    """For these albums (album artist, album), those that have a tracklist kept: how many of its tracks the library has and how many it has in all."""
    kept = found_keys(conn)
    out: dict[tuple[str, str], tuple[int, int]] = {}
    for artist, album in albums:
        if keys(artist, album) in kept and (state := standing(conn, artist, album)) is not None and state.trusted:
            out[(artist, album)] = (state.have, state.total)
    return out


def incomplete(conn: sqlite3.Connection) -> list[Incomplete]:
    """The albums that the library has only in part, by their tracklists: those that miss the most first."""
    kept = found_keys(conn)
    found = []
    for artist, album, _songs in library_albums(conn, 1):
        if keys(artist, album) not in kept:
            continue
        state = standing(conn, artist, album)
        if state is not None and state.trusted and state.missing > 0:
            found.append(Incomplete(artist, album, state.have, state.total, state.cached.tracklist.year if state.cached.tracklist else None))
    found.sort(key=lambda one: (-one.missing, one.artist.casefold(), one.album.casefold(), one.artist, one.album))
    return found


def rearrange(conn: sqlite3.Connection) -> int:
    """Put the songs of every album that has a tracklist kept in its order again, for songs came or went since (no network). Says for how many albums the order changed. The caller commits."""
    kept = found_keys(conn)
    changed = 0
    for artist, album, _songs in library_albums(conn, 1):
        if keys(artist, album) not in kept:
            continue
        state = standing(conn, artist, album)
        if state is not None and arrange(conn, state.songs, state.outline):
            changed += 1
    return changed


def summary(conn: sqlite3.Connection) -> dict[str, Any]:
    """How many albums the library has to ask about, and how many were asked, found and are incomplete."""
    albums = library_albums(conn)
    counts = {row["status"]: row["n"] for row in conn.execute("SELECT status, COUNT(*) AS n FROM tracklists GROUP BY status").fetchall()}
    last = conn.execute("SELECT MAX(fetched_at) AS last FROM tracklists").fetchone()["last"]
    return {"albums": len(albums), "found": counts.get("found", 0), "none": counts.get("none", 0), "due": len(due(conn, albums)), "last": last}

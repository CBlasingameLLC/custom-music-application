"""Files that cannot be played: the songs of the library whose file is only tags (an MP3 that is just an ID3 tag, or an empty file). Such a file has a place in every list and nothing to play, and
the only thing to do with it is to get the music again; so the way out is here: its files are moved to the trash, and its songs are forgotten.

Only files that are marked as having no audio, that are inside a library folder, and that have no audio in them *now* (the file is read again, so one that was filled in since is left alone) are
moved. They go to the trash (the Recycle Bin of a desktop, the trash of the drive of a server: `.Trash-<number>`, which *Add music* empties), never deleted for good, so that the way back is the
trash. A lyrics file with the name of the song goes with it (unless another song of the folder has that name); a folder that is then empty is tidied away."""

from __future__ import annotations

import logging
import sqlite3
from collections import defaultdict
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from musictoolkit.ingest import cleanup, moves, scanner

logger = logging.getLogger("musictoolkit")

ALBUM_ARTIST = "COALESCE(NULLIF(album_artist, ''), NULLIF(artist, ''), 'Unknown Artist')"  # (how the albums list names who an album is by, and what it is called)
ALBUM = "COALESCE(NULLIF(album, ''), 'Unknown Album')"
SHOWN_SONGS = 8  # how many files of an album the page lists
SHOWN_ERRORS = 20
Progress = Callable[[int, int], None]


@dataclass
class Album:
    artist: str
    album: str
    songs: int  # files with no audio
    total: int  # songs the library has of this album, with or without audio
    bytes: int
    ids: list[int]
    rows: list[dict[str, Any]]

    @property
    def whole(self) -> bool:
        """Is every song of this album a file with no audio? (Then the album cannot be played at all.)"""
        return self.songs >= self.total

    def to_dict(self) -> dict[str, Any]:
        return {
            "artist": self.artist, "album": self.album, "songs": self.songs, "total": self.total, "playable": self.total - self.songs, "whole": self.whole,
            "bytes": self.bytes, "ids": self.ids, "rows": self.rows[:SHOWN_SONGS],
        }


def albums(conn: sqlite3.Connection) -> list[Album]:
    """The albums that have files with no audio, with those files (the albums by artist, then by name)."""
    rows = conn.execute(
        f"SELECT id, file_path, title, track_number, COALESCE(file_size, 0) AS size, {ALBUM_ARTIST} AS artist, {ALBUM} AS album FROM tracks "
        "WHERE no_audio = 1 AND is_missing = 0 ORDER BY artist COLLATE NOCASE, album COLLATE NOCASE, COALESCE(disc_number, 0), COALESCE(track_number, 0), file_path"
    ).fetchall()
    held: dict[tuple[str, str], list[sqlite3.Row]] = defaultdict(list)
    for row in rows:
        held[(row["artist"], row["album"])].append(row)
    # (`aa` and `al`, and not `artist` and `album`: a name that a column has too means the column in a GROUP BY, which would count the songs of an album for each artist they are by and not for the album)
    totals = {
        (row["aa"], row["al"]): row["n"]
        for row in conn.execute(f"SELECT {ALBUM_ARTIST} AS aa, {ALBUM} AS al, COUNT(*) AS n FROM tracks WHERE is_missing = 0 GROUP BY aa, al")
        if (row["aa"], row["al"]) in held
    }
    found = []
    for (artist, album), members in held.items():
        found.append(Album(
            artist, album, len(members), totals.get((artist, album), len(members)), sum(row["size"] for row in members), [row["id"] for row in members],
            [{"id": row["id"], "title": row["title"] or Path(row["file_path"]).stem, "file": Path(row["file_path"]).name, "bytes": row["size"], "track": row["track_number"] or 0} for row in members],
        ))
    return found


def summary(conn: sqlite3.Connection) -> dict[str, int]:
    """How many files have no audio, in how many albums, and how much room they take."""
    row = conn.execute("SELECT COUNT(*) AS files, COALESCE(SUM(COALESCE(file_size, 0)), 0) AS bytes FROM tracks WHERE no_audio = 1 AND is_missing = 0").fetchone()
    count = conn.execute(f"SELECT COUNT(*) AS n FROM (SELECT 1 FROM tracks WHERE no_audio = 1 AND is_missing = 0 GROUP BY {ALBUM_ARTIST}, {ALBUM})").fetchone()["n"]
    return {"files": row["files"], "albums": count, "bytes": row["bytes"]}


@dataclass
class Result:
    moved: int = 0
    skipped: int = 0
    freed: int = 0  # bytes of the files that went to the trash
    tidied_folders: int = 0
    errors: list[dict[str, str]] = field(default_factory=list)
    errors_total: int = 0

    def skip(self, what: Path | str, why: str) -> None:
        self.skipped += 1
        self.errors_total += 1
        if len(self.errors) < SHOWN_ERRORS:
            self.errors.append({"file": Path(what).name if isinstance(what, Path) else str(what), "error": why})

    def to_dict(self) -> dict[str, Any]:
        return {"moved": self.moved, "skipped": self.skipped, "freed": self.freed, "tidied_folders": self.tidied_folders, "errors": self.errors, "errors_total": self.errors_total}


def trash(
    conn: sqlite3.Connection,
    track_ids: list[int],
    roots: list[Path],
    on_progress: Progress | None = None,
    check: Callable[[], None] | None = None,
    to_trash: Callable[[str], None] | None = None,
) -> Result:
    """Move the files of these songs to the trash and forget the songs. A song that is not a file with no audio (any more), a file outside the library folders, or one that cannot be moved is left
    alone, and told."""
    if to_trash is None:
        from send2trash import send2trash as to_trash  # noqa: PLC0415 - only needed here, and keeps start-up light
    result = Result()
    ids = list(dict.fromkeys(track_ids))
    folders: set[Path] = set()
    forgotten: list[int] = []
    try:
        for done, track_id in enumerate(ids):
            if check:
                check()
            if on_progress:
                on_progress(done, len(ids))
            row = conn.execute("SELECT id, file_path, no_audio, is_missing, COALESCE(file_size, 0) AS size FROM tracks WHERE id = ?", (track_id,)).fetchone()
            if row is None:
                result.skip("A song", "It is not in the library any more")
                continue
            path = Path(row["file_path"])
            if not row["no_audio"] or row["is_missing"]:
                result.skip(path, "That song is not a file with no audio any more")
                continue
            root = moves.root_of(path, roots)
            if root is None:
                result.skip(path, "Only files inside a library folder can be moved to the trash here")
                continue
            if not path.is_file():
                result.skip(path, "The file is not there any more (the next scan forgets it)")
                continue
            if not scanner.read_basic_tags(path)["no_audio"]:
                result.skip(path, "This file has audio in it now, so it was left alone")
                continue
            try:
                to_trash(str(path))
            except Exception as exc:  # send2trash raises OSError subclasses, but a desktop's trash can fail in other ways
                logger.warning("Could not move %s to the trash: %s", path, exc)
                result.skip(path, f"Could not move it to the trash ({exc})")
                continue
            for sidecar in moves.sidecars(path):  # after the song is gone, so a lyrics file that two songs share goes with the last of them
                try:
                    to_trash(str(sidecar))
                except Exception as exc:
                    logger.warning("Could not move %s to the trash: %s", sidecar, exc)
            folders.add(path.parent)
            forgotten.append(track_id)
            result.moved += 1
            result.freed += row["size"]
        if on_progress:
            on_progress(len(ids), len(ids))
    finally:
        cleanup.forget_tracks(conn, forgotten)
        for folder in sorted(folders):
            root = moves.root_of(folder, roots)
            if root is not None:
                result.tidied_folders += moves.prune_empty_folders(folder, root, allow_art=True)
    return result

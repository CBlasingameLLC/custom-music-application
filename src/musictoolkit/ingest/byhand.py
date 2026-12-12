"""Songs dealt with by hand, one at a time: a song taken out of the library (hidden, its file untouched, or its file moved to the trash) and a song moved to the album it belongs
to (its tags written as one undoable edit, and marked so that the fixes of albums leave it there).

- **Hidden** songs are kept by their path (`hidden_songs`): the song's row is marked missing, and a scan leaves the file out, as it does a file outside the library folders. Showing
  it again takes the row away and brings the song back if its file is there.
- **Placed** songs are kept by their number (`placed_songs`), with the album they were moved to and the tag edit that moved them: `albumfix.load` gives them to the fixes as songs
  that are not to be written, and undoing that edit takes the mark away.
- **To the trash**: the file (and the files beside it that belong to it: lyrics, a cue sheet) goes to the system's trash, which is the way back, and the song is forgotten.
"""

from __future__ import annotations

import json
import logging
import sqlite3
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from musictoolkit.ingest import cleanup, moves

logger = logging.getLogger("musictoolkit")


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _label(row: sqlite3.Row) -> str:
    title = (row["title"] or "").strip() or Path(row["file_path"]).name
    artist = (row["artist"] or row["album_artist"] or "").strip()
    return f"{title} - {artist}" if artist else title


def _rows(conn: sqlite3.Connection, ids: Iterable[int]) -> list[sqlite3.Row]:
    wanted = list(dict.fromkeys(int(i) for i in ids))
    found = {
        row["id"]: row
        for row in conn.execute(
            "SELECT id, file_path, title, artist, album_artist, album, file_size FROM tracks WHERE is_missing = 0 AND id IN (SELECT value FROM json_each(?))",
            (json.dumps(wanted),),
        )
    }
    return [found[i] for i in wanted if i in found]


# ------------------------------------------------------------------------------------------------------------------------------ hidden


def hide(conn: sqlite3.Connection, ids: Iterable[int]) -> int:
    """Take these songs out of the library and keep them out; their files are not touched. Returns how many were taken out."""
    now = _now()
    hidden = 0
    for row in _rows(conn, ids):
        conn.execute("INSERT OR REPLACE INTO hidden_songs (file_path, label, hidden_at) VALUES (?, ?, ?)", (row["file_path"], _label(row), now))
        conn.execute("UPDATE tracks SET is_missing = 1 WHERE id = ?", (row["id"],))
        hidden += 1
    conn.commit()
    return hidden


def hidden_paths(conn: sqlite3.Connection) -> set[str]:
    return {row["file_path"] for row in conn.execute("SELECT file_path FROM hidden_songs")}


def list_hidden(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    return [
        {"path": row["file_path"], "label": row["label"], "hidden_at": row["hidden_at"], "there": Path(row["file_path"]).is_file()}
        for row in conn.execute("SELECT file_path, label, hidden_at FROM hidden_songs ORDER BY hidden_at DESC, label")
    ]


def show(conn: sqlite3.Connection, path: str) -> bool:
    """Show a hidden song again: it is back in the library at once when its file is there (and its row is), and the next scan finds it otherwise. False if it was not hidden."""
    if conn.execute("DELETE FROM hidden_songs WHERE file_path = ?", (path,)).rowcount == 0:
        return False
    if Path(path).is_file():
        conn.execute("UPDATE tracks SET is_missing = 0 WHERE file_path = ?", (path,))
    conn.commit()
    return True


def unhide_path(conn: sqlite3.Connection, path: str) -> None:
    """A file a person opened by name is wanted: it is not hidden any more (no commit: the caller stores the song)."""
    conn.execute("DELETE FROM hidden_songs WHERE file_path = ?", (path,))


# ------------------------------------------------------------------------------------------------------------------------------ placed


def place(conn: sqlite3.Connection, ids: Iterable[int], album: str, album_artist: str, batch_id: str | None) -> int:
    """Mark these songs as moved by hand to this album (the fixes of albums leave them alone). Returns how many were marked."""
    now = _now()
    placed = 0
    for row in _rows(conn, ids):
        conn.execute(
            "INSERT OR REPLACE INTO placed_songs (track_id, label, album, album_artist, batch_id, placed_at) VALUES (?, ?, ?, ?, ?, ?)",
            (row["id"], _label(row), album, album_artist, batch_id, now),
        )
        placed += 1
    conn.commit()
    return placed


def placed_ids(conn: sqlite3.Connection) -> set[int]:
    return {row["track_id"] for row in conn.execute("SELECT track_id FROM placed_songs")}


def list_placed(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    return [
        {"track_id": row["track_id"], "label": row["label"], "album": row["album"], "album_artist": row["album_artist"], "placed_at": row["placed_at"]}
        for row in conn.execute(
            "SELECT p.track_id, p.label, p.album, p.album_artist, p.placed_at FROM placed_songs p JOIN tracks t ON t.id = p.track_id WHERE t.is_missing = 0 ORDER BY p.placed_at DESC, p.label"
        )
    ]


def unplace(conn: sqlite3.Connection, track_id: int) -> bool:
    """Let the fixes of albums change this song again. False if it was not marked."""
    gone = conn.execute("DELETE FROM placed_songs WHERE track_id = ?", (track_id,)).rowcount > 0
    conn.commit()
    return gone


def unplace_batch(conn: sqlite3.Connection, batch_id: str) -> int:
    """The tag edit that moved these songs was undone: they are where they were, and not placed by hand any more."""
    gone = conn.execute("DELETE FROM placed_songs WHERE batch_id = ?", (batch_id,)).rowcount
    conn.commit()
    return gone


# ------------------------------------------------------------------------------------------------------------------------------ to the trash


@dataclass
class Trashed:
    moved: int = 0
    freed: int = 0
    left: list[dict[str, str]] = field(default_factory=list)  # what was left alone, and why

    def to_dict(self) -> dict[str, Any]:
        return {"moved": self.moved, "freed": self.freed, "left": self.left}


def trash(
    conn: sqlite3.Connection,
    ids: Iterable[int],
    roots: list[Path],
    to_trash: Callable[[str], None] | None = None,
    check: Callable[[], None] | None = None,
) -> Trashed:
    """Move the files of these songs to the system's trash and forget the songs. Only files inside a library folder are moved; a file that is not there, or that cannot be
    moved, is left and told."""
    if to_trash is None:
        from send2trash import send2trash as to_trash  # noqa: PLC0415 - only needed here
    result = Trashed()
    forgotten: list[int] = []
    try:
        for row in _rows(conn, ids):
            if check:
                check()
            path = Path(row["file_path"])
            if moves.root_of(path, roots) is None:
                result.left.append({"song": _label(row), "why": "Only songs inside a library folder can be moved to the trash here"})
                continue
            if not path.is_file():
                result.left.append({"song": _label(row), "why": "The file is not there any more (the next scan forgets it)"})
                continue
            try:
                to_trash(str(path))
            except Exception as exc:  # send2trash raises OSError subclasses, but a desktop's trash can fail in other ways
                logger.warning("Could not move %s to the trash: %s", path, exc)
                result.left.append({"song": _label(row), "why": f"Could not move it to the trash ({exc})"})
                continue
            for sidecar in moves.sidecars(path):
                try:
                    to_trash(str(sidecar))
                except Exception as exc:
                    logger.warning("Could not move %s to the trash: %s", sidecar, exc)
            forgotten.append(row["id"])
            result.moved += 1
            result.freed += row["file_size"] or 0
    finally:
        cleanup.forget_tracks(conn, forgotten)
    return result

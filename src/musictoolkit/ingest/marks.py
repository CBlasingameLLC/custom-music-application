"""What a person says is wrong with an artist, an album or a song, and what is right.

The mixes work out what a song is (its kind of music, its decade) from tags that are often missing or wrong and from what MusicBrainz answered (see recommend/facets.py). A person who knows better
says so here: this artist is rock, this album came out in 1998, this song is of no decade. What is said is **above all of it**, and the most particular word wins: a song's over its album's over
its artist's. Nothing is written to a file: a mark is what the program knows, and it can be taken back.

- `family`: one of the kinds of music (`genres.KEYS`), or `none` (leave it out of the mixes of a kind of music).
- `year`: a year that can be right (`years.released`), or `none` (leave it out of the mixes of a decade).
"""

from __future__ import annotations

import sqlite3
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

from musictoolkit.ingest import names as artistnames
from musictoolkit.ingest import years as yearsmod
from musictoolkit.recommend import genres
from musictoolkit.recommend.planner import artist_key, edition_key

KINDS = ("artist", "album", "song")
FIELDS = ("family", "year")
NONE = "none"
MAX_LABEL = 300


@dataclass(frozen=True)
class Mark:
    id: int
    kind: str
    key: str
    label: str
    field: str
    value: str
    created_at: str

    def to_dict(self) -> dict[str, Any]:
        return {"id": self.id, "kind": self.kind, "key": self.key, "label": self.label, "field": self.field, "value": self.value, "created_at": self.created_at}

    @property
    def said(self) -> Any:
        """What the mark says, as the facets take it: a family's key, a year as a number, or `none`."""
        return int(self.value) if self.field == "year" and self.value != NONE else self.value


def artist_subject(name: str) -> tuple[str, str]:
    """The key of an artist as the library files it (the one before its guests, folded) and how it is called."""
    lead = artistnames.primary(str(name or ""))  # (already tidy: no space at the ends or doubled)
    return artist_key(lead), lead


def album_key_of(credit: str, album: str) -> str:
    """The key of an album: whose it is, a bar, and its name with its edition kept ("Graduation" and "Graduation (Deluxe Edition)" are two albums)."""
    return f"{artist_key(artistnames.primary(str(credit or '')))}|{edition_key(album)}"


def album_subject(credit: str, album: str) -> tuple[str, str]:
    lead = artistnames.primary(str(credit or ""))
    return album_key_of(credit, album), f"{lead}: {' '.join(str(album or '').split())}"


def clean(field: str, value: object, last: int | None = None) -> str | None:
    """The value as it is kept, or None when it is not one that the field can have."""
    text = str(value if value is not None else "").strip().lower()
    if field == "family":
        return text if text == NONE or text in genres.KEYS else None
    if field == "year":
        if text == NONE:
            return NONE
        try:
            number = int(text)
        except ValueError:
            return None
        return str(number) if yearsmod.released(number, last or yearsmod.last_year()) else None
    return None


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def save(conn: sqlite3.Connection, kind: str, key: str, label: str, field: str, value: object) -> Mark:
    """Say what is right about an artist, an album or a song (the same thing said again replaces what was said). Raises ValueError for what cannot be marked."""
    if kind not in KINDS:
        raise ValueError(f"kind must be one of {', '.join(KINDS)}")
    if field not in FIELDS:
        raise ValueError(f"field must be one of {', '.join(FIELDS)}")
    if not str(key or "").strip("| "):
        raise ValueError("there is nothing to mark")
    kept = clean(field, value)
    if kept is None:
        raise ValueError("that is not a kind of music" if field == "family" else "that is not a year that can be right")
    name = " ".join(str(label or "").split())[:MAX_LABEL] or str(key)
    conn.execute(
        """
        INSERT INTO marks (kind, key, label, field, value, created_at) VALUES (?, ?, ?, ?, ?, ?)
        ON CONFLICT(kind, key, field) DO UPDATE SET label = excluded.label, value = excluded.value, created_at = excluded.created_at
        """,
        (kind, str(key), name, field, kept, _now()),
    )
    row = conn.execute("SELECT * FROM marks WHERE kind = ? AND key = ? AND field = ?", (kind, str(key), field)).fetchone()
    return _mark(row)


def remove(conn: sqlite3.Connection, mark_id: int) -> bool:
    return conn.execute("DELETE FROM marks WHERE id = ?", (int(mark_id),)).rowcount > 0


def _mark(row: sqlite3.Row) -> Mark:
    return Mark(row["id"], row["kind"], row["key"], row["label"], row["field"], row["value"], row["created_at"])


def read_all(conn: sqlite3.Connection) -> list[Mark]:
    """Every mark, the newest first."""
    return [_mark(row) for row in conn.execute("SELECT * FROM marks ORDER BY created_at DESC, id DESC")]


def overrides(conn: sqlite3.Connection, songs: Iterable[Any]) -> dict[int, dict[str, Any]]:
    """For each song that a mark reaches, what the marks say of it ({"family": ..., "year": ...}): its artist's, then its album's, then its own, the last of them winning. `songs` are what
    recommend/facets.py takes (id, artist, album_artist, album)."""
    marks = read_all(conn)
    if not marks:
        return {}
    said: dict[str, dict[str, dict[str, Any]]] = {kind: {} for kind in KINDS}
    for mark in reversed(marks):  # (the older first: the order does not matter, a field is said once for a subject)
        said[mark.kind].setdefault(mark.key, {})[mark.field] = mark.said
    found: dict[int, dict[str, Any]] = {}
    for song in songs:
        merged: dict[str, Any] = {}
        merged.update(said["artist"].get(artist_key(song.lead), {}))
        merged.update(said["album"].get(album_key_of(song.album_artist or song.artist, song.album), {}))
        merged.update(said["song"].get(str(song.id), {}))
        if merged:
            found[song.id] = merged
    return found


def summary(conn: sqlite3.Connection) -> dict[str, int]:
    """How many marks there are of each kind and field."""
    counts = {f"{row['kind']}_{row['field']}": row["n"] for row in conn.execute("SELECT kind, field, COUNT(*) AS n FROM marks GROUP BY kind, field")}
    return {"marks": sum(counts.values()), **{f"{kind}_{field}": counts.get(f"{kind}_{field}", 0) for kind in KINDS for field in FIELDS}}

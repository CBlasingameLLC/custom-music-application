"""The kind of music of an artist, from the tags that people gave it at MusicBrainz.

A third of a library may be by artists none of whose songs has a genre, so that a mix of a kind of music has nothing to put them in. MusicBrainz knows the artist: its tags ("hip hop", "alternative rock",
"seen live", "american") are what people gave it, with how many gave each. What is asked, and what is kept:

- **The question**: the artist before the guests, one a second (the client keeps to that). The artist that answers is the one whose name is the same (case, accents and punctuation aside) and that
  MusicBrainz is at least 90 percent sure of; the first of those is the one. Another artist with a like name is not the artist.
- **What is kept** (table `artist_genres`) is the facts, the tags as given, and not the family that they say: `genres.family_of_tags` works that out when it is wanted, so a better rule can work it out
  again without asking again. An artist that MusicBrainz has none of is `none`, and is asked about again after a month.
- Nothing is written to a song: the family is what the mixes use for the songs of the artist that have no genre of their own.
"""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Iterable, Mapping
from datetime import datetime, timedelta, timezone
from typing import Any, Protocol

from musictoolkit.ingest import names as artistnames
from musictoolkit.recommend import genres
from musictoolkit.recommend.planner import artist_key

ASK_AGAIN_DAYS = 30  # an artist that MusicBrainz had nothing for is asked about again after this long
MIN_SCORE = 90  # percent of sure that MusicBrainz must be that an artist is the one that was asked for


class Client(Protocol):
    """What `look_up` asks of MusicBrainz (`integrations/musicbrainz_client.py`'s `Lookup` has it)."""

    def search_artists(self, name: str) -> list[dict]: ...


def lead_of(name: str) -> str:
    """The artist a song is asked for by: the one before its guests."""
    return artistnames.primary(name)


def key_of(name: str) -> str:
    return artist_key(lead_of(name))


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _int(value: Any) -> int:
    try:
        return int(str(value).strip())
    except (TypeError, ValueError):
        return 0


def look_up(client: Client, artist: str) -> list[tuple[str, int]] | None:
    """The tags of the artist at MusicBrainz as (name, how many gave it), or None when MusicBrainz has no artist of that name. An artist with no tags is an empty list."""
    wanted = key_of(artist)
    if not wanted:
        return None
    for found in client.search_artists(lead_of(artist)):
        if _int(found.get("ext:score")) < MIN_SCORE or artist_key(str(found.get("name") or "")) != wanted:
            continue
        return [(str(tag.get("name") or ""), _int(tag.get("count"))) for tag in found.get("tag-list") or [] if tag.get("name")]
    return None


# ------------------------------------------------------------ what was asked, kept


def save(conn: sqlite3.Connection, artist: str, tags: Iterable[tuple[str, int]] | None, when: str | None = None) -> None:
    kept = [[name, count] for name, count in tags] if tags is not None else []
    conn.execute(
        """
        INSERT INTO artist_genres (artist_key, artist, status, tags, fetched_at) VALUES (?, ?, ?, ?, ?)
        ON CONFLICT(artist_key) DO UPDATE SET artist = excluded.artist, status = excluded.status, tags = excluded.tags, fetched_at = excluded.fetched_at
        """,
        (key_of(artist), lead_of(artist), "none" if tags is None else "found", json.dumps(kept, separators=(",", ":")), when or now()),
    )


def _older(stamp: str, at: datetime, span: timedelta) -> bool:
    try:
        then = datetime.fromisoformat(stamp)
    except ValueError:
        return True
    if then.tzinfo is None:
        then = then.replace(tzinfo=timezone.utc)
    return at - then >= span


def read_all(conn: sqlite3.Connection, at: datetime | None = None) -> dict[str, str]:
    """The family that MusicBrainz's tags say for each artist that was asked about and has one, by the artist's key (an artist whose tags say none is not in it)."""
    return {key: family for key, (family, _) in answered(conn, at).items() if family}


def answered(conn: sqlite3.Connection, at: datetime | None = None) -> dict[str, tuple[str, str]]:
    """Each artist that was asked about and does not need to be again: {key: (family or "", status)}. One that MusicBrainz had nothing for a month ago or more is not in it."""
    stamp = at or datetime.now(timezone.utc)
    held: dict[str, tuple[str, str]] = {}
    for row in conn.execute("SELECT artist_key, status, tags, fetched_at FROM artist_genres"):
        if row["status"] == "none" and _older(row["fetched_at"], stamp, timedelta(days=ASK_AGAIN_DAYS)):
            continue
        family = ""
        if row["status"] == "found":
            try:
                tags = [(str(name), _int(count)) for name, count in json.loads(row["tags"])]
            except (ValueError, TypeError):
                continue  # (what cannot be read is asked again)
            family = genres.family_of_tags(tags)
        held[row["artist_key"]] = (family, row["status"])
    return held


def forget(conn: sqlite3.Connection, artist: str) -> None:
    conn.execute("DELETE FROM artist_genres WHERE artist_key = ?", (key_of(artist),))


def summary(conn: sqlite3.Connection) -> dict[str, int]:
    """How many artists were asked about, how many of them have a family now, and how many MusicBrainz knows no tag of."""
    held = answered(conn)
    with_family = sum(1 for family, _ in held.values() if family)
    return {"asked": len(held), "found": with_family, "none": len(held) - with_family}


def unknown(artists: Iterable[str], held: Mapping[str, tuple[str, str]]) -> list[str]:
    """Of these artists (each as the library names it), those that were not asked about, each once however it is spelled: the first spelling."""
    chosen: dict[str, str] = {}
    for name in artists:
        key = key_of(name)
        if key and key not in held and key not in chosen:
            chosen[key] = lead_of(name)
    return list(chosen.values())

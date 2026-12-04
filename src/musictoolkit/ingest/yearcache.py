"""The years that MusicBrainz gave for albums, kept (table `album_years`), and the question put to it.

`ingest/years.py` decides what the songs of an album should have and needs nothing else; this is the part that reads and writes the library's database and asks MusicBrainz. An album is found
again by its folded names (`keys`: the same as the tracklists use), so that the row of "Dirt" is the album of "Dirt (2022 Remaster)" and of "dirt"."""

from __future__ import annotations

import sqlite3
from collections.abc import Iterable, Mapping
from datetime import datetime, timedelta, timezone
from typing import Any, Protocol

from musictoolkit.ingest.tracklists import group_value, query_for, rank_groups
from musictoolkit.ingest.years import Asked, plausible, year_of
from musictoolkit.recommend.planner import album_key, artist_key

ASK_AGAIN_DAYS = 30  # an album that MusicBrainz had nothing for is asked about again after this long


class Client(Protocol):
    """What `look_up` asks of MusicBrainz (`integrations/musicbrainz_client.py`'s `Lookup` has it)."""

    def search_groups(self, query: str) -> list[dict]: ...


def keys(artist: str, album: str) -> tuple[str, str]:
    return artist_key(artist), album_key(album)


def unique(albums: Iterable[tuple[str, str]]) -> list[tuple[str, str]]:
    """The albums ((Album artist, Album) of each), each once however its songs spell it: the first time it is named is where it stands, the last spelling is the one that is kept."""
    return list({keys(artist, album): (artist, album) for artist, album in albums}.values())


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def look_up(client: Client, artist: str, album: str, last: int) -> tuple[int | None, str]:
    """The year of the first release of the album, and the id of its release group at MusicBrainz: ask for the release groups of that name by that artist and take the best of those whose name is the
    album's own (not one that is only like it) and that have a date that can be right. (None, "") when there is none."""
    ranked = rank_groups(client.search_groups(query_for(artist, album)), artist, album)
    for group in ranked:
        value = group_value(group, artist, album)
        if value is None or not value[0]:  # (the first number is 1 for a name that is the album's own)
            break
        year = year_of(group.get("first-release-date"))
        if plausible(year, last):
            return year, str(group.get("id") or "")
    return None, ""


def save(conn: sqlite3.Connection, artist: str, album: str, year: int | None, group_mbid: str = "", when: str | None = None) -> None:
    artist_part, album_part = keys(artist, album)
    conn.execute(
        """
        INSERT INTO album_years (artist_key, album_key, artist, album, status, year, group_mbid, fetched_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(artist_key, album_key) DO UPDATE SET artist = excluded.artist, album = excluded.album, status = excluded.status, year = excluded.year,
            group_mbid = excluded.group_mbid, fetched_at = excluded.fetched_at
        """,
        (artist_part, album_part, artist, album, "found" if year else "none", year or None, group_mbid if year else "", when or now()),
    )


def read_all(conn: sqlite3.Connection, at: datetime | None = None) -> dict[tuple[str, str], Asked]:
    """What MusicBrainz said of every album that was asked about, by the albums' keys. An album that it had nothing for a month ago or more is not in it: it is asked about again."""
    stamp = at or datetime.now(timezone.utc)
    held: dict[tuple[str, str], Asked] = {}
    for row in conn.execute("SELECT artist_key, album_key, status, year, fetched_at FROM album_years"):
        if row["status"] == "none" and _older(row["fetched_at"], stamp, timedelta(days=ASK_AGAIN_DAYS)):
            continue
        held[(row["artist_key"], row["album_key"])] = Asked(row["year"] if row["status"] == "found" else None)
    return held


def _older(stamp: str, at: datetime, span: timedelta) -> bool:
    try:
        then = datetime.fromisoformat(stamp)
    except ValueError:
        return True
    if then.tzinfo is None:
        then = then.replace(tzinfo=timezone.utc)
    return at - then >= span


def forget(conn: sqlite3.Connection, artist: str, album: str) -> None:
    artist_part, album_part = keys(artist, album)
    conn.execute("DELETE FROM album_years WHERE artist_key = ? AND album_key = ?", (artist_part, album_part))


def summary(conn: sqlite3.Connection) -> dict[str, Any]:
    row = conn.execute("SELECT COUNT(*) AS asked, COALESCE(SUM(status = 'found'), 0) AS found FROM album_years").fetchone()
    return {"asked": row["asked"], "found": row["found"], "none": row["asked"] - row["found"]}


def known(held: Mapping[tuple[str, str], Asked], artist: str, album: str) -> Asked | None:
    return held.get(keys(artist, album))

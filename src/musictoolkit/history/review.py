"""Year in review: one calendar year of listening, told as a handful of headline facts.

Built on the Stats figures for `year:YYYY` (the same plays, the same time zone rules), plus what a review needs and the
Stats screen does not: how the year compares with the one before, the share the top artist took, the first song of
the year, and the year's most played songs that are still in the library, ready to be kept as a playlist.
"""

from __future__ import annotations

import sqlite3
from datetime import datetime, timedelta, timezone
from typing import Any

from musictoolkit.history import stats

REVIEW_TOP = 5  # artists and songs shown on the page
DISCOVERIES_SHOWN = 5
PLAYLIST_SIZE = stats.MAX_LIMIT  # songs in "Your Top Songs YYYY": the most the Stats figures rank (50)
FIRST_YEAR, LAST_YEAR = 1970, stats.LAST_CALENDAR_YEAR


def playlist_name(year: int) -> str:
    return f"Your Top Songs {year}"


def _minutes_between(conn: sqlite3.Connection, start: int, end: int) -> int:
    row = conn.execute(
        "SELECT COALESCE(SUM(COALESCE(ms_played, 0)), 0) AS ms FROM play_history WHERE played_at_epoch >= ? AND played_at_epoch < ?", (start, end)
    ).fetchone()
    return round(row["ms"] / 60000)


def _change(now_minutes: int, before_minutes: int) -> dict[str, int] | None:
    """How this year's listening time compares with the year before, or None when there is nothing to compare."""
    if before_minutes <= 0:
        return None
    return {"previous_minutes": before_minutes, "percent": round((now_minutes - before_minutes) * 100 / before_minutes)}


def _busiest(counts: list[int]) -> int:
    """The index of the largest count (the first, on a tie). A year with a review has a play, so one count is above 0."""
    return counts.index(max(counts))


def _first_song(conn: sqlite3.Connection, start: int, end: int, offset: int) -> dict[str, Any] | None:
    row = conn.execute(
        f"SELECT title, artist, at, track_id FROM ({stats.NAMED_PLAYS}) WHERE title IS NOT NULL ORDER BY at, title LIMIT 1",
        {"off": offset * 60, "start": start, "end": end},
    ).fetchone()
    return None if row is None else {"title": row["title"], "artist": row["artist"], "played_at": row["at"], "track_id": row["track_id"]}


def _in_library(conn: sqlite3.Connection, ids: list[int]) -> list[int]:
    """The ids, in their order and without repeats, of songs that are in the library and can be played."""
    ordered = list(dict.fromkeys(i for i in ids if i is not None))
    if not ordered:
        return []
    marks = ",".join("?" * len(ordered))
    present = {r["id"] for r in conn.execute(f"SELECT id FROM tracks WHERE is_missing = 0 AND no_audio = 0 AND id IN ({marks})", ordered)}
    return [i for i in ordered if i in present]


def review(conn: sqlite3.Connection, year: int, offset_minutes: int = 0, now: datetime | None = None) -> dict[str, Any] | None:
    """The year's review, or None when the year has no plays."""
    if not FIRST_YEAR <= int(year) <= LAST_YEAR:
        raise stats.BadRange(f"the year must be between {FIRST_YEAR} and {LAST_YEAR}")
    offset = stats.clamp_offset(offset_minutes)
    data = stats.overview(conn, f"year:{int(year)}", offset, PLAYLIST_SIZE, now)
    if data["empty"]:
        return None
    totals = data["totals"]
    zone = timezone(timedelta(minutes=offset))
    today = (now or datetime.now(timezone.utc)).astimezone(zone)
    before_start = int(datetime(int(year) - 1, 1, 1, tzinfo=zone).timestamp()) if year > FIRST_YEAR else data["start"]
    top_artist = data["top_artists"][0] if data["top_artists"] else None
    busiest_month = max(data["by_month"], key=lambda m: (m["plays"], m["minutes"])) if data["by_month"] else None
    return {
        "year": int(year),
        "in_progress": today.year == int(year),
        "offset_minutes": offset,
        "totals": totals,
        "change": _change(totals["minutes"], _minutes_between(conn, before_start, data["start"])),
        "top_artist": None if top_artist is None else {**top_artist, "share": round(top_artist["plays"] * 100 / totals["plays"])},
        "top_artists": data["top_artists"][:REVIEW_TOP],
        "top_tracks": data["top_tracks"][:REVIEW_TOP],
        "top_genre": data["top_genres"][0] if data["top_genres"] else None,
        "busiest_month": busiest_month,
        "busiest_weekday": _busiest(data["by_weekday"]),  # Monday is 0
        "favourite_hour": _busiest(data["by_hour"]),
        "streak": data["streak"],
        "discoveries": {"count": data["discoveries"]["count"], "items": data["discoveries"]["items"][:DISCOVERIES_SHOWN]},
        "first_song": _first_song(conn, data["start"], data["end"], offset),
        "playlist": {"name": playlist_name(int(year)), "track_ids": _in_library(conn, [t["track_id"] for t in data["top_tracks"]])},
    }

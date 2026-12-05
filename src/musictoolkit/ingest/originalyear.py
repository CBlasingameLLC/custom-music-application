"""The year a song first came out, from the releases that MusicBrainz knows it on.

The year in a tag is the year of the release the file came from: a collection (the year of the collection), a remaster (the year of the remaster), a single that a store sold (any year, or 1970 when the
program that made the file did not know). A mix of one decade needs the year the song came out. MusicBrainz lists every release a recording is on, with its date, and the first of the official ones is
that year. What is asked, and what is kept:

- **The question** is the one that `realalbum` asks (the artist before the guests, the title without what only says which version it is), and one recording is the song by the same rules: its title is
  the song's own, one of the artists it is credited to is the song's artist, MusicBrainz is at least 90 percent sure, and when both lengths are known they are within six seconds (a live take is
  another recording, and so is the version of a radio edit).
- **Which release dates count**: every *official* release of those recordings, whatever it is (an album, a single, a collection, a soundtrack): the first of them is when the song was out. A
  bootleg, a promotion and a release that has no date do not count.
- **What is kept** (table `song_years`) is the facts, each recording's length and the dates of its official releases, so that the choice can be made again by a better rule without asking again. A
  song with no recording that fits is `none`, and is asked again after a month.
- Nothing is written to a song: the year is what the mixes use for the decade of a song whose own year cannot be right.
"""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Iterable, Mapping
from datetime import datetime, timedelta, timezone
from typing import Any

from musictoolkit.ingest import names as artistnames
from musictoolkit.ingest import years as yearsmod
from musictoolkit.ingest.albumnames import tidy
from musictoolkit.ingest.realalbum import LENGTH_SLACK, MIN_SCORE, Client, credited, keys
from musictoolkit.recommend.planner import artist_keys, song_name, title_key

ASK_AGAIN_DAYS = 30  # a song that MusicBrainz had nothing for is asked about again after this long
EPOCH_DATE = "1970-01-01"  # a release that has this date was most likely given no date: it is no year
UNOFFICIAL = {"bootleg", "promotion", "pseudo-release", "withdrawn", "cancelled"}  # the status of a release that is not the song coming out


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _int(value: Any) -> int:
    try:
        return int(str(value).strip())
    except (TypeError, ValueError):
        return 0


def recordings_from(recordings: Iterable[Mapping[str, Any]], artist: str, title: str) -> list[dict[str, Any]]:
    """The recordings of the answer that are the song, each with its length and the dates of its official releases (one that has no date to give is left out)."""
    wanted = title_key(title)
    artists = set(artist_keys(artist))
    found: list[dict[str, Any]] = []
    for recording in recordings:
        credit = tidy(recording.get("artist-credit-phrase"))
        if _int(recording.get("ext:score")) < MIN_SCORE or title_key(recording.get("title")) != wanted or not artists & credited(credit):
            continue
        dates = []
        for release in recording.get("release-list") or []:
            status = str(release.get("status") or "").casefold()
            date = str(release.get("date") or "").strip()
            if status in UNOFFICIAL or yearsmod.year_of(date) is None:
                continue
            dates.append(date)
        if dates:
            found.append({"id": str(recording.get("id") or ""), "ms": _int(recording.get("length")), "dates": sorted(set(dates))})
    return found


def look_up(client: Client, artist: str, title: str) -> list[dict[str, Any]]:
    """Ask MusicBrainz for the recordings of the song and keep the ones that are it, with the dates of their releases. Empty when it has none."""
    return recordings_from(client.search_recordings(artist, song_name(title)), artist, title)


def choose(recordings: Iterable[Mapping[str, Any]], length: float, last: int) -> int | None:
    """The year the song first came out: the earliest year of an official release of a recording that is the song (about the length of the file, when both are known) that can be right.
    None when there is no such year."""
    best: int | None = None
    for recording in recordings:
        ms = _int(recording.get("ms"))
        if length > 0 and ms > 0 and abs(ms / 1000 - length) > LENGTH_SLACK:
            continue
        for date in recording.get("dates") or []:
            if str(date).startswith(EPOCH_DATE):  # (the clock's time 0, typed in where no date was known)
                continue
            year = yearsmod.year_of(date)
            if year is not None and yearsmod.released(year, last) and (best is None or year < best):
                best = year
    return best


# ------------------------------------------------------------ what was asked, kept


def save(conn: sqlite3.Connection, artist: str, title: str, recordings: list[dict[str, Any]], when: str | None = None) -> None:
    artist_part, title_part = keys(artist, title)
    conn.execute(
        """
        INSERT INTO song_years (artist_key, title_key, artist, title, status, recordings, fetched_at) VALUES (?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(artist_key, title_key) DO UPDATE SET artist = excluded.artist, title = excluded.title, status = excluded.status, recordings = excluded.recordings,
            fetched_at = excluded.fetched_at
        """,
        (artist_part, title_part, artist, title, "found" if recordings else "none", json.dumps(recordings, separators=(",", ":")), when or now()),
    )


def _older(stamp: str, at: datetime, span: timedelta) -> bool:
    try:
        then = datetime.fromisoformat(stamp)
    except ValueError:
        return True
    if then.tzinfo is None:
        then = then.replace(tzinfo=timezone.utc)
    return at - then >= span


def read_all(conn: sqlite3.Connection, at: datetime | None = None) -> dict[tuple[str, str], list[dict[str, Any]]]:
    """What MusicBrainz said of every song that was asked about, by the songs' keys: the recordings that are the song (none for a song it had nothing for). A song that it had nothing for a month
    ago or more is not in it: it is asked about again."""
    stamp = at or datetime.now(timezone.utc)
    held: dict[tuple[str, str], list[dict[str, Any]]] = {}
    for row in conn.execute("SELECT artist_key, title_key, status, recordings, fetched_at FROM song_years"):
        if row["status"] == "none" and _older(row["fetched_at"], stamp, timedelta(days=ASK_AGAIN_DAYS)):
            continue
        try:
            recordings = json.loads(row["recordings"]) if row["status"] == "found" else []
        except ValueError:
            continue  # (what cannot be read is asked again)
        held[(row["artist_key"], row["title_key"])] = recordings if isinstance(recordings, list) else []
    return held


def forget(conn: sqlite3.Connection, artist: str, title: str) -> None:
    artist_part, title_part = keys(artist, title)
    conn.execute("DELETE FROM song_years WHERE artist_key = ? AND title_key = ?", (artist_part, title_part))


def summary(conn: sqlite3.Connection) -> dict[str, int]:
    row = conn.execute("SELECT COUNT(*) AS asked, COALESCE(SUM(status = 'found'), 0) AS found FROM song_years").fetchone()
    return {"asked": row["asked"], "found": row["found"], "none": row["asked"] - row["found"]}


def unknown(songs: Iterable[tuple[str, str]], held: Mapping[tuple[str, str], Any]) -> list[tuple[str, str]]:
    """Of these songs ((artist, title) of each), those that were not asked about, each once however its songs spell it: the first spelling, with the artist before its guests."""
    chosen: dict[tuple[str, str], tuple[str, str]] = {}
    for artist, title in songs:
        key = keys(artist, title)
        if key[0] and key[1] and key not in held and key not in chosen:
            chosen[key] = (artistnames.primary(artist), title)
    return list(chosen.values())

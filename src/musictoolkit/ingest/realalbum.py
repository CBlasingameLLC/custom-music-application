"""The real album of a song that has lost its own, from MusicBrainz.

A song whose Album is empty, or only repeats its own title, has lost its album: a single from a store, a download from a video site. The listening history names the album of the songs that
were played (albumnames); MusicBrainz knows the albums of the rest. What is asked, and what is chosen from the answer:

- **The question**: the artist before the guests and the title without what only says which version it is (a "(feat. …)", "- Remastered 2011"), as the recordings of MusicBrainz are searched.
  One question for each song, one a second; the answer is kept (`song_albums`) so that the same song is not asked about again, and an empty answer is asked again after a month.
- **Which recordings are the song**: the title is the song's own (case, accents, punctuation, a bracketed version aside), one of the artists of its credit (or of a pair of artists, "A & B",
  that it is credited to; not a guest) is the song's artist, and MusicBrainz is at least 90 percent sure of it. When the length of the file and the length of the recording are both known, they are within six seconds of each other: a radio edit and a
  live take are not the song that is in the file.
- **Which release is its album**: an **official** release whose release group is an **Album** or an **EP**, with no other type than a mixtape (not a single, a compilation, a live album,
  a soundtrack, a remix album, a demo), and not by Various Artists. Of those the **earliest**: the first album the song was on; a later one is a reissue or a collection (of two released on one day, the
  plain edition and not the deluxe one). The album is never one that only repeats the song's title (that tells nothing).
- **What it gives the song**: the album, the year (when it can be right), the disc (when it is after the first) and the number of the song on it. The artist of the album is the one the songs of the album are filed
  under (albumfix): MusicBrainz is asked what the album is, not who the person files it under. Nothing is guessed: a song MusicBrainz has no such album for is left as it is.

What is kept of each answer is the facts (the releases that qualify, with their dates and numbers), not the choice, so that the choice can be made again by a better rule without asking again.
"""

from __future__ import annotations

import json
import re
import sqlite3
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any, Protocol

from musictoolkit.ingest import names as artistnames
from musictoolkit.ingest import years as yearsmod
from musictoolkit.ingest.albumnames import Name, lost, only_repeats, tidy
from musictoolkit.recommend.planner import NOT_AN_ARTIST, artist_key, artist_keys, is_expansion, song_name, title_key

ASK_AGAIN_DAYS = 30  # a song that MusicBrainz had no album for is asked about again after this long
MIN_SCORE = 90  # percent of sure that MusicBrainz must be that a recording is the one that was asked for
LENGTH_SLACK = 6.0  # seconds that the length of a file and of a recording may differ by
ALBUM_TYPES = {"album": 0, "ep": 1}  # the primary types of a release group that are an album of a song, the commonest first
KEPT_OTHER = {"mixtape/street"}  # the only other type that does not stop a release group from being an album (many artists release mixtapes, not albums)
_NUMBER = re.compile(r"^\s*(\d{1,4})\b")
_PAIR = re.compile(r"\s*(?:&|\+|\band\b|\bx\b|\bvs\b\.?)\s*", re.IGNORECASE)  # (what joins the two artists of a pair)


class Client(Protocol):
    """What `look_up` asks of MusicBrainz (`integrations/musicbrainz_client.py`'s `Lookup` has it)."""

    def search_recordings(self, artist: str, title: str) -> list[dict]: ...


@dataclass
class Asked:
    """What MusicBrainz said of a song when it was asked: the recordings that are the song, each with its length and the releases that qualify as its album. Empty: nothing fits."""

    candidates: list[dict[str, Any]] = field(default_factory=list)


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def lead_of(song: Any) -> str:
    """The artist a song is asked for by: the one before its guests, of its Album artist and without one its Artist."""
    return artistnames.primary(song.album_artist or song.artist)


def keys(artist: str, title: str) -> tuple[str, str]:
    return artist_key(artistnames.primary(artist)), title_key(title)


def _int(value: Any) -> int:
    try:
        return int(str(value).strip())
    except (TypeError, ValueError):
        return 0


def _release(release: Mapping[str, Any]) -> dict[str, Any] | None:
    """One release of a recording as it is kept, or None when it is not an album of the song (see the top)."""
    if str(release.get("status") or "").casefold() != "official":
        return None
    group = release.get("release-group") or {}
    primary = str(group.get("primary-type") or group.get("type") or "").casefold()
    other = [str(kind).casefold() for kind in group.get("secondary-type-list") or []]
    if primary not in ALBUM_TYPES or any(kind not in KEPT_OTHER for kind in other):
        return None
    by = tidy(release.get("artist-credit-phrase"))
    if by and artist_key(by) in NOT_AN_ARTIST:
        return None  # (a compilation of many artists is not the album of the song)
    medium = next(iter(release.get("medium-list") or []), {})
    track = next(iter(medium.get("track-list") or []), {})
    number = _NUMBER.match(str(track.get("number") or ""))
    return {
        "id": str(release.get("id") or ""), "album": tidy(release.get("title")), "by": by, "date": str(release.get("date") or ""), "kind": primary, "other": other,
        "disc": _int(medium.get("position")), "track": int(number.group(1)) if number else 0,
    }


def credited(credit: str) -> set[str]:
    """The artists a recording is credited to, as the library knows an artist: the credit as one name, the artist before its guests, and each of a pair joined with an "&", "+", "and", "x" or
    "vs" ("Jay-Z & Kanye West" is the song of each of them). A guest is not one ("feat.", "with", a comma, a slash): that is the song of another artist, that this one sings on."""
    before = artistnames.primary(credit)
    keys = set(artist_keys(credit)) | {artist_key(part) for part in _PAIR.split(before)}
    return {key for key in keys if key and key not in NOT_AN_ARTIST}


def candidates_from(recordings: Iterable[Mapping[str, Any]], artist: str, title: str) -> list[dict[str, Any]]:
    """The recordings of the answer that are the song (see the top), each with the releases of it that are an album."""
    wanted = title_key(title)
    artists = set(artist_keys(artist))
    found: list[dict[str, Any]] = []
    for recording in recordings:
        credit = tidy(recording.get("artist-credit-phrase"))
        if _int(recording.get("ext:score")) < MIN_SCORE or title_key(recording.get("title")) != wanted or not artists & credited(credit):
            continue
        releases = [kept for kept in (_release(release) for release in recording.get("release-list") or []) if kept is not None]
        if releases:
            found.append({"id": str(recording.get("id") or ""), "ms": _int(recording.get("length")), "credit": credit, "releases": releases})
    return found


def look_up(client: Client, artist: str, title: str) -> list[dict[str, Any]]:
    """Ask MusicBrainz for the recordings of the song and keep the ones that are it, with their albums. Empty when it has none."""
    return candidates_from(client.search_recordings(artist, song_name(title)), artist, title)


def _when(date_text: str) -> tuple[int, int, int]:
    """(year, month, day) of a release date as MusicBrainz writes it ("1993-04-06", "1993-04", "1993"); what is missing is the end of the year, so that a dated release sorts before it."""
    parts = [_int(part) for part in date_text.split("-")[:3]]
    return (parts[0] if parts else 0, parts[1] if len(parts) > 1 and parts[1] else 12, parts[2] if len(parts) > 2 and parts[2] else 31)


def choose(candidates: Iterable[Mapping[str, Any]], title: str, length: float, last: int) -> Name | None:
    """The album of a song among what MusicBrainz said: the earliest official album or EP of the recordings that are the song (those that are about its length). A release with no date that can
    be right comes after every release that has one. None when there is no album that says more than the title does."""
    best: tuple[tuple[Any, ...], Mapping[str, Any], Mapping[str, Any]] | None = None
    for recording in candidates:
        ms = _int(recording.get("ms"))
        if length > 0 and ms > 0 and abs(ms / 1000 - length) > LENGTH_SLACK:
            continue
        for release in recording.get("releases") or []:
            album = tidy(release.get("album"))
            if not album or only_repeats(album, title):
                continue
            year, month, day = _when(str(release.get("date") or ""))
            dated = yearsmod.plausible(year, last)
            rank = (not dated, year if dated else 0, month, day, is_expansion(album), ALBUM_TYPES.get(str(release.get("kind")), 9), len(release.get("other") or []), str(release.get("id") or ""))
            if best is None or rank < best[0]:
                best = (rank, recording, release)
    if best is None:
        return None
    _, recording, release = best
    year = _when(str(release.get("date") or ""))[0]
    return Name(
        album=tidy(release["album"]), plays=0, source="musicbrainz", year=year if yearsmod.plausible(year, last) else 0, track=_int(release.get("track")), disc=_int(release.get("disc")),
    )


def propose(songs: Iterable[Any], taken: Mapping[int, Any], held: Mapping[tuple[str, str], Asked], last: int) -> tuple[dict[int, Name], list[tuple[str, str]]]:
    """For each song that has lost its album and that the history names none for (`taken`), the album MusicBrainz gives it ({song id: Name}); and the songs that it was never asked about, as
    (artist, title) of each, once however the songs spell them. A song that cannot be written to is neither: nothing would come of it."""
    named: dict[int, Name] = {}
    to_ask: dict[tuple[str, str], tuple[str, str]] = {}
    for song in lost(songs):
        if song.id in taken or not getattr(song, "writable", True):
            continue
        artist = lead_of(song)
        key = keys(artist, song.title)
        if key[0] in NOT_AN_ARTIST:
            continue  # (no artist, or none that one can ask for: "" is one of those; the title says something, `lost` sees to that)
        asked = held.get(key)
        if asked is None:
            to_ask.setdefault(key, (artist, song.title))
            continue
        name = choose(asked.candidates, song.title, float(getattr(song, "length", 0.0) or 0.0), last)
        if name is not None:
            named[song.id] = name
    return named, list(to_ask.values())


# ------------------------------------------------------------ what was asked, kept


def save(conn: sqlite3.Connection, artist: str, title: str, candidates: list[dict[str, Any]], when: str | None = None) -> None:
    artist_part, title_part = keys(artist, title)
    conn.execute(
        """
        INSERT INTO song_albums (artist_key, title_key, artist, title, status, candidates, fetched_at) VALUES (?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(artist_key, title_key) DO UPDATE SET artist = excluded.artist, title = excluded.title, status = excluded.status, candidates = excluded.candidates,
            fetched_at = excluded.fetched_at
        """,
        (artist_part, title_part, artist, title, "found" if candidates else "none", json.dumps(candidates, separators=(",", ":")), when or now()),
    )


def read_all(conn: sqlite3.Connection, at: datetime | None = None) -> dict[tuple[str, str], Asked]:
    """What MusicBrainz said of every song that was asked about, by the songs' keys. A song that it had nothing for a month ago or more is not in it: it is asked about again."""
    stamp = at or datetime.now(timezone.utc)
    held: dict[tuple[str, str], Asked] = {}
    for row in conn.execute("SELECT artist_key, title_key, status, candidates, fetched_at FROM song_albums"):
        if row["status"] == "none" and _older(row["fetched_at"], stamp, timedelta(days=ASK_AGAIN_DAYS)):
            continue
        try:
            candidates = json.loads(row["candidates"]) if row["status"] == "found" else []
        except ValueError:
            continue  # (what cannot be read is asked again)
        held[(row["artist_key"], row["title_key"])] = Asked(candidates if isinstance(candidates, list) else [])
    return held


def _older(stamp: str, at: datetime, span: timedelta) -> bool:
    try:
        then = datetime.fromisoformat(stamp)
    except ValueError:
        return True
    if then.tzinfo is None:
        then = then.replace(tzinfo=timezone.utc)
    return at - then >= span


def forget(conn: sqlite3.Connection, artist: str, title: str) -> None:
    artist_part, title_part = keys(artist, title)
    conn.execute("DELETE FROM song_albums WHERE artist_key = ? AND title_key = ?", (artist_part, title_part))


def summary(conn: sqlite3.Connection) -> dict[str, int]:
    row = conn.execute("SELECT COUNT(*) AS asked, COALESCE(SUM(status = 'found'), 0) AS found FROM song_albums").fetchone()
    return {"asked": row["asked"], "found": row["found"], "none": row["asked"] - row["found"]}


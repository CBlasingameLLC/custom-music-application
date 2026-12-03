"""The Auto-DJ: an endless queue of songs from your library, each with the reason it was chosen.

It asks the listening history and never a model, and every reason it gives is something it counted:

* **What goes with what is playing.** The last few songs of the queue steer the next ones: songs you played within twenty minutes of them in earlier sittings, songs of the
  same genre and years, and what you play a lot (the song, and the artist).
* **The slider** (Familiar, Mixed, New to you) is the share of three kinds of song. *Familiar*: played, and not that long ago. *Rediscover*: played, but not for 180 days or
  more. *New*: never played. The queue keeps to the shares from one top-up to the next, whatever the size of the top-up.
* **Time of day.** A song that is mostly played around this hour of the day (on the listener's clock) weighs more.
* **Skips.** A song left inside ten seconds is passed over for three days and weighs less for weeks; its artist weighs a little less for the rest of the sitting.
* **Never** the same artist twice in a row, no more than a third of any thirty songs from one artist, and no song twice inside sixty songs. A library too small to keep the
  last two loosens them, and the answer says so.

The same ask against the same history gives the same songs: nothing here is random but the seed the caller sends.

With `sets` on (what the app asks for) the queue is not one song at a time but a programme of short sets, each with an idea that is named and counted (see `djsets`): a run of an album in its own order, more of
one artist, a few years, a genre, what was played together, what has not been heard for months, what was just added. The rules above hold for the songs of every set (the same artist twice in a row is the
point of a set of one artist's, and nothing else).
"""

from __future__ import annotations

import math
import sqlite3
import zlib
from collections import Counter, deque
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any

DAY = 86400
KINDS = ("familiar", "rediscover", "new")
UNKNOWN_ALBUM, UNKNOWN_ARTIST = "Unknown Album", "Unknown Artist"  # (what the library calls an album that has no name, and an artist that has none)

# The slider: the share of each kind at Familiar (0), Mixed (0.5) and New to you (1), and the straight line between them.
SHARE_STOPS = ((0.0, (0.75, 0.20, 0.05)), (0.5, (0.50, 0.25, 0.25)), (1.0, (0.15, 0.25, 0.60)))
QUOTA_WINDOW = 20  # how many of the last songs the DJ added count towards the shares: few enough that a moved slider is heard within a song or two, many enough that any twenty keep to it

FORGOTTEN_DAYS = 180  # a song not played for this long is one to rediscover
REPEAT_WINDOW = 60  # a song does not come again inside this many songs
ARTIST_WINDOW = 30  # in any run of this many songs...
ARTIST_SHARE = 3  # ...no artist has more than a third of them
SEED_WEIGHTS = (1.0, 0.6, 0.35)  # how much each of the last songs steers what comes next, the last song most
SEEDS = len(SEED_WEIGHTS)  # (so many songs steer)
CO_LISTEN_SECONDS = 20 * 60  # songs played this close to a seed belong to its sitting
CO_LISTEN_PLAYS = 300  # the seed's most recent plays that are looked at
CO_LISTEN_SONGS = 300  # the songs most often played with it that are kept
SHORTLIST = 400  # songs read for each kind before they are scored
MIN_COUNT, MAX_COUNT = 1, 30

SKIP_HIDE_DAYS = 3  # a song left inside ten seconds is not offered again for this long
SKIP_HALF_LIFE_DAYS = 14  # and weighs less for longer, by half every this many days
SKIP_LOOKBACK_DAYS = 60
SKIP_KEEP_DAYS = 400
SITTING_HOURS = 3  # skips this recent count against their artist
HARD_SKIP_MS = 10_000  # left inside this: a full skip
SOFT_SKIP_MS = 30_000  # left inside this: half a skip; after it, the song was given its chance and nothing is written down
DUPLICATE_SKIP_SECONDS = 5  # a second skip of the same song this soon is the same skip

# What each thing is worth to a song's score. These are judgment, not measurement: they are printed on the Settings card, and tests keep each one in play.
W_TOGETHER = 4.0  # at most: for the song most often played with the seeds
W_GENRE = 2.0
W_ERA = 1.0
W_ARTIST = 1.5  # at most: for the artist played most
W_SONG = 1.5  # at most: for the song played most
W_FAVORITE = 1.0
W_TIME = 1.0  # at most
W_FRESH = 1.0  # at most: a song just added, never played
PENALTY_SKIP = 2.0
PENALTY_SITTING = 0.6  # per skip of the same artist in this sitting
PENALTY_SITTING_MAX = 1.8
JITTER = 0.4  # how far a seeded draw may move a song from where its score puts it
STRENGTH_KIND = {"familiar": 0.0, "rediscover": 3.0, "new": 3.0}  # what a kind's own reason is worth when the reasons are put in order: more than anything but a strong "played together"
SONG_REASON_BIAS = 0.2  # of two reasons that count the same, the one about this song is said before the one about its artist
TIME_WINDOW = 1  # hours either side of now
TIME_MIN_PLAYS = 5  # a song needs this many plays before its hours mean anything
TIME_MIN_LIFT = 1.6  # and its plays must be this much more at this hour than plays in general

RELAXED = ("artist_share", "repeat_window", "repeat")  # what a library too small for the rules gives up, in this order
REMEMBERED_MAX = 8
_held: dict[tuple, tuple[tuple, Any]] = {}


def shares(mix: float) -> tuple[float, float, float]:
    """The share of familiar, rediscovered and new songs for a slider position from 0 (Familiar) to 1 (New to you)."""
    mix = min(max(float(mix), 0.0), 1.0)
    (x0, a), (x1, b), (x2, c) = SHARE_STOPS
    low, high, t = (a, b, (mix - x0) / (x1 - x0)) if mix <= x1 else (b, c, (mix - x1) / (x2 - x1))
    return tuple(l + (h - l) * t for l, h in zip(low, high))  # type: ignore[return-value]


@dataclass(frozen=True)
class Ask:
    now: datetime
    count: int = 10
    mix: float = 0.5
    recent: tuple[int, ...] = ()  # songs played this sitting, the last one last
    queued: tuple[int, ...] = ()  # songs already waiting to be played, in order: not to be offered again, and the artists to spread
    kinds: tuple[str, ...] = ()  # the kind of each of the last songs the DJ added, oldest first: the shares carry on from them
    seed: int = 0
    offset_minutes: int = 0  # the listener's clock: minutes east of UTC
    sets: bool = False  # play in sets (`djsets`) and not one song at a time
    tail: tuple[tuple[str, str], ...] = ()  # the set (its type and its theme) each of the last songs the DJ added was in, oldest first: what the next sets are not to repeat


@dataclass
class Pick:
    track_id: int
    kind: str
    why: str
    reasons: list[str]
    score: float
    set: dict[str, Any] | None = None  # the set it is in: its type, its theme, its name, which of how many it is, and what was counted for the whole set (None: chosen on its own)
    own: str = ""  # what was counted for this song alone (the first of its reasons that is not about the set it is in)


@dataclass
class Answer:
    picks: list[Pick] = field(default_factory=list)
    relaxed: list[str] = field(default_factory=list)  # the rules a library too small for them had to loosen


@dataclass
class Song:
    """A song that could be played next, with everything its score and its reasons are made from."""

    id: int
    kind: str
    title: str
    artist: str
    genre: str
    year: int | None
    favorite: bool
    rating: int
    added: datetime | None
    plays: int
    last_played: int | None
    key: str  # the artist, as the history compares artists
    album: str = ""
    album_artist: str = ""  # (these two as the library names the album: the album artist or else the artist, and the album or else Unknown Album)
    artist_plays: int = 0  # how often the artist was played, over every song of theirs in the library
    together: float = 0.0  # weighted: how much it was played with the songs that steer
    together_n: int = 0
    together_seed: str = ""
    best_year: int | None = None  # for a song to rediscover: the year it was played most, and how often
    best_year_n: int = 0
    hours: list[int] | None = None
    score: float = 0.0
    parts: dict[str, float] = field(default_factory=dict)
    reasons: list[tuple[float, str]] = field(default_factory=list)


@dataclass
class Profile:
    artist_plays: dict[str, int]
    artist_raw: dict[str, str]
    top_artists: list[str]
    max_artist_plays: int
    max_song_plays: int
    hours: list[int]
    artist_last: dict[str, int] = field(default_factory=dict)  # when each artist was last played (seconds since the epoch)


# ------------------------------------------------------------------------------------------------- reading the history


def artist_key(artist: str | None, album_artist: str | None = None) -> str:
    return (artist or album_artist or "").strip().lower()


def _held_read(conn: sqlite3.Connection, what: tuple, read: Any) -> Any:
    """`read()`'s answer for this database, kept until the history or the library changes."""
    file = conn.execute("PRAGMA database_list").fetchone()[2]
    if not file:
        return read()
    mark = tuple(conn.execute(
        "SELECT (SELECT COUNT(*) FROM play_history), (SELECT COALESCE(MAX(id), 0) FROM play_history), (SELECT COUNT(*) FROM tracks), "
        "(SELECT COALESCE(MAX(id), 0) FROM tracks), (SELECT COALESCE(SUM(is_missing), 0) FROM tracks), (SELECT COALESCE(SUM(plays), 0) FROM track_plays)"
    ).fetchone())
    key = (file, *what)
    kept = _held.get(key)
    if kept and kept[0] == mark:
        return kept[1]
    value = read()
    while len(_held) >= REMEMBERED_MAX:
        _held.pop(next(iter(_held)))
    _held[key] = (mark, value)
    return value


def _profile(conn: sqlite3.Connection, offset_minutes: int) -> Profile:
    def read() -> Profile:
        artist_plays: Counter[str] = Counter()
        raw: dict[str, str] = {}
        max_song = 1
        last: dict[str, int] = {}
        for row in conn.execute("SELECT t.artist, t.album_artist, h.plays, h.last_played FROM tracks t JOIN track_plays h ON h.track_id = t.id WHERE t.is_missing = 0"):
            key = artist_key(row["artist"], row["album_artist"])
            if not key:
                continue
            artist_plays[key] += row["plays"]
            raw.setdefault(key, (row["artist"] or row["album_artist"]).strip())
            max_song = max(max_song, row["plays"])
            if row["last_played"] is not None:
                last[key] = max(last.get(key, 0), row["last_played"])
        hours = [0] * 24
        for row in conn.execute(
            "SELECT ((played_at_epoch + ?) / 3600) % 24 AS hour, COUNT(*) AS n FROM play_history WHERE track_id IS NOT NULL GROUP BY hour", (offset_minutes * 60,)
        ):
            hours[row["hour"]] = row["n"]
        top = [raw[key] for key, _ in artist_plays.most_common(40)]
        return Profile(dict(artist_plays), raw, top, max(artist_plays.values(), default=1), max_song, hours, last)

    return _held_read(conn, ("profile", offset_minutes), read)


def _library_size(conn: sqlite3.Connection) -> int:
    return conn.execute("SELECT COUNT(*) FROM tracks WHERE is_missing = 0 AND no_audio = 0").fetchone()[0]


def _chunks(ids: list[int], size: int = 400) -> list[list[int]]:
    return [ids[i:i + size] for i in range(0, len(ids), size)]


def _parse_added(text: str | None) -> datetime | None:
    if not text:
        return None
    try:
        return datetime.fromisoformat(str(text).replace(" ", "T")[:19]).replace(tzinfo=timezone.utc)
    except ValueError:
        return None


def _text_time(moment: datetime) -> str:
    return moment.strftime("%Y-%m-%d %H:%M:%S")


KIND_WHERE = {
    "new": "COALESCE(h.plays, 0) = 0",
    "familiar": "h.plays > 0 AND h.last_played >= :forgotten",
    "rediscover": "h.plays > 0 AND h.last_played < :forgotten",
}
SONG_COLUMNS = (
    "t.id, t.title, t.artist, t.album_artist, t.album, t.genre, t.year, t.favorite, COALESCE(t.rating, 0) AS rating, t.date_added, "
    "COALESCE(h.plays, 0) AS plays, h.last_played"
)


def _song(row: sqlite3.Row, now_epoch: int) -> Song:
    plays, last = row["plays"], row["last_played"]
    kind = "new" if not plays else ("rediscover" if last is not None and last < now_epoch - FORGOTTEN_DAYS * DAY else "familiar")
    return Song(
        row["id"], kind, (row["title"] or "").strip(), (row["artist"] or row["album_artist"] or "").strip(), (row["genre"] or "").strip(),
        row["year"] or None, bool(row["favorite"]), row["rating"] or 0, _parse_added(row["date_added"]), plays, last, artist_key(row["artist"], row["album_artist"]),
        row["album"] or UNKNOWN_ALBUM, row["album_artist"] or row["artist"] or UNKNOWN_ARTIST,
    )


def _shortlist(conn: sqlite3.Connection, kind: str, now: datetime, seeds: list[sqlite3.Row], profile: Profile, salt: int) -> list[Song]:
    """The best few hundred songs of one kind by what the database can say cheaply (genre, years, artist, plays, favorites, how new): not read into Python one by one for a large library."""
    now_epoch = int(now.timestamp())
    params: dict[str, Any] = {"forgotten": now_epoch - FORGOTTEN_DAYS * DAY, "now": _text_time(now), "salt": salt, "limit": SHORTLIST}
    genres = sorted({(s["genre"] or "").strip() for s in seeds if (s["genre"] or "").strip()})
    for i, genre in enumerate(genres):
        params[f"g{i}"] = genre
    for i, artist in enumerate(profile.top_artists):
        params[f"a{i}"] = artist
    year = next((s["year"] for s in seeds if s["year"]), None)
    if year:
        params["year"] = year
    genre_hit = f"LOWER(TRIM(COALESCE(t.genre, ''))) IN ({', '.join(f'LOWER(TRIM(:g{i}))' for i in range(len(genres)))})" if genres else "0"
    artist_hit = (f"LOWER(TRIM(COALESCE(NULLIF(t.artist, ''), t.album_artist, ''))) IN ({', '.join(f'LOWER(TRIM(:a{i}))' for i in range(len(profile.top_artists)))})"
                  if profile.top_artists else "0")
    year_hit = "CASE WHEN t.year IS NULL THEN 0 WHEN ABS(:year - t.year) <= 3 THEN 1 ELSE 0 END" if year else "0"
    sql = (
        f"SELECT {SONG_COLUMNS} FROM tracks t LEFT JOIN track_plays h ON h.track_id = t.id "
        f"WHERE t.is_missing = 0 AND t.no_audio = 0 AND {KIND_WHERE[kind]} "
        f"ORDER BY (CASE WHEN {genre_hit} THEN 2 ELSE 0 END + CASE WHEN {artist_hit} THEN 2 ELSE 0 END + {year_hit} "
        "+ CASE WHEN t.favorite = 1 OR COALESCE(t.rating, 0) >= 4 THEN 1 ELSE 0 END + MIN(COALESCE(h.plays, 0), 20) / 10.0 "
        "+ CASE WHEN julianday(:now) - julianday(t.date_added) <= 30 THEN 1 ELSE 0 END) DESC, ((t.id + :salt) * 2654435761) % 4294967296 LIMIT :limit"
    )
    return [_song(row, now_epoch) for row in conn.execute(sql, params)]


def _together(conn: sqlite3.Connection, seeds: list[sqlite3.Row]) -> dict[int, tuple[float, int, str]]:
    """For each song: how much it was played with the songs that steer (weighted by how recent each of those is), how many plays of the strongest of them it was played within twenty minutes of, and which."""
    found: dict[int, tuple[float, int, str]] = {}
    for weight, seed in zip(SEED_WEIGHTS, seeds):
        rows = conn.execute(
            "SELECT o.track_id AS id, COUNT(DISTINCT s.played_at_epoch) AS n "
            "FROM (SELECT played_at_epoch FROM play_history WHERE track_id = ? ORDER BY played_at_epoch DESC LIMIT ?) s "
            "JOIN play_history o ON o.track_id IS NOT NULL AND o.track_id <> ? AND o.played_at_epoch BETWEEN s.played_at_epoch - ? AND s.played_at_epoch + ? "
            "GROUP BY o.track_id ORDER BY n DESC, o.track_id LIMIT ?",
            (seed["id"], CO_LISTEN_PLAYS, seed["id"], CO_LISTEN_SECONDS, CO_LISTEN_SECONDS, CO_LISTEN_SONGS),
        ).fetchall()
        top = max((r["n"] for r in rows), default=0)
        for r in rows:
            total, best_n, best_seed = found.get(r["id"], (0.0, 0, ""))
            total += weight * r["n"] / top
            if r["n"] > best_n:
                best_n, best_seed = r["n"], (seed["title"] or "").strip()
            found[r["id"]] = (total, best_n, best_seed)
    return found


def _hours(conn: sqlite3.Connection, ids: list[int], offset_minutes: int) -> dict[int, list[int]]:
    found: dict[int, list[int]] = {}
    for chunk in _chunks(ids):
        marks = ",".join("?" * len(chunk))
        for row in conn.execute(
            f"SELECT track_id, ((played_at_epoch + ?) / 3600) % 24 AS hour, COUNT(*) AS n FROM play_history WHERE track_id IN ({marks}) GROUP BY track_id, hour",
            (offset_minutes * 60, *chunk),
        ):
            found.setdefault(row["track_id"], [0] * 24)[row["hour"]] = row["n"]
    return found


def _best_years(conn: sqlite3.Connection, ids: list[int], offset_minutes: int) -> dict[int, tuple[int, int]]:
    best: dict[int, tuple[int, int]] = {}
    for chunk in _chunks(ids):
        marks = ",".join("?" * len(chunk))
        for row in conn.execute(
            f"SELECT track_id, CAST(strftime('%Y', played_at_epoch + ?, 'unixepoch') AS INTEGER) AS year, COUNT(*) AS n FROM play_history WHERE track_id IN ({marks}) GROUP BY track_id, year",
            (offset_minutes * 60, *chunk),
        ):
            if row["track_id"] not in best or (row["n"], row["year"]) > (best[row["track_id"]][1], best[row["track_id"]][0]):
                best[row["track_id"]] = (row["year"], row["n"])
    return best


def _skips(conn: sqlite3.Connection, now: datetime) -> tuple[dict[int, float], set[int], Counter[str]]:
    """What skips weigh on each song, the songs skipped too recently to be offered, and what the skips of this sitting weigh on each artist."""
    now_epoch = int(now.timestamp())
    weights: dict[int, float] = {}
    hidden: set[int] = set()
    recent: list[tuple[int, float]] = []
    for row in conn.execute("SELECT track_id, skipped_at_epoch, ms_heard FROM track_skips WHERE skipped_at_epoch >= ?", (now_epoch - SKIP_LOOKBACK_DAYS * DAY,)):
        weight = 1.0 if row["ms_heard"] < HARD_SKIP_MS else (0.5 if row["ms_heard"] < SOFT_SKIP_MS else 0.0)
        if not weight:
            continue
        age = max(now_epoch - row["skipped_at_epoch"], 0)
        weights[row["track_id"]] = weights.get(row["track_id"], 0.0) + weight * 0.5 ** (age / (SKIP_HALF_LIFE_DAYS * DAY))
        if weight == 1.0 and age < SKIP_HIDE_DAYS * DAY:
            hidden.add(row["track_id"])
        if age < SITTING_HOURS * 3600:
            recent.append((row["track_id"], weight))
    by_artist: Counter[str] = Counter()
    if recent:
        marks = ",".join("?" * len({i for i, _ in recent}))
        keys = {r["id"]: artist_key(r["artist"], r["album_artist"]) for r in conn.execute(f"SELECT id, artist, album_artist FROM tracks WHERE id IN ({marks})", sorted({i for i, _ in recent}))}
        for track_id, weight in recent:
            if keys.get(track_id):
                by_artist[keys[track_id]] += weight
    return weights, hidden, by_artist


# ------------------------------------------------------------------------------------------------- words


def _times(n: int) -> str:
    return "once" if n == 1 else f"{n} times"


def _month(moment: datetime, now: datetime) -> str:
    return moment.strftime("%B") if moment.year == now.year else moment.strftime("%B %Y")


def _hour_label(hour: int) -> str:
    return f"{hour % 12 or 12} {'am' if hour < 12 else 'pm'}"


def _words(song: Song, now: datetime, local_hour: int, seeds: list[sqlite3.Row], zone: timezone, weigh: dict[str, float] | None = None) -> None:
    """Put the reasons for a song in order of how much each counted. Each is a number the history gave: nothing here is said that was not counted.
    `weigh` moves the reasons of some parts up or down the order (a set that says "more of this artist" has no need for the song to say it again)."""
    reasons: list[tuple[float, str]] = []
    parts = song.parts
    moved = weigh or {}
    if parts.get("together", 0) > 0 and song.together_n:
        reasons.append((parts["together"] + moved.get("together", 0.0), f"You played it within 20 minutes of “{song.together_seed or 'a song in this queue'}” {_times(song.together_n)}"))
    if parts.get("genre", 0) > 0:
        seed = next((s for s in seeds if (s["genre"] or "").strip().lower() == song.genre.lower()), None)
        if seed is not None:
            reasons.append((parts["genre"] + moved.get("genre", 0.0), f"Same genre as “{(seed['title'] or '').strip()}” ({song.genre})"))
    if parts.get("era", 0) > 0 and song.year:
        seed = next((s for s in seeds if s["year"] and abs(s["year"] - song.year) <= 8), None)
        if seed is not None:
            title = (seed["title"] or "").strip()
            reasons.append((parts["era"] + moved.get("era", 0.0), f"From the same year as “{title}” ({song.year})" if seed["year"] == song.year else f"From the same years as “{title}” ({seed['year']} and {song.year})"))
    if parts.get("artist", 0) > 0.5 and song.artist:
        reasons.append((parts["artist"] + moved.get("artist", 0.0), f"By {song.artist}, whom you have played {_times(song.artist_plays)}"))
    if parts.get("song", 0) > 0 and song.plays >= 3:
        reasons.append((parts["song"] + SONG_REASON_BIAS + moved.get("song", 0.0), f"You have played it {_times(song.plays)}"))
    if parts.get("favorite", 0) > 0:
        reasons.append((parts["favorite"] + moved.get("favorite", 0.0), "You starred it" if song.favorite else f"You rated it {song.rating} stars"))
    if parts.get("time", 0) > 0 and song.hours is not None:
        window = sum(song.hours[(local_hour + d) % 24] for d in range(-TIME_WINDOW, TIME_WINDOW + 1))
        reasons.append((parts["time"] + moved.get("time", 0.0), f"{round(100 * window / sum(song.hours))}% of your plays of it are around {_hour_label(local_hour)}"))
    if song.kind == "rediscover" and song.last_played is not None:
        last = _month(datetime.fromtimestamp(song.last_played, zone), now)
        text = (f"You played it {_times(song.best_year_n)} in {song.best_year} and not since {last}"
                if song.best_year and song.best_year_n >= 3 and song.best_year_n >= 0.6 * song.plays and song.best_year_n < song.plays
                else f"You played it {_times(song.plays)}, and not since {last}")
        reasons.append((STRENGTH_KIND["rediscover"], text))
    if song.kind == "new":
        if song.added is not None and (now - song.added).days <= 60:
            days = max((now - song.added).days, 0)
            reasons.append((STRENGTH_KIND["new"] + parts.get("fresh", 0), "Added today and not played yet" if days == 0 else f"Added {days} day{'s' if days != 1 else ''} ago and not played yet"))
        elif song.added is not None:
            reasons.append((STRENGTH_KIND["new"], f"In your library since {song.added.strftime('%B %Y')}, not played yet"))
        else:
            reasons.append((STRENGTH_KIND["new"], "In your library, not played yet"))
    if song.kind == "familiar" and not reasons and song.last_played is not None:
        reasons.append((0.1, f"You have played it {_times(song.plays)}, last {_month(datetime.fromtimestamp(song.last_played, zone), now)}"))
    song.reasons = sorted(reasons, key=lambda r: -r[0])


# ------------------------------------------------------------------------------------------------- scoring


def _unit(song_id: int, seed: int) -> float:
    """A number from 0 up to 1 that is the same for the same song and seed, and unlike for another."""
    return zlib.crc32(f"{seed}:{song_id}".encode()) / 2 ** 32


def _score(song: Song, now: datetime, seed: int, profile: Profile, seeds: list[sqlite3.Row], most_together: float, skips: dict[int, float], sitting: Counter[str], local_hour: int) -> None:
    parts: dict[str, float] = {}
    if song.together and most_together:
        parts["together"] = W_TOGETHER * song.together / most_together
    if seeds:
        weights = SEED_WEIGHTS[: len(seeds)]
        total = sum(weights)
        if song.genre:
            parts["genre"] = W_GENRE * sum(w for w, s in zip(weights, seeds) if (s["genre"] or "").strip().lower() == song.genre.lower()) / total
        if song.year:
            near = [(w, abs(s["year"] - song.year)) for w, s in zip(weights, seeds) if s["year"]]
            parts["era"] = W_ERA * sum(w * (1.0 if gap <= 3 else 0.5 if gap <= 8 else 0.0) for w, gap in near) / total if near else 0.0
    song.artist_plays = profile.artist_plays.get(song.key, 0)
    if song.artist_plays:
        parts["artist"] = W_ARTIST * math.log1p(song.artist_plays) / math.log1p(profile.max_artist_plays)
    if song.plays:
        parts["song"] = W_SONG * math.log1p(song.plays) / math.log1p(profile.max_song_plays)
    if song.favorite or song.rating >= 4:
        parts["favorite"] = W_FAVORITE
    if song.kind == "new" and song.added is not None:
        parts["fresh"] = W_FRESH * max(0.0, 1.0 - (now - song.added).days / 120)
    if song.hours is not None and sum(song.hours) >= TIME_MIN_PLAYS:
        window = [(local_hour + d) % 24 for d in range(-TIME_WINDOW, TIME_WINDOW + 1)]
        mine, everyone = sum(song.hours[h] for h in window), sum(profile.hours[h] for h in window)
        if mine >= 3 and everyone and sum(profile.hours):
            lift = (mine / sum(song.hours)) / (everyone / sum(profile.hours))
            if lift >= TIME_MIN_LIFT:
                parts["time"] = W_TIME * min(1.0, (lift - 1.0) / 2.0)
    song.parts = parts
    penalty = PENALTY_SKIP * skips.get(song.id, 0.0) + min(PENALTY_SITTING * sitting.get(song.key, 0.0), PENALTY_SITTING_MAX)
    song.score = sum(parts.values()) - penalty + JITTER * _unit(song.id, seed)


# ------------------------------------------------------------------------------------------------- the next songs


def next_songs(conn: sqlite3.Connection, ask: Ask) -> Answer:
    """The songs to add to the end of a queue, in the order to play them."""
    count = max(MIN_COUNT, min(int(ask.count), MAX_COUNT))
    now = ask.now.astimezone(timezone.utc)
    now_epoch = int(now.timestamp())
    zone = timezone(timedelta(minutes=ask.offset_minutes))
    local_hour = ((now_epoch + ask.offset_minutes * 60) // 3600) % 24
    sequence = list(ask.recent) + list(ask.queued)
    profile = _profile(conn, ask.offset_minutes)
    answer = Answer()

    # The songs that steer: the last few of the queue, the last one first.
    steer_ids = list(dict.fromkeys(reversed(sequence)))[:SEEDS]
    seed_rows: dict[int, sqlite3.Row] = {}
    for chunk in _chunks(steer_ids):
        marks = ",".join("?" * len(chunk))
        for row in conn.execute(f"SELECT id, title, artist, album_artist, genre, year FROM tracks WHERE id IN ({marks})", chunk):
            seed_rows[row["id"]] = row
    seeds = [seed_rows[i] for i in steer_ids if i in seed_rows]

    # Every song that could be next: the best of each kind, and whatever was played with the songs that steer.
    salt = zlib.crc32(f"{ask.seed}".encode())
    pool: dict[int, Song] = {}
    for kind in KINDS:
        for song in _shortlist(conn, kind, now, seeds, profile, salt):
            pool[song.id] = song
    together = _together(conn, seeds) if seeds else {}
    missing = [i for i in together if i not in pool]
    for chunk in _chunks(missing):
        marks = ",".join("?" * len(chunk))
        for row in conn.execute(f"SELECT {SONG_COLUMNS} FROM tracks t LEFT JOIN track_plays h ON h.track_id = t.id WHERE t.is_missing = 0 AND t.no_audio = 0 AND t.id IN ({marks})", chunk):
            pool[row["id"]] = _song(row, now_epoch)
    most_together = 0.0
    for song_id, (weighted, n, seed_title) in together.items():
        if song_id in pool:
            pool[song_id].together, pool[song_id].together_n, pool[song_id].together_seed = weighted, n, seed_title
            most_together = max(most_together, weighted)
    if not pool:
        return answer

    skips, hidden, sitting = _skips(conn, now)
    hours = _hours(conn, [s.id for s in pool.values() if s.plays >= TIME_MIN_PLAYS], ask.offset_minutes)
    years = _best_years(conn, [s.id for s in pool.values() if s.kind == "rediscover"], ask.offset_minutes)
    for song in pool.values():
        song.hours = hours.get(song.id)
        if song.id in years:
            song.best_year, song.best_year_n = years[song.id]
        _score(song, now, ask.seed, profile, seeds, most_together, skips, sitting, local_hour)
    by_kind = {kind: sorted((s for s in pool.values() if s.kind == kind and s.id not in hidden), key=lambda s: (-s.score, s.id)) for kind in KINDS}

    # What the queue already holds: the songs not to repeat, and the artists to spread.
    context_ids = list(dict.fromkeys(sequence[-max(REPEAT_WINDOW, ARTIST_WINDOW):]))
    artists: dict[int, str] = {}
    for chunk in _chunks(context_ids):
        marks = ",".join("?" * len(chunk))
        for row in conn.execute(f"SELECT id, artist, album_artist FROM tracks WHERE id IN ({marks})", chunk):
            artists[row["id"]] = artist_key(row["artist"], row["album_artist"])
    window = min(REPEAT_WINDOW, _library_size(conn) // 2)  # (a library of twenty songs cannot keep sixty apart)
    played = deque(sequence[-REPEAT_WINDOW:], maxlen=REPEAT_WINDOW)
    spread = deque((artists.get(i, "") for i in sequence[-ARTIST_WINDOW:]), maxlen=ARTIST_WINDOW)
    cap = max(1, ARTIST_WINDOW // ARTIST_SHARE)
    wanted = shares(ask.mix)
    done = Counter(k for k in ask.kinds[-QUOTA_WINDOW:] if k in KINDS)

    def rules(level: int) -> tuple[set[int], str, set[str]]:
        """What a song may not be at this level of strictness: a song of the last few, the artist just heard, an artist that already has a third. Each level drops one more rule."""
        reach = window if level < 2 else min(window, 10)
        blocked = set(list(played)[-reach:]) if reach and level < 3 else set(list(played)[-1:])
        again = spread[-1] if spread and level < 3 else ""
        full = {a for a, n in Counter(spread).items() if n >= cap and a} if level == 0 else set()
        return blocked, again, full

    taken: set[int] = set(ask.queued)  # (a song already waiting in the queue is never added a second time, however small the library)

    def pick_one() -> Song | None:
        """The one song that the shares and the rules choose next (a library too small for the rules loosens them, one at a time, and the answer says which)."""
        order = sorted(KINDS, key=lambda k: (-(wanted[KINDS.index(k)] * (sum(done.values()) + 1) - done[k]), KINDS.index(k)))
        chosen: Song | None = None
        for level in range(len(RELAXED) + 1):
            blocked, again, full = rules(level)
            for kind in order:
                chosen = next((s for s in by_kind[kind] if s.id not in taken and s.id not in blocked and not (s.key and (s.key == again or s.key in full))), None)
                if chosen:
                    break
            if chosen:
                if level and RELAXED[level - 1] not in answer.relaxed:
                    answer.relaxed.append(RELAXED[level - 1])
                break
        return chosen

    def add(song: Song, why: str | None = None, reasons: list[str] | None = None, in_set: dict[str, Any] | None = None, own: str = "") -> None:
        """Put a song at the end of the answer, with the reasons it has (or the ones it is given), and count it towards the shares and the rules."""
        taken.add(song.id)
        _words(song, now, local_hour, seeds, zone)
        answer.picks.append(Pick(
            song.id, song.kind, song.reasons[0][1] if why is None and song.reasons else (why or ""), [text for _, text in song.reasons[:3]] if reasons is None else reasons, round(song.score, 4), in_set,
            own or (song.reasons[0][1] if song.reasons else ""),
        ))
        played.append(song.id)
        spread.append(song.key)
        done[song.kind] += 1

    if ask.sets:
        from musictoolkit.recommend import djsets  # (it builds on this module, so it is read when it is wanted)

        djsets.fill(djsets.Run(
            conn=conn, ask=ask, now=now, zone=zone, local_hour=local_hour, count=count, profile=profile, answer=answer, pool=pool, by_kind=by_kind, hidden=hidden, skips=skips, sitting=sitting,
            seeds=seeds, most_together=most_together, played=played, spread=spread, cap=cap, wanted=wanted, done=done, taken=taken, rules=rules, pick_one=pick_one, add=add,
        ))
        return answer
    for _ in range(count):
        chosen = pick_one()
        if chosen is None:
            break
        add(chosen)
    return answer


# ------------------------------------------------------------------------------------------------- skips and status


def record_skip(conn: sqlite3.Connection, track_id: int, ms_heard: int, now: datetime) -> bool:
    """Write down that a song was left after `ms_heard` milliseconds, if that was short enough to say anything. Returns whether it was written."""
    if ms_heard < 0 or ms_heard >= SOFT_SKIP_MS:
        return False
    if conn.execute("SELECT 1 FROM tracks WHERE id = ?", (track_id,)).fetchone() is None:
        return False
    at = int(now.timestamp())
    if conn.execute("SELECT 1 FROM track_skips WHERE track_id = ? AND skipped_at_epoch > ?", (track_id, at - DUPLICATE_SKIP_SECONDS)).fetchone():
        return False
    conn.execute("INSERT INTO track_skips (track_id, skipped_at_epoch, ms_heard) VALUES (?, ?, ?)", (track_id, at, int(ms_heard)))
    conn.execute("DELETE FROM track_skips WHERE skipped_at_epoch < ?", (at - SKIP_KEEP_DAYS * DAY,))
    conn.commit()
    return True


def forget_skips(conn: sqlite3.Connection) -> int:
    removed = conn.execute("DELETE FROM track_skips").rowcount
    conn.commit()
    return removed


def status(conn: sqlite3.Connection, now: datetime) -> dict[str, Any]:
    """What the DJ has to draw on: how many songs of each kind the library has, and how many skips it has noted."""
    forgotten = int(now.timestamp()) - FORGOTTEN_DAYS * DAY
    row = conn.execute(
        "SELECT COUNT(*) AS songs, COALESCE(SUM(CASE WHEN COALESCE(h.plays, 0) = 0 THEN 1 ELSE 0 END), 0) AS new, "
        "COALESCE(SUM(CASE WHEN h.plays > 0 AND h.last_played >= ? THEN 1 ELSE 0 END), 0) AS familiar, "
        "COALESCE(SUM(CASE WHEN h.plays > 0 AND h.last_played < ? THEN 1 ELSE 0 END), 0) AS rediscover "
        "FROM tracks t LEFT JOIN track_plays h ON h.track_id = t.id WHERE t.is_missing = 0 AND t.no_audio = 0", (forgotten, forgotten),
    ).fetchone()
    skips = conn.execute("SELECT COUNT(*) AS total, COALESCE(SUM(CASE WHEN skipped_at_epoch >= ? THEN 1 ELSE 0 END), 0) AS month FROM track_skips", (int(now.timestamp()) - 30 * DAY,)).fetchone()
    from musictoolkit.recommend import djsets  # (it builds on this module)

    return {
        "songs": row["songs"], "kinds": {"familiar": row["familiar"], "rediscover": row["rediscover"], "new": row["new"]}, "skips": skips["total"], "skips_30d": skips["month"],
        "albums": len(djsets._album_index(conn)),
    }

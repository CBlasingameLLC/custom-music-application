"""Mixes: ready-made queues from the library and the listening history, and song radio.

A mix is a question asked of the library ("what have I been playing a lot this month?", "what used to be a favourite that I have not heard in half a year?"). Mixes that pick at random pick the same
songs all day, so a card on Home keeps its cover and opening it twice gives the same list; tomorrow it is a new draw.

The mixes of a kind of music and of a decade are **strict**: a song is in the mix of a family only when its family is known to be that one (`recommend/facets.py`: its own genre, or what most of its
artist's songs are, or what MusicBrainz says of the artist), and in the mix of a decade only when the year it came out is known and is in it. A song that is not known is in no such mix: it is left
out, and never put in by luck. Their draw changes every day, takes none of the songs of yesterday's draw while there are others, and does not hold more than a few songs of one artist; and which of
them are on the shelf changes every day too (the others are on the page of the mixes).
"""

from __future__ import annotations

import base64
import heapq
import json
import math
import random
import sqlite3
import zlib
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any

from musictoolkit.ingest import mixfacts
from musictoolkit.recommend import facets, genres
from musictoolkit.recommend.planner import title_key
from musictoolkit.web.queries import ALBUM_ARTIST_SQL, ARTIST_SQL, HISTORY_JOIN, tracks_by_ids

MIN_TRACKS = 8  # fewer than this is not worth a card
MIN_KIND = 12  # songs that a mix of a kind of music or a decade needs: fewer would be the same songs every day
DEFAULT_SIZE = 50
MAX_SIZE = 200
RECENT_DAYS = 30
FORGOTTEN_DAYS = 180
LOVED_FORGOTTEN_DAYS = 90
SHELF_FAMILIES = 4  # mixes of a kind of music on the shelf each day
SHELF_DECADES = 3  # mixes of a decade on the shelf each day
ARTIST_SHARE = 8  # one artist has at most a size / ARTIST_SHARE (and never fewer than three) of the songs of a draw
POOL_SHARE = 2 / 3  # a draw from a small pool holds at most this share of it: what is left out today is for tomorrow
FROM = f"FROM tracks t {HISTORY_JOIN}"
THIS_IS = "this-is-"  # the ids of "This Is <artist>": this and the artist's name, as a mix id is spelled (see `this_is_id`)
THIS_IS_MIN = 5  # different songs that an artist needs for a "This Is" of its own
THIS_IS_SIZE = 50  # songs in it at the most
DAYLIST_DAYS = 120  # the listening that the daylist looks at
DAYLIST_SAME_DAY = 2  # a play on the same day of the week counts this much more than a play on another day
PARTS_OF_DAY = (  # the part of the day of an hour of the viewer's clock: the first whose start the hour is at or after, from the latest (night runs past midnight)
    (21, "night"), (17, "evening"), (12, "afternoon"), (5, "morning"), (0, "night"),
)
DAY_NAMES = ("Sunday", "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday")  # (as SQLite's %w counts them: Sunday is 0)
THIS_IS_SHELF = 8  # cards of "This Is" on Home: the artists you play most
THIS_IS_LOOK = 40  # artists looked at for them, most played first (one with too few different songs is passed over)


@dataclass
class Mix:
    id: str
    title: str
    subtitle: str
    where: str
    params: list[Any] = field(default_factory=list)
    order: str | None = None  # None: a pseudo-random draw; otherwise an SQL ORDER BY
    join: str = ""  # extra tables the where and order refer to, read once rather than once per song
    join_params: list[Any] = field(default_factory=list)
    pool: list[int] | None = None  # the songs that can be in it, when they are known by name and not by a question to the database (a kind of music, a decade)
    why: str = ""  # what it is made of, in a sentence, for its page


def daily_seed(now: datetime) -> int:
    return int(now.timestamp() // 86400)


def _since(now: datetime, days: int) -> int:
    return int((now - timedelta(days=days)).timestamp())


def _earlier_years_around_today(conn: sqlite3.Connection, now: datetime, offset_minutes: int, spread: int = 3) -> list[tuple[int, int]]:
    """For each earlier year that has history, the epoch range from `spread` days before today's date to `spread` days after
    it, on the viewer's calendar: where to look for what was played around this date in other years."""
    zone = timezone(timedelta(minutes=offset_minutes))
    today = now.astimezone(zone).date()
    first = conn.execute("SELECT MIN(played_at_epoch) AS first FROM play_history").fetchone()["first"]
    if first is None:
        return []
    first_year = datetime.fromtimestamp(first, zone).year
    windows = []
    for year in range(first_year, today.year):
        try:
            centre = today.replace(year=year)
        except ValueError:  # the 29th of February in a year without one
            centre = today.replace(year=year, day=28)
        low = datetime.combine(centre - timedelta(days=spread), datetime.min.time(), zone)
        high = datetime.combine(centre + timedelta(days=spread + 1), datetime.min.time(), zone)
        windows.append((int(low.timestamp()), int(high.timestamp()) - 1))
    return windows


def part_of_day(hour: int) -> str:
    return next(name for start, name in PARTS_OF_DAY if hour >= start)


def _hours_of(part: str) -> list[tuple[int, int]]:
    """The hours (from, to, both in) of a part of the day; night is two ranges, before and after midnight."""
    starts = sorted({start for start, _ in PARTS_OF_DAY})
    ranges = []
    for index, start in enumerate(starts):
        end = (starts[index + 1] if index + 1 < len(starts) else 24) - 1
        if part_of_day(start) == part:
            ranges.append((start, end))
    return ranges


def daylist_moment(now: datetime, offset_minutes: int) -> tuple[int, str]:
    """The day of the week (0 for Sunday, as SQLite counts) and the part of the day that it is on the viewer's clock."""
    local = now.astimezone(timezone(timedelta(minutes=offset_minutes)))
    return (local.weekday() + 1) % 7, part_of_day(local.hour)


def _daylist(now: datetime, offset_minutes: int) -> Mix:
    """The daylist: what you play at this time of day (the part of the day on your clock, over the last DAYLIST_DAYS days), the plays on the same day of the week counting more; most played first."""
    weekday, part = daylist_moment(now, offset_minutes)
    shift = offset_minutes * 60
    hour = "CAST(strftime('%H', played_at_epoch + ?, 'unixepoch') AS INTEGER)"
    ranges = _hours_of(part)
    when = " OR ".join([f"{hour} BETWEEN ? AND ?"] * len(ranges))
    day = DAY_NAMES[weekday]
    return Mix(
        "daylist", f"Daylist: {day} {part}", f"What you play in the {part}, on {day}s most",
        "1 = 1",
        order=f"(r.n + {int(DAYLIST_SAME_DAY)} * r.d) DESC, h.last_played DESC, t.id",
        join=(
            f"JOIN (SELECT track_id, COUNT(*) AS n, SUM(CASE WHEN CAST(strftime('%w', played_at_epoch + ?, 'unixepoch') AS INTEGER) = ? THEN 1 ELSE 0 END) AS d FROM play_history "
            f"WHERE track_id IS NOT NULL AND played_at_epoch >= ? AND ({when}) GROUP BY track_id) r ON r.track_id = t.id"
        ),
        join_params=[shift, weekday, _since(now, DAYLIST_DAYS), *[value for low, high in ranges for value in (shift, low, high)]],
        why=f"The songs you have played in the {part} (on your clock) in the last {DAYLIST_DAYS} days, the most played first; a play on a {day} counts {DAYLIST_SAME_DAY + 1} times. "
        "It changes with the part of the day: morning from 5, afternoon from 12, evening from 17 and night from 21.",
    )


def _specs(conn: sqlite3.Connection, now: datetime, offset_minutes: int) -> list[Mix]:
    recent = _since(now, RECENT_DAYS)
    windows = _earlier_years_around_today(conn, now, offset_minutes)
    if windows:
        on_this_day = Mix(
            "on-this-day", "On this day", "What you were playing around this date in earlier years", "1 = 1", order="h.plays DESC, t.id",
            join="JOIN (SELECT DISTINCT track_id FROM play_history WHERE track_id IS NOT NULL AND (" + " OR ".join(["played_at_epoch BETWEEN ? AND ?"] * len(windows)) + ")) r ON r.track_id = t.id",
            join_params=[bound for window in windows for bound in window],
        )
    else:
        on_this_day = Mix("on-this-day", "On this day", "What you were playing around this date in earlier years", "0 = 1")
    specs = [
        _daylist(now, offset_minutes),
        Mix(
            "on-repeat", "On repeat", f"What you have kept coming back to in the last {RECENT_DAYS} days",
            "1 = 1",
            order="r.n DESC, h.last_played DESC, t.id",
            join="JOIN (SELECT track_id, COUNT(*) AS n FROM play_history WHERE track_id IS NOT NULL AND played_at_epoch >= ? GROUP BY track_id HAVING n >= 2) r ON r.track_id = t.id",
            join_params=[recent],
        ),
        Mix(
            "rediscover", "Rediscover", "Songs you loved and have not heard in a while",
            "((COALESCE(h.plays, 0) >= 3 AND (h.last_played IS NULL OR h.last_played < ?)) OR (t.favorite = 1 AND h.last_played < ?))",
            [_since(now, FORGOTTEN_DAYS), _since(now, LOVED_FORGOTTEN_DAYS)],
        ),
        on_this_day,
        Mix(
            "new-arrivals", "New in your library", f"Added in the last {RECENT_DAYS} days",
            "julianday(t.date_added) >= julianday(?)", [(now - timedelta(days=RECENT_DAYS)).strftime("%Y-%m-%d %H:%M:%S")],
            "t.date_added DESC, t.id",
        ),
        Mix("unheard", "Never played", "Songs in your library you have not listened to yet", "COALESCE(h.plays, 0) = 0"),
        Mix("favorites", "Your favorites", "The songs you have starred, shuffled", "t.favorite = 1"),
    ]
    return specs + _kinds(conn)


def _unit(number: int, salt: int) -> float:
    """A number from 0 up to (not including) 1 that is the same for the same pair and looks like any other: a multiplicative hash, as the draw of the other mixes uses."""
    return (((number + salt) * 2654435761) % 4294967296) / 4294967296


def _are(n: int) -> str:
    return "is" if n == 1 else "are"


def _songs(n: int) -> str:
    return f"{n:,} song{'' if n == 1 else 's'}"


def _kinds(conn: sqlite3.Connection) -> list[Mix]:
    """The mixes of a kind of music and of a decade that the library has songs enough for: each holds only the songs that are known to be of it, and says how it knows."""
    placed = mixfacts.index(conn)
    specs: list[Mix] = []
    for family, ids in sorted(placed.by_family.items(), key=lambda item: (-len(item[1]), item[0])):
        if len(ids) < MIN_KIND:
            continue
        sources = Counter(placed.facets[song_id].family_source for song_id in ids)
        label = genres.label_of(family)
        how = [
            f"{n:,} {_are(n)} {text}"
            for n, text in (
                (sources["tag"], "tagged that way"), (sources["artist"], "by an artist whose songs mostly are"), (sources["musicbrainz"], "by an artist that MusicBrainz says is"), (sources["mark"], "marked by you"),
            )
            if n
        ]
        specs.append(Mix(
            f"family-{family}", f"{label} Mix", f"Only {label}, nothing else", "1 = 1", pool=list(ids),
            why=f"{_songs(len(ids))} of your library {_are(len(ids))} {label.lower()}: {', '.join(how)}. A song that is not known to be of this kind is not in it.",
        ))
    for decade, ids in sorted(placed.by_decade.items(), key=lambda item: (-len(item[1]), item[0])):
        if len(ids) < MIN_KIND:
            continue
        sources = Counter(placed.facets[song_id].year_source for song_id in ids)
        how = [f"{n:,} by {text}" for n, text in ((sources["original"], "the date MusicBrainz gives for the song"), (sources["mark"], "what you said")) if n]
        specs.append(Mix(
            f"decade-{decade}", f"{decade}s Mix", f"Only songs from the {decade}s", "1 = 1", pool=list(ids),
            why=f"{_songs(len(ids))} of your library came out in the {decade}s" + (f" ({', '.join(how)}, the rest by the year in the tags)" if how else "")
            + ". A song whose year is not known (1970 is what a program writes when it does not know the date) or is the year of a collection is not in it.",
        ))
    return specs


def _shelf(specs: list[Mix], seed: int) -> list[Mix]:
    """The mixes for today's shelf: the ones that are not of a kind or a decade (they are the person's own listening), and of the kinds and decades a few that change from day to day (a draw that
    favours the bigger ones, the same all day). The rest are on the page of the mixes."""
    chosen: set[str] = set()
    for prefix, count in (("family-", SHELF_FAMILIES), ("decade-", SHELF_DECADES)):
        group = [spec for spec in specs if spec.id.startswith(prefix)]
        # a draw in which the chance of a mix is its share of the songs: the smaller the number, the earlier it is taken (the "exponential race")
        ranked = sorted(group, key=lambda spec: -math.log(max(_unit(zlib.crc32(spec.id.encode("utf-8")), seed * 7919), 1e-12)) / max(1, len(spec.pool or [])))
        chosen.update(spec.id for spec in ranked[:count])
    return [spec for spec in specs if not spec.id.startswith(("family-", "decade-")) or spec.id in chosen]


def _length(pool: int, size: int) -> int:
    """How many songs a draw from a pool of `pool` songs holds when a list of `size` is asked for: no more than two thirds of the pool (a kind of music with fifty songs would show all of them
    every day, in another order), and never fewer than a mix is worth."""
    return min(size, max(MIN_KIND, int(pool * POOL_SHARE)))


def _draw(conn: sqlite3.Connection, spec: Mix, size: int, seed: int, avoid: set[int] | None = None) -> list[int]:
    """The day's draw of a mix whose songs are known by name: favourites and songs that have been played are likelier, yesterday's draw is left until the others are used up, and no artist has
    more than its share. The same for the same day; another day another set."""
    pool = spec.pool or []
    if not pool:
        return []
    rows = conn.execute(
        f"SELECT t.id AS id, LOWER(TRIM(COALESCE(NULLIF(t.artist, ''), t.album_artist, ''))) AS artist, t.favorite AS favorite, COALESCE(h.plays, 0) AS plays "
        f"{FROM} WHERE t.is_missing = 0 AND t.no_audio = 0 AND t.id IN (SELECT value FROM json_each(?))",
        (json.dumps(pool),),
    ).fetchall()
    salt = _salt(spec.id, seed)
    avoid = avoid or set()
    keyed = sorted(
        ((_unit(row["id"], salt) - (0.3 if row["favorite"] else 0.0) - (0.15 if row["plays"] else 0.0) + (1.0 if row["id"] in avoid else 0.0), row["id"], row["artist"]) for row in rows)
    )
    cap = max(3, size // ARTIST_SHARE)
    taken: dict[str, int] = {}
    picked: list[tuple[int, str]] = []
    left: list[tuple[int, str]] = []
    for _, song_id, artist in keyed:
        if len(picked) >= size:
            break
        if taken.get(artist, 0) >= cap:
            left.append((song_id, artist))
            continue
        taken[artist] = taken.get(artist, 0) + 1
        picked.append((song_id, artist))
    for song_id, artist in left:  # (a library of few artists: the share gives way before the mix is short)
        if len(picked) >= size:
            break
        picked.append((song_id, artist))
    return [song_id for song_id, _ in _apart(picked)]


def _apart(songs: list[tuple[int, str]], after: str | None = None) -> list[tuple[int, str]]:
    """The songs in an order with no artist twice in a row, where that can be done (`after` is the artist of the song that comes before the first)."""
    ordered: list[tuple[int, str]] = []
    waiting = list(songs)
    last = after
    while waiting:
        index = next((i for i, (_, artist) in enumerate(waiting) if artist != last), 0)
        song = waiting.pop(index)
        ordered.append(song)
        last = song[1]
    return ordered


def _from(spec: Mix) -> str:
    return f"FROM tracks t {HISTORY_JOIN} {spec.join} WHERE t.is_missing = 0 AND t.no_audio = 0 AND {spec.where}"


def _count(conn: sqlite3.Connection, spec: Mix, cap: int) -> int:
    """How many songs the mix has, counted only up to `cap` (a card says "50 songs" for a mix of five thousand)."""
    if spec.pool is not None:
        return min(len(spec.pool), cap)
    return conn.execute(f"SELECT COUNT(*) AS n FROM (SELECT 1 {_from(spec)} LIMIT ?)", [*spec.join_params, *spec.params, cap]).fetchone()["n"]


def _salt(mix_id: str, seed: int) -> int:
    return (seed * 1009 + zlib.crc32(mix_id.encode("utf-8"))) % 1_000_003


def _ids(conn: sqlite3.Connection, spec: Mix, size: int, seed: int) -> list[int]:
    """The songs of a mix in order. A mix with no order of its own is a pseudo-random draw: the songs sorted by a
    multiplicative hash of their id and the day's seed, so the same day gives the same songs and another day another set,
    without reading every song into memory to sample from."""
    if spec.pool is not None:
        size = _length(len(spec.pool), size)
        return _draw(conn, spec, size, seed, avoid=set(_draw(conn, spec, size, seed - 1)))  # (what was drawn yesterday comes last)
    order = spec.order or "((t.id + ?) * 2654435761) % 4294967296"
    order_params = [] if spec.order else [_salt(spec.id, seed)]
    rows = conn.execute(f"SELECT t.id {_from(spec)} ORDER BY {order} LIMIT ?", [*spec.join_params, *spec.params, *order_params, size]).fetchall()
    return [r["id"] for r in rows]


def _cover(conn: sqlite3.Connection, spec: Mix, seed: int) -> int | None:
    """The song whose cover is the card's: for a mix of a kind or a decade the one that the day's hash puts first (the pool is not read from the database to find it), else the first song of the mix."""
    if spec.pool is not None:
        salt = _salt(spec.id, seed)
        return min(spec.pool, key=lambda song_id: _unit(song_id, salt), default=None)
    found = _ids(conn, spec, 1, seed)
    return found[0] if found else None


def _card(conn: sqlite3.Connection, spec: Mix, size: int, seed: int, minimum: int) -> dict[str, Any] | None:
    """The card of a mix: None when it has too few songs to be worth one (however short the list asked for is: a mix of five thousand songs is a mix when five are asked for)."""
    needed = minimum if spec.pool is None else max(minimum, MIN_KIND)
    found = _count(conn, spec, max(size, needed))
    if found < needed:
        return None
    count = _length(len(spec.pool), size) if spec.pool is not None else min(found, size)
    return {"id": spec.id, "title": spec.title, "subtitle": spec.subtitle, "count": count, "cover_track_id": _cover(conn, spec, seed)}


def available_all(
    conn: sqlite3.Connection, now: datetime | None = None, offset_minutes: int = 0, size: int = DEFAULT_SIZE, minimum: int = MIN_TRACKS
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """The mixes worth showing today, each with how many songs it holds and a song to take the cover from: those for the shelf, and the others (the kinds of music and the decades that are not on
    the shelf today, which change from day to day)."""
    now = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    seed = daily_seed(now)
    specs = _specs(conn, now, offset_minutes)
    on_the_shelf = {spec.id for spec in _shelf(specs, seed)}
    shelf, more = [], []
    for spec in specs:
        card = _card(conn, spec, size, seed, minimum)
        if card is not None:
            (shelf if spec.id in on_the_shelf else more).append(card)
    return shelf, more


def available(conn: sqlite3.Connection, now: datetime | None = None, offset_minutes: int = 0, size: int = DEFAULT_SIZE, minimum: int = MIN_TRACKS) -> list[dict[str, Any]]:
    """The mixes for the shelf today (see `available_all`)."""
    return available_all(conn, now, offset_minutes, size, minimum)[0]


def _legacy(mix_id: str) -> Mix | None:
    """A mix of one exact genre name, as the ids of the first versions made them: a link that was kept still opens the songs that have that very genre."""
    genre = genre_of(mix_id)
    return Mix(mix_id, genre, "The songs tagged with this genre, shuffled", "LOWER(t.genre) = LOWER(?)", [genre]) if genre else None


def build(conn: sqlite3.Connection, mix_id: str, now: datetime | None = None, offset_minutes: int = 0, size: int = DEFAULT_SIZE, seed: int | None = None) -> dict[str, Any] | None:
    """One mix with its songs in play order, or None if there is no such mix (or it is empty today)."""
    now = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    size = max(1, min(int(size), MAX_SIZE))
    artist = this_is_of(mix_id)
    if artist is not None:
        return this_is(conn, artist, size, seed, now)
    chosen = next((s for s in _specs(conn, now, offset_minutes) if s.id == mix_id), None) or _legacy(mix_id)
    if chosen is None:
        return None
    ids = _ids(conn, chosen, size, daily_seed(now) if seed is None else seed)
    if not ids:
        return None
    # `ordered`: the songs are in an order of their own (what you keep coming back to, what is new); otherwise they are the day's draw, in no order that means anything
    why = chosen.why + (f" Today's draw holds {len(ids):,} of them." if chosen.pool is not None and len(ids) < len(chosen.pool) else "")
    return {"id": chosen.id, "title": chosen.title, "subtitle": chosen.subtitle, "why": why, "ordered": chosen.order is not None, "tracks": tracks_by_ids(conn, ids)}


def _spelled(text: str) -> str:
    """A name as a mix id has it: safe in a URL whatever it is called (letters, digits, - and _ only)."""
    return base64.urlsafe_b64encode(text.encode("utf-8")).decode("ascii").rstrip("=")


def _unspelled(encoded: str) -> str | None:
    try:
        text = base64.b64decode((encoded + "=" * (-len(encoded) % 4)).replace("-", "+").replace("_", "/"), validate=True).decode("utf-8")
    except ValueError:  # not base64, or not text
        return None
    return text or None


def genre_id(genre: str) -> str:
    return "genre-" + _spelled(genre)


def genre_of(mix_id: str) -> str | None:
    return _unspelled(mix_id[len("genre-"):]) if mix_id.startswith("genre-") else None


# ------------------------------------------------------------------------------------------- "This Is <artist>"


def this_is_id(artist: str) -> str:
    return THIS_IS + _spelled(artist)


def this_is_of(mix_id: str) -> str | None:
    """The artist of the mix "This Is <artist>" that has this id, or None for any other id."""
    return _unspelled(mix_id[len(THIS_IS):]) if mix_id.startswith(THIS_IS) else None


def _essentials(conn: sqlite3.Connection, artist: str, seed: int) -> list[sqlite3.Row]:
    """The songs of an artist, one for each song name (a song that is on an album, on a compilation and live is one song), best first: the ones you starred, then the ones you play most, then the ones
    you rated highest; what is still level is in an order that changes with the day. The artist is what the artist's own page means by it: the songs it is the artist of, and the songs of its albums."""
    rows = conn.execute(
        f"SELECT t.id AS id, t.title AS title, t.favorite AS favorite, COALESCE(t.rating, 0) AS rating, COALESCE(h.plays, 0) AS plays "
        f"{FROM} WHERE t.is_missing = 0 AND t.no_audio = 0 AND ({ARTIST_SQL} = ? OR {ALBUM_ARTIST_SQL} = ?)",
        (artist, artist),
    ).fetchall()
    rows.sort(key=lambda row: (-row["favorite"], -row["plays"], -row["rating"], _unit(row["id"], seed)))
    seen: set[str] = set()
    best: list[sqlite3.Row] = []
    for row in rows:
        name = title_key(row["title"])
        if name not in seen:
            seen.add(name)
            best.append(row)
    return best


def this_is_count(conn: sqlite3.Connection, artist: str) -> int:
    """How many different songs "This Is <artist>" could hold (none, when there is too little for one)."""
    count = len(_essentials(conn, artist, 0))
    return count if count >= THIS_IS_MIN else 0


def this_is(conn: sqlite3.Connection, artist: str, size: int = THIS_IS_SIZE, seed: int | None = None, now: datetime | None = None) -> dict[str, Any] | None:
    """"This Is <artist>": the songs of one artist that you care for most, in that order. None when the library has too few different songs of the artist (or none) for one."""
    best = _essentials(conn, artist, daily_seed((now or datetime.now(timezone.utc)).astimezone(timezone.utc)) if seed is None else seed)
    if len(best) < THIS_IS_MIN:
        return None
    picked = best[: max(1, min(int(size), MAX_SIZE))]
    starred, played = sum(1 for row in picked if row["favorite"]), sum(1 for row in picked if row["plays"])
    if starred or played:
        how = f"{_songs(len(picked))} of {artist}, " + " and ".join(
            text for n, text in ((starred, f"{starred:,} that you starred first"), (played, f"{played:,} that you have played, the most played first")) if n
        ) + "."
    else:
        how = f"{_songs(len(picked))} of {artist}. You have not starred or played any of them yet, so they come in an order that changes every day."
    return {
        "id": this_is_id(artist), "title": f"This Is {artist}", "subtitle": f"The songs of {artist} you care for most", "why": how + " A song that is on more than one album, or in more than one version (a remaster, an edit), is in it once.",
        "ordered": True, "tracks": tracks_by_ids(conn, [row["id"] for row in picked]),
    }


def this_is_shelf(conn: sqlite3.Connection, limit: int = THIS_IS_SHELF) -> list[dict[str, Any]]:
    """The cards of "This Is" for the artists you care for most: the ones whose songs you have played most, then the ones with the most songs starred, each with five different songs or more.
    An artist you have neither played nor starred has none (the shelf is of your listening, and the artist's page has the button anyway)."""
    leaders = conn.execute(
        f"SELECT {ARTIST_SQL} AS name, SUM(COALESCE(h.plays, 0)) AS artist_plays, SUM(t.favorite) AS artist_starred {FROM} "  # (not named `plays`: that is a column of the join)
        f"WHERE t.is_missing = 0 AND t.no_audio = 0 GROUP BY name HAVING (artist_plays > 0 OR artist_starred > 0) AND name != 'Unknown Artist' "
        f"ORDER BY artist_plays DESC, artist_starred DESC, name LIMIT ?",
        (THIS_IS_LOOK,),
    ).fetchall()
    cards: list[dict[str, Any]] = []
    for row in leaders:
        best = _essentials(conn, row["name"], 0)
        if len(best) < THIS_IS_MIN:
            continue
        cards.append({
            "id": this_is_id(row["name"]), "title": f"This Is {row['name']}", "subtitle": f"The songs of {row['name']} you care for most", "artist": row["name"],
            "count": min(len(best), THIS_IS_SIZE), "cover_track_id": best[0]["id"],
        })
        if len(cards) >= limit:
            break
    return cards


# ------------------------------------------------------------------------------------------- song radio

CO_LISTEN_SECONDS = 20 * 60  # songs played within twenty minutes of the seed belong to the same sitting
CO_LISTEN_PLAYS = 400  # the seed's most recent plays that are looked at
CO_LISTEN_SONGS = 500  # the songs most often played with it that are kept
CANDIDATES_PER_PLACE = 12  # best-scoring songs read for each place in the radio, so the artist limit has room to work
OWN_ARTIST_SONGS = 200  # songs of the seed's own artist that are looked at, whatever kind of music they are
ERA_NEAR = 3  # years: the songs this near the seed's year are of its time (2 points), and those within ERA_FAR of it are of its age (1)
ERA_FAR = 8


def _together(conn: sqlite3.Connection, track_id: int) -> dict[int, int]:
    """Which songs were played in the same sittings as the seed and how often: looked at for the seed's most recent plays only (how you listen now, and a bounded amount of work however often it was
    played), the most often together kept."""
    return {
        row["id"]: row["n"]
        for row in conn.execute(
            "SELECT o.track_id AS id, COUNT(*) AS n "
            "FROM (SELECT played_at_epoch FROM play_history WHERE track_id = ? ORDER BY played_at_epoch DESC LIMIT ?) s "
            "JOIN play_history o ON o.track_id IS NOT NULL AND o.track_id <> ? AND o.played_at_epoch BETWEEN s.played_at_epoch - ? AND s.played_at_epoch + ? "
            "GROUP BY o.track_id ORDER BY n DESC LIMIT ?",
            (track_id, CO_LISTEN_PLAYS, track_id, CO_LISTEN_SECONDS, CO_LISTEN_SECONDS, CO_LISTEN_SONGS),
        )
    }


def _who(row: sqlite3.Row) -> str:
    return (row["artist"] or row["album_artist"] or "").strip().lower()


def _kin(conn: sqlite3.Connection, track_id: int, seed_row: sqlite3.Row, mine: facets.Facet, placed: facets.Index, together: dict[int, int], wanted: int, salt: int) -> dict[int, tuple[float, str]]:
    """The candidates for a song whose kind of music is known, each with what it scores before the sittings are counted (and the artist, for spreading them). Only songs of that kind are in it (the
    nearest in time first, and in a year that can be right: 1970 and the year of a collection say nothing), songs of the same artist, and songs that were played in the same sittings: a song of
    another kind that nothing joins to this one is not a candidate, whatever its tags say."""

    def era(song_id: int) -> int:
        facet = placed.facets.get(song_id)
        if facet is None or not mine.year:  # (a song with no year, and a seed with none, are of no time)
            return 0
        gap = abs(facet.year - mine.year)
        return 2 if gap <= ERA_NEAR else 1 if gap <= ERA_FAR else 0

    kind = heapq.nlargest(wanted, (song_id for song_id in placed.by_family[mine.family] if song_id != track_id), key=lambda song_id: (era(song_id), _unit(song_id, salt)))
    artist = seed_row["artist"] or seed_row["album_artist"] or ""
    own = [
        row["id"]
        for row in conn.execute(
            "SELECT t.id FROM tracks t WHERE t.is_missing = 0 AND t.no_audio = 0 AND t.id <> ? AND TRIM(?) <> '' AND LOWER(TRIM(COALESCE(NULLIF(t.artist, ''), t.album_artist, ''))) = LOWER(TRIM(?)) "
            "ORDER BY ((t.id + ?) * 2654435761) % 4294967296 LIMIT ?",
            (track_id, artist, artist, salt, OWN_ARTIST_SONGS),
        )
    ]
    candidates = sorted({*kind, *own, *together})
    chosen: dict[int, tuple[float, str]] = {}
    for row in conn.execute(
        "SELECT t.id, t.artist, t.album_artist, t.favorite, COALESCE(t.rating, 0) AS rating, "
        "CASE WHEN TRIM(?) <> '' AND LOWER(TRIM(COALESCE(NULLIF(t.artist, ''), t.album_artist, ''))) = LOWER(TRIM(?)) THEN 1 ELSE 0 END AS same "
        "FROM tracks t WHERE t.is_missing = 0 AND t.no_audio = 0 AND t.id IN (SELECT value FROM json_each(?))",
        (artist, artist, json.dumps(candidates)),
    ):
        facet = placed.facets.get(row["id"])
        partial = (3 if facet is not None and facet.family == mine.family else 0) + era(row["id"]) + (2.5 if row["same"] else 0) + (1 if row["favorite"] or row["rating"] >= 4 else 0)
        chosen[row["id"]] = (partial, _who(row))
    return chosen


def _like(conn: sqlite3.Connection, track_id: int, seed_row: sqlite3.Row, together: dict[int, int], wanted: int, salt: int) -> dict[int, tuple[float, str]]:
    """The candidates for a song whose kind of music is not known: by what its own tags say (the same genre name, a year near, the same artist, what you like), which the database scores and of which
    it hands back only the best few hundred (a library of a hundred thousand songs is not read into Python to score one by one); the songs of its sittings join them, with the same scores."""
    year = int(seed_row["year"]) if seed_row["year"] else None
    raw_genre = seed_row["genre"] or ""  # compared inside the database with its own LOWER, on both sides, so non-ASCII names agree
    raw_artist = seed_row["artist"] or seed_row["album_artist"] or ""
    columns = (
        "t.id, t.artist, t.album_artist, t.genre, t.year, t.favorite, COALESCE(t.rating, 0) AS rating, "
        "( CASE WHEN TRIM(?) <> '' AND LOWER(TRIM(COALESCE(t.genre, ''))) = LOWER(TRIM(?)) THEN 3 ELSE 0 END"
        "  + CASE WHEN ? IS NULL OR t.year IS NULL THEN 0 WHEN ABS(? - t.year) <= 3 THEN 2 WHEN ABS(? - t.year) <= 8 THEN 1 ELSE 0 END"
        "  + CASE WHEN TRIM(?) <> '' AND LOWER(TRIM(COALESCE(NULLIF(t.artist, ''), t.album_artist, ''))) = LOWER(TRIM(?)) THEN 2.5 ELSE 0 END"
        "  + CASE WHEN t.favorite = 1 OR COALESCE(t.rating, 0) >= 4 THEN 1 ELSE 0 END ) AS partial"
    )
    best = conn.execute(
        f"SELECT {columns} FROM tracks t WHERE t.is_missing = 0 AND t.no_audio = 0 AND t.id <> ? ORDER BY partial DESC, ((t.id + ?) * 2654435761) % 4294967296 LIMIT ?",
        (raw_genre, raw_genre, year, year, year, raw_artist, raw_artist, track_id, salt, wanted),
    ).fetchall()
    chosen = {row["id"]: (row["partial"], _who(row)) for row in best}
    if together:
        marks = ",".join("?" * len(together))
        for row in conn.execute(
            f"SELECT {columns} FROM tracks t WHERE t.is_missing = 0 AND t.no_audio = 0 AND t.id IN ({marks})", (raw_genre, raw_genre, year, year, year, raw_artist, raw_artist, *together)
        ):
            chosen[row["id"]] = (row["partial"], _who(row))
    return chosen


def goes_with(conn: sqlite3.Connection, track_id: int, seed_row: sqlite3.Row, wanted: int, salt: int, placed: facets.Index | None = None) -> dict[int, tuple[float, str]]:
    """The songs that go with one song, each with how well (more is better, always above nothing) and its artist: the same sitting in your history, the same kind of music and time, the same artist,
    and what you tend to like (see `_kin` and `_like`). `wanted` is how many the database is asked to hand back at the most for each of those. `placed` is the library's songs placed (`mixfacts.index`), for a
    caller that asks about several songs and has it already: looking whether it is still the library's costs about as much as asking one song what goes with it, at a hundred thousand songs."""
    if placed is None:
        placed = mixfacts.index(conn)
    together = _together(conn, track_id)
    most_together = max(together.values(), default=0)
    mine = placed.facets.get(track_id)
    chosen = _kin(conn, track_id, seed_row, mine, placed, together, wanted, salt) if mine is not None and mine.family else _like(conn, track_id, seed_row, together, wanted, salt)
    # The songs that were played together get their bonus here: nothing else has it.
    scored: dict[int, tuple[float, str]] = {}
    for candidate, (partial, artist) in chosen.items():
        score = partial + (4 * together[candidate] / most_together + 2 if candidate in together else 0)
        if score > 0:
            scored[candidate] = (score, artist)
    return scored


def radio(conn: sqlite3.Connection, track_id: int, size: int = DEFAULT_SIZE, seed: int | None = None) -> list[dict[str, Any]]:
    """Songs that go with one song: the same sitting in your history, the same kind of music and time (when the kind of the song is known only songs of that kind, the same artist and those of the
    same sitting; see `_kin`), the same artist (a few), and what you tend to like. Returns the seed first, then the rest in an order that does not repeat an artist back to back."""
    size = max(2, min(int(size), MAX_SIZE))
    seed_row = conn.execute("SELECT id, artist, album_artist, genre, year FROM tracks WHERE id = ? AND is_missing = 0", (track_id,)).fetchone()
    if seed_row is None:
        return []
    seed_artist = _who(seed_row)
    rng = random.Random(f"radio:{track_id}:{seed}")
    salt = _salt(f"radio:{track_id}", seed if seed is not None else 0)
    scored = [(score + rng.random() * 0.5, candidate, artist) for candidate, (score, artist) in goes_with(conn, track_id, seed_row, size * CANDIDATES_PER_PLACE, salt).items()]
    scored.sort(reverse=True)
    return tracks_by_ids(conn, [track_id, *(candidate for candidate, _ in _apart(spread(scored, size - 1, max(2, size // 3)), seed_artist))])


def spread(scored: list[tuple[float, int, str]], count: int, cap: int) -> list[tuple[int, str]]:
    """The first `count` songs of a list that is best first, with no more than `cap` of one artist: how a radio and a list of recommendations are kept from being one artist's songs."""
    per_artist: dict[str, int] = {}
    picked: list[tuple[int, str]] = []
    for _, candidate, artist in scored:
        if per_artist.get(artist, 0) >= cap:
            continue
        per_artist[artist] = per_artist.get(artist, 0) + 1
        picked.append((candidate, artist))
        if len(picked) >= count:
            break
    return picked

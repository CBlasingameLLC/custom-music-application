"""The DJ's sets: a programme of short runs, each with an idea that is named and counted, instead of one song at a time.

A queue that is chosen song by song, each from the best of what is left, has no shape: it is a shuffle that knows what you like. A DJ has a shape. Here it is a run of three to five songs that belong together for
a reason the history can give, and then another run for another reason:

* **album**: a run of an album in its own order (the order the artist chose, which the tracklist of 0.30.0 gives when the tags do not), from the top when the album is mostly new to you and from the song you play
  most when you know it. *You have played 3 of its 12 songs.*
* **artist**: more of one artist, from more than one album, the songs you know and some you do not. *You have played Radiohead 214 times.*
* **genre** and **era**: songs of one genre, or of one decade, by different artists.
* **together**: what you played within twenty minutes of the songs that are playing.
* **rediscover**: songs you played most in one year and have not played for 180 days or more.
* **fresh**: songs added in the last thirty days that you have not played.
* **single**: one song, chosen as the DJ always chose it, for a library with nothing else to offer and to fill the shares.

What keeps the programme from being the same set again and again:

* a set is never of the type the one before it was, and no more than the memory of the last three sets repeats a type without a cost;
* a theme (this album, this artist, this genre, this decade, this year) is not used again inside the last eight sets;
* a set whose artist was not heard in the last twelve songs counts for a little more;
* what is chosen keeps to the slider: the set that leaves the shares of familiar, rediscovered and new songs nearest to what the slider asks for counts for more, the others for less;
* the same ask gives the same sets, and another seed gives others.

Every song of a set says which set it is in, which song of it, and what was counted for the whole set, next to the reason it has on its own: nothing is said here that was not counted.
"""

from __future__ import annotations

import math
import sqlite3
import zlib
from collections import Counter, deque
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, timezone

from musictoolkit.recommend import dj

ALBUM, ARTIST, GENRE, ERA, TOGETHER, REDISCOVER, FRESH, SINGLE = "album", "artist", "genre", "era", "together", "rediscover", "fresh", "single"
TYPES = (ALBUM, ARTIST, GENRE, ERA, TOGETHER, REDISCOVER, FRESH, SINGLE)

ALBUM_ARTIST = "IFNULL(NULLIF(t.album_artist, ''), IFNULL(NULLIF(t.artist, ''), 'Unknown Artist'))"  # (as the library names the artist of an album: the index of the albums is of these two)
ALBUM_NAME = "IFNULL(NULLIF(t.album, ''), 'Unknown Album')"

SET_MIN, SET_MAX = 3, 5  # the songs in a set
ALBUM_MIN = 4  # an album has to have this many songs to be played as a run of itself
ALBUM_CANDIDATES = 24  # the albums of the library whose songs are read for each set that is chosen
GROUPS_TRIED = 8  # the artists, genres and decades looked into for each set that is chosen
TYPE_MEMORY = 3  # the last sets whose types count against a type
RECENT_SETS = 8  # the last sets whose themes are not used again
NOVELTY_WINDOW = 12  # the last songs whose artists are not "new to the ear"
FRESH_DAYS = 30  # a song added this recently, and not played, is fresh

# What a set is worth, besides how well its songs score. Judgment, not measurement: they are printed on the Settings card, and the tests keep each one in play.
TYPE_STOPS = {  # at Familiar (0), Mixed (0.5) and New to you (1), and the straight line between
    ALBUM: (0.4, 0.4, 0.4),
    ARTIST: (0.8, 0.4, 0.1),
    TOGETHER: (1.0, 0.7, 0.4),
    GENRE: (0.4, 0.6, 0.8),
    ERA: (0.4, 0.6, 0.8),
    REDISCOVER: (0.3, 0.8, 0.8),
    FRESH: (0.0, 0.5, 1.2),
    SINGLE: (-1.5, -1.5, -1.5),
}
ALBUM_BONUS = 0.4  # a run of an album is the thing a shuffle cannot do
PEN_TYPE = 1.2  # for each of the last three sets that were of the same type
NOVELTY = 0.5
CONTRAST = 0.5  # a set whose songs are of other genres than the set before it (or the song that is playing) counts for a little more
FIT_WEIGHT = 0.5  # per square of how far a set would move a kind's count from its share
SET_JITTER = 0.6  # how far a seeded draw may move a set from where its worth puts it
REST_SONG = 2.5  # what a song that was played just now loses, and half as much for each REST_HALF_LIFE_DAYS that have gone by since
REST_ARTIST = 1.2  # the same for the artist: a day of music that was all of one band does not begin the next day with that band
REST_HALF_LIFE_DAYS = 3.0


@dataclass
class Run:
    """Everything `dj.next_songs` has worked out by the time the songs are chosen, and the means of choosing and adding them."""

    conn: sqlite3.Connection
    ask: dj.Ask
    now: datetime
    zone: timezone
    local_hour: int
    count: int
    profile: dj.Profile
    answer: dj.Answer
    pool: dict[int, dj.Song]
    by_kind: dict[str, list[dj.Song]]
    hidden: set[int]
    skips: dict[int, float]
    sitting: Counter[str]
    seeds: list[sqlite3.Row]
    most_together: float
    played: deque[int]
    spread: deque[str]
    cap: int
    wanted: tuple[float, float, float]
    done: Counter[str]
    taken: set[int]
    rules: Callable[[int], tuple[set[int], str, set[str]]]
    pick_one: Callable[[], dj.Song | None]
    add: Callable[..., None]
    history: list[tuple[str, str]] = field(default_factory=list)  # the sets so far, before this ask and in it: (type, theme)
    albums: dict[tuple[str, str], list[dj.Song]] = field(default_factory=dict)  # the songs of the albums read so far, in the album's order
    genres: frozenset[str] = frozenset()  # the genres of the set before, or of the song that is playing: what the next set is a change from


@dataclass
class Plan:
    """A set that could be played next."""

    type: str
    key: str  # its theme: what makes two sets of one type the same set
    title: str
    why: str  # what was counted for the whole set
    songs: list[dj.Song]
    strength: float  # how well its songs score, on average
    artists: frozenset[str] = frozenset()
    bonus: float = 0.0


@dataclass(frozen=True)
class AlbumRow:
    artist: str  # as the library names it
    album: str
    songs: int
    played: int  # how many of them have been played
    plays: int
    last: int | None
    added: str | None


# ------------------------------------------------------------------------------------------------- choosing the sets


def fill(run: Run) -> None:
    """Add sets to the answer until it has the songs that were asked for (the last set is finished, so a few more may come)."""
    run.history = _history(run.ask.tail)
    run.genres = frozenset({(run.seeds[0]["genre"] or "").strip().casefold()} - {""}) if run.seeds else frozenset()
    here = [bool(run.by_kind[kind]) for kind in dj.KINDS]  # (a kind that the library has no songs of gives its share to the others, as it always did)
    total = sum(share for share, found in zip(run.wanted, here) if found) or 1.0
    run.wanted = tuple(share / total if found else 0.0 for share, found in zip(run.wanted, here))  # type: ignore[assignment]
    for songs in run.by_kind.values():  # (what was played lately is rested: without that, the songs that score best are the ones that were played yesterday, and every day begins as the one before did)
        for song in songs:
            song.score -= _rest(run, song)
        songs.sort(key=lambda s: (-s.score, s.id))
    while len(run.answer.picks) < run.count:
        plan = _best(run, _plans(run))
        if plan is None:
            song = run.pick_one()  # a library with nothing to make a set of: one song at a time, the rules loosening as they did before sets
            if song is None:
                break
            run.add(song)
            continue
        _commit(run, plan)


def _history(tail: tuple[tuple[str, str], ...]) -> list[tuple[str, str]]:
    """The sets the songs at the end of the queue belong to, oldest first (one tag for each song: the songs of a set are the tags that are the same; every single is a set of its own)."""
    out: list[tuple[str, str]] = []
    for kind, key in tail:
        if kind == SINGLE or not out or out[-1] != (kind, key):
            out.append((kind, key))
    return out


def _plans(run: Run) -> list[Plan]:
    blocked, again, full = run.rules(0)

    def ok(song: dj.Song) -> bool:
        return song.id not in run.taken and song.id not in blocked and song.id not in run.hidden and not (song.key and (song.key in full or song.key == again))

    found: list[Plan] = []
    for build in (_albums, _artists, _genres, _eras, _togethers, _rediscovers, _fresh):
        found += build(run, ok)
    found += _singles(run, ok)
    return found


def _sets(run: Run) -> list[tuple[str, str]]:
    """The sets so far, leaving out the songs that were played one at a time (they have no type and no theme to repeat)."""
    return [found for found in run.history if found[0] != SINGLE]


def _best(run: Run, plans: list[Plan]) -> Plan | None:
    sets = _sets(run)
    last = sets[-1][0] if sets else ""
    themes = set(sets[-RECENT_SETS:])
    allowed = [p for p in plans if p.type != last and (p.type, p.key) not in themes]  # (a song played alone is no set: it is never the type before it, and has no theme to come back)
    if not allowed:
        return None
    return max(allowed, key=lambda p: (_value(run, p), p.type, p.key))


def _type_weight(kind: str, mix: float) -> float:
    mix = min(max(float(mix), 0.0), 1.0)
    low, mid, high = TYPE_STOPS[kind]
    return low + (mid - low) * (mix / 0.5) if mix <= 0.5 else mid + (high - mid) * ((mix - 0.5) / 0.5)


def _fit(run: Run, plan: Plan) -> float:
    """How far the shares would be from what the slider asks for with this set added (0 is on the mark; a set of the wrong kind of song is a long way off)."""
    added = Counter(song.kind for song in plan.songs)
    total = sum(run.done.values()) + len(plan.songs)
    off = sum((run.done[kind] + added[kind] - run.wanted[i] * total) ** 2 for i, kind in enumerate(dj.KINDS))
    return -FIT_WEIGHT * off


def _value(run: Run, plan: Plan) -> float:
    recent = [kind for kind, _ in _sets(run)[-TYPE_MEMORY:]]
    value = plan.strength + plan.bonus + _type_weight(plan.type, run.ask.mix) + _fit(run, plan) - PEN_TYPE * recent.count(plan.type)
    if plan.artists and not plan.artists & set(list(run.spread)[-NOVELTY_WINDOW:]):
        value += NOVELTY
    if run.genres and _genres_of(plan) and not _genres_of(plan) & run.genres:
        value += CONTRAST
    return value + SET_JITTER * dj._unit(zlib.crc32(f"{plan.type}:{plan.key}".encode()), run.ask.seed * 1000 + len(run.history))


def _genres_of(plan: Plan) -> frozenset[str]:
    return frozenset(song.genre.casefold() for song in plan.songs if song.genre)


def _rest(run: Run, song: dj.Song) -> float:
    """What a song loses for having been played lately, and what it loses for its artist having been."""
    now = int(run.now.timestamp())
    lost = 0.0
    if song.last_played is not None:
        lost += REST_SONG * 0.5 ** (max(now - song.last_played, 0) / (REST_HALF_LIFE_DAYS * dj.DAY))
    artist = run.profile.artist_last.get(song.key)
    if artist is not None:
        lost += REST_ARTIST * 0.5 ** (max(now - artist, 0) / (REST_HALF_LIFE_DAYS * dj.DAY))
    return lost


def _size(run: Run, key: str) -> int:
    return SET_MIN + zlib.crc32(f"{run.ask.seed}:{len(run.answer.picks)}:{key}".encode()) % (SET_MAX - SET_MIN + 1)


# What a song says of itself inside a set comes first (how often it was played, that it is a favorite); what the set already says (the artist, the genre, the years) is left to the set.
SET_SAYS = {ARTIST: "artist", GENRE: "genre", ERA: "era"}
OWN_FIRST = 5.0


def _commit(run: Run, plan: Plan) -> None:
    if plan.type == SINGLE:
        run.add(plan.songs[0])
    else:
        total = len(plan.songs)
        weigh = {"song": OWN_FIRST, "favorite": OWN_FIRST, **({SET_SAYS[plan.type]: -OWN_FIRST} if plan.type in SET_SAYS else {})}
        for number, song in enumerate(plan.songs, start=1):
            dj._words(song, run.now, run.local_hour, run.seeds, run.zone, weigh)
            own = [text for _, text in song.reasons[:2]]
            where = f"{plan.title} ({number} of {total})"
            run.add(
                song, f"{where}: {own[0]}" if own else where, [plan.why, *own],
                {"type": plan.type, "key": plan.key, "title": plan.title, "n": number, "of": total, "why": plan.why}, own[0] if own else "",
            )
    run.history.append((plan.type, plan.key))
    if _genres_of(plan):
        run.genres = _genres_of(plan)


# ------------------------------------------------------------------------------------------------- the sets there could be


def _mean(songs: list[dj.Song]) -> float:
    return sum(song.score for song in songs) / len(songs)


def _distinct(songs: list[dj.Song], size: int) -> list[dj.Song]:
    """The best songs, one for each artist, up to `size` (fewer when there are not enough artists)."""
    seen: set[str] = set()
    out: list[dj.Song] = []
    for song in sorted(songs, key=lambda s: (-s.score, s.id)):
        if song.key in seen:
            continue
        seen.add(song.key)
        out.append(song)
        if len(out) == size:
            break
    return out


def _artists(run: Run, ok: Callable[[dj.Song], bool]) -> list[Plan]:
    groups: dict[str, list[dj.Song]] = {}
    for song in run.pool.values():
        if song.key and ok(song):
            groups.setdefault(song.key, []).append(song)
    ranked = sorted((g for g in groups.values() if len(g) >= SET_MIN), key=lambda g: (-sum(sorted((s.score for s in g), reverse=True)[:SET_MAX]), g[0].key))
    used = Counter(run.spread)
    plans: list[Plan] = []
    for group in ranked[:GROUPS_TRIED]:
        key = group[0].key
        size = min(_size(run, key), len(group))
        if used[key] + size > run.cap:
            continue
        chosen: list[dj.Song] = []
        albums: Counter[str] = Counter()
        ordered = sorted(group, key=lambda s: (-s.score, s.id))
        for song in ordered:  # (no more than two from one album while there are others: a run of one artist is not a run of one album)
            if albums[song.album] < 2:
                chosen.append(song)
                albums[song.album] += 1
            if len(chosen) == size:
                break
        have = {song.id for song in chosen}
        for song in ordered:
            if len(chosen) == size:
                break
            if song.id not in have:
                chosen.append(song)
        artist = chosen[0].artist or chosen[0].album_artist
        new = sum(1 for song in chosen if song.kind == "new")
        plays = chosen[0].artist_plays
        why = f"You have played {artist} {dj._times(plays)}" if plays else f"You have not played {artist} yet"
        if plays and new:
            why += f", and {new} of these {'songs has' if new == 1 else 'songs have'} never been played"
        plans.append(Plan(ARTIST, key, f"More of {artist}", why, chosen, _mean(chosen), frozenset({key})))
    return plans


def _genres(run: Run, ok: Callable[[dj.Song], bool]) -> list[Plan]:
    groups: dict[str, list[dj.Song]] = {}
    for song in run.pool.values():
        if song.genre and ok(song):
            groups.setdefault(song.genre.casefold(), []).append(song)
    ranked = sorted((g for g in groups.values() if len({s.key for s in g}) >= SET_MIN), key=lambda g: (-sum(sorted((s.score for s in g), reverse=True)[:SET_MAX]), g[0].genre.casefold()))
    plans: list[Plan] = []
    for group in ranked[:GROUPS_TRIED]:
        chosen = _distinct(group, min(_size(run, group[0].genre.casefold()), len({s.key for s in group})))
        spelling = Counter(song.genre for song in group).most_common(1)[0][0]
        plans.append(Plan(GENRE, spelling.casefold(), f"More {spelling}", f"{len(chosen)} artists in {spelling}", chosen, _mean(chosen), frozenset(s.key for s in chosen)))
    return plans


def _eras(run: Run, ok: Callable[[dj.Song], bool]) -> list[Plan]:
    groups: dict[int, list[dj.Song]] = {}
    for song in run.pool.values():
        if song.year and ok(song):
            groups.setdefault(song.year // 10 * 10, []).append(song)
    ranked = sorted((g for g in groups.items() if len({s.key for s in g[1]}) >= SET_MIN), key=lambda g: (-sum(sorted((s.score for s in g[1]), reverse=True)[:SET_MAX]), g[0]))
    plans: list[Plan] = []
    for decade, group in ranked[:GROUPS_TRIED]:
        chosen = _distinct(group, min(_size(run, str(decade)), len({s.key for s in group})))
        plans.append(Plan(ERA, str(decade), f"From the {decade}s", f"{len(chosen)} artists, all from the {decade}s", chosen, _mean(chosen), frozenset(s.key for s in chosen)))
    return plans


def _togethers(run: Run, ok: Callable[[dj.Song], bool]) -> list[Plan]:
    close = [song for song in run.pool.values() if song.together > 0 and ok(song)]
    if len({s.key for s in close}) < SET_MIN:
        return []
    close.sort(key=lambda s: (-s.together, -s.score, s.id))
    seen: set[str] = set()
    chosen: list[dj.Song] = []
    for song in close:
        if song.key in seen:
            continue
        seen.add(song.key)
        chosen.append(song)
        if len(chosen) == _size(run, TOGETHER):
            break
    seed = chosen[0].together_seed or "a song in this queue"
    return [Plan(TOGETHER, seed, "Played together", f"You played each of these within 20 minutes of “{seed}”", chosen, _mean(chosen), frozenset(s.key for s in chosen))]


def _rediscovers(run: Run, ok: Callable[[dj.Song], bool]) -> list[Plan]:
    groups: dict[int, list[dj.Song]] = {}
    for song in run.pool.values():
        if song.kind == "rediscover" and song.best_year and ok(song):
            groups.setdefault(song.best_year, []).append(song)
    ranked = sorted((g for g in groups.items() if len({s.key for s in g[1]}) >= SET_MIN), key=lambda g: (-sum(sorted((s.score for s in g[1]), reverse=True)[:SET_MAX]), g[0]))
    plans: list[Plan] = []
    for year, group in ranked[:GROUPS_TRIED]:
        chosen = _distinct(group, min(_size(run, str(year)), len({s.key for s in group})))
        why = f"{len(chosen)} songs you played most in {year}, and not for {dj.FORGOTTEN_DAYS} days or more"
        plans.append(Plan(REDISCOVER, str(year), f"Back to {year}", why, chosen, _mean(chosen), frozenset(s.key for s in chosen)))
    return plans


def _fresh(run: Run, ok: Callable[[dj.Song], bool]) -> list[Plan]:
    new = [song for song in run.pool.values() if song.kind == "new" and song.added is not None and (run.now - song.added).days <= FRESH_DAYS and ok(song)]
    if len({s.key for s in new}) < SET_MIN:
        return []
    chosen = _distinct(new, min(_size(run, FRESH), len({s.key for s in new})))
    return [Plan(FRESH, FRESH, "Just added", f"{len(chosen)} songs added in the last {FRESH_DAYS} days that you have not played", chosen, _mean(chosen), frozenset(s.key for s in chosen))]


def _singles(run: Run, ok: Callable[[dj.Song], bool]) -> list[Plan]:
    plans: list[Plan] = []
    for kind in dj.KINDS:
        song = next((s for s in run.by_kind[kind] if ok(s)), None)
        if song is not None:
            plans.append(Plan(SINGLE, str(song.id), "", "", [song], song.score))
    return plans


# ------------------------------------------------------------------------------------------------- albums


def _albums(run: Run, ok: Callable[[dj.Song], bool]) -> list[Plan]:
    now_epoch = int(run.now.timestamp())
    themes = {key for kind, key in _sets(run)[-RECENT_SETS:] if kind == ALBUM}
    used = Counter(run.spread)
    wanted: list[tuple[float, AlbumRow]] = []
    for row in _album_index(run.conn):
        key = f"{row.artist} | {row.album}"
        if key in themes:
            continue
        artist = dj.artist_key(row.artist)
        affinity = math.log1p(run.profile.artist_plays.get(artist, 0)) / math.log1p(run.profile.max_artist_plays)
        rested = 1.0 if row.last is None else min(1.0, max(0.0, (now_epoch - row.last) / (30 * dj.DAY)))
        added = dj._parse_added(row.added)
        recent = max(0.0, 1.0 - (run.now - added).days / 60) if added is not None else 0.0
        know = row.played / row.songs
        quick = affinity + 0.6 * rested + (0.5 * recent if not row.played else 0.3 * know) + 0.4 * dj._unit(zlib.crc32(key.encode()), run.ask.seed * 1000 + len(run.history))
        wanted.append((quick, row))
    wanted.sort(key=lambda item: (-item[0], item[1].artist, item[1].album))
    plans: list[Plan] = []
    for _, row in wanted[:ALBUM_CANDIDATES]:
        songs = _album_songs(run, row)
        usable = [song for song in songs if ok(song)]
        if len(usable) < SET_MIN:
            continue
        size = min(_size(run, f"{row.artist}|{row.album}"), len(usable))
        start = 0 if row.played * 3 < row.songs else min(max(range(len(usable)), key=lambda i: (usable[i].score, -i)), len(usable) - size)
        chosen = usable[start:start + size]
        if any(used[artist] + n > run.cap for artist, n in Counter(song.key for song in chosen).items()):
            continue
        played = f"You have played {row.played} of its {row.songs} songs" if 0 < row.played < row.songs else (
            f"You have not played any of its {row.songs} songs" if not row.played else f"You have played all {row.songs} of its songs")
        key = f"{row.artist} | {row.album}"
        plans.append(Plan(ALBUM, key, f"From the album “{row.album}”", played, chosen, _mean(chosen), frozenset({chosen[0].key}), ALBUM_BONUS))
    return plans


def _album_index(conn: sqlite3.Connection) -> list[AlbumRow]:
    """The albums of the library that have enough songs for a run, with how much of each has been played (kept until the library or the history changes)."""

    def read() -> list[AlbumRow]:
        rows = conn.execute(
            f"SELECT {ALBUM_ARTIST} AS aa, {ALBUM_NAME} AS al, COUNT(*) AS n, SUM(CASE WHEN COALESCE(h.plays, 0) > 0 THEN 1 ELSE 0 END) AS played, COALESCE(SUM(h.plays), 0) AS plays, "
            "MAX(h.last_played) AS last, MAX(t.date_added) AS added FROM tracks t LEFT JOIN track_plays h ON h.track_id = t.id WHERE t.is_missing = 0 AND t.no_audio = 0 "
            "GROUP BY aa, al HAVING n >= ? AND al <> ?",
            (ALBUM_MIN, dj.UNKNOWN_ALBUM),
        ).fetchall()
        return [AlbumRow(r["aa"], r["al"], r["n"], r["played"], r["plays"], r["last"], r["added"]) for r in rows]

    return dj._held_read(conn, ("albums",), read)


def _album_songs(run: Run, row: AlbumRow) -> list[dj.Song]:
    """The songs of an album in its own order, each with its score (the ones the pool has are the ones it has)."""
    if (row.artist, row.album) in run.albums:
        return run.albums[(row.artist, row.album)]
    now_epoch = int(run.now.timestamp())
    found = run.conn.execute(
        f"SELECT {dj.SONG_COLUMNS} FROM tracks t LEFT JOIN track_plays h ON h.track_id = t.id LEFT JOIN track_order o ON o.track_id = t.id "
        f"WHERE t.is_missing = 0 AND t.no_audio = 0 AND {ALBUM_ARTIST} = ? AND {ALBUM_NAME} = ? "
        "ORDER BY (o.track_id IS NULL), COALESCE(o.disc, t.disc_number, 0), COALESCE(o.position, t.track_number, 0), t.id",
        (row.artist, row.album),
    ).fetchall()
    songs = [run.pool.get(r["id"]) or dj._song(r, now_epoch) for r in found]
    fresh = [song for song in songs if song.id not in run.pool]  # (the ones of the pool were rested when the sets began)
    if fresh:
        hours = dj._hours(run.conn, [s.id for s in fresh if s.plays >= dj.TIME_MIN_PLAYS], run.ask.offset_minutes)
        years = dj._best_years(run.conn, [s.id for s in fresh if s.kind == "rediscover"], run.ask.offset_minutes)
        for song in fresh:
            song.hours = hours.get(song.id)
            if song.id in years:
                song.best_year, song.best_year_n = years[song.id]
            dj._score(song, run.now, run.ask.seed, run.profile, run.seeds, run.most_together, run.skips, run.sitting, run.local_hour)
            song.score -= _rest(run, song)
    run.albums[(row.artist, row.album)] = songs
    return songs


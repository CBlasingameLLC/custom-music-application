"""What to get next: the albums that would bring the most of what a person plays into their library.

The listening history says which songs a person plays and how often; the library says which of them they have. Getting an album brings in all of its songs at once, so the best
album to get next is the one that covers the most plays that are not covered yet, and the one after it is the one that covers the most of what is then left. That is the
maximum-coverage problem, and taking the best album at each step is the usual answer to it: the list comes with its reasons (these songs, played this often) and with the share
of everything played that each album brings in, so the person can see where the list stops being worth the trouble.

What counts
- A play counts when it lasted 30 seconds (the length Spotify counts a stream from) or when its length is not known (a play made here). A song that was skipped is not a song played.
- Songs, albums and artists are compared by name with case, accents and punctuation left out, and with "(Remastered 2009)", "(Deluxe)", "(feat. ...)" and the like left off:
  the history has Spotify's names and the library has what the files say, and they differ in exactly these ways.
- A liked song counts as three more plays and a saved album as eight, because choosing something says more than playing it does; an artist who is followed is shown as such.
- A song counts as in the library when a song of that name by that artist (or by the artist the album is credited to) is there, on whichever album.

The order
- "broad" takes an artist's second album at half the worth it has and the third at a quarter, so that fifty albums reach thirty artists and not eight. "plays" takes them as they are.
- The share each album brings in is always counted in plays, whatever the order is.

Nothing is downloaded: each album carries links to look it up, the way Discover does.
"""

from __future__ import annotations

import csv
import heapq
import io
import re
import sqlite3
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime, timezone
from functools import lru_cache
from typing import Any
from urllib.parse import quote_plus
import unicodedata

MIN_LISTEN_MS = 30_000  # a play of this many milliseconds or more is a song played; less is a song skipped
LIKED_WEIGHT = 3  # a liked song counts as this many more plays
SAVED_WEIGHT = 8  # a saved album counts as this many plays, as long as the library has none of it
BROAD_DISCOUNT = 0.5  # in the broad order, each further album by an artist is worth this much of the one before
MIN_GAIN = 3  # an album that would bring in less than this many plays is not worth a line
MAX_ITEMS = 500
CURVE_AT = (10, 25, 50, 100, 250, 500)  # the lengths of list the coverage is told for
DAYS_IN_YEAR = 365.25
NOT_AN_ARTIST = {"", "unknown", "unknownartist", "various", "variousartists", "va"}
MODES = ("broad", "plays")
PERIODS = {"all": None, "3y": 3, "1y": 1}
MAX_NAME = 300  # characters of a name kept: no real name is longer


# ------------------------------------------------------------ names

_ASCII_NOISE = re.compile(r"[^a-z0-9]")
_BRACKETED = re.compile(r"\s*[(\[][^()\[\]]*[)\]]")
_DASHES = re.compile(r"\s+[–—]\s+")
_YEAR_ONLY = re.compile(r"(?:19|20)\d\d")
_LEADING_THE = re.compile(r"^\s*the\s+", re.IGNORECASE)
_FEATURING = re.compile(r"\s*(?:\bfeat\b\.?|\bft\b\.?|\bfeaturing\b|;|/|,|\bwith\b)\s*", re.IGNORECASE)
_SONG_NOISE = re.compile(r"\b(?:remaster(?:ed)?|mono|stereo|version|edit|mix|explicit|clean|bonus|feat|ft|featuring|with)\b", re.IGNORECASE)
_ALBUM_NOISE = re.compile(
    r"\b(?:deluxe|expanded|remaster(?:ed)?|anniversary|edition|reissue|bonus|version|mono|stereo|explicit|clean|collector|special|platinum|legacy|digital|standard)\b", re.IGNORECASE
)
# What says that an album is another edition of the same songs (a remaster, a mono mix, the clean cut) and what says that it has more songs than the one it is an edition of (a deluxe edition):
# the first are one album with it, the second are an album of their own that has the songs of the first on it too.
_EXPANSION = re.compile(r"\b(?:deluxe|expanded|anniversary|bonus|collector|special|platinum|legacy)\b", re.IGNORECASE)


def fold(text: Any) -> str:
    """The name with case, accents, spaces and punctuation taken out: what two spellings of one name have in common."""
    text = str(text or "").casefold()
    if text.isascii():
        kept = _ASCII_NOISE.sub("", text)
    else:
        letters = []
        for ch in text:
            base = unicodedata.normalize("NFKD", ch)
            if base[0].isascii() and all(unicodedata.combining(c) for c in base[1:]):
                ch = base[0]  # é is e; a letter of another script stays as it is
            if ch.isalnum() or unicodedata.category(ch).startswith("M"):
                letters.append(ch)
        kept = "".join(letters)
    return kept or "".join(text.split())  # (a name that is all symbols, like the album "+" or the band "!!!", is still a name: only its spaces are taken out)


def _without(text: str, noise: re.Pattern) -> str:
    """The name without its bracketed parts and its last " - ..." part that say which edition or version it is, and the year that comes before that part ("Hand of Doom - 2012 - Remaster")."""
    text = _DASHES.sub(" - ", str(text or ""))
    text = _BRACKETED.sub(lambda found: "" if noise.search(found.group()) else found.group(), text)
    head, dash, tail = text.rpartition(" - ")
    if not (dash and head.strip() and noise.search(tail)):
        return text
    before, before_dash, year = head.rpartition(" - ")
    if before_dash and before.strip() and _YEAR_ONLY.fullmatch(year.strip()):  # (the year of the remaster is part of the part that says so)
        return before
    return head


@lru_cache(maxsize=1 << 18)
def artist_key(name: Any) -> str:
    return fold(_LEADING_THE.sub("", str(name or "")))


def song_name(title: Any) -> str:
    """The title of a song as it is asked for: without its bracketed parts and its last " - ..." part that only say which version it is (feat., remastered, edit, mix...)."""
    plain = " ".join(str(title or "").split())
    return " ".join(_without(plain, _SONG_NOISE).split()) or plain


@lru_cache(maxsize=1 << 18)
def title_key(title: Any) -> str:
    return fold(_without(title, _SONG_NOISE)) or fold(title)


@lru_cache(maxsize=1 << 18)
def album_key(album: Any) -> str:
    return fold(_without(album, _ALBUM_NOISE)) or fold(album)


class _Reissue:
    """The part of an album's name that only says it is a re-release of the same songs: a part that has one of the words of `_ALBUM_NOISE` and none that says it has more songs."""

    @staticmethod
    def search(part: str) -> bool:
        return bool(_ALBUM_NOISE.search(part)) and not _EXPANSION.search(part)


def _edition_parts(album: Any) -> list[str]:
    """The parts of an album's name that can say which edition it is: the bracketed ones, and what follows the last " - "."""
    text = _DASHES.sub(" - ", str(album or ""))
    parts = [found.group() for found in _BRACKETED.finditer(text)]
    head, dash, tail = text.rpartition(" - ")
    if dash and head.strip():
        parts.append(tail)
    return parts


def is_expansion(album: Any) -> bool:
    """Does the name say that the album is an edition with more songs than the plain one (Deluxe, Expanded, Anniversary, Bonus, Collector's, Special, Platinum, Legacy)? Only the part of the name
    that says which edition it is counts: an album that is called "Special" is not one."""
    return any(_EXPANSION.search(part) for part in _edition_parts(album))


# What says that an album holds other recordings of the songs of another album (its instrumentals, its remixes, a live album, an acoustic one, a piano mix): its songs have the names of the
# others and nearly their lengths, and are not them. Some words say it wherever they are in the name, some only in the part that says which edition it is ("Live Through This" is not live).
_ALTERNATE_WORD = re.compile(r"\b(?:instrumentals?|remix(?:es|ed)?|karaoke|acoustic|unplugged|a\s?cap{1,2}ella|demos?)\b", re.IGNORECASE)
_ALTERNATE_PART = re.compile(r"\b(?:live|mix(?:es)?|sessions?|stripped|reimagined|rehearsals?|outtakes?|rarities)\b", re.IGNORECASE)
_ALTERNATE_LEAD = re.compile(r"^\s*live\s+(?:at|in|from|on|with)\b", re.IGNORECASE)


def is_alternate(album: Any) -> bool:
    """Does the name say that the album holds other recordings of songs and not the songs themselves ("Madvillainy Instrumentals", "Blue - Piano Mix", "Dirt (Live)", "Live at Leeds", "Songs
    (Acoustic)")? Such an album neither lends a song to another album nor takes one from it."""
    text = str(album or "")
    return bool(_ALTERNATE_WORD.search(text) or _ALTERNATE_LEAD.match(text) or any(_ALTERNATE_PART.search(part) for part in _edition_parts(text)))


_FILLER = re.compile(r"\b(?:edition|version|remaster(?:ed)?|reissue|standard|digital|explicit|clean|mono|stereo)\b", re.IGNORECASE)


@lru_cache(maxsize=1 << 18)
def edition_key(album: Any) -> str:
    """`album_key` for the places where an edition with more songs is an album of its own ("Graduation" and "Graduation (Deluxe Edition)" are two albums, "Dirt" and "Dirt (2022 Remaster)" are one).
    "(Deluxe Edition)", "[Deluxe]" and "- Deluxe Version" are one edition: of the part that says it has more songs, the words that only say it is an edition are taken out."""
    text = _without(album, _Reissue)  # type: ignore[arg-type]
    text = _BRACKETED.sub(lambda found: _FILLER.sub(" ", found.group()) if _EXPANSION.search(found.group()) else found.group(), text)
    head, dash, tail = text.rpartition(" - ")
    if dash and head.strip() and _EXPANSION.search(tail):
        text = f"{head} - {_FILLER.sub(' ', tail)}"
    return fold(text) or fold(album)


@lru_cache(maxsize=1 << 18)
def artist_keys(name: str) -> tuple[str, ...]:
    """The artist a song is filed under in the library, and the one before "feat." or a comma: files say "A feat. B" where the history says "A"."""
    keys = {artist_key(name), artist_key(_FEATURING.split(name, 1)[0])}
    return tuple(sorted(key for key in keys if key and key not in NOT_AN_ARTIST))


def clip(text: Any) -> str:
    return str(text or "").strip()[:MAX_NAME]


# ------------------------------------------------------------ what is played, what is had, what is wanted

@dataclass
class Song:
    artist: str
    title: str
    plays: int = 0
    liked: bool = False
    owned: bool = False

    @property
    def weight(self) -> int:
        return self.plays + (LIKED_WEIGHT if self.liked else 0)


@dataclass
class Album:
    artist_key: str
    album_key: str
    artist: str
    album: str
    songs: set[tuple[str, str]] = field(default_factory=set)
    plays: int = 0
    ms: int = 0
    first: int | None = None
    last: int | None = None
    saved: bool = False
    had: bool = False  # the library has a song of it

    @property
    def sort(self) -> str:
        return f"{self.artist_key}\0{self.album_key}"


HEARD = """
SELECT MIN(artist) AS artist, MIN(album) AS album, MIN(title) AS title, COUNT(*) AS plays, SUM(ms) AS ms, MIN(at) AS first, MAX(at) AS last FROM (
  SELECT COALESCE(NULLIF(TRIM(h.raw_artist_name), ''), NULLIF(TRIM(t.artist), '')) AS artist,
         COALESCE(NULLIF(TRIM(h.raw_album_name), ''), NULLIF(TRIM(t.album), '')) AS album,
         COALESCE(NULLIF(TRIM(h.raw_track_name), ''), NULLIF(TRIM(t.title), '')) AS title,
         COALESCE(h.ms_played, 0) AS ms, h.played_at_epoch AS at
  FROM play_history h LEFT JOIN tracks t ON t.id = h.track_id
  WHERE h.played_at_epoch >= :start AND (h.ms_played IS NULL OR h.ms_played >= :min_ms)
)
GROUP BY LOWER(IFNULL(artist, '')), LOWER(IFNULL(album, '')), LOWER(IFNULL(title, ''))
ORDER BY plays DESC, artist, title
"""


# What was read from the database is kept, with a mark of what it was read from, until that changes: a long history takes a second or more to group (a few seconds on a small
# computer), and the order and the period are chosen again and again on one screen. The marks are cheap sums over the tables, which change whenever a row is added, removed or retagged.
_REMEMBERED: dict[tuple, tuple[tuple, Any]] = {}
MAX_REMEMBERED = 6
HISTORY_MARK = "SELECT COUNT(*), COALESCE(MAX(id), 0), COALESCE(SUM(played_at_epoch), 0), COALESCE(SUM(COALESCE(ms_played, -1)), 0), COALESCE(SUM(track_id IS NULL), 0) FROM play_history"
LIBRARY_MARK = (
    "SELECT COUNT(*), COALESCE(MAX(id), 0), COALESCE(SUM(is_missing), 0), COALESCE(SUM(file_mtime), 0), "
    "COALESCE(SUM(LENGTH(COALESCE(title, '')) + 3 * LENGTH(COALESCE(artist, '')) + 7 * LENGTH(COALESCE(album, '')) + 11 * LENGTH(COALESCE(album_artist, ''))), 0) FROM tracks"
)


def _remembered(conn: sqlite3.Connection, what: tuple, mark_sql: str, read: Any) -> Any:
    """`read()`'s answer for this database, kept until the mark of the table it reads changes."""
    file = conn.execute("PRAGMA database_list").fetchone()[2]
    if not file:  # (a database that is not a file has no name to tell it from another by)
        return read()
    mark = tuple(conn.execute(mark_sql).fetchone())
    key = (file, *what)
    held = _REMEMBERED.get(key)
    if held and held[0] == mark:
        return held[1]
    value = read()
    while len(_REMEMBERED) >= MAX_REMEMBERED:
        _REMEMBERED.pop(next(iter(_REMEMBERED)))
    _REMEMBERED[key] = (mark, value)
    return value


def read_history(conn: sqlite3.Connection, start: int) -> tuple[dict[tuple[str, str], Song], dict[tuple[str, str], Album], int]:
    """The songs played since `start` and the albums they are on, and how many plays had no artist or no song to say."""
    rows = _remembered(conn, ("history", start // 86400), HISTORY_MARK, lambda: [tuple(row) for row in conn.execute(HEARD, {"start": start, "min_ms": MIN_LISTEN_MS})])
    songs: dict[tuple[str, str], Song] = {}
    albums: dict[tuple[str, str], Album] = {}
    unnamed = 0
    for artist, album_name, title, plays, ms, first, last in rows:
        who, what = artist_key(artist), title_key(title)
        if not who or who in NOT_AN_ARTIST or not what:
            unnamed += plays
            continue
        key = (who, what)
        song = songs.get(key)
        if song is None:
            song = songs[key] = Song(clip(artist), clip(title))
        song.plays += plays
        which = album_key(album_name)
        if which:
            album = albums.get((who, which))
            if album is None:
                album = albums[(who, which)] = Album(who, which, clip(artist), clip(album_name))
            album.songs.add(key)
            album.plays += plays
            album.ms += ms or 0
            album.first = first if album.first is None else min(album.first, first)
            album.last = last if album.last is None else max(album.last, last)
    return songs, albums, unnamed


def read_library(conn: sqlite3.Connection) -> tuple[set[tuple[str, str]], set[tuple[str, str]]]:
    """(artist, song) and (artist, album) for everything in the library, with every name an artist is filed under."""

    def read() -> tuple[set[tuple[str, str]], set[tuple[str, str]]]:
        songs: set[tuple[str, str]] = set()
        albums: set[tuple[str, str]] = set()
        for artist, album_artist, album, title in conn.execute("SELECT artist, album_artist, album, title FROM tracks WHERE is_missing = 0").fetchall():
            what, which = title_key(title), album_key(album)
            for name in (artist, album_artist):
                for who in artist_keys(str(name or "")):
                    if what:
                        songs.add((who, what))
                    if which:
                        albums.add((who, which))
        return songs, albums

    return _remembered(conn, ("library",), LIBRARY_MARK, read)


def merge_saved(conn: sqlite3.Connection, songs: dict, albums: dict) -> set[str]:
    """What the person saved or liked on Spotify joins what they played. Returns the artists they follow."""
    followed: set[str] = set()
    for row in conn.execute("SELECT kind, artist, album, title FROM spotify_saved"):
        who = artist_key(row["artist"])
        if not who or who in NOT_AN_ARTIST:
            continue
        if row["kind"] == "artist":
            followed.add(who)
            continue
        which = album_key(row["album"])
        album = albums.setdefault((who, which), Album(who, which, clip(row["artist"]), clip(row["album"]))) if which else None
        if row["kind"] == "album" and album:
            album.saved = True
        elif row["kind"] == "song" and title_key(row["title"]):
            key = (who, title_key(row["title"]))
            songs.setdefault(key, Song(clip(row["artist"]), clip(row["title"]))).liked = True
            if album:
                album.songs.add(key)
    return followed


def read_hidden(conn: sqlite3.Connection) -> set[tuple[str, str]]:
    return {(artist_key(row["artist"]), album_key(row["album"])) for row in conn.execute("SELECT artist, album FROM plan_hidden")}


# ------------------------------------------------------------ choosing

def choose(albums: list[Album], songs: dict[tuple[str, str], Song], discount: float, depth: int, min_gain: float) -> list[dict[str, Any]]:
    """The albums in the order to get them. Each step takes the album that would bring in the most that is not in the library or already chosen. What an album would bring in
    can only go down as others are chosen, so an album is looked at again only when it comes to the top (the usual way to do this over a long list without looking at every album each time)."""
    covered = {key for key, song in songs.items() if song.owned}
    taken: Counter[str] = Counter()

    def value(album: Album) -> tuple[int, int]:
        gain = plays = 0
        for key in album.songs:
            if key not in covered:
                gain += songs[key].weight
                plays += songs[key].plays
        if album.saved and not album.had:
            gain += SAVED_WEIGHT
        return gain, plays

    heap: list[tuple[float, str, int, int]] = []
    for index, album in enumerate(albums):
        gain, _ = value(album)
        if gain >= min_gain:
            heap.append((-gain, album.sort, index, 0))
    heapq.heapify(heap)
    picks: list[dict[str, Any]] = []
    while heap and len(picks) < depth:
        _, order, index, stamp = heapq.heappop(heap)
        album = albums[index]
        gain, plays = value(album)
        score = gain * discount ** taken[album.artist_key]
        if stamp != len(picks):  # worked out before the last choice: say what it is worth now, and put it back
            if score >= min_gain:
                heapq.heappush(heap, (-score, order, index, len(picks)))
            continue
        news = [key for key in album.songs if key not in covered]
        covered.update(news)
        taken[album.artist_key] += 1
        picks.append({"album": album, "plays": plays, "news": news})
    return picks


def _year(epoch: int | None) -> int | None:
    return datetime.fromtimestamp(epoch, timezone.utc).year if epoch else None


def search_links(artist: str, album: str) -> list[dict[str, str]]:
    """Where to look at it. Getting the music stays a deliberate step: nothing is downloaded."""
    query = quote_plus(f"{artist} {album}".strip())
    return [
        {"label": "MusicBrainz", "url": f"https://musicbrainz.org/search?query={query}&type=release_group&method=indexed"},
        {"label": "Bandcamp", "url": f"https://bandcamp.com/search?q={query}"},
        {"label": "YouTube", "url": f"https://www.youtube.com/results?search_query={query}"},
    ]


def plan(conn: sqlite3.Connection, *, mode: str = "broad", years: float | None = None, limit: int = 100, min_gain: float = MIN_GAIN, now: datetime | None = None) -> dict[str, Any]:
    """The albums to get, in order, with what each brings in and how much of all that is played the library would then hold."""
    if mode not in MODES:
        raise ValueError(f"order must be one of {', '.join(MODES)}")
    now = now or datetime.now(timezone.utc)
    start = max(0, int(now.timestamp() - years * DAYS_IN_YEAR * 86400)) if years else 0
    songs, albums, unnamed = read_history(conn, start)
    followed = merge_saved(conn, songs, albums)
    own_songs, own_albums = read_library(conn)
    for key, song in songs.items():
        song.owned = key in own_songs
    for key, album in albums.items():
        album.had = key in own_albums
    hidden = read_hidden(conn)
    candidates = [album for key, album in sorted(albums.items()) if key not in hidden]
    picks = choose(candidates, songs, BROAD_DISCOUNT if mode == "broad" else 1.0, MAX_ITEMS, min_gain)

    total = sum(song.plays for song in songs.values())
    held = sum(song.plays for song in songs.values() if song.owned)
    reached, curve = held, []
    cumulative = []
    for pick in picks:
        reached += pick["plays"]
        cumulative.append(reached)
    for count in sorted({*(c for c in CURVE_AT if c <= len(picks)), len(picks)} - {0}):
        curve.append({"albums": count, "coverage": round(cumulative[count - 1] / total, 4) if total else 0.0})

    items = []
    for rank, pick in enumerate(picks[: max(1, min(int(limit), MAX_ITEMS))], start=1):
        album: Album = pick["album"]
        news = sorted((songs[key] for key in pick["news"]), key=lambda song: (-song.weight, song.title))
        items.append({
            "rank": rank, "artist": album.artist, "album": album.album,
            "plays": album.plays, "hours": round(album.ms / 3_600_000, 1) if album.ms else None,
            "songs": len(album.songs), "owned": sum(1 for key in album.songs if songs[key].owned),
            "gain": pick["plays"], "share": round(pick["plays"] / total, 4) if total else 0.0,
            "first_year": _year(album.first), "last_year": _year(album.last),
            "saved": album.saved, "liked": sum(1 for key in album.songs if songs[key].liked), "followed": album.artist_key in followed,
            "missing": [{"title": song.title, "plays": song.plays, "liked": song.liked} for song in news[:3]],
            "links": search_links(album.artist, album.album),
        })
    return {
        "mode": mode, "years": years, "items": items,
        "summary": {
            "history": conn.execute("SELECT 1 FROM play_history LIMIT 1").fetchone() is not None,  # (any play at all, whatever the period: "nothing played this year" is not "nothing imported yet")
            "plays": total, "unnamed": unnamed, "songs": sum(1 for song in songs.values() if song.plays), "songs_owned": sum(1 for song in songs.values() if song.plays and song.owned),
            "covered": round(held / total, 4) if total else 0.0, "candidates": len(picks), "curve": curve, "hidden": len(hidden),
            "saved": saved_counts(conn), "weights": {"liked": LIKED_WEIGHT, "saved": SAVED_WEIGHT, "seconds": MIN_LISTEN_MS // 1000, "broad": BROAD_DISCOUNT},
        },
    }


# ------------------------------------------------------------ what the person says

def hide(conn: sqlite3.Connection, artist: str, album: str, reason: str, now: datetime | None = None) -> None:
    if reason not in ("have", "skip"):
        raise ValueError("reason must be have or skip")
    conn.execute(
        "INSERT OR REPLACE INTO plan_hidden (artist, album, reason, hidden_at) VALUES (?, ?, ?, ?)",
        (clip(artist), clip(album), reason, (now or datetime.now(timezone.utc)).isoformat()),
    )
    conn.commit()


def unhide(conn: sqlite3.Connection, artist: str, album: str) -> int:
    """Back into the list. The names are matched the way the list matches them, so an album hidden as "Abbey Road (Remastered 2009)" comes back as "Abbey Road" too."""
    wanted = (artist_key(artist), album_key(album))
    rows = [row for row in conn.execute("SELECT artist, album FROM plan_hidden") if (artist_key(row["artist"]), album_key(row["album"])) == wanted]
    conn.executemany("DELETE FROM plan_hidden WHERE artist = ? AND album = ?", [(row["artist"], row["album"]) for row in rows])
    conn.commit()
    return len(rows)


def hidden_list(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    return [dict(row) for row in conn.execute("SELECT artist, album, reason, hidden_at FROM plan_hidden ORDER BY hidden_at DESC, artist, album")]


def saved_counts(conn: sqlite3.Connection) -> dict[str, int]:
    counts = {row["kind"]: row["n"] for row in conn.execute("SELECT kind, COUNT(*) AS n FROM spotify_saved GROUP BY kind")}
    return {"albums": counts.get("album", 0), "songs": counts.get("song", 0), "artists": counts.get("artist", 0)}


def replace_saved(conn: sqlite3.Connection, rows: list[tuple[str, str, str, str]], now: datetime | None = None) -> dict[str, int]:
    """Make the saved library what a newer export says (kind, artist, album, title for each). It is a picture of one day, so what was un-saved since goes too."""
    stamp = (now or datetime.now(timezone.utc)).isoformat()
    conn.execute("DELETE FROM spotify_saved")
    conn.executemany(
        "INSERT OR IGNORE INTO spotify_saved (kind, artist, album, title, saved_at) VALUES (?, ?, ?, ?, ?)",
        [(kind, clip(artist), clip(album), clip(title), stamp) for kind, artist, album, title in rows],
    )
    conn.commit()
    return saved_counts(conn)


def forget_saved(conn: sqlite3.Connection) -> int:
    removed = conn.execute("DELETE FROM spotify_saved").rowcount
    conn.commit()
    return removed


# ------------------------------------------------------------ to take away

def _cell(value: Any) -> str:
    """A value for a spreadsheet: one that starts like a formula is written as text, so opening the file runs nothing (a lone + or = is an album, and stays as it is)."""
    text = str(value if value is not None else "")
    return "'" + text if len(text) > 1 and text[0] in "=+-@\t\r" else text


COLUMNS = ("Rank", "Artist", "Album", "Plays", "Hours", "Songs you play", "Songs you have", "Plays it would bring in", "Saved on Spotify", "Liked songs", "First played", "Last played")


def to_csv(answer: dict[str, Any]) -> str:
    """The list as a spreadsheet: names and counts, nothing that says who the person is (no account, no address, no times of day)."""
    out = io.StringIO()
    writer = csv.writer(out, lineterminator="\r\n")
    writer.writerow(COLUMNS)
    for item in answer["items"]:
        writer.writerow([
            item["rank"], _cell(item["artist"]), _cell(item["album"]), item["plays"], item["hours"] if item["hours"] is not None else "", item["songs"], item["owned"], item["gain"],
            "yes" if item["saved"] else "", item["liked"] or "", item["first_year"] or "", item["last_year"] or "",
        ])
    return out.getvalue()


def _md(text: Any) -> str:
    return str(text).replace("\\", "\\\\").replace("|", "\\|").replace("\r", " ").replace("\n", " ")


def to_markdown(answer: dict[str, Any]) -> str:
    """The same list as text a person can paste into a message: the numbers it was worked out from, then one line for each album."""
    s = answer["summary"]
    order = "broad (each further album by an artist counts for less)" if answer["mode"] == "broad" else "most played first"
    years = answer["years"]
    period = "all time" if not years else f"the last {years:g} year" + ("" if years == 1 else "s")
    lines = [
        "# What to get next",
        "",
        f"{s['plays']:,} plays of {s['songs']:,} songs; {s['songs_owned']:,} of those songs are in the library already, which is {s['covered'] * 100:.1f}% of the plays.",
        f"Order: {order}. Period: {period}.",
    ]
    if s["curve"]:
        lines.append("Coverage if these are added: " + ", ".join(f"top {point['albums']} → {point['coverage'] * 100:.0f}%" for point in s["curve"]) + ".")
    lines += ["", "| # | Artist | Album | Plays | You have | Adds |", "|--:|---|---|--:|--:|--:|"]
    for item in answer["items"]:
        lines.append(f"| {item['rank']} | {_md(item['artist'])} | {_md(item['album'])} | {item['plays']:,} | {item['owned']} of {item['songs']} | {item['share'] * 100:.1f}% |")
    return "\n".join(lines) + "\n"

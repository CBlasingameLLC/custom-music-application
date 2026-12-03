"""The album a song with no real album name belongs to, from what the person listened to.

A song whose Album tag is empty, or is only the song's own title ("Life Sentence" on the album "Life Sentence"), has lost its album: a single from a store, a download from a video
site, a file that was tagged by hand. The library files each of them as an album of one song, and nothing in the file says better.

The Spotify history does: every play in it says on which album the song was played. So a song of that kind is looked up by its artist and title, and **the album it was played on** is
what is proposed (never written without being shown first). Nothing else is guessed:

- Only a song that has a title and an artist is looked up, and only by those two names (case, accents, punctuation, "(Remastered)" and "feat." aside).
- An album that only repeats the song's own name tells nothing and is not proposed ("Life Sentence" played on the single "Life Sentence").
- A song that was played on more than one album gets the one the library already has other songs of (by the same artist), else the one it was played on most. The others are told.
- A song that was never played, or never on an album, is left as it is.
"""

from __future__ import annotations

import re
import sqlite3
from collections import Counter, defaultdict
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any, Protocol

from musictoolkit.recommend.planner import album_key, artist_keys, fold, title_key

SHOWN_OTHERS = 3  # how many of the other albums a song was played on are told
_SINGLE = re.compile(r"\s*(?:[-–—]\s*(?:single|ep)|[(\[]\s*(?:single|ep)\s*[)\]])\s*$", re.IGNORECASE)

# (artist, song) as the history spells them, folded: the albums they were played on, and how many times
Index = dict[tuple[str, str], Counter[str]]


def tidy(text: str) -> str:
    """A name with its spaces made one each and none at the ends."""
    return " ".join(str(text or "").split())


class Song(Protocol):
    id: int
    title: str
    artist: str
    album_artist: str
    album: str


@dataclass(frozen=True)
class Name:
    album: str  # the album the history names, as Spotify spells it
    plays: int  # how many times the song was played on it
    others: tuple[tuple[str, int], ...] = ()  # the other albums it was played on (album, plays), in the order they were weighed

    def to_dict(self) -> dict[str, Any]:
        return {"album": self.album, "plays": self.plays, "others": [{"album": album, "plays": plays} for album, plays in self.others]}


def only_repeats(album: str, title: str) -> bool:
    """Does the album say no more than the song's own name does ("Life Sentence", "Life Sentence - Single", "Life Sentence (Remastered)")?"""
    wanted = title_key(_SINGLE.sub("", title))
    return bool(wanted) and title_key(_SINGLE.sub("", album)) == wanted


def is_weak(title: str, album: str) -> bool:
    """A song that has a title and whose album is empty or only repeats the title: it can be looked up in the history."""
    if not title_key(title):
        return False
    return not tidy(album) or only_repeats(album, title)


def read_history(conn: sqlite3.Connection) -> Index:
    """Every (artist, song) of the listening history with the albums it was played on. A play with no album, or a song with no name, says nothing and is left out."""
    index: Index = defaultdict(Counter)
    rows = conn.execute(
        "SELECT raw_artist_name AS artist, raw_track_name AS title, raw_album_name AS album, COUNT(*) AS plays FROM play_history "
        "WHERE TRIM(IFNULL(raw_artist_name, '')) <> '' AND TRIM(IFNULL(raw_track_name, '')) <> '' AND TRIM(IFNULL(raw_album_name, '')) <> '' "
        "GROUP BY raw_artist_name, raw_track_name, raw_album_name"
    )
    for row in rows:
        song, album = title_key(row["title"]), tidy(row["album"])
        for artist in artist_keys(str(row["artist"])):
            index[(artist, song)][album] += row["plays"]
    return index


def describe(conn: sqlite3.Connection) -> dict[str, int]:
    """How much history there is to name songs from: plays, and of those the ones that say an album."""
    row = conn.execute(
        "SELECT COUNT(*) AS plays, COALESCE(SUM(TRIM(IFNULL(raw_album_name, '')) <> ''), 0) AS with_album FROM play_history"
    ).fetchone()
    return {"plays": row["plays"], "with_album": row["with_album"]}


def _artists(song: Song) -> tuple[str, ...]:
    return tuple(dict.fromkeys(key for name in (song.artist, song.album_artist) for key in artist_keys(str(name or ""))))


def _played(index: Index, artists: Iterable[str], song: str) -> dict[str, tuple[str, int]]:
    """The albums a song was played on, folded: {folded name: (the spelling most plays used, plays)}. A play found under two names of the artist counts once."""
    found: dict[str, Counter[str]] = defaultdict(Counter)
    for artist in artists:
        for album, plays in index.get((artist, song), {}).items():
            spellings = found[fold(album)]
            spellings[album] = max(spellings[album], plays)
    return {key: (min(spellings.items(), key=lambda item: (-item[1], item[0]))[0], sum(spellings.values())) for key, spellings in found.items()}


def propose(songs: Iterable[Song], index: Index) -> dict[int, Name]:
    """For each weak song the history names an album for: {song id: Name}. Songs that are not weak, or that the history says nothing of, are not in the answer. Nor is a song whose album
    only repeats its title when other songs of the library are on that album (by the same artist): the title song of an album is part of it, and is not a single."""
    songs = list(songs)
    held: Counter[tuple[str, str]] = Counter()  # (artist, folded album): the songs of the library that are on it (weak songs are not an album)
    for song in songs:
        if not is_weak(song.title, song.album):
            for artist in _artists(song):
                held[(artist, album_key(song.album))] += 1
    named: dict[int, Name] = {}
    for song in songs:
        if not is_weak(song.title, song.album):
            continue
        artists = _artists(song)
        if tidy(song.album) and any(held[(artist, album_key(song.album))] for artist in artists):
            continue  # (its album is one that the library holds other songs of: this is the song that the album is named after, not a single)
        candidates = {
            key: found for key, found in _played(index, artists, title_key(song.title)).items()
            if not only_repeats(found[0], song.title)
        }
        if not candidates:
            continue

        def rank(item: tuple[str, tuple[str, int]]) -> tuple[bool, int, int, int, str]:
            """Smallest first: an album the library holds other songs of, then the most plays, then the most songs held, then the shorter name (of equals, the first in the history)."""
            spelling, plays = item[1]
            held_by = max((held[(artist, album_key(spelling))] for artist in artists), default=0)
            return (held_by == 0, -plays, -held_by, len(spelling))

        (_, (album, plays)), *rest = sorted(candidates.items(), key=rank)
        named[song.id] = Name(album, plays, tuple(spelling_and_plays for _, spelling_and_plays in rest[:SHOWN_OTHERS]))
    return named

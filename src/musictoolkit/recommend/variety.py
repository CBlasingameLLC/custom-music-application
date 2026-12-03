"""How much variety a run of songs has, counted: not a feeling about a queue but figures that can be compared (a plain shuffle has them too).

A queue can be varied in two ways that do not go together by themselves. One is spread: many artists, genres and decades, nothing twice. The other is shape: runs that mean something (an album in its own
order, a few songs of one artist, a few years) and are not the same kind of run twice in a row. A shuffle has the first and none of the second, and a queue that always takes the best song left has neither.
`measure` counts both for the songs a DJ (or a shuffle) played in order, so that "more variety" is a number that went up and not a claim.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass, field

WINDOW = 20  # the songs that are taken together when spread is counted: about an hour of music


@dataclass(frozen=True)
class Entry:
    """One song of the run, as far as variety is concerned."""

    artist: str
    album: str
    disc: int = 0
    track: int = 0
    genre: str = ""
    year: int | None = None
    kind: str = ""  # familiar, rediscover or new
    set_type: str = ""  # the kind of set the DJ played it in ("" for a song that was not in one)
    set_key: str = ""
    song: int = 0  # which song (to count how many different ones many runs play)


@dataclass(frozen=True)
class Variety:
    songs: int
    artists_per_window: float  # distinct artists in any twenty songs in a row, on average
    genres_per_window: float
    decades_per_window: float
    longest_artist_run: int  # the most songs in a row by one artist
    same_artist_next: float  # the share of songs that come straight after a song by the same artist
    album_in_order: float  # the share of songs that come straight after an earlier track of the same album
    sets: int  # runs the DJ planned (each single is none)
    set_types: int  # the kinds of them there are
    repeated_types: int  # sets that are of the same type as the set before them
    shares: dict[str, float] = field(default_factory=dict)  # of familiar, rediscovered and new songs


def sets_of(run: Sequence[Entry]) -> list[tuple[str, str]]:
    """The sets the songs were played in, in order (the songs that were in none are left out: they are not sets, and two sets with one of them between are still one after the other)."""
    out: list[tuple[str, str]] = []
    for entry in run:
        if not entry.set_type or entry.set_type == "single":
            continue
        if not out or out[-1] != (entry.set_type, entry.set_key):
            out.append((entry.set_type, entry.set_key))
    return out


def _windows(run: Sequence[Entry], pick) -> float:
    """The average number of different values `pick` finds in the windows of the run (the whole run when it is shorter than one)."""
    size = min(WINDOW, len(run))
    spans = [run[i:i + size] for i in range(len(run) - size + 1)]
    return sum(len({pick(entry) for entry in span if pick(entry) not in ("", None)}) for span in spans) / len(spans)


def measure(run: Sequence[Entry]) -> Variety:
    """Count the variety of songs in the order they were played."""
    if not run:
        return Variety(0, 0.0, 0.0, 0.0, 0, 0.0, 0.0, 0, 0, 0)
    longest = current = 1
    same = forward = 0
    for before, after in zip(run, run[1:]):
        if after.artist.casefold() == before.artist.casefold():
            same += 1
            current += 1
            longest = max(longest, current)
        else:
            current = 1
        if after.album == before.album and after.artist.casefold() == before.artist.casefold() and (after.disc, after.track) > (before.disc, before.track):
            forward += 1
    pairs = max(1, len(run) - 1)
    sets = sets_of(run)
    kinds = Counter(entry.kind for entry in run if entry.kind)
    return Variety(
        songs=len(run),
        artists_per_window=_windows(run, lambda e: e.artist.casefold()),
        genres_per_window=_windows(run, lambda e: e.genre.casefold()),
        decades_per_window=_windows(run, lambda e: e.year // 10 * 10 if e.year else None),
        longest_artist_run=longest,
        same_artist_next=same / pairs,
        album_in_order=forward / pairs,
        sets=len(sets),
        set_types=len({kind for kind, _ in sets}),
        repeated_types=sum(1 for a, b in zip(sets, sets[1:]) if a[0] == b[0]),
        shares={kind: kinds[kind] / len(run) for kind in ("familiar", "rediscover", "new")},
    )

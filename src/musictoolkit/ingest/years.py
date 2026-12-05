"""The year of an album, when its songs say one that cannot be right.

A program that does not know when a song came out often writes the year of the epoch, 1970 (the time 0 of a computer's clock), and the library then lists the album as 1970: the year of an
album is the earliest of its songs'. This looks at the songs of one album and says what year they should have, or why it cannot say. It writes nothing and needs no network: what MusicBrainz said
of the album, if it was asked, is given to it (`Asked`), and `ingest/albumfix.py` turns the answer into a fix.

- A year **cannot be right** when it is 1970 (a real album of 1970 exists: see below), before 1900, or after next year. A song with no year has none to be wrong.
- **The songs decide** when most of the songs that have a year have one that can be right and nearly all of those (80 percent) have the same: that is the year of the album, and the songs
  that cannot be right are given it. (A compilation whose songs have each their own year has no such year, and is left alone: a song of 1970 on it may be the song's own.)
- **Otherwise MusicBrainz decides**: the year it gives for the album (its first release), when it was asked and knows it. When it was not asked, the album says so, so that the page can
  offer to ask. When it says 1970, the album is a real album of 1970, and nothing is wrong with it.
- When the songs and MusicBrainz say different years, or the songs say several, nothing is written and the album is told.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date

EPOCH_YEAR = 1970  # what a program writes when it does not know a date: the clock's time 0
FIRST_YEAR = 1900  # no song of a library is older than this (the first recordings are a few years older)
AGREE = 80  # percent of the songs that have a year that must have the same one, for it to be the year of the album


@dataclass(frozen=True)
class Asked:
    """What MusicBrainz said of an album when it was asked for its year: the year of its first release, or None when it has nothing that fits."""

    year: int | None


@dataclass(frozen=True)
class Decision:
    """What should be done about the years of an album: `year` is what the songs that cannot be right are given (and `source` says where it comes from: "songs" or "musicbrainz");
    when there is none, `why` says why not, and `ask` that MusicBrainz was not asked and may know it. Nothing at all (no year, no reason) is an album with nothing wrong."""

    year: int | None = None
    source: str = ""
    why: str = ""
    ask: bool = False


def last_year(today: date | None = None) -> int:
    """The latest year a song can have: next year's (an album that is announced is on sale a few months before it is dated)."""
    return (today or date.today()).year + 1


def suspect(year: int | None, last: int) -> bool:
    """A year that cannot be right: the epoch's, one before there were records, or one that has not come. (No year is not a wrong year.)"""
    return bool(year) and (year == EPOCH_YEAR or year < FIRST_YEAR or year > last)  # type: ignore[operator]


def plausible(year: int | None, last: int) -> bool:
    return bool(year) and not suspect(year, last)


def released(year: int | None, last: int) -> bool:
    """A year that a database of releases (or a person) gave for a song: any that can be right, and 1970 too. In a tag 1970 is what a program writes when it does not know the date; a database of
    releases has songs that came out in 1970, and says so with the month and the day."""
    return bool(year) and (plausible(year, last) or year == EPOCH_YEAR)


def decide(years: Sequence[int | None], asked: Asked | None, last: int) -> Decision:
    """What the songs of one album (`years`: the year of each, 0 or None for a song that has none) should have."""
    given = [year for year in years if year]
    said = asked.year if asked is not None else None  # (what MusicBrainz said: None when it was not asked, and when it has nothing)
    known = bool(said) and (plausible(said, last) or said == EPOCH_YEAR)  # (an album of 1970 is a real album when MusicBrainz says so)
    wrong = [year for year in given if suspect(year, last) and not (known and year == said)]
    if not wrong:
        return Decision()
    good = [year for year in given if plausible(year, last)]
    if good and 2 * len(good) > len(given):  # (most of the songs that have a year have one that can be right)
        year, count = Counter(good).most_common(1)[0]
        if count * 100 >= AGREE * len(good):
            return Decision(year, "songs")
        return Decision(why=f"the songs of this album say different years ({_list(good)})")
    if asked is None:
        return Decision(why="nothing in its songs says what year it is, and MusicBrainz has not been asked", ask=True)
    if not said:
        return Decision(why="nothing in its songs says what year it is, and MusicBrainz does not know the album")
    if not known:
        return Decision(why=f"MusicBrainz gives the year {said}, which cannot be right either")
    if good and said not in good:
        return Decision(why=f"MusicBrainz says {said} and its songs say {_list(good)}")
    return Decision(said, "musicbrainz")


def _list(years: Sequence[int]) -> str:
    return ", ".join(str(year) for year in sorted(set(years)))


def year_of(date_text: object) -> int | None:
    """The year of a MusicBrainz date ("1992-09-29", "1992-09", "1992"), or None when it does not start with one."""
    text = str(date_text or "").strip()
    return int(text[:4]) if len(text) >= 4 and text[:4].isdigit() else None

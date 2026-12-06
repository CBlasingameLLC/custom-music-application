"""The genre family and the decade of every song of the library, as far as they can be trusted: what a mix of "Hip-Hop" or "The 1990s" is made from.

A mix that holds a song of another kind is wrong, and a mix that misses songs of its kind is only short, so every answer here is "I know" or "I do not know", and a song that is not known is in no mix of its
kind. The tags of a real library are far from clean: a genre on four songs in ten, one artist with fourteen different genre names, 1970 (what a program writes when it does not know the date) on one
song in six, the year of a collection on the songs of the albums it was made from. So:

- **Genre.** The family of the song's own genre name (`genres.family_of`). But when most of the songs of an artist that have a genre agree on one family (at least two, and 60 percent), that family is the
  artist's, and it is the family of all the songs of the artist: an artist's gospel album and its one "Deep House" song are the artist's songs. When they do not agree, each song has its own. A song with no
  genre of its own has the artist's family, or what MusicBrainz says of the artist (`artist_families`, asked for by *Better mixes*), or none.
- **Year.** A year that can be right is kept: not 1970 (the placeholder), not before 1900 or after next year, not blank, and not on a collection ("Greatest Hits", "The ... Collection", "Chronicle"),
  whose songs carry the year of the collection, not of the song. The year that MusicBrainz gave for the song (`original_years`: the earliest official release of it) is taken instead when there is one,
  and when it is earlier than the year of the tag it is the one that counts: a reissue is later than the first release, never earlier.
- A person's own word (`overrides`, from the marks of *Mark and fix*, see ingest/marks.py) is above all of it: a kind of music, a year, or `none` (leave the song out of such mixes).
"""

from __future__ import annotations

import re
from collections import Counter, defaultdict
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from typing import Any

from musictoolkit.ingest import names as artistnames
from musictoolkit.ingest import years as yearsmod
from musictoolkit.recommend import genres
from musictoolkit.recommend.planner import artist_key

MIN_ARTIST_SONGS = 2  # songs of an artist with a genre of their own, at least, before the artist is given one
ARTIST_SHARE = 0.6  # and the share of them that agree on it
_COMPILATION = re.compile(
    r"\b(?:greatest hits|best of|the best|anthology|anthologies|collection|chronicle|essentials?|hits|compilation|definitive|ultimate|complete|retrospective|rarities|b-sides|selected)\b",
    re.IGNORECASE,
)


_REISSUE = re.compile(r"\b(?:re-?master(?:ed)?|re-?issue[d]?|anniversary|expanded|deluxe|special edition|collector'?s?|legacy|edition|bonus)\b", re.IGNORECASE)


def is_reissue(album: object, title: object = "") -> bool:
    """Do the names say that the song is on a later release of an older album (a remaster, an anniversary or deluxe edition)? Its tags may then carry the year of that release, and the year that
    MusicBrainz gives for the song is worth asking for, even though the tag has a year that can be right."""
    return bool(_REISSUE.search(str(album or "")) or _REISSUE.search(str(title or "")))


def is_collection(album: object) -> bool:
    """Does the name say that the album is a collection of songs from other albums, whose year is the collection's and not the songs'?"""
    return bool(_COMPILATION.search(str(album or "")))


def trusted_year(year: object, album: object = "", last: int | None = None) -> int:
    """The year of a song, or 0 when it cannot be taken for the year the song came out (see above)."""
    last = last or yearsmod.last_year()
    try:
        number = int(year or 0)  # type: ignore[call-overload]
    except (TypeError, ValueError):
        return 0
    if not yearsmod.plausible(number, last) or is_collection(album):  # (1970, the date that a program writes when it does not know one, is not a year that can be right)
        return 0
    return number


@dataclass(frozen=True)
class Song:
    """What is needed of a song to place it."""

    id: int
    artist: str
    album_artist: str
    album: str
    title: str
    genre: str
    year: int

    @property
    def lead(self) -> str:
        """The artist the song is by, as the library files it: the one before the guests."""
        return artistnames.primary(self.artist or self.album_artist)

    @property
    def artist_key(self) -> str:
        return artist_key(self.lead)


@dataclass(frozen=True)
class Facet:
    family: str = ""  # a key of genres.FAMILIES, or "" when the song's family is not known
    family_source: str = ""  # tag (its own genre), artist (what most of the artist's songs are), musicbrainz, mark; none (a person left it out of the mixes of a kind of music)
    year: int = 0  # the year the song came out, or 0 when it is not known
    year_source: str = ""  # tag, original (MusicBrainz), mark; none (a person left it out of the mixes of a decade)

    @property
    def decade(self) -> int:
        return self.year // 10 * 10 if self.year else 0


@dataclass
class Index:
    """Every song of the library placed, and the songs of each family and each decade."""

    facets: dict[int, Facet] = field(default_factory=dict)
    by_family: dict[str, list[int]] = field(default_factory=lambda: defaultdict(list))
    by_decade: dict[int, list[int]] = field(default_factory=lambda: defaultdict(list))

    def coverage(self) -> dict[str, int]:
        """How many songs there are, and how many of them have a family and a decade: for the page that says how good the mixes can be."""
        songs = len(self.facets)
        return {
            "songs": songs,
            "family": sum(1 for facet in self.facets.values() if facet.family),
            "family_tag": sum(1 for facet in self.facets.values() if facet.family_source == "tag"),
            "family_artist": sum(1 for facet in self.facets.values() if facet.family_source == "artist"),
            "family_musicbrainz": sum(1 for facet in self.facets.values() if facet.family_source == "musicbrainz"),
            "family_mark": sum(1 for facet in self.facets.values() if facet.family_source == "mark"),
            "decade": sum(1 for facet in self.facets.values() if facet.year),
            "decade_original": sum(1 for facet in self.facets.values() if facet.year_source == "original"),
            "decade_mark": sum(1 for facet in self.facets.values() if facet.year_source == "mark"),
        }


def artist_families(songs: Iterable[Song]) -> dict[str, str]:
    """For each artist (by its key) whose songs that have a genre agree on a family, that family."""
    own: dict[str, list[str]] = defaultdict(list)
    for song in songs:
        family = genres.family_of(song.genre)
        if family:
            own[song.artist_key].append(family)
    found = {}
    for key, families in own.items():
        family = genres.dominant(families, minimum=MIN_ARTIST_SONGS, share=ARTIST_SHARE)
        if family:
            found[key] = family
    return found


def build(
    songs: Iterable[Song],
    *,
    asked_artists: Mapping[str, str] | None = None,
    original_years: Mapping[tuple[str, str], int] | None = None,
    overrides: Mapping[int, Mapping[str, Any]] | None = None,
    last: int | None = None,
    title_key: Any = None,
) -> Index:
    """Place every song. `asked_artists` is the family that MusicBrainz gave an artist (by key), `original_years` the first year it gave a song (by the artist's key and the title's key as `title_key`
    makes it), `overrides` what a person said of a song ({"family": ..., "year": ...})."""
    last = last or yearsmod.last_year()
    songs = list(songs)
    asked_artists = asked_artists or {}
    original_years = original_years or {}
    overrides = overrides or {}
    consensus = artist_families(songs)
    index = Index()
    for song in songs:
        index.facets[song.id] = _place(song, consensus, asked_artists, original_years, overrides.get(song.id) or {}, last, title_key)
    for song_id, facet in index.facets.items():
        if facet.family:
            index.by_family[facet.family].append(song_id)
        if facet.year:
            index.by_decade[facet.decade].append(song_id)
    return index


def _place(song: Song, consensus: Mapping[str, str], asked: Mapping[str, str], original: Mapping[tuple[str, str], int], said: Mapping[str, Any], last: int, title_key: Any) -> Facet:
    own = genres.family_of(song.genre)
    key = song.artist_key
    if said.get("family") == "none":
        family, family_source = "", "none"  # (a person left it out of the mixes of a kind of music)
    elif said.get("family") in genres.KEYS:
        family, family_source = str(said["family"]), "mark"
    elif key in consensus:
        family, family_source = consensus[key], "tag" if own == consensus[key] else "artist"
    elif own:
        family, family_source = own, "tag"
    elif key in asked and asked[key] in genres.KEYS:
        family, family_source = asked[key], "musicbrainz"
    else:
        family, family_source = "", ""

    year, year_source = 0, ""
    said_year = said.get("year")
    if said_year == "none":
        year, year_source = 0, "none"  # (a person left it out of the mixes of a decade)
    elif isinstance(said_year, int) and yearsmod.released(said_year, last):
        year, year_source = said_year, "mark"
    else:
        tagged = trusted_year(song.year, song.album, last)
        first = original.get((key, title_key(song.title))) if title_key and original else None
        first = first if first and yearsmod.released(first, last) else 0
        if first and (not tagged or first < tagged):
            year, year_source = first, "original"
        elif tagged:
            year, year_source = tagged, "tag"
    return Facet(family, family_source, year, year_source)


def counts(index: Index) -> Counter[str]:
    """How many songs each family has."""
    return Counter({family: len(ids) for family, ids in index.by_family.items()})

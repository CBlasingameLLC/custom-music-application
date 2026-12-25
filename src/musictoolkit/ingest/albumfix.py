"""Albums that the library holds in pieces, and what to write into the files so that each is one album again.

The library makes an album of the songs that have the same **Album artist and Album**, and where a song has no Album artist it uses the song's **Artist** instead. A store's files
often have no Album artist, and the Artist of a song names the guests: "Kanye West", "Kanye West, Rihanna", "Kanye West, JAY-Z" on one album are three albums to the library,
and Organize files then puts them in three folders. The same album with its name spelt two ways ("Graduation", "graduation "), or with the disc in its name ("The Wall [Disc 1]",
"The Wall [Disc 2]"), is two albums as well. A compilation whose songs each have their own Artist and no Album artist is an album for every song.

What this does is look at what the files say and propose the smallest change that joins them, written into the files so that every other program groups them the same way. It does
not guess at anything the files do not say:

- **One artist, one spelling** (looked at first, so that the albums are then looked at with the names already put right): an artist written two ways ("Metallica" and "Metallica"
  with a mark after it, "METALLICA", "Beyonce" and "Beyoncé") is two artists to the library, with two profiles. The spelling most songs use (and not one with a symbol at its end) is
  written to the songs that have another. Guests are not this: "A feat. B" and "A/B" are filed under A when the file is read (see names.py), and need no writing.

- Songs are one album when their Album names are the same (case, accents, spaces and punctuation aside, a disc in the name taken out, and a re-release taken out: a bracketed or
  "- " part of the name that says remaster, reissue, version, mono, stereo, explicit, clean, digital or standard). "Dirt" and "Dirt (2022 Remaster)" are one album, which is written
  with the name most of its songs use (of equals the one without the edition); "Dirt (Live)" and "Dirt II" are other albums. **An edition with more songs than the plain one is an album
  of its own**: "Graduation (Deluxe Edition)" (deluxe, expanded, anniversary, bonus, collector's, special, platinum, legacy) is not joined to "Graduation", and the songs that the two share
  are on both (the album page lists a song that is filed under the other: see tracklistcache). Two re-releases that number their songs differently are two albums of one name, and are
  left alone (see below).
- **The Album artist** is one of the names that the songs already carry: the one that most songs have (alone, or among guests, or before a "feat."), and at least 70 percent of them
  have it. A song whose credits do not name that artist at all is left alone (it may be another album of the same name).
- **A compilation**: when no artist is on enough of the songs, the songs of one folder that have the same Album, at least three of them and most of them with a track number (a
  folder of single songs has none), become "Various Artists". Songs that are in other folders are never joined to them.
- **Discs**: "The Wall [Disc 2]" becomes "The Wall", with disc number 2 where the song had none.
- Two different songs of one album that have the same disc and track number mean that this is more than one album of that name: it is left alone, and told. The same song twice (the same
  disc, track number and title: an album downloaded twice, a copy in the folder) is not that: the album is joined with its copies, and the copies are told (Find duplicates moves them away).
- A song with no Album tag is never joined to anything. (The listening history may name it: see albumnames. So may MusicBrainz, for the songs the history has nothing for: see
  realalbum, which gives the album, the number of the song on it, its disc and the year the album came out. Both are suggestions: a person looks at them before they are written.)
- Nothing is proposed for an album that the library already has as one album.

And one thing that is about a song and not about its album, listed under the album the song is on because that is how a person looks at it:

- **A title that starts with the song's own number** ("01 - Intro" on track 1: what a program that names files by number leaves in the tag) is written without it ("Intro"; see
  `numbered_title`). A number is taken out only when it is the song's own track number, which is what `tracklists.song_title` says and what matching with a tracklist and Find duplicates
  already read past, so "99 Problems" and "7 Rings" are titles that start with a number and stay as they are. It replaces a title that is there, so a person sees each song with its title
  before and after (the card lists each song that changes, up to `SHOWN_TITLES` of them, where the other kinds list the first `SHOWN_SONGS`), and *Fix everything* leaves it to this page.
  A title that would be empty is never written, and nor is one to a file whose format cannot be written to (that is told).
"""

from __future__ import annotations

import json
import re
import sqlite3
import unicodedata
from collections import Counter, defaultdict
from collections.abc import Collection, Iterable, Mapping
from dataclasses import dataclass, field, replace
from datetime import date
from functools import lru_cache
from pathlib import Path
from typing import Any

from musictoolkit.ingest import names as artistnames
from musictoolkit.ingest import realalbum, tagwrite, years as yearsmod
from musictoolkit.ingest.albumnames import Name, tidy
from musictoolkit.ingest.tracklists import song_title
from musictoolkit.recommend.planner import NOT_AN_ARTIST, album_key, artist_key, edition_key, fold

VARIOUS = "Various Artists"
SHARE = 70  # percent of an album's songs that have to carry the artist for it to be the album's
MIN_COMPILATION = 3  # songs of one folder that have to share an Album for them to be a compilation
SHOWN_SONGS = 6  # how many of an album's songs a fix lists
SHOWN_TITLES = 100  # ... and a fix of titles, which replaces a title that is there, so a person is to see each song before and after (more than this many on one album is a box set: the rest is counted)
SHOWN_SOURCES = 6  # how many of the different credits that were replaced a fix lists
SHOWN_FOLDERS = 3
KINDS = ("artists", "join", "compilation", "years", "titles", "names")  # in the order they are listed
_SEPARATORS = re.compile(r"\s*(?:,|;|/|&|\+|\bfeat\b|\bft\b|\bfeaturing\b|\bwith\b|\band\b|\bx\b|\bvs\b)\s*", re.IGNORECASE)  # (a dot after one is taken away with the punctuation)
_BRACKETS = re.compile(r"[()\[\]]")
_GUESTS = re.compile(r"\s*[(\[]?\s*\b(?:feat|ft|featuring|with)\b", re.IGNORECASE)
_DISC = re.compile(
    r"(?:\s*[(\[]\s*(?:disc|disk|cd)\s*0*(?P<bracketed>[1-9]\d?)\s*[)\]]|(?:\s*[-–—:,]\s*|\s+)(?:disc|disk|cd)\s*0*(?P<plain>[1-9]\d?))\s*$", re.IGNORECASE
)


@dataclass(frozen=True)
class Song:
    id: int
    path: str
    title: str
    artist: str  # as the file says it
    album_artist: str
    album: str
    track: int
    disc: int
    writable: bool = True  # False too for a song a person placed in its album by hand (`placed`): no fix writes it
    year: int = 0  # 0 for a song that has none
    length: float = 0.0  # seconds; 0 when the library does not know
    placed: bool = False  # a person moved it to its album by hand (ingest/byhand.py): the fixes leave it where it is

    @property
    def raw_credit(self) -> str:
        """What the library files the song under: the Album artist, or without one the Artist (exactly as written, which is how it groups)."""
        return self.album_artist or self.artist

    @property
    def credit(self) -> str:
        return tidy(self.raw_credit)

    @property
    def name(self) -> str:
        return tidy(self.album)


@dataclass(frozen=True)
class _Entry:
    song: Song
    album: str  # its album as it is joined with others: no disc in the name, or the album the history names
    disc: int  # its own disc number, or the one its album's name carried
    named: Name | None = None


@dataclass
class Fix:
    """What is written to the songs of one album (or of the part of it that one folder holds) so that the library has it as one album."""

    key: str
    album: str  # the name the album is given (the commonest spelling)
    artist: str  # the Album artist it is given ("" when only names from the history are written)
    kind: str  # one of KINDS
    songs: int  # how many songs the album has
    changed: int  # how many of them are written to
    artist_set: int  # songs that get the Album artist
    album_set: int  # songs whose Album is written (the spelling, or the disc taken out of the name)
    disc_set: int  # songs that get a disc number from their album's name
    named: int  # songs that get their Album from the listening history
    sources: list[tuple[str, int]]  # what the songs that get a new Album artist had, commonest first (credit, songs)
    folders: list[str]
    rows: list[dict[str, Any]]
    edits: list[tuple[int, dict[str, Any]]] = field(default_factory=list)
    id: int = 0
    copies: int = 0  # songs of the album that are an extra copy of another (the same disc, track number and title)
    year: int = 0  # the year the songs are given (kind "years")
    year_set: int = 0  # songs that are given it
    source: str = ""  # where that year comes from: "songs" (the other songs of the album) or "musicbrainz"; for the albums named to songs: "history", "musicbrainz" or "both"
    track_set: int = 0  # songs that are given their number on the album (the albums that MusicBrainz names)
    title_set: int = 0  # songs whose title is written without the number it starts with (kind "titles")

    @property
    def suggested(self) -> bool:
        """Is some of what it writes an album that MusicBrainz gave to songs that had lost theirs? That is a guess of a database, however strict the rule: it is looked at before it is written."""
        return self.kind != "years" and self.source in ("musicbrainz", "both")

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id, "album": self.album, "artist": self.artist, "kind": self.kind, "songs": self.songs, "changed": self.changed, "artist_set": self.artist_set,
            "album_set": self.album_set, "disc_set": self.disc_set, "named": self.named, "folders": self.folders, "rows": self.rows, "copies": self.copies,
            "year": self.year, "year_set": self.year_set, "source": self.source, "track_set": self.track_set, "title_set": self.title_set, "suggested": self.suggested,
            "sources": [{"credit": credit, "songs": n} for credit, n in self.sources],
        }


def written_songs(fixes: Iterable[Fix]) -> int:
    """How many songs the fixes write to: a song that two of them write to (its artist and its album) is one song."""
    return len({song_id for fix in fixes for song_id, _ in fix.edits})


def edits_for(fixes: Iterable[Fix], song_ids: Collection[int]) -> list[tuple[int, dict[str, Any]]]:
    """What the fixes write to the songs of `song_ids` and to no other song, merged as `merged` does: the album a song is given, with what comes with it (its Album artist, disc, number and year)
    without the joining of the other songs of that album, which is theirs to be asked for."""
    return merged(replace(fix, edits=[(song_id, changes) for song_id, changes in fix.edits if song_id in song_ids]) for fix in fixes)


def merged(fixes: Iterable[Fix]) -> list[tuple[int, dict[str, Any]]]:
    """What the fixes write, with one entry for each song (a song that two of them write to is one edit and one undo record, with both changes), in the order the songs first appear. The fixes
    are taken in the order they are given, and what a later one writes to a song is what the song ends with: the order they were looked for in (the artists first)."""
    together: dict[int, dict[str, Any]] = {}
    for fix in fixes:
        for song_id, changes in fix.edits:
            together.setdefault(song_id, {}).update(changes)
    return list(together.items())


@dataclass
class Left:
    album: str
    songs: int
    why: str

    def to_dict(self) -> dict[str, Any]:
        return {"album": self.album, "songs": self.songs, "why": self.why}


@dataclass
class Report:
    songs: int = 0
    albums_before: int = 0
    albums_after: int = 0
    one_song_before: int = 0
    one_song_after: int = 0
    unwritable: int = 0  # songs that would be written to but whose format cannot be
    by_hand: int = 0  # songs that would be written to but that a person placed in their album by hand
    fixes: list[Fix] = field(default_factory=list)
    left: list[Left] = field(default_factory=list)
    unwritable_ids: set[int] = field(default_factory=set, repr=False, compare=False)  # (which: a song that two fixes would write to is counted once)
    ask_years: list[tuple[str, str]] = field(default_factory=list)  # the albums (Album artist, Album) whose songs say a year that cannot be right and that MusicBrainz may know the year of
    ask_found: list[tuple[str, str]] = field(default_factory=list)  # the songs (artist, title) that have lost their album, that the history does not name and that MusicBrainz was not asked about
    last: int = 0  # the latest year there can be (what a year is judged by)

    def note_unwritable(self, song: Song) -> None:
        if song.id not in self.unwritable_ids:
            self.unwritable_ids.add(song.id)
            if song.placed:
                self.by_hand += 1
            else:
                self.unwritable += 1

    @property
    def edited_songs(self) -> int:
        return written_songs(self.fixes)

    @property
    def named_songs(self) -> int:
        return sum(fix.named for fix in self.fixes)

    def summary(self) -> dict[str, Any]:
        return {
            "songs": self.songs, "albums_before": self.albums_before, "albums_after": self.albums_after, "one_song_before": self.one_song_before,
            "one_song_after": self.one_song_after, "unwritable": self.unwritable, "by_hand": self.by_hand, "fixes": len(self.fixes), "edited_songs": self.edited_songs,
            "named_songs": self.named_songs, "left": len(self.left), "years_to_ask": len(self.ask_years), "found_to_ask": len(self.ask_found), "kinds": {kind: sum(1 for fix in self.fixes if fix.kind == kind) for kind in KINDS},
        }


# ------------------------------------------------------------ names


@lru_cache(maxsize=1 << 16)
def pieces(credit: str) -> tuple[str, ...]:
    """The names in a credit ("A, B feat. C" is A, B and C), each folded. "Tyler, The Creator" is two pieces, which is why one credit is only ever compared with another
    as a run of whole pieces."""
    return tuple(name for name in (fold(part) for part in _SEPARATORS.split(_BRACKETS.sub(",", credit))) if name)


def has_credit(credit: str, artist: str) -> bool:
    """Does the credit name the artist, alone or among others (as a run of whole names, never as part of one)?"""
    wanted, have = pieces(artist), pieces(credit)
    if not wanted:
        return False
    return any(have[start:start + len(wanted)] == wanted for start in range(len(have) - len(wanted) + 1))


def lead(credit: str) -> str:
    """The artist before the guests: "A feat. B", "A (with B)", "A ft B" and "A/B" are A. A credit that is only guests gives nothing."""
    return artistnames.first_artist(_GUESTS.split(credit, 1)[0].strip()).strip(" ,;&+/-")


def split_disc(album: str) -> tuple[str, int]:
    """("The Wall", 2) for "The Wall [Disc 2]", "The Wall (CD 2)" and "The Wall - Disc 2"; an album that does not name a disc, or is nothing but one, is (album, 0)."""
    name = tidy(album)
    found = _DISC.search(name)
    if found is None:
        return name, 0
    base = name[:found.start()]
    if not fold(base):
        return name, 0
    return base, int(found.group("bracketed") or found.group("plain"))


def _commonest(strings: Iterable[str]) -> str:
    """The spelling most songs use; of equals the one that is not all in capitals or all in small letters, then the first in alphabetical order."""
    counts = Counter(strings)
    return min(counts, key=lambda text: (-counts[text], text.islower() or text.isupper(), text))


def _artist_of(credits: list[str]) -> str | None:
    """The artist that the songs' credits have in common (one of the credits themselves, or what one has before its guests), or None when no artist is on enough of them."""
    needed = max(2, -(-SHARE * len(credits) // 100))  # ceil(SHARE percent of them), and at least two
    best: str | None = None
    best_rank = (0, 0)
    for candidate in sorted(set(credits) | {lead(credit) for credit in credits}):
        if fold(candidate) in NOT_AN_ARTIST:  # (a name that is nothing but separators is not found on any song, so it never has enough)
            continue
        support = sum(1 for credit in credits if has_credit(credit, candidate))
        if support < needed:
            continue
        rank = (support, sum(1 for credit in credits if credit == candidate))  # the most songs, then the credit that is exactly it
        if best is None or rank > best_rank:
            best, best_rank = candidate, rank
    return best


UNKNOWN_ARTIST = "Unknown Artist"
UNKNOWN_ALBUM = "Unknown Album"


def _filed(song: Song, change: Mapping[str, Any]) -> tuple[str, str]:
    """The Album artist and the Album that the albums list files a song under, once `change` is written to it: the Album artist, and without one the Artist; what has none is "Unknown"."""
    credit = change.get("album_artist") or song.album_artist or change.get("artist") or song.artist
    return credit or UNKNOWN_ARTIST, change.get("album") or song.album or UNKNOWN_ALBUM


def _groups(songs: list[Song], applied: Mapping[int, Mapping[str, Any]]) -> tuple[int, int]:
    """How many albums the songs make as the albums list groups them (once `applied` is written), and how many of those have one song only."""
    sizes: Counter[tuple[str, str]] = Counter(_filed(song, applied.get(song.id, {})) for song in songs)
    return len(sizes), sum(1 for n in sizes.values() if n == 1)


# ------------------------------------------------------------ the plan


def _entry(song: Song, name: Name | None) -> _Entry:
    if name is not None:
        return _Entry(song, tidy(name.album), song.disc, name)
    base, disc = split_disc(song.album)
    return _Entry(song, base, song.disc or disc)


def _credits(entries: list[_Entry]) -> list[str]:
    return [entry.song.credit for entry in entries if entry.song.credit]


def _numbered(entries: list[_Entry]) -> dict[tuple[int, int], list[str]]:
    """The titles (folded) of the songs that have each disc and track number. (Songs that the history names are not counted: their numbers are those of the single they came from.)"""
    held: dict[tuple[int, int], list[str]] = defaultdict(list)
    for entry in entries:
        if entry.named is None and entry.song.track > 0:
            held[(entry.disc or 1, entry.song.track)].append(fold(entry.song.title))
    return held


def _clash(entries: list[_Entry]) -> bool:
    """Do two different songs of the album have the same disc and track number? The same song twice (the same title as well) is a copy, not a clash; two songs that have no title may be the
    same song or not, and clash."""
    return any(len(titles) > 1 and (len(set(titles)) > 1 or not titles[0]) for titles in _numbered(entries).values())


def _copies(entries: list[_Entry]) -> int:
    """How many songs of the album are an extra copy of another one: the songs that share a disc and track number. (Asked only of an album that is joined, which has no clash, so the songs that
    share a number are the same song.)"""
    return sum(len(titles) - 1 for titles in _numbered(entries).values())


def _folders(entries: list[_Entry]) -> list[tuple[str, list[_Entry]]]:
    held: dict[str, list[_Entry]] = defaultdict(list)
    for entry in entries:
        held[str(Path(entry.song.path).parent)].append(entry)
    return list(held.items())


def _row(entry: _Entry, changes: Mapping[str, Any]) -> dict[str, Any]:
    song = entry.song
    return {
        "id": song.id, "title": song.title or Path(song.path).name, "file": Path(song.path).name,
        "title_from": song.title, "title_to": changes.get("title") or song.title,
        "artist_from": song.raw_credit, "artist_to": changes.get("album_artist") or changes.get("artist") or song.raw_credit,
        "album_from": song.album, "album_to": changes.get("album") or song.album,
        "disc_to": changes.get("disc_number") or 0, "track_from": song.track, "track_to": changes.get("track_number") or 0,
        "year_from": song.year, "year_to": changes.get("year") or song.year,
        "plays": entry.named.plays if entry.named else 0,
        "also": [{"album": album, "plays": plays} for album, plays in entry.named.others] if entry.named else [],
        "named_by": entry.named.source if entry.named else "",
    }


def _album_year(group: list[_Entry], last: int) -> int | None:
    """The one year that the songs MusicBrainz names for an album are given, so that the songs of an album do not say different years: the year that the other songs of the album say (when most of
    them agree on one), or without any, the first of the years MusicBrainz says of the songs it names (an album came out when its first song did). None: each song is given its own."""
    others = [entry.song.year for entry in group if entry.named is None and yearsmod.plausible(entry.song.year, last)]
    if others:
        year, count = Counter(others).most_common(1)[0]
        return year if count * 100 >= yearsmod.AGREE * len(others) else None
    named = [entry.named.year for entry in group if entry.named is not None and entry.named.source == "musicbrainz" and yearsmod.plausible(entry.named.year, last)]
    return min(named) if named else None


def _part(group: list[_Entry], scope: str, artist: str | None, report: Report, clash: bool = False) -> Fix | None:
    """The fix for the songs of one album (or the part of it that one folder holds), or None when nothing is to be written. What is left alone is told in the report.
    `artist` is the one that is on enough of the songs, if there is one; `clash` says that the songs clash in numbers with those of another folder that has the same album."""
    members = group if artist is None else [entry for entry in group if has_credit(entry.song.credit, artist)]  # (the songs that are, or may be, the album's)
    voters = [entry for entry in members if entry.named is None] or members
    clash = clash or _clash(members)
    numbered = sum(1 for entry in voters if entry.song.track > 0)
    compilation = artist is None and len(voters) >= MIN_COMPILATION and 3 * numbered >= 2 * len(voters)  # (a clash is told by `joined`)
    if compilation:
        artist = VARIOUS
    joined = artist is not None and not clash
    name = _commonest(entry.album for entry in voters)
    split = len({(entry.song.raw_credit, entry.song.album) for entry in voters}) > 1  # (the library holds the songs in more than one piece as they are)
    if split and not joined:
        if clash:
            why = "two of the songs have the same disc and track number and are not the same song, so this may be two albums with one name"
        elif len(voters) >= MIN_COMPILATION:
            why = "most of the songs have no track number, so this may be a folder of single songs and not one album"
        else:
            why = f"fewer than {MIN_COMPILATION} songs of this folder have this name and no artist is on enough of them, so they may be more than one album"
        report.left.append(Left(name, len(voters), why))

    shared_year = _album_year(group, report.last)
    edits: list[tuple[_Entry, dict[str, Any]]] = []
    for entry in group:
        song = entry.song
        fits = joined and (compilation or has_credit(song.credit, artist))
        changes: dict[str, Any] = {}
        if fits and (split or entry.named):
            if compilation:
                if song.album_artist != VARIOUS:
                    changes["album_artist"] = VARIOUS
            elif song.raw_credit != artist:
                changes["album_artist"] = artist
            if entry.disc != song.disc:
                changes["disc_number"] = entry.disc
        if (entry.named or (fits and split)) and song.album != name:
            changes["album"] = name
        if entry.named is not None and entry.named.source == "musicbrainz":  # (MusicBrainz says more than the name of the album: where the song is on it, and when it came out)
            if entry.named.track and entry.named.track != song.track:
                changes["track_number"] = entry.named.track
            if entry.named.disc > 1 and entry.named.disc != song.disc:
                changes["disc_number"] = entry.named.disc
            if entry.named.year and (not song.year or yearsmod.suspect(song.year, report.last)):
                changes["year"] = shared_year or entry.named.year
        if not changes:
            continue
        if not song.writable:
            report.note_unwritable(song)
            continue
        edits.append((entry, changes))
    if not edits:
        return None

    artist_set = sum(1 for _, changes in edits if "album_artist" in changes)
    named = sum(1 for entry, _ in edits if entry.named)
    album_set = sum(1 for entry, changes in edits if entry.named is None and "album" in changes)
    disc_set = sum(1 for _, changes in edits if "disc_number" in changes)
    track_set = sum(1 for _, changes in edits if "track_number" in changes)
    years_set = Counter(changes["year"] for _, changes in edits if "year" in changes)
    sources = {entry.named.source for entry, _ in edits if entry.named}
    kind = "names" if not (artist_set or album_set) else "compilation" if compilation else "join"
    ordered = sorted(edits, key=lambda item: (item[0].song.track <= 0, item[0].disc or 1, item[0].song.track, item[0].song.title.casefold(), item[0].song.id))  # (the numbered by disc and track, then the rest by title)
    credits = Counter(entry.song.credit for entry, changes in edits if "album_artist" in changes)
    return Fix(
        key=f"{edition_key(name)}|{fold(artist or '')}|{scope}", album=name, artist=(artist or "") if joined else "", kind=kind, songs=len(group), changed=len(edits),
        artist_set=artist_set, album_set=album_set, disc_set=disc_set, named=named, sources=credits.most_common(SHOWN_SOURCES), copies=_copies(members) if kind != "names" else 0,
        folders=list(dict.fromkeys(Path(entry.song.path).parent.name for entry in group))[:SHOWN_FOLDERS],
        rows=[_row(entry, changes) for entry, changes in ordered[:SHOWN_SONGS]], edits=[(entry.song.id, changes) for entry, changes in edits],
        year=years_set.most_common(1)[0][0] if years_set else 0, year_set=sum(years_set.values()), track_set=track_set,
        source="" if not sources else "both" if len(sources) > 1 else next(iter(sources)),
    )


def _cluster(entries: list[_Entry], report: Report) -> list[Fix]:
    """The fixes for the songs that have one album name. When an artist is on enough of all of them they are one album; when none is, each folder is looked at by itself."""
    artist = _artist_of(_credits(entries))
    if artist is not None:
        fix = _part(entries, "", artist, report)
        return [fix] if fix is not None else []
    folders = [(scope, group, _artist_of(_credits(group))) for scope, group in _folders(entries)]
    bare = [(scope, group) for scope, group, found in folders if found is None and sum(1 for entry in group if entry.named is None) >= MIN_COMPILATION]
    # (two folders that would each become the compilation of that name are one album to the library: they must not clash with each other)
    together = _clash([entry for _, group in bare for entry in group])
    fixes = []
    for scope, group, found in folders:
        fix = _part(group, scope, found, report, clash=together and any(scope == taken for taken, _ in bare))
        if fix is not None:
            fixes.append(fix)
    return fixes


def _stray(spelling: str) -> int:
    """How many symbols an artist is written with at its ends ("Metallica" with a mark after it): the spelling to write is never the one that has more of them."""
    count = 0
    for text in (spelling, spelling[::-1]):
        for char in text:
            if not unicodedata.category(char).startswith("S"):
                break
            count += 1
    return count


def _artist_fixes(songs: list[Song], report: Report) -> dict[int, dict[str, Any]]:
    """One artist, one spelling. The songs are grouped by the artist they are filed under (the Album artist, and without one the Artist, folded: case, accents, spaces and punctuation
    taken out); a group that is written more than one way gets the spelling most of its songs use, and the songs that have another are written to. Returns what is written, for
    each song, so that the albums can then be looked at as they will be."""
    groups: dict[str, list[Song]] = defaultdict(list)
    for song in songs:
        key = fold(artistnames.primary(song.raw_credit))
        if key and key not in NOT_AN_ARTIST:
            groups[key].append(song)
    applied: dict[int, dict[str, Any]] = {}
    for key, members in groups.items():
        spellings = Counter(artistnames.primary(song.raw_credit) for song in members)
        if len(spellings) < 2:
            continue
        right = min(spellings, key=lambda text: (_stray(text), -spellings[text], text.islower() or text.isupper(), text))
        edits: list[tuple[_Entry, dict[str, Any]]] = []
        for song in members:
            changes: dict[str, Any] = {}
            if song.album_artist and artistnames.primary(song.album_artist) != right:
                changes["album_artist"] = right
            if fold(song.artist) == key and song.artist != right:  # (only a spelling of the same artist: an Artist with guests is more letters than the artist, and never folds to it)
                changes["artist"] = right
            if not changes:
                continue
            if not song.writable:
                report.note_unwritable(song)
                continue
            edits.append((_Entry(song, song.album, song.disc), changes))
        if not edits:
            continue
        ordered = sorted(edits, key=lambda item: (item[0].song.credit.casefold(), item[0].song.title.casefold(), item[0].song.id))
        sources = Counter(entry.song.raw_credit for entry, _ in edits)
        report.fixes.append(Fix(
            key=f"artist|{key}", album=right, artist=right, kind="artists", songs=len(members), changed=len(edits), artist_set=len(edits), album_set=0, disc_set=0, named=0,
            sources=sources.most_common(SHOWN_SOURCES), folders=list(dict.fromkeys(Path(entry.song.path).parent.name for entry, _ in edits))[:SHOWN_FOLDERS],
            rows=[_row(entry, changes) for entry, changes in ordered[:SHOWN_SONGS]], edits=[(entry.song.id, changes) for entry, changes in edits],
        ))
        applied.update({entry.song.id: changes for entry, changes in edits})
    return applied


def _year_fixes(songs: list[Song], applied: Mapping[int, Mapping[str, Any]], asked: Mapping[tuple[str, str], yearsmod.Asked], last: int, report: Report) -> None:
    """The songs whose year cannot be right, for each album as the library will have it once the other fixes are written: the year that the other songs of the album have, or that MusicBrainz gave
    for it (`asked`, by the keys of the album), or what is told of the album when there is none."""
    albums: dict[tuple[str, str], list[Song]] = defaultdict(list)
    for song in songs:
        albums[_filed(song, applied.get(song.id, {}))].append(song)
    now = {song.id: applied.get(song.id, {}).get("year", song.year) for song in songs}  # (a year that an album named by MusicBrainz writes is the year the song will have)
    asking: set[tuple[str, str]] = set()
    for (credit, album), members in albums.items():
        if credit == UNKNOWN_ARTIST or album == UNKNOWN_ALBUM:  # (the songs that are filed under no artist, or on no album, are not one album: nothing can be said of their year)
            continue
        keys = (artist_key(credit), album_key(album))
        decision = yearsmod.decide([now[song.id] for song in members], asked.get(keys), last)
        wrong = [song for song in members if yearsmod.suspect(now[song.id], last) and now[song.id] != decision.year]
        if decision.year is None:
            if decision.why:
                report.left.append(Left(album, sum(1 for song in members if yearsmod.suspect(now[song.id], last)), f"{decision.why} (the album is by {credit})"))
            if decision.ask and keys not in asking:  # (an album and its deluxe edition are one question: the year of the album)
                asking.add(keys)
                report.ask_years.append((credit, album))
            continue
        edits: list[tuple[_Entry, dict[str, Any]]] = []
        for song in wrong:
            if not song.writable:
                report.note_unwritable(song)
                continue
            edits.append((_Entry(song, song.album, song.disc), {"year": decision.year}))
        if not edits:
            continue
        ordered = sorted(edits, key=lambda item: (item[0].song.track <= 0, item[0].song.track, item[0].song.title.casefold(), item[0].song.id))
        had = Counter(str(now[entry.song.id]) for entry, _ in edits)
        report.fixes.append(Fix(
            key=f"year|{fold(credit)}|{edition_key(album)}", album=album, artist=credit, kind="years", songs=len(members), changed=len(edits), artist_set=0, album_set=0, disc_set=0, named=0,
            sources=had.most_common(SHOWN_SOURCES), folders=list(dict.fromkeys(Path(entry.song.path).parent.name for entry, _ in edits))[:SHOWN_FOLDERS],
            rows=[_row(entry, changes) for entry, changes in ordered[:SHOWN_SONGS]], edits=[(entry.song.id, changes) for entry, changes in edits],
            year=decision.year, year_set=len(edits), source=decision.source,
        ))


# ------------------------------------------------------------ titles


def numbered_title(song: Song) -> str | None:
    """The title to write to a song whose title starts with its own track number ("01 - Intro" on track 1 is "Intro"), or None when nothing is to be written: no number starts the title, the number
    is not the song's own ("99 Problems" on track 4, "7 Rings"; a song with no track number has no number of its own), or nothing would be left of the title once it is out. What counts as the
    song's own number is `tracklists.song_title`'s, which matching with a tracklist and Find duplicates already read the title by, so that what is written is what they already took it to be."""
    cleaned = song_title(song.title, song.track)
    if cleaned == song.title:
        return None
    return artistnames.tidy(cleaned) or None  # (tidied as every title the library keeps is: a title of nothing that can be seen is no title)


def _title_fixes(songs: list[Song], applied: Mapping[int, Mapping[str, Any]], report: Report) -> None:
    """The songs whose title starts with their own number, listed under the album they are on once the other fixes are written, so that a person sees an album's songs together. The songs are
    written to the title and nothing else; a song whose file cannot be written to is told, not proposed."""
    albums: dict[tuple[str, str], list[Song]] = defaultdict(list)
    for song in songs:
        albums[_filed(song, applied.get(song.id, {}))].append(song)
    for (credit, album), members in albums.items():
        edits: list[tuple[_Entry, dict[str, Any]]] = []
        for song in members:
            title = numbered_title(song)
            if title is None:
                continue
            if not song.writable:
                report.note_unwritable(song)
                continue
            edits.append((_Entry(song, song.album, song.disc or applied.get(song.id, {}).get("disc_number") or 0), {"title": title}))  # (its disc, or the one that joining the album gives it)
        if not edits:
            continue
        ordered = sorted(edits, key=lambda item: (item[0].disc or 1, item[0].song.track, item[0].song.id))
        report.fixes.append(Fix(
            key=f"title|{json.dumps([credit, album], ensure_ascii=False)}",  # (the album exactly as the library groups it: two spellings that differ in case are two albums, and two fixes)
            album=album, artist=credit, kind="titles", songs=len(members), changed=len(edits), artist_set=0, album_set=0, disc_set=0, named=0, sources=[],
            folders=list(dict.fromkeys(Path(entry.song.path).parent.name for entry, _ in edits))[:SHOWN_FOLDERS],
            rows=[_row(entry, changes) for entry, changes in ordered[:SHOWN_TITLES]], edits=[(entry.song.id, changes) for entry, changes in edits], title_set=len(edits),
        ))


def analyze(
    songs: Iterable[Song], names: Mapping[int, Name] | None = None, years: Mapping[tuple[str, str], yearsmod.Asked] | None = None, today: date | None = None,
    found: Mapping[tuple[str, str], realalbum.Asked] | None = None,
) -> Report:
    """What to write so that the albums the library holds in pieces become whole, and the songs whose year cannot be right have the year of their album. `names` are the albums that the listening
    history gives to songs that have none of their own; `years` is what MusicBrainz said of the year of the albums it was asked about (by `yearcache.keys`); `found` is what it said of the albums
    of the songs that have none and that the history names none for (by `realalbum.keys`: it gives them the album, and where they are on it and when it came out); `today` is for the latest
    year there can be."""
    songs = list(songs)
    last = yearsmod.last_year(today)
    named, to_ask = realalbum.propose(songs, names or {}, found or {}, last)
    names = {**(names or {}), **named}  # (they do not overlap: a song that the history names is left to it, what a person played the song on is better than what a database says)
    report = Report(songs=len(songs), ask_found=to_ask, last=last)
    spelled = _artist_fixes(songs, report)
    before = songs
    songs = [replace(song, **spelled[song.id]) if song.id in spelled else song for song in songs]  # (the albums are looked at once the artists are written as they will be)
    clusters: dict[str, list[_Entry]] = defaultdict(list)
    for song in songs:
        entry = _entry(song, names.get(song.id))
        if fold(entry.album):
            clusters[edition_key(entry.album)].append(entry)  # (a re-release in the name is not part of it: "Dirt" and "Dirt (2022 Remaster)" are one album; "Dirt (Deluxe Edition)" is another)

    applied: dict[int, dict[str, Any]] = {song_id: dict(changes) for song_id, changes in spelled.items()}
    for entries in clusters.values():
        for fix in _cluster(entries, report):
            report.fixes.append(fix)
            for song_id, changes in fix.edits:
                applied.setdefault(song_id, {}).update(changes)
    report.albums_before, report.one_song_before = _groups(before, {})
    report.albums_after, report.one_song_after = _groups(before, applied)
    _year_fixes(before, applied, years or {}, last, report)
    _title_fixes(before, applied, report)
    report.fixes.sort(key=lambda fix: (KINDS.index(fix.kind), -fix.changed, fix.key))
    for number, fix in enumerate(report.fixes):
        fix.id = number
    report.left.sort(key=lambda left: (-left.songs, left.album.casefold()))
    return report


def load(conn: sqlite3.Connection) -> list[Song]:
    """Every song in the library that can be found, as the albums list sees it."""
    rows = conn.execute(
        "SELECT id, file_path, title, artist, album_artist, album, track_number, disc_number, year, duration_seconds FROM tracks WHERE is_missing = 0 ORDER BY id"
    ).fetchall()
    placed = {row["track_id"] for row in conn.execute("SELECT track_id FROM placed_songs")}
    return [
        Song(row["id"], row["file_path"], row["title"] or "", row["artist"] or "", row["album_artist"] or "", row["album"] or "", row["track_number"] or 0,
             row["disc_number"] or 0, tagwrite.can_write(row["file_path"]) and row["id"] not in placed, row["year"] or 0, float(row["duration_seconds"] or 0),
             placed=row["id"] in placed)
        for row in rows
    ]

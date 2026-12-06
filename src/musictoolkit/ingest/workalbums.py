"""Albums that were cut into pieces: a work of many parts (a set of études, a suite, a symphony, the Goldberg Variations) whose every part is an album of its own.

Classical files from a store often come named "Work: Part" ("12 Études, Op. 10: No. 1 in C Major", "Goldberg Variations, BWV 988: Variatio 1 a 1 Clav.") with the Album tag copied from the title, so
that **every part is an album of one song** and an artist of sixty-six songs has sixty-five albums. The library makes an album of the songs that have the same Album artist and Album, so nothing
here is a bug of the library: the files say it. This is the tool a person uses on an artist that they know is wrong in this way (it is never run by itself: a title with a colon is often only a title).

What it does, for the songs of the artist that were chosen:

- A title is `Work: Part` when it has a colon and a space (the last one: "The Four Seasons: Concerto No. 1 in E Major, RV 269: I. Allegro" is the work "The Four Seasons: Concerto No. 1 in E Major,
  RV 269" and the part "I. Allegro").
- The songs of one work **by the same performer** are one album. (The artist of such a file is "Composer/Performer": the performer is what tells two recordings of one work apart, so the credit
  as the file writes it is part of what makes two songs one album.) Spelling, case, accents and spaces do not matter ("24 Préludes, Op. 28" and "24 Preludes, Op. 28" are one work).
- Its name is the album that its songs already have, when they have one that is not a copy of their title and all agree on it ("Bach: The Goldberg Variations, BWV 988"); else the work. Two works
  that end up with the same name are one album (a record of the Études of Op. 10 and of Op. 25 is one album of twenty-four songs).
- Its songs are numbered in the order the parts say: "I.", "II." (roman numerals), "No. 1", "No. 10" (numbers, not letters: 10 comes after 2), the first number in a name that has one ("Variatio 12",
  "BWV 942"), an Aria or a Theme first and a da Capo or a Finale last, then by name. Where every song of the album already has its own number, the numbers are kept.
- A work with one song only is left as it is: it is one song, and the album it has is its own.

Nothing is guessed at beyond that, and nothing is written until a person has looked at the albums and chosen (see web/routers/marks.py).
"""

from __future__ import annotations

import re
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from typing import Any

from musictoolkit.ingest import names as artistnames
from musictoolkit.ingest.albumfix import Song
from musictoolkit.ingest.albumnames import tidy
from musictoolkit.recommend.planner import artist_key, fold

MIN_WORK_SONGS = 2  # songs of one work (by one performer) that make an album
MIN_SAVED = 4  # albums that must be saved by it for an artist to be offered as one that was cut into pieces
SHOWN_SONGS = 80  # songs of an album that are listed (the album says how many it has)
_PART = re.compile(r"^(?P<work>.*\S)\s*:\s+(?P<part>\S.*)$")
_ROMAN = re.compile(r"^(?P<roman>[IVXLC]{1,7})\s*[.)](?:\s|$)", re.IGNORECASE)
_FIRST_NUMBER = re.compile(r"\d+")
_OPENING = re.compile(r"(?:aria|theme|thema|overture|ouverture|introduction|intro|prologue)\b", re.IGNORECASE)  # (matched at the start of a part)
_CLOSING = re.compile(r"\b(?:da capo|finale|coda|reprise|epilogue|postlude)\b", re.IGNORECASE)
_ROMAN_VALUES = {"I": 1, "V": 5, "X": 10, "L": 50, "C": 100}
_UNNUMBERED = 10**9


def split_title(title: object) -> tuple[str, str] | None:
    """`(work, part)` of a title that is "Work: Part", or None."""
    found = _PART.match(" ".join(str(title or "").split()))
    if not found:
        return None
    work, part = found.group("work").strip(), found.group("part").strip()
    return (work, part) if len(work) >= 2 and len(part) >= 1 else None


def _roman(text: str) -> int:
    total = 0
    values = [_ROMAN_VALUES[letter] for letter in text.upper()]
    for index, value in enumerate(values):
        total += -value if index + 1 < len(values) and values[index + 1] > value else value
    return total


def part_key(part: object) -> tuple[int, int, str]:
    """Where a part comes among the parts of its work: an opening ("Aria", "Theme") first, a closing ("da Capo", "Finale") last, in between by the number in it (a roman numeral before the first
    word, else the first number anywhere in the name: "3. Allegro", "No. 10", "Variatio 12"), and by its name where there is none."""
    text = " ".join(str(part or "").split())
    rank = 1
    number = _UNNUMBERED
    roman = _ROMAN.match(text)
    if roman:
        number = _roman(roman.group("roman"))
    else:
        found = _FIRST_NUMBER.search(text)
        if found:
            number = int(found.group())
    if _CLOSING.search(text):
        rank = 2
    elif number == _UNNUMBERED and _OPENING.match(text):
        rank = 0
    return rank, number, fold(text)


def _natural(text: str) -> tuple[tuple[int, Any], ...]:
    """A name as something that sorts "Op. 9" before "Op. 10"."""
    return tuple((0, int(chunk)) if chunk.isdigit() else (1, chunk) for chunk in re.split(r"(\d+)", fold(text)) if chunk)


@dataclass
class Row:
    """A song of a proposed album, as the person is shown it."""

    id: int
    title: str
    part: str
    album: str  # what it is now
    track: int  # the number it gets (or keeps)

    def to_dict(self) -> dict[str, Any]:
        return {"id": self.id, "title": self.title, "part": self.part, "was": self.album, "track": self.track}


@dataclass
class Album:
    """One album that the songs of an artist are put into."""

    key: str
    name: str
    credit: str  # the Album artist (or the artist) the songs are filed under
    performer: str  # what the Artist tag of its songs says (the composer and who plays)
    named_from: str  # "work" (the name of the work) or "album" (the name its songs already had)
    works: list[str]
    rows: list[Row]
    was_albums: int  # how many albums its songs are on now
    edits: list[tuple[int, dict[str, Any]]] = field(default_factory=list)
    id: int = 0
    unwritable: int = 0  # songs whose files cannot be written to (their format has no tags this program writes): they are not changed

    @property
    def changed(self) -> int:
        return len(self.edits)

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id, "album": self.name, "artist": self.credit, "performer": self.performer, "named_from": self.named_from, "works": self.works, "songs": len(self.rows),
            "changed": self.changed, "album_set": self._set("album"), "track_set": self._set("track_number"), "disc_set": self._set("disc_number"),
            "was_albums": self.was_albums, "unwritable": self.unwritable, "rows": [row.to_dict() for row in self.rows[:SHOWN_SONGS]],
        }

    def _set(self, column: str) -> int:
        """How many songs have this written to them."""
        return sum(1 for _, changes in self.edits if column in changes)


@dataclass
class Proposal:
    """What the songs of one artist would be if every work of two or more songs were an album."""

    artist: str
    songs: int
    albums_now: int
    one_song_now: int
    albums: list[Album] = field(default_factory=list)
    untouched: int = 0  # songs that are not part of a work (a title with no colon, or a work of one song)
    left_albums: int = 0  # the albums of those songs, which stay as they are

    @property
    def albums_after(self) -> int:
        """The albums the artist would have: the new ones, and what is left as it is."""
        return len(self.albums) + self.left_albums

    @property
    def saved(self) -> int:
        return self.albums_now - self.albums_after

    def to_dict(self) -> dict[str, Any]:
        return {
            "artist": self.artist, "songs": self.songs, "albums_now": self.albums_now, "one_song_now": self.one_song_now, "albums_after": self.albums_after, "saved": self.saved,
            "untouched": self.untouched, "albums": [album.to_dict() for album in self.albums],
        }


def _lead(song: Song) -> str:
    return artistnames.primary(song.raw_credit)


def artist_songs(songs: list[Song], name: str) -> list[Song]:
    """The songs of one artist, as the library files them (the credit before its guests, folded)."""
    wanted = artist_key(artistnames.primary(name))
    return [song for song in songs if artist_key(_lead(song)) == wanted] if wanted else []


def _is_own_title(song: Song) -> bool:
    return fold(song.album) == fold(song.title)


def propose(songs: list[Song], *, use_names: bool = True) -> Proposal:
    """The albums that the songs of one artist (all of them from one credit) are cut into, and what they would be if every work of at least two songs were one album. `use_names` takes the album that
    the songs of a work already have, when they have one and agree on it; else every work is named after itself."""
    credit = Counter(song.credit for song in songs).most_common(1)[0][0] if songs else ""
    now: Counter[tuple[str, str]] = Counter((fold(song.credit), fold(song.album)) for song in songs)
    proposal = Proposal(artist=credit, songs=len(songs), albums_now=len(now), one_song_now=sum(1 for count in now.values() if count == 1))
    buckets: dict[tuple[str, str], list[tuple[Song, str, str]]] = defaultdict(list)
    for song in songs:
        split = split_title(song.title)
        if split:
            buckets[(fold(song.artist), fold(split[0]))].append((song, split[0], split[1]))
    named: dict[tuple[str, str], tuple[str, str]] = {}  # (performer, album name folded) -> (album name, where from), for the works of two songs or more
    chosen: dict[tuple[str, str], tuple[str, str]] = {}
    for key, members in buckets.items():
        if len(members) < MIN_WORK_SONGS:
            continue
        works = Counter(work for _, work, _ in members)
        work = sorted(works.items(), key=lambda item: (-item[1], item[0]))[0][0]
        name, source = tidy(work), "work"
        if use_names:
            real = Counter(tidy(song.album) for song, _, _ in members if song.album and not _is_own_title(song) and fold(song.album) != fold(work))
            if len(real) == 1 and sum(real.values()) >= 1:
                name, source = next(iter(real)), "album"
        chosen[key] = (name, source)
        named[(key[0], fold(name))] = (name, source)
    # a song of a work of one song, whose own album is the name of an album that its performer has here, goes into that album
    for key, members in buckets.items():
        if key in chosen:  # (what is not chosen is a work of one song)
            continue
        song = members[0][0]
        target = (key[0], fold(song.album))
        if use_names and song.album and not _is_own_title(song) and target in named:
            chosen[key] = named[target]
    albums: dict[tuple[str, str], list[tuple[Song, str, str, str]]] = defaultdict(list)
    sources: dict[tuple[str, str], str] = {}
    for key, (name, source) in chosen.items():
        slot = (key[0], fold(name))
        sources[slot] = source if sources.get(slot, source) == source else "album"
        for song, work, part in buckets[key]:
            albums[slot].append((song, work, part, name))
    names = {slot: Counter(entry[3] for entry in members).most_common(1)[0][0] for slot, members in albums.items()}
    same: dict[tuple[str, str], list[tuple[str, str]]] = defaultdict(list)
    for slot, members in albums.items():
        credit_of = Counter(entry[0].credit for entry in members).most_common(1)[0][0]
        same[(fold(credit_of), fold(names[slot]))].append(slot)
    for slots in same.values():
        if len(slots) > 1:  # (the library makes one album of what has the same Album artist and Album, whoever plays: two performers' records of a work are told apart by their names)
            for slot in slots:
                who = performer_of(Counter(entry[0].artist for entry in albums[slot]).most_common(1)[0][0])
                if who and fold(who) not in fold(names[slot]):
                    names[slot] = f"{names[slot]} ({who})"
    grouped = 0
    for slot, members in albums.items():
        name = names[slot]
        ordered = sorted(members, key=lambda entry: (_natural(entry[1]), part_key(entry[2]), entry[0].id))
        rows, edits, unwritable = _numbered(ordered, name)
        performer = Counter(entry[0].artist for entry in members).most_common(1)[0][0]
        was = len({(fold(entry[0].credit), fold(entry[0].album)) for entry in members})
        credit_of = Counter(entry[0].credit for entry in members).most_common(1)[0][0]
        works = sorted({entry[1] for entry in members}, key=_natural)
        proposal.albums.append(Album(key=f"{slot[0]}|{fold(name)}", name=name, credit=credit_of, performer=performer, named_from=sources[slot], works=works, rows=rows, was_albums=was, edits=edits, unwritable=unwritable))
        grouped += len(members)
    proposal.albums.sort(key=lambda album: (_natural(album.works[0]), album.key))
    for number, album in enumerate(proposal.albums, 1):
        album.id = number
    taken = {entry[0].id for members in albums.values() for entry in members}
    proposal.untouched = len(songs) - grouped
    proposal.left_albums = len({(fold(song.credit), fold(song.album)) for song in songs if song.id not in taken})
    return proposal


def performer_of(artist: str) -> str:
    """Who plays, in the Artist of a classical file ("Composer/Performer"): what comes after the first name; the whole of it when there is no slash."""
    parts = [part.strip() for part in str(artist or "").split("/") if part.strip()]
    return ", ".join(parts[1:]) if len(parts) > 1 else (parts[0] if parts else "")


def _numbered(ordered: list[tuple[Song, str, str, str]], name: str) -> tuple[list[Row], list[tuple[int, dict[str, Any]]], int]:
    """The songs of an album in order, with the number each has (its own, when they all have one of their own, else 1, 2, 3...), what is written to the songs that are not as it should be, and how
    many songs cannot be written to."""
    tracks = [entry[0].track for entry in ordered]
    keep = all(track > 0 for track in tracks) and len(set(tracks)) == len(tracks)
    no_discs = {entry[0].disc for entry in ordered} == {0}  # (no song has a disc number: nothing is written for it; where every song is on disc 1 nothing is written either, as no song is on another disc)
    rows: list[Row] = []
    edits: list[tuple[int, dict[str, Any]]] = []
    unwritable = 0
    for position, (song, _, part, _) in enumerate(ordered, 1):
        number = song.track if keep else position
        rows.append(Row(song.id, song.title, part, song.album, number))
        changes: dict[str, Any] = {}
        if song.album != name:
            changes["album"] = name
        if song.track != number:
            changes["track_number"] = number
        if not no_discs and song.disc != 1:
            changes["disc_number"] = 1
        if not changes:
            continue
        if song.writable:
            edits.append((song.id, changes))
        else:
            unwritable += 1
    return rows, edits, unwritable


def candidates(songs: list[Song]) -> list[Proposal]:
    """The artists whose songs are cut into pieces in this way, the ones that would lose most albums first: those with at least MIN_SAVED albums fewer once every work is one album."""
    everyone: dict[str, list[Song]] = defaultdict(list)
    shaped: Counter[str] = Counter()
    for song in songs:
        key = artist_key(_lead(song))
        if not key:
            continue
        everyone[key].append(song)
        if split_title(song.title):
            shaped[key] += 1
    found = []
    for key, count in shaped.items():
        if count < MIN_WORK_SONGS * 2:
            continue
        proposal = propose(everyone[key])
        if proposal.saved >= MIN_SAVED:
            found.append(proposal)
    found.sort(key=lambda proposal: (-proposal.saved, proposal.artist))
    return found

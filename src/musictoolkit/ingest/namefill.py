"""Fill in the blanks of a song's tags from the names of its file and its folders.

Songs that were downloaded or ripped often have no title (or no track number, artist or album) in the tags, but a name like `Pink Floyd/The Wall/02 - The Thin Ice.mp3` that says all of it. The
library groups, sorts and shows songs by their tags, so a song with a blank title is a gap in every list, and songs with no track numbers are listed in no order that the album has.

What is looked at is only what the name itself says, and a blank is the only thing that is ever filled (a tag that has a value is never replaced):

- **Title**: the file's name without its extension, without the track number it starts with (`01 - `, `01. `, `01) `, `(01) `, `1-03 - `, `Track 01 - `) and, when the folder's files are
  named `Artist - Title`, without the artist. A name that is nothing but a number or a word like `Track 01` or `Untitled` says no title, and the song is left.
- **Track number and disc**: the number the name starts with. A number is taken for a track number only when the folder agrees on it, because a name may start with a number that is part
  of the title (`99 Problems`, `7-Eleven`): at least two thirds of the folder's files start with one, no two have the same, and when the number is followed by nothing but a space (`01 Title`)
  every file has one, there are three or more, and they start low. The disc comes from the `1-03` form, or from a folder called `CD 2`, `Disc 2` or `Disk 2`.
- **Artist**: from `Artist - Title` file names, or from the folder above the album folder (`Artist/Album/01 - Title`), or from a folder called `Artist - Album`.
- **Album**: from the folder the songs are in (the one above a `CD 2` folder), without the year or the format it may carry (`The Wall (1979) [FLAC]`).

How sure the name is decides what is proposed as a certainty and what only as a guess (a guess is listed apart and starts unticked): an artist is sure when the library already has that artist
or when every file of the folder says it, and a folder is sure as an album when most of the songs that do have an Album are filed that way in the library (their Album is the name of their
folder). Library folders themselves, and folders called `Music`, `Downloads` or `Unknown Album`, are never an album or an artist.
"""

from __future__ import annotations

import re
import sqlite3
from collections import Counter, defaultdict
from collections.abc import Iterable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from musictoolkit.ingest import tagwrite
from musictoolkit.ingest.albumnames import tidy
from musictoolkit.recommend.planner import NOT_AN_ARTIST, fold

KINDS = ("titles", "details", "guesses")  # in the order they are listed
FIELDS = ("title", "track_number", "disc_number", "artist", "album")  # what can be filled, in the order a row tells it
SHOWN_SONGS = 6  # how many of a folder's songs a fix lists
SHARE = 70  # percent of a folder's songs that have an artist (an album) that have to share it for the songs that have none to be given it
SHOWN_LEFT = 200
LAYOUT_SHARE = 60  # percent of the songs that have tags that have to be filed by their folders for the folders to be taken as the album and the artist
LAYOUT_MINIMUM = 10  # and how many such songs there have to be
NAME_LENGTH = 60  # an artist in a file name is not longer than this
GENERIC_NAMES = frozenset({"track", "trk", "audio", "audiotrack", "untitled", "unknown", "notitle", "newrecording", "noname", "unnamed"})  # (`Track 7`, `Untitled 3`: not `Song 2`, which is a song)
NOT_ARTISTS = GENERIC_NAMES | {"part", "pt", "disc", "disk", "cd", "side", "vol", "volume", "chapter", "act", "scene", "episode", "ep", "intro", "outro", "bonus", "demo", "live"}  # (what comes before a dash that is no artist)
GENERIC_FOLDERS = frozenset({
    "music", "songs", "mp3", "mp3s", "audio", "download", "downloads", "newfolder", "unknown", "unknownalbum", "unknownartist", "misc", "miscellaneous", "various", "variousartists",
    "unsorted", "singles", "itunes", "itunesmedia", "mymusic", "desktop", "documents", "tracks", "new", "inbox", "incoming", "temp", "tmp", "compilations", "soundtracks", "cd", "disc",
    "disk", "flac", "lossless", "library", "collection", "albums", "artists", "media", "files", "stuff", "other",
})

_DASHES = "-–—"
_PUNCT = r"[-–—:.)_]"
_DISC_TRACK = re.compile(rf"^(?P<d>[1-9])\s*[-.]\s*(?P<t>\d{{2}})(?P<sep>\s+{_PUNCT}\s*|\s*{_PUNCT}+\s*|\s+)(?P<rest>\S.*)$")
_TRACK = re.compile(
    rf"^(?:(?:track|trk)\s*)?(?P<open>[(\[])?(?P<n>\d{{1,2}})(?P<close>[)\]])?(?P<sep>\s+{_PUNCT}\s*|\s*{_PUNCT}+\s*|\s+)(?P<rest>\S.*)$", re.IGNORECASE
)
_DASH = re.compile(rf"\s+[{_DASHES}]\s+")
_DISC_FOLDER = re.compile(r"^(?:cd|disc|disk)\s*[-_ ]?\s*0*(?P<n>[1-9]\d?)(?:\s*[-–—:.]\s*.*)?$", re.IGNORECASE)
_YEAR_BRACKETED = re.compile(r"\s*[(\[]\s*(?:19|20)\d\d\s*[)\]]\s*")
_YEAR_LEADING = re.compile(r"^\s*(?:19|20)\d\d\s*[-–—:.]\s+")
_FORMAT_BRACKET = re.compile(
    r"\s*[(\[{]\s*(?:flac|mp3|aac|m4a|ogg|opus|wav|alac|web|cd|vinyl|lossless|cbr|vbr|v0|v2|\d{2,3}\s*(?:kbps|k)?|\d{2}\s*[-/]\s*\d{2,3}(?:\.\d)?(?:\s*khz)?|\d{2}\s*bit)\s*[)\]}]\s*",
    re.IGNORECASE,
)


# ------------------------------------------------------------ one name


@dataclass(frozen=True)
class Name:
    """What a file's name says: the track (and the disc) it starts with, how sure that is, and the rest of it."""

    track: int  # 0: the name starts with no number
    disc: int
    strength: int  # 0: no number; 1: a number and a space ("01 Title"); 2: a number and a mark with no space ("01-Title"); 3: a number and a mark with a space ("01 - Title", "01. Title")
    rest: str  # the name without that number; all of it when it starts with none


def _spaced(raw: str) -> str:
    """A name with its spaces made one each; a name that has no space at all is written with underscores for them (`Come_Together`)."""
    text = tidy(raw)
    return tidy(text.replace("_", " ")) if " " not in text else text


def _strength(sep: str, marked: bool) -> int:
    """How sure a number at the start of a name is a track number: 1 when only a space follows it (`01 Title`, and `99 Problems`), 2 when a mark does (`01-Title`), 3 when a mark and a
    space do (`01 - Title`, `01. Title`, `01) Title`). `marked` says that the number carries a mark of its own: a bracket, or the dot of `1.03`."""
    if not sep.strip():
        return 3 if marked else 1
    return 3 if sep[:1].isspace() or sep[-1:].isspace() else 2


def parse(stem: str) -> Name:
    """What the name of a file (without its extension) says."""
    raw = tidy(stem)
    for pattern in (_DISC_TRACK, _TRACK):
        found = pattern.match(raw)
        if found is None:
            continue
        groups = found.groupdict()
        track = int(groups.get("t") or groups.get("n") or 0)
        if track == 0:
            continue
        marked = pattern is _DISC_TRACK or bool(groups.get("close"))
        rest = found.group("rest").replace("_", " ") if " " not in raw else found.group("rest")
        return Name(track, int(groups.get("d") or 0), _strength(found.group("sep"), marked), tidy(rest))
    return Name(0, 0, 0, _spaced(raw))


def _usable(title: str) -> bool:
    """Is this a name for a song? A number, `Track 01` and `Untitled` are not."""
    key = fold(title)
    if key.isdigit() or not any(ch.isalnum() for ch in title):
        return False
    return key.rstrip("0123456789") not in GENERIC_NAMES


def _name_like(text: str) -> bool:
    """Could this be an artist's name in a file name (and not `Part 1`, `Disc 2`, a number or a generic word)?"""
    key = fold(text)
    return bool(key) and len(text) <= NAME_LENGTH and not key.isdigit() and key.rstrip("0123456789") not in NOT_ARTISTS and key not in NOT_AN_ARTIST


def numbered(names: list[Name]) -> bool:
    """Do the file names of a folder agree that they start with a track number? (One name that starts with a number may be a title: `99 Problems`, `7-Eleven`.)"""
    count = len(names)
    hits = [name for name in names if name.track]
    if not hits or len(hits) * 3 < 2 * count:
        return False
    keys = [(name.disc, name.track) for name in hits]
    if len(set(keys)) != len(keys):
        return False
    weakest = min(name.strength for name in hits)
    if count == 1:
        return weakest >= 3
    if weakest >= 2:
        return True
    return len(hits) == count and count >= 3 and min(name.track for name in hits) <= 2  # (numbers and spaces only: "01 Title", "02 Title", ... and never "99 Problems")


def split_artist(rest: str) -> tuple[str, str] | None:
    """("Artist", "Title") for "Artist - Title" (the first dash that has a space on both sides), or None."""
    parts = _DASH.split(rest, 1)
    if len(parts) != 2:
        return None
    left, right = tidy(parts[0]), tidy(parts[1])
    return (left, right) if left and right else None


def clean_folder(name: str) -> str:
    """A folder's name as an album: without the year or the format it may carry (`The Wall (1979) [FLAC]` is `The Wall`)."""
    text = tidy(name)
    previous = None
    while previous != text:
        previous = text
        text = _FORMAT_BRACKET.sub(" ", text)
        text = _YEAR_BRACKETED.sub(" ", text)
        text = _YEAR_LEADING.sub("", text)
        text = tidy(text)
    return text


def disc_of(folder: str) -> int:
    """The disc a folder called `CD 2`, `Disc 2` or `Disk 2` is (0 for any other folder)."""
    found = _DISC_FOLDER.match(tidy(folder))
    return int(found.group("n")) if found else 0


def generic_folder(name: str) -> bool:
    key = fold(name)
    return key in GENERIC_FOLDERS or key in NOT_AN_ARTIST or key.isdigit()  # (nothing at all is in NOT_AN_ARTIST)


# ------------------------------------------------------------ the songs


@dataclass(frozen=True)
class Song:
    id: int
    path: str
    title: str
    artist: str
    album_artist: str
    album: str
    track: int
    disc: int
    writable: bool = True

    @property
    def credit(self) -> str:
        return self.album_artist or self.artist


def load(conn: sqlite3.Connection) -> list[Song]:
    """Every song of the library that can be found and has audio in it (a file that is only tags has nothing to be named after, and is not written to)."""
    rows = conn.execute(
        "SELECT id, file_path, title, artist, album_artist, album, track_number, disc_number FROM tracks WHERE is_missing = 0 AND no_audio = 0 ORDER BY id"
    ).fetchall()
    return [
        Song(row["id"], row["file_path"], tidy(row["title"]), tidy(row["artist"]), tidy(row["album_artist"]), tidy(row["album"]), row["track_number"] or 0,
             row["disc_number"] or 0, tagwrite.can_write(row["file_path"]))
        for row in rows
    ]


def count_blanks(conn: sqlite3.Connection) -> dict[str, int]:
    """How many songs have no title, no track number, no artist and no album (what this tool is for), counted from the library as it is."""
    row = conn.execute(
        "SELECT COALESCE(SUM(TRIM(COALESCE(title, '')) = ''), 0) AS titles, COALESCE(SUM(COALESCE(track_number, 0) = 0), 0) AS numbers, "
        "COALESCE(SUM(TRIM(COALESCE(artist, '')) = '' AND TRIM(COALESCE(album_artist, '')) = ''), 0) AS artists, "
        "COALESCE(SUM(TRIM(COALESCE(album, '')) = ''), 0) AS albums, COUNT(*) AS songs FROM tracks WHERE is_missing = 0 AND no_audio = 0"
    ).fetchone()
    return {"songs": row["songs"], "titles": row["titles"], "numbers": row["numbers"], "artists": row["artists"], "albums": row["albums"]}


# ------------------------------------------------------------ the plan


@dataclass
class Fix:
    """What is written to the songs of one folder."""

    key: str
    folder: str  # the folder's name, and the one above it
    path: str
    kind: str  # one of KINDS
    songs: int  # songs in the folder (the discs of an album are one folder), with something to fill in or not
    counts: dict[str, int]  # per field: how many songs get it
    rows: list[dict[str, Any]]
    edits: list[tuple[int, dict[str, Any]]] = field(default_factory=list)
    id: int = 0
    with_id: int = 0  # for the guesses of an album: the number of the fix of its certainties, which writes to some of the same songs (0 when it has none)
    shared: int = 0  # and how many of the songs that both write to

    @property
    def changed(self) -> int:
        return len(self.edits)

    def to_dict(self) -> dict[str, Any]:
        return {"id": self.id, "folder": self.folder, "path": self.path, "kind": self.kind, "songs": self.songs, "changed": self.changed, "counts": self.counts, "rows": self.rows}


@dataclass
class Left:
    folder: str
    songs: int
    why: str

    def to_dict(self) -> dict[str, Any]:
        return {"folder": self.folder, "songs": self.songs, "why": self.why}


@dataclass
class Report:
    songs: int = 0
    unwritable_ids: set[int] = field(default_factory=set)  # songs that would be written to but whose format cannot be
    layout: dict[str, Any] = field(default_factory=dict)
    fixes: list[Fix] = field(default_factory=list)
    left: list[Left] = field(default_factory=list)

    @property
    def unwritable(self) -> int:
        return len(self.unwritable_ids)

    @property
    def edited_songs(self) -> int:
        """How many songs are written to (a song that is in the fix of its certainties and in the one of its guesses is one song)."""
        return len({song_id for fix in self.fixes for song_id, _ in fix.edits})

    def totals(self) -> dict[str, int]:
        """How many songs get each field, over every fix."""
        sums: Counter[str] = Counter()
        for fix in self.fixes:
            sums.update(fix.counts)
        return {name: sums[name] for name in FIELDS}

    def summary(self) -> dict[str, Any]:
        return {
            "songs": self.songs, "unwritable": self.unwritable, "fixes": len(self.fixes), "edited_songs": self.edited_songs, "left": len(self.left), "layout": self.layout,
            "kinds": {kind: sum(1 for fix in self.fixes if fix.kind == kind) for kind in KINDS}, "totals": self.totals(),
        }


@dataclass(frozen=True)
class _Where:
    """Where a song is: the folders between its library folder and it (outermost first), as names; None when it is in none of them."""

    folders: tuple[str, ...] | None

    @property
    def disc(self) -> int:
        """The disc of a song that is in a `CD 2` folder."""
        return disc_of(self.folders[-1]) if self.folders else 0

    @property
    def album_folders(self) -> tuple[str, ...]:
        """The folders down to the album's own: a `CD 2` folder is part of its album, not the album."""
        if not self.folders:
            return ()
        return self.folders[:-1] if self.disc else self.folders

    @property
    def album(self) -> str:
        """The folder that is the album: the song's own, or the one above a `CD 2` folder."""
        folders = self.album_folders
        return folders[-1] if folders else ""

    @property
    def artist(self) -> str:
        """The folder above the album folder."""
        folders = self.album_folders
        return folders[-2] if len(folders) >= 2 else ""


def _where(path: str, roots: list[str]) -> _Where:
    """The folders between the library folder that holds the song and the song (a song in a library folder itself has none)."""
    song = Path(path)
    best: tuple[str, ...] | None = None
    for root in roots:
        try:
            parts = song.relative_to(root).parts[:-1]
        except ValueError:
            continue
        if best is None or len(parts) < len(best):
            best = tuple(parts)
    return _Where(best)


def _folder_album(where: _Where, artist: str = "", known: frozenset[str] | set[str] = frozenset()) -> str:
    """The album a song's folder names: `Artist - Album` is Album (when that artist is the one that is meant), and the year and the format are taken away. "" when it names none, or when
    the folder is an artist's (a folder with no folder of an artist above it, named as an artist the library has)."""
    name = clean_folder(where.album)
    pair = split_artist(name)
    if pair and artist and fold(pair[0]) == fold(artist):
        name = pair[1]
    if generic_folder(name) or (not where.artist and fold(name) in known):
        return ""
    return name


def _layout(songs: list[Song], places: dict[int, _Where]) -> dict[str, Any]:
    """Do the songs that have an Album say that this library is filed by folders (the Album is the name of the folder)? Counted from the songs that have both."""
    total = hits = 0
    for song in songs:
        where = places[song.id]
        if where.folders and song.album:
            total += 1
            hits += fold(song.album) == fold(_folder_album(where, song.credit))
    return {"albums": total, "album_hits": hits, "album_sure": total >= LAYOUT_MINIMUM and hits * 100 >= LAYOUT_SHARE * total, "minimum": LAYOUT_MINIMUM}


def _known_artists(songs: list[Song]) -> set[str]:
    """The artists that the library's songs have in their tags, folded (an artist that is only a credit for more than one is not one of them)."""
    return {key for song in songs for key in (fold(song.artist), fold(song.album_artist)) if key and key not in NOT_AN_ARTIST}


def _row(song: Song, changes: dict[str, Any]) -> dict[str, Any]:
    return {"id": song.id, "file": Path(song.path).name, "title": song.title, **{name: changes[name] for name in FIELDS if name in changes}}


def _splits(rests: Iterable[str]) -> bool:
    """Do the file names of a folder agree that they are `Artist - Title`? There are two or more, and at least two thirds of them have a name before a dash."""
    names = list(rests)
    pairs = [pair for pair in (split_artist(rest) for rest in names) if pair and _name_like(pair[0])]
    return len(names) >= 2 and len(pairs) * 3 >= 2 * len(names)


def _artist_for(said: str, where: _Where, known: set[str], said_here: Counter[str], count: int) -> tuple[str, bool]:
    """The artist for a song that has none, and whether the names make sure of it: ("", False) when they name none. `said` is the one its file name gives."""
    if said and _name_like(said):
        return said, fold(said) in known or said_here[fold(said)] == count  # (the library has that artist, or every file of the folder names it)
    folder = where.artist
    if folder and not generic_folder(folder) and split_artist(clean_folder(folder)) is None:
        return folder, fold(folder) in known  # (a folder is only an artist that is sure when the library has that artist: `Rap/Hits` is a genre and an album)
    pair = split_artist(clean_folder(where.album))  # a folder called `Artist - Album`
    if pair and _name_like(pair[0]):
        return pair[0], fold(pair[0]) in known
    return "", False


def _commonest(values: Iterable[str]) -> str:
    """The value that most of the songs that have one have (at least two of them, and SHARE percent), or "" when there is none."""
    counts = Counter(value for value in values if value)
    if not counts:
        return ""
    value, number = counts.most_common(1)[0]
    return value if number >= 2 and number * 100 >= SHARE * sum(counts.values()) else ""


def _look(report: Report, found: dict[str, Fix], folder: str, members: list[Song], where: _Where, layout: dict[str, Any], known: set[str]) -> None:
    """The fixes for the songs of one folder (and what is left alone in it). The folders of one album (its discs) have one fix between them."""
    names = {song.id: parse(Path(song.path).stem) for song in members}
    agreed = numbered(list(names.values()))
    rests = {song.id: names[song.id].rest if agreed and names[song.id].track else _spaced(Path(song.path).stem) for song in members}
    splitting = _splits(rests.values())
    said_here = Counter(fold(pair[0]) for pair in (split_artist(rest) for rest in rests.values()) if pair)
    # what the folder's own songs say: a song that has no artist or album is given the one that the others have
    own_artist = _commonest(song.artist for song in members if fold(song.artist) not in NOT_AN_ARTIST)
    own_album = _commonest(song.album for song in members)
    album_dir = str(Path(folder).parent) if where.disc else folder
    shown = " / ".join(where.album_folders[-2:]) if where.album_folders else Path(folder).name
    sure: list[tuple[Song, dict[str, Any]]] = []
    guessed: list[tuple[Song, dict[str, Any]]] = []
    nameless = unagreed = 0
    for song in members:
        name = names[song.id]
        certain: dict[str, Any] = {}
        maybe: dict[str, Any] = {}
        credit = song.credit
        title, said = rests[song.id], ""
        pair = split_artist(title)
        if pair:
            own = fold(pair[0]) in (fold(song.artist), fold(song.album_artist))  # (the artist that the song already has: it is only taken off the front of the title)
            if own or (not credit and (fold(pair[0]) in known or splitting)):
                title, said = pair[1], pair[0]
        if not song.title:
            if _usable(title):
                certain["title"] = title
            else:
                nameless += 1
        if not song.track and name.track:
            if agreed:
                certain["track_number"] = name.track
            elif name.strength >= 2:  # (`99 Problems` is not told: a number and a space are no sign of a track number)
                unagreed += 1
        if not song.disc:
            disc = name.disc if agreed and name.disc else where.disc
            if disc:
                certain["disc_number"] = disc
        artist = ""
        if not credit:
            if own_artist:
                artist, is_sure = own_artist, True
            else:
                artist, is_sure = _artist_for(said, where, known, said_here, len(members))
            if artist:
                (certain if is_sure else maybe)["artist"] = artist
        if not song.album:
            if own_album:
                certain["album"] = own_album
            else:
                album = _folder_album(where, credit or artist, known)
                if album:
                    (certain if layout["album_sure"] else maybe)["album"] = album
        if certain:
            sure.append((song, certain))
        if maybe:
            guessed.append((song, maybe))
    if nameless:
        report.left.append(Left(shown, nameless, "the file names say no title: they are only numbers, or words like Track 01 or Untitled"))
    if unagreed:
        report.left.append(Left(shown, unagreed, "the file names of this folder do not agree on track numbers (some start with a number and some do not, or two have the same one), so none is taken for one"))
    for kind, group in (("titles" if any("title" in changes for _, changes in sure) else "details", sure), ("guesses", guessed)):
        for song, changes in group:
            if not song.writable:
                report.unwritable_ids.add(song.id)
                continue
            key = f"{kind}|{album_dir}"
            fix = found.get(key)
            if fix is None:
                fix = found[key] = Fix(key, shown, album_dir, kind, 0, {}, [])
                report.fixes.append(fix)
            fix.edits.append((song.id, changes))
            for field_name in changes:
                fix.counts[field_name] = fix.counts.get(field_name, 0) + 1
            if len(fix.rows) < SHOWN_SONGS:
                fix.rows.append(_row(song, changes))


def _join(report: Report, found: dict[str, Fix]) -> None:
    """The discs of an album are looked at one folder at a time, and one may have titles to fill in where another has only numbers: the album's certainties are one fix, the one of its titles."""
    for key, details in list(found.items()):
        if details.kind != "details":
            continue
        titles = found.get(f"titles|{details.path}")
        if titles is None:
            continue
        titles.edits.extend(details.edits)
        for name, number in details.counts.items():
            titles.counts[name] = titles.counts.get(name, 0) + number
        titles.rows.extend(details.rows[: max(0, SHOWN_SONGS - len(titles.rows))])
        report.fixes.remove(details)
        del found[key]


def analyze(songs: list[Song], roots: list[str]) -> Report:
    """What the names of the songs' files and folders can fill in: one fix for each album folder (and kind of certainty) that has something to write, and what is left alone."""
    report = Report(songs=len(songs))
    places = {song.id: _where(song.path, roots) for song in songs}
    layout = _layout(songs, places)
    report.layout = layout
    known = _known_artists(songs)
    folders: dict[str, list[Song]] = defaultdict(list)
    in_album: Counter[str] = Counter()
    for song in songs:
        parent = str(Path(song.path).parent)
        folders[parent].append(song)
        in_album[str(Path(parent).parent) if places[song.id].disc else parent] += 1
    found: dict[str, Fix] = {}
    for folder, members in sorted(folders.items()):
        _look(report, found, folder, members, places[members[0].id], layout, known)
    _join(report, found)
    for fix in report.fixes:
        fix.songs = in_album[fix.path]
    report.fixes.sort(key=lambda fix: (KINDS.index(fix.kind), fix.path))
    for number, fix in enumerate(report.fixes, 1):
        fix.id = number
    certain = {fix.path: fix for fix in report.fixes if fix.kind != "guesses"}
    for fix in report.fixes:
        other = certain.get(fix.path) if fix.kind == "guesses" else None
        if other is not None:
            fix.with_id = other.id
            fix.shared = len({song_id for song_id, _ in fix.edits} & {song_id for song_id, _ in other.edits})
    return report


def merged(edits: Iterable[tuple[int, dict[str, Any]]]) -> list[tuple[int, dict[str, Any]]]:
    """The edits with one entry for each song (the certainties and the guesses of a song are written to its file in one go), in the order the songs first appear."""
    together: dict[int, dict[str, Any]] = {}
    for song_id, changes in edits:
        together.setdefault(song_id, {}).update(changes)
    return list(together.items())

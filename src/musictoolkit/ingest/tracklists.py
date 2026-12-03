"""Album tracklists: what MusicBrainz says an album holds, set against what the library has of it.

An album that the library holds in part (six songs of twelve, say) is listed with the songs that are not there greyed out, and its songs are in the order the artist put them in, which no tag says when
the songs have no track numbers (they come out in the order of their file names). This module is the part that needs no network and no database:

- `query_for`, `rank_groups` and `pick_releases` choose which MusicBrainz release group is the album, and which of its editions to take the tracklist of (the one most editions are, unless the library
  holds more songs than that: a deluxe edition);
- `parse_release` reads the tracklist of a release;
- `match` says which song of the library is which track (the same title first, then a title that is alike, with the place on the album to tell two apart), which tracks no song is, and which songs are
  no track;
- `look_up` goes through the three, asking a `client` (the functions of `integrations/musicbrainz_client.py`) for each, and gives the first tracklist that holds at least half of the songs the library has.

A tracklist is only taken for an album's when it holds half of the songs the library has of it (`MIN_SHARE`): a name that two albums share is not told apart by its name alone, and a wrong tracklist
would grey out songs that are there. The songs are put in its order only when it holds four in five of them (`ORDER_SHARE`)."""

from __future__ import annotations

import re
from collections import Counter, defaultdict
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from difflib import SequenceMatcher
from typing import Any, Protocol

from musictoolkit.recommend.planner import NOT_AN_ARTIST, album_key, artist_key, fold, title_key

VARIOUS_ARTISTS = "89ad4ac3-39f7-470e-963a-56509c546377"  # (MusicBrainz's own artist for an album that is by many)
MIN_SHARE = 0.5  # of the songs the library has of an album, the share that a tracklist has to hold to be taken for that album's
ORDER_SHARE = 0.8  # ... and the share it has to hold for the songs to be put in its order
LIKE = 0.82  # how alike two titles are (0 to 1) when they are not the same, for them to be taken for one song
LIKE_AT_PLACE = 0.6  # ... when the song is also at the place on the album that the track is (its disc and number)
GROUP_LIKE = 0.9  # how alike an album's name and a release group's have to be
GROUPS_TRIED = 2  # the release groups that are looked into, best first
EDITIONS_TRIED = 2  # the editions of one group whose tracklists are fetched, when the first is not the album
MAX_TRACKS = 500  # no album has more
PRIMARY = {"album": 4, "ep": 3, "single": 2, "broadcast": 1}  # what a release group of this type is worth against another
OTHER = {"live", "compilation", "soundtrack", "remix", "dj-mix", "mixtape/street", "demo", "spokenword", "interview", "audiobook", "audio drama"}  # (secondary types: not what a plain name means)

_QUOTE = re.compile(r'(["\\])')
_BRACKETED = re.compile(r"\s*[(\[][^()\[\]]*[)\]]")
_DISC = re.compile(r"\s*[(\[]?\b(?:disc|disk|cd)\s*\d+\b[)\]]?", re.IGNORECASE)
_EDITION = re.compile(r"\b(?:deluxe|expanded|remaster(?:ed)?|anniversary|edition|reissue|bonus|version|mono|stereo|explicit|clean|collector|special|platinum|legacy|digital|standard)\b", re.IGNORECASE)


@dataclass(frozen=True)
class Track:
    """One track of a release."""

    disc: int
    position: int  # (on its disc)
    title: str
    length_ms: int = 0
    recording: str = ""

    @property
    def place(self) -> tuple[int, int]:
        return (self.disc, self.position)

    def to_dict(self) -> dict[str, Any]:
        return {"disc": self.disc, "position": self.position, "title": self.title, "length_ms": self.length_ms, "recording": self.recording}


@dataclass
class Tracklist:
    """The tracks of one release, in the order of the album."""

    release: str
    group: str
    artist: str
    title: str
    year: int | None
    tracks: list[Track] = field(default_factory=list)


@dataclass(frozen=True)
class Have:
    """A song of the library that is on the album."""

    id: int
    title: str
    disc: int = 0  # (0: the song has no disc number)
    track: int = 0  # (0: no track number)

    @property
    def place(self) -> tuple[int, int]:
        return (self.disc or 1, self.track)


@dataclass
class Match:
    """Which song is which track."""

    placed: dict[int, Track] = field(default_factory=dict)  # the id of a song: the track it is
    missing: list[Track] = field(default_factory=list)  # tracks that no song is, in the order of the album
    extra: list[int] = field(default_factory=list)  # songs that are no track of the tracklist

    def share(self, songs: int) -> float:
        """How much of what the library has of the album the tracklist holds (0 to 1)."""
        return len(self.placed) / songs if songs else 0.0


@dataclass
class Found:
    tracklist: Tracklist
    match: Match


class Client(Protocol):
    """What `look_up` asks of MusicBrainz (`integrations/musicbrainz_client.py` has them)."""

    def search_groups(self, query: str) -> list[dict]: ...

    def releases_of(self, group: str) -> list[dict]: ...

    def release(self, release: str) -> dict | None: ...


# ------------------------------------------------------------ which release group is the album


def search_title(album: str) -> str:
    """The name of an album as MusicBrainz is asked for it: without the disc it is a part of, and without the brackets that only say which edition it is."""
    text = _DISC.sub("", str(album or ""))
    text = _BRACKETED.sub(lambda found: "" if _EDITION.search(found.group()) else found.group(), text)
    return " ".join(text.split()) or " ".join(str(album or "").split())


def _quoted(text: str) -> str:
    return '"' + _QUOTE.sub(r"\\\1", text) + '"'


def query_for(artist: str, album: str) -> str:
    """The Lucene query that finds the release groups of an album (an album by many artists is asked for by its name alone and the artist MusicBrainz has for those)."""
    title = f"releasegroup:{_quoted(search_title(album))}"
    if artist_key(artist) in NOT_AN_ARTIST:
        return f"{title} AND arid:{VARIOUS_ARTISTS}"
    return f"{title} AND artist:{_quoted(artist)}"


def _credit_names(group: Mapping[str, Any]) -> set[str]:
    names: set[str] = set()
    for credit in group.get("artist-credit") or []:
        if not isinstance(credit, Mapping):
            continue
        artist = credit.get("artist") or {}
        names.add(artist_key(credit.get("name") or artist.get("name") or ""))
        names.add(artist_key(artist.get("name") or ""))
        for alias in artist.get("alias-list") or []:
            names.add(artist_key(alias.get("alias") or ""))
    names.add(artist_key(group.get("artist-credit-phrase") or ""))
    names.discard("")
    return names


def _various(group: Mapping[str, Any]) -> bool:
    return any((credit.get("artist") or {}).get("id") == VARIOUS_ARTISTS for credit in group.get("artist-credit") or [] if isinstance(credit, Mapping))


def _int(value: Any) -> int:
    try:
        return int(str(value).strip())
    except (TypeError, ValueError):
        return 0


def group_value(group: Mapping[str, Any], artist: str, album: str) -> tuple[int, int, int, int, int] | None:
    """What a release group is worth as the album, to rank it against others (None: it is not the album at all: another name, or another artist's)."""
    wanted = album_key(search_title(album))
    named = album_key(group.get("title") or "")
    if not wanted or not named:
        return None
    exact = named == wanted
    if not exact and SequenceMatcher(None, named, wanted).ratio() < GROUP_LIKE:
        return None
    by_many = artist_key(artist) in NOT_AN_ARTIST
    if by_many:
        by = _various(group) or bool(_credit_names(group) & NOT_AN_ARTIST)
    else:
        by = artist_key(artist) in _credit_names(group)
    if not by:
        return None
    primary = str(group.get("primary-type") or group.get("type") or "").casefold()
    others = {str(kind).casefold() for kind in group.get("secondary-type-list") or []}
    return (int(exact), PRIMARY.get(primary, 0), int(not (others & OTHER)), _int(group.get("ext:score")), _int(group.get("release-count")))


def rank_groups(candidates: Iterable[Mapping[str, Any]], artist: str, album: str) -> list[Mapping[str, Any]]:
    """The release groups that can be the album, best first: its own name, an album before an EP before a single, not a live album or a compilation if there is another, the score MusicBrainz gave it, and
    how many releases it has (the real album of a name has many more than the one somebody made last year with the same name)."""
    valued = [(value, group) for group in candidates if (value := group_value(group, artist, album)) is not None and group.get("id")]
    valued.sort(key=lambda item: tuple(-part for part in item[0]))  # (a sort keeps equal ones in the order they came in)
    return [group for _, group in valued]


# ------------------------------------------------------------ which edition


def release_tracks(release: Mapping[str, Any]) -> int:
    """How many tracks a release has, over all its discs."""
    return sum(_int(medium.get("track-count")) for medium in release.get("medium-list") or [])


def pick_releases(releases: Iterable[Mapping[str, Any]], wanted: int) -> list[Mapping[str, Any]]:
    """The editions of a release group whose tracklists are worth fetching, the best first: of the official ones (all of them when none is), the earliest of those that most editions are, and, when the
    library holds more songs than that (a deluxe edition), the earliest of the smallest that holds as many as it does. At most `EDITIONS_TRIED`, each with a number of tracks of its own."""
    found = [release for release in releases if release.get("id") and release_tracks(release) > 0]
    official = [release for release in found if str(release.get("status") or "").casefold() == "official"]
    found = official or found
    if not found:
        return []
    counts = Counter(release_tracks(release) for release in found)
    usual = max(counts, key=lambda n: (counts[n], -n))
    best = {n: min((r for r in found if release_tracks(r) == n), key=lambda r: (str(r.get("date") or "9999"), str(r.get("id")))) for n in counts}
    order = [usual]
    if wanted > usual:
        bigger = sorted(n for n in counts if n >= wanted)
        if bigger:
            order.insert(0, bigger[0])
    order += sorted((n for n in counts if n not in order), key=lambda n: (abs(n - wanted), n))
    return [best[n] for n in order[:EDITIONS_TRIED]]


def parse_release(release: Mapping[str, Any], group: str = "") -> Tracklist | None:
    """The tracklist of a release as MusicBrainz gives it (discs of tracks), or None when it has no tracks."""
    tracks: list[Track] = []
    for disc_number, medium in enumerate(release.get("medium-list") or [], start=1):
        disc = _int(medium.get("position")) or disc_number
        for track_number, track in enumerate(medium.get("track-list") or [], start=1):
            recording = track.get("recording") or {}
            title = " ".join(str(track.get("title") or recording.get("title") or "").split())
            if not title:
                continue
            tracks.append(Track(disc, _int(track.get("position")) or track_number, title, _int(track.get("length") or recording.get("length")), str(recording.get("id") or "")))
            if len(tracks) >= MAX_TRACKS:
                break
        if len(tracks) >= MAX_TRACKS:
            break
    if not tracks:
        return None
    year = _int(str(release.get("date") or "")[:4]) or None
    return Tracklist(str(release.get("id") or ""), group, str(release.get("artist-credit-phrase") or ""), str(release.get("title") or ""), year, tracks)


# ------------------------------------------------------------ which song is which track


def _like(a: str, b: str) -> float:
    return SequenceMatcher(None, a, b).ratio()


def match(songs: Iterable[Have], tracklist: Tracklist) -> Match:
    """Which song of the library is which track. A song is the track that has its title (with the edition's words and the case, spaces and punctuation taken out); where two tracks have one title, the one at
    the song's own disc and number; and one that has no track of its title is the track whose title is alike (and a little less alike when it is also at the place the track is). A track is one song's only,
    and the first of two songs of one title is the track (the other is a copy, which the tracklist does not hold)."""
    ordered = sorted(songs, key=lambda song: (song.disc or 0, song.track or 0, song.id))
    result = Match()
    by_title: dict[str, list[Track]] = defaultdict(list)
    for track in tracklist.tracks:
        by_title[title_key(track.title)].append(track)
    taken: set[tuple[int, int]] = set()
    left: list[Have] = []
    for song in ordered:
        free = [track for track in by_title.get(title_key(song.title), []) if track.place not in taken]
        if not free:
            left.append(song)
            continue
        chosen = next((track for track in free if track.place == song.place), free[0])
        taken.add(chosen.place)
        result.placed[song.id] = chosen
    pairs = []
    for song in left:
        key = fold(title_key(song.title))
        for track in tracklist.tracks:
            alike = _like(key, fold(title_key(track.title)))
            at_place = track.place == song.place
            if alike >= LIKE or (at_place and alike >= LIKE_AT_PLACE):
                pairs.append((-alike - (0.01 if at_place else 0.0), song.id, track.place, song, track))
    pairs.sort(key=lambda pair: pair[:3])
    used: set[int] = set()
    for _, _, _, song, track in pairs:
        if song.id in used or track.place in taken:
            continue
        used.add(song.id)
        taken.add(track.place)
        result.placed[song.id] = track
    result.extra = [song.id for song in left if song.id not in used]
    result.missing = [track for track in tracklist.tracks if track.place not in taken]
    return result


@dataclass(frozen=True)
class Row:
    """One track of an album, and the song of the library that is it (None: the library has none)."""

    track: Track
    song: int | None


@dataclass
class Outline:
    """An album as its tracklist has it, with what the library has of it filled in."""

    rows: list[Row]  # every track, in the order of the album
    extra: list[int]  # the songs of the library that are no track of it
    have: int
    total: int
    ordered: bool  # does the tracklist hold enough of the library's songs for them to be put in its order?


def outline(songs: Iterable[Have], tracklist: Tracklist) -> Outline:
    """The album as the tracklist has it, every track with the song that is it, or with none."""
    songs = list(songs)
    result = match(songs, tracklist)
    song_at = {track.place: song for song, track in result.placed.items()}
    rows = [Row(track, song_at.get(track.place)) for track in tracklist.tracks]
    return Outline(rows, result.extra, len(result.placed), len(tracklist.tracks), result.share(len(songs)) >= ORDER_SHARE)


# ------------------------------------------------------------ the three steps, in one


def look_up(client: Client, artist: str, album: str, songs: Sequence[Have]) -> Found | None:
    """The tracklist of an album: the release group that is it, then its editions best first, and the first that holds at least `MIN_SHARE` of the songs the library has."""
    groups = rank_groups(client.search_groups(query_for(artist, album)), artist, album)[:GROUPS_TRIED]
    for group in groups:
        for edition in pick_releases(client.releases_of(str(group["id"])), len(songs)):
            tracklist = parse_release(client.release(str(edition["id"])) or {}, str(group["id"]))
            if tracklist is None:
                continue
            found = match(songs, tracklist)
            if found.share(len(songs)) >= MIN_SHARE:
                return Found(tracklist, found)
    return None

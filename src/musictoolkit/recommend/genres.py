"""Which family of music a genre name belongs to, so that "Conscious Hip-Hop/Rap", "Contemporary Hip Hop" and "West Coast Rap" are one thing and a mix of it holds no other.

The genre of a song is whatever its tag says: a CD database's own names ("General Hard Rock", "Pop Metal", "Other Easy Listening"), a store's, MusicBrainz's tags ("seen live", "hip hop", "00s"). There are
dozens of them for a library of thousands of songs, and a mix built on one exact name holds a fraction of what a person calls that kind of music. A **family** is what a person calls it: about fifteen
of them, each found by the words in the name. Nothing here guesses: a name with no word of any family ("Abstract", "Unknown", "General") belongs to none, and a song that belongs to none is in no genre
mix, rather than in a wrong one.

Order matters, because a name can have a word of two families ("Rap Metal" is metal, "Hardcore Rap" is rap, "Christian Rap" is rap, "Alternative Dance" is dance): the first family whose words are in
the name is the one. A few words that only hint (a coast, "abstract") are looked at only when no other word says anything.
"""

from __future__ import annotations

import re
import unicodedata
from collections import Counter
from collections.abc import Iterable, Sequence

# (key, name shown, the words of the family). The first family that has a word of the name is the family of the name.
FAMILIES: tuple[tuple[str, str, re.Pattern[str]], ...] = tuple(
    (key, label, re.compile(pattern))
    for key, label, pattern in (
        ("classical", "Classical", r"classical|baroque|opera|symphon|concerto|sonata|chamber|orchestra|art music|choral|requiem|early music|piano solo|solo instrumental|minimalis"),
        ("metal", "Metal", r"metal|thrash|grindcore|deathcore|\bdoom\b|sludge"),
        ("hip-hop", "Hip-Hop & Rap", r"\brap\b|hip[ -]?hop|\btrap\b|grime|\bdrill\b|boom bap|crunk"),
        ("punk", "Punk & Hardcore", r"punk|hardcore|\bemo\b|screamo|oi!"),
        ("country", "Country & Folk", r"country|bluegrass|western|rockabilly|honky|americana|outlaw|folk|singer[ -]?songwriter|cowboy"),
        ("electronic", "Electronic", r"electronic|house|techno|\bidm\b|intelligent|trance|dubstep|ambient|synth|dance(?!hall)|\bedm\b|electro|downtempo|drum and bass|jungle|industrial"),
        ("rock", "Rock", r"rock|grunge|alternative|indie|britpop|shoegaze|new wave|post-punk|garage|psychedelic|\bprog"),
        ("soul", "R&B & Soul", r"r and b|rhythm and blues|\brnb\b|soul|funk|motown|urban|quiet storm|disco"),
        ("jazz", "Jazz", r"jazz|bebop|big band|swing|fusion|bossa"),
        ("blues", "Blues", r"blues"),
        ("pop", "Pop", r"\bpop\b|vocal|adult contemporary|easy listening|lounge|mainstream|top 40|oldies"),
        ("gospel", "Gospel & Christian", r"gospel|christian|worship|choir|spiritual|praise"),
        ("world", "World & Reggae", r"world|latin|reggae|\bska\b|afro|caribbean|celtic|j-?pop|k-?pop|flamenco|japanese|indian|asian|african|brazil|salsa|tango|polka|dancehall"),
        ("soundtrack", "Soundtracks", r"soundtrack|\bscore\b|musical|\bfilm\b|video game|anime|\bost\b|cast recording"),
        ("spoken", "Spoken word", r"spoken|comedy|audiobook|speech|poetry"),
    )
)
# Words that say something only when nothing else does.
HINTS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("hip-hop", re.compile(r"abstract|east coast|west coast|dirty south|midwestern|southern")),
)
LABELS = {key: label for key, label, _ in FAMILIES}
KEYS = tuple(key for key, _, _ in FAMILIES)

_SEPARATORS = re.compile(r"\s*;\s*|\s+/\s+")  # a tag that holds several names ("Rock; Pop", "Rock / Pop"); a slash inside a name ("Hip-Hop/Rap") is not one
_NOISE = re.compile(r"[^a-z0-9!\- ]+")
MIN_TAG_VOTES = 2  # tags of an artist that name a family, together, before the artist is given it
MIN_TAG_SHARE = 0.4  # and the share of the tags that name any family that the family has


def _plain(text: object) -> str:
    folded = unicodedata.normalize("NFKD", str(text or "")).encode("ascii", "ignore").decode("ascii").lower()
    return " ".join(_NOISE.sub(" ", folded.replace("&", " and ")).split())  # ("R&B" is "r and b")


def label_of(family: str) -> str:
    return LABELS.get(family, "")


def _family_of_one(name: str) -> str:
    text = _plain(name)
    if not text:
        return ""
    for key, _, pattern in FAMILIES:
        if pattern.search(text):
            return key
    for key, pattern in HINTS:
        if pattern.search(text):
            return key
    return ""


def family_of(genre: object) -> str:
    """The family of a genre name ("" for none: a name of no family, or no name). A name that holds several ("Rock; Pop") is the family of the first of them that has one."""
    text = str(genre or "").strip()
    if not text:
        return ""
    for part in _SEPARATORS.split(text):
        family = _family_of_one(part)
        if family:
            return family
    return ""


def _votes(count: object) -> int:
    """How many people gave a tag: at least one (somebody did), whatever the count says (a count that is missing or that is not a number is one)."""
    try:
        return max(1, int(count or 0))  # type: ignore[call-overload]
    except (TypeError, ValueError):
        return 1


def family_of_tags(tags: Iterable[tuple[str, int]]) -> str:
    """The family that the tags of an artist at MusicBrainz say, as (name, how many people gave it) pairs: the family with the most votes, when it has at least `MIN_TAG_VOTES` of them and
    `MIN_TAG_SHARE` of the votes that name any family. Tags that name none ("seen live", "american", "00s") say nothing."""
    votes: Counter[str] = Counter()
    for name, count in tags:
        family = family_of(name)
        if family:
            votes[family] += _votes(count)
    total = sum(votes.values())
    if not total:
        return ""
    family, best = votes.most_common(1)[0]
    return family if best >= MIN_TAG_VOTES and best / total >= MIN_TAG_SHARE else ""


def dominant(families: Sequence[str], *, minimum: int = 2, share: float = 0.6) -> str:
    """The family that most of these songs of an artist are in, when at least `minimum` of them have one and `share` of those that have one are in it ("" when they do not agree)."""
    counted = Counter(family for family in families if family)
    total = sum(counted.values())
    if total < minimum:
        return ""
    family, best = counted.most_common(1)[0]
    return family if best / total >= share else ""

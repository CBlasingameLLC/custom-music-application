"""What the DJ says before a song, and what a small model may and may not do to it.

The sentence is made of facts the DJ counted: the title, the artist, and the reason it chose the song ("You played it 41 times in 2023 and not since March 2024"). Nothing in it is made up.
A model, if there is one, is asked to say the same facts in its own way, and its answer is read before anybody hears it: it may use no number, no number in words, no name and no month that
is not in the facts, may not leave the song out, and may use nothing but letters, numbers and ordinary punctuation. An answer that does not pass is thrown away, and the sentence made
here is said instead. So whatever a model does, what is said is never more than what was counted.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

MIN_LENGTH = 8
MAX_LENGTH = 240  # characters of what is said (about fifteen seconds of speech)
OPENINGS = ("Up next", "Coming up", "Next", "Here comes")
PUNCTUATION = frozenset(".,;:!?'’‘“”\"()&/-–—%")
NUMBER_WORDS = frozenset(
    "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen twenty thirty forty fifty sixty seventy eighty ninety "
    "hundred thousand million billion dozen once twice thrice first second third fourth fifth sixth seventh eighth ninth tenth".split()
)
WORD = re.compile(r"[^\W\d_][\w'’-]*")  # a word: starts with a letter
SENTENCE_END = ".!?:"


def clean(text: object, limit: int) -> str:
    """Fit to be said and to be shown: no control characters, one space between words, cut at `limit`."""
    flat = re.sub(r"[\x00-\x1f\x7f]", " ", str(text or ""))
    return re.sub(r"\s+", " ", flat).strip()[:limit].strip()


@dataclass(frozen=True)
class Facts:
    """What is known of the song that comes next, and why it was chosen (what the DJ counted; empty when it counted nothing)."""

    title: str
    artist: str = ""
    album: str = ""
    why: str = ""

    @classmethod
    def of(cls, title: object, artist: object = "", album: object = "", why: object = "") -> Facts:
        return cls(clean(title, 100), clean(artist, 100), clean(album, 100), clean(why, 160))

    def text(self) -> str:
        return " ".join(part for part in (self.title, self.artist, self.album, self.why) if part)

    def vocabulary(self) -> set[str]:
        return {word.lower() for word in re.findall(r"[\w'’-]+", self.text())}


def sentence(facts: Facts, seed: int = 0) -> str:
    """The words the DJ says when no model has a say: which song, by whom, and what the DJ counted. `seed` (a song's number) picks how it starts, so that it is not always the same."""
    said = f"{OPENINGS[seed % len(OPENINGS)]}: {facts.title}" + (f", by {facts.artist}." if facts.artist else ".")
    if facts.why and len(said) + len(facts.why) + 2 <= MAX_LENGTH:
        said += " " + facts.why.rstrip(". ") + "."
    return said


def tidy(raw: object) -> str:
    """What a model answered, without the quotation marks it may have put round it."""
    return clean(raw, 2000).strip(" \"“”'‘’")


def _plain(text: str) -> str:
    return " ".join(re.findall(r"[\w]+", text.lower()))


def _said_the_song(text: str, title: str) -> bool:
    without_brackets = re.sub(r"\s*[\(\[].*?[\)\]]", "", title)
    return any(_plain(candidate) and _plain(candidate) in _plain(text) for candidate in (title, without_brackets))


def problem(text: str, facts: Facts) -> str:
    """Why this may not be said ("" if it may): a number or a name that is not in the facts, a song that is not named, anything that is not plain words."""
    if len(text) < MIN_LENGTH:
        return "it is too short"
    if len(text) > MAX_LENGTH:
        return "it is too long"
    if any(not (char.isalnum() or char.isspace() or char in PUNCTUATION) for char in text):
        return "it uses a character that is not a letter, a number or ordinary punctuation"
    lowered = text.lower()
    if "http" in lowered or "www" in lowered:
        return "it has an address in it"
    known = facts.vocabulary()
    allowed_numbers = set(re.findall(r"\d+", facts.text()))
    for number in re.findall(r"\d+", text):
        if number not in allowed_numbers:
            return f"it has the number {number}, which is not in the facts"
    for match in WORD.finditer(text):
        word = match.group(0)
        base = re.sub(r"['’]s$", "", word.lower())
        if base in NUMBER_WORDS and base not in known:
            return f"it has the number {word}, said in words, which is not in the facts"
        before = text[: match.start()].rstrip()
        starts_a_sentence = not before or before[-1] in SENTENCE_END
        if word[0].isupper() and not starts_a_sentence and base not in known and word.lower() not in known:
            return f"it has the name {word}, which is not in the facts"
    if not _said_the_song(text, facts.title):
        return "it does not say which song"
    return ""

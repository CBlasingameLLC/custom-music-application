"""Names as the library keeps them.

A tag that another program wrote often has something in it that cannot be seen: a space at the end (or a no-break one), a zero-width character, a byte-order mark, an
accent written as a letter and a mark. Such a name is not the name it looks like: "Metallica" and "Metallica" with a zero-width space after it are two artists to the library,
with two profiles, and the songs of each sort apart. So the library keeps every name it reads **tidy** (`tidy`), and files a song under the artist **before the guests** of its
credit (`primary`): "Kanye West feat. Rihanna" is a song by Kanye West, not by a third artist with one song.
"""

from __future__ import annotations

import re
import unicodedata

_JOINERS = "\u200c\u200d"  # (they are part of some scripts' spelling, and of emoji: kept inside a name, never at its ends)
_CONTROLS = re.compile(r"[\x00-\x08\x0e-\x1b\x7f]")  # (the controls that are not spaces)
_GUESTS = re.compile(
    r"\s*(?:[(\[]\s*(?:feat|ft|featuring|with)\b|(?<![\w])(?:feat|ft|featuring)\b)",
    re.IGNORECASE,
)
_LEFT_OVER = re.compile(r"(?:\s[&+/-]+|[\s,;])+$")  # (what the guests leave at the end of the artist: "Kanye West," "Kanye West &" "Kanye West -", never the "-" of "-M-")


def tidy(text: object) -> str:
    """What a tag is kept as: composed (NFC), with nothing in it that cannot be seen (zero-width and direction marks, soft hyphens, byte-order marks, variation selectors, controls),
    every kind of space one plain space, spaces made one each, and none at the ends."""
    raw = "" if text is None else str(text)
    if raw.isascii():
        return " ".join(_CONTROLS.sub("", raw).split())
    kept: list[str] = []
    for char in raw:
        category = unicodedata.category(char)
        if char.isspace():  # (a no-break, thin, ideographic or line-separating space, a tab, a line break)
            kept.append(" ")
        elif category == "Cc" or (category == "Cf" and char not in _JOINERS) or "\ufe00" <= char <= "\ufe0f":
            continue
        else:
            kept.append(char)
    # (composed once what cannot be seen is gone: a letter and its accent with a mark between them are one letter only then)
    return " ".join(unicodedata.normalize("NFC", "".join(kept)).split()).strip(_JOINERS + " ")


def lead(credit: object) -> str:
    """The artist before the guests: "A feat. B", "A ft B", "A (with B)", "A [featuring B]" and "A; B" are A. Nothing when the credit is only guests ("feat. B")."""
    text = tidy(credit)
    head = _GUESTS.split(text, 1)[0].split(";", 1)[0]
    return text if head == text else _LEFT_OVER.sub("", head)  # (a credit with no guests is cut nowhere: "-M-", "+44" and "Kanye West &" are what they are)


def primary(credit: object) -> str:
    """The credit as the library files it: the artist before the guests, or the credit itself when it has no guests (or is nothing but guests)."""
    text = tidy(credit)
    head = lead(text)
    return head if head and head != text else text


def album_artist_of(artist: object, album_artist: object) -> str:
    """The Album artist the library keeps for a song, from what its file says: the Album artist the file names, or without one the artist before the guests of the Artist.
    "" when the file names none and the Artist has no guests: nothing is made up."""
    named = tidy(album_artist)
    if named:
        return primary(named)
    credit = tidy(artist)
    head = primary(credit)
    return head if head != credit else ""

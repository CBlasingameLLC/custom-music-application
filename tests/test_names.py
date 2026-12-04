"""Names as the library keeps them (ingest/names.py): what is kept tidy, and the artist a song with guests is filed under."""

from __future__ import annotations

import random
import unicodedata

import pytest

from musictoolkit.ingest import names

# ============================================================================================================================== tidy


@pytest.mark.parametrize(
    ("raw", "kept"),
    [
        ("Metallica", "Metallica"),
        ("Metallica ", "Metallica"),
        (" Metallica", "Metallica"),
        ("Metallica\u00a0", "Metallica"),  # a no-break space
        ("Metallica\u3000", "Metallica"),  # an ideographic space
        ("Metallica\u2009", "Metallica"),  # a thin space
        ("Metallica\u200b", "Metallica"),  # a zero-width space
        ("\ufeffMetallica", "Metallica"),  # a byte-order mark
        ("Met\u00adallica", "Metallica"),  # a soft hyphen
        ("Metallica\u200e", "Metallica"),  # a left-to-right mark
        ("Metallica\u2060", "Metallica"),  # a word joiner
        ("Metallica\ufe0f", "Metallica"),  # a variation selector
        ("Metallica\x00", "Metallica"),  # a control
        ("Met\x07allica", "Metallica"),
        ("Guns  N'   Roses", "Guns N' Roses"),
        ("Guns\tN' Roses", "Guns N' Roses"),
        ("Guns\nN' Roses", "Guns N' Roses"),
        ("Guns\u00a0N'\u00a0Roses", "Guns N' Roses"),
        ("Guns\x1fN' Roses", "Guns N' Roses"),  # (a separator control is a space, as str.split says)
        ("Beyonce\u0301", "Beyoncé"),  # an accent as a mark after the letter is the one letter
        ("Beyoncé", "Beyoncé"),
        ("Mötley Crüe", "Mötley Crüe"),
        ("A$AP Rocky", "A$AP Rocky"),  # a symbol that is part of a name stays
        ("Metallica🤘", "Metallica🤘"),  # so does an emoji: whether it is the same artist is for the fix to ask
        ("می\u200cخواهم", "می\u200cخواهم"),  # a joiner between letters is the spelling of some scripts
        ("\u200dMetallica\u200c", "Metallica"),  # and at the ends it is nothing
        ("", ""),
        ("   ", ""),
        ("\u200b", ""),
        (None, ""),
        (5, "5"),
    ],
)
def test_a_name_is_kept_without_what_cannot_be_seen_in_it(raw: object, kept: str) -> None:
    assert names.tidy(raw) == kept


@pytest.mark.parametrize("code", range(128))
def test_every_ascii_character_is_kept_a_space_or_taken_out_as_str_split_says_it_is_a_space(code: int) -> None:
    char = chr(code)
    if char.isspace():
        expected = "a b"  # (a tab, a line break, a form feed, a separator control: one space)
    elif unicodedata.category(char) == "Cc":
        expected = "ab"  # (a control that is not a space cannot be seen)
    else:
        expected = f"a{char}b"

    assert names.tidy(f"a{char}b") == expected


@pytest.mark.parametrize("space", ["\t", "\n", "\r", "\x0b", "\x0c", "\x1c", "\x1d", "\x1e", "\x1f", "\x85", "\xa0", "\u1680", "\u2003", "\u2009", "\u2028", "\u2029", "\u202f", "\u3000"])
def test_a_space_between_two_words_of_a_name_that_is_not_ascii_is_one_plain_space(space: str) -> None:
    assert names.tidy(f"Mötley{space}Crüe") == "Mötley Crüe"
    assert names.tidy(f"Mötley{space}{space}Crüe{space}") == "Mötley Crüe"


@pytest.mark.parametrize("control", ["\x00", "\x07", "\x08", "\x0e", "\x1b", "\x7f", "\x80", "\x9f"])
def test_a_control_that_is_not_a_space_is_taken_out_of_a_name_that_is_not_ascii(control: str) -> None:
    assert names.tidy(f"Mötley{control}Crüe") == "MötleyCrüe"


def test_tidy_is_tidy_already_when_it_is_asked_again_and_is_composed() -> None:
    pool = ["a", "B", " ", "\u00a0", "\u200b", "\ufeff", "\u0301", "é", "\t", "\u3000", "🤘", "\ufe0f", "\x00", "\u200d", "-", "$", "ñ", "\u0308"]
    rng = random.Random(7)
    for _ in range(2000):
        text = "".join(rng.choice(pool) for _ in range(rng.randint(0, 12)))
        once = names.tidy(text)
        assert names.tidy(once) == once, repr(text)
        assert once == unicodedata.normalize("NFC", once)
        assert once == once.strip() and "  " not in once
        assert not any(unicodedata.category(char) in ("Cc", "Zs", "Zl", "Zp") and char != " " for char in once)


def test_an_ascii_name_and_a_name_that_is_not_come_to_the_same_when_they_mean_the_same() -> None:
    assert names.tidy("Metallica ") == names.tidy("Metallica\u00a0") == names.tidy("\u200bMetallica")


# ============================================================================================================================== guests


@pytest.mark.parametrize(
    ("credit", "artist"),
    [
        ("Kanye West feat. Rihanna", "Kanye West"),
        ("Kanye West Feat. Rihanna", "Kanye West"),
        ("Kanye West FEAT Rihanna", "Kanye West"),
        ("Kanye West ft. Rihanna", "Kanye West"),
        ("Kanye West ft Rihanna", "Kanye West"),
        ("Kanye West Ft. Rihanna", "Kanye West"),
        ("Kanye West featuring Rihanna", "Kanye West"),
        ("Kanye West (feat. Rihanna)", "Kanye West"),
        ("Kanye West [feat. Rihanna]", "Kanye West"),
        ("Kanye West (ft. Rihanna)", "Kanye West"),
        ("Kanye West (featuring Rihanna)", "Kanye West"),
        ("Kanye West (with Rihanna)", "Kanye West"),
        ("Kanye West [with Rihanna]", "Kanye West"),
        ("Kanye West(feat. Rihanna)", "Kanye West"),
        ("Kanye West; Rihanna", "Kanye West"),
        ("Kanye West;Rihanna", "Kanye West"),
        ("Kanye West feat. Jay-Z & Rihanna", "Kanye West"),
        ("Kanye West feat. Rihanna feat. Jay-Z", "Kanye West"),
        ("Simon & Garfunkel feat. Art", "Simon & Garfunkel"),
        ("Jay-Z feat. Alicia Keys", "Jay-Z"),
        ("AC/DC feat. Axl Rose", "AC/DC"),
        ("Beyoncé feat. Jay-Z", "Beyoncé"),
        ("  Kanye  West  feat.  Rihanna ", "Kanye West"),
        ("Kanye West, feat. Rihanna", "Kanye West"),  # (what is left at the end of the artist goes with the guests)
        ("Kanye West & feat. Rihanna", "Kanye West"),
        ("Kanye West - feat. Rihanna", "Kanye West"),
        ("Kanye West + ft. Rihanna", "Kanye West"),
        ("Kanye West / featuring Rihanna", "Kanye West"),
        ("Kanye West , & feat. Rihanna", "Kanye West"),
        ("Kanye West ; Rihanna", "Kanye West"),
        ("Kanye West;", "Kanye West"),
        ("Simon & Garfunkel, feat. Art", "Simon & Garfunkel"),
        ("-M- feat. Toumani Diabate", "-M-"),  # (a sign that is part of the name stays: it is not left over from the guests)
        ("+44 (feat. Someone)", "+44"),
        ("-M-; Toumani Diabate", "-M-"),
    ],
)
def test_the_artist_before_the_guests_is_the_artist(credit: str, artist: str) -> None:
    assert names.lead(credit) == artist
    assert names.primary(credit) == artist


@pytest.mark.parametrize(
    "credit",
    [
        "Kanye West",
        "Kanye West, Rihanna",  # (a comma is what a store writes for guests, and for "Tyler, The Creator": that is for the album to say, it has the other songs to ask)
        "Kanye West & Rihanna",
        "Kanye West x Rihanna",
        "Kanye West and Rihanna",
        "Kanye West with Rihanna",  # (a name has "with" in it: only a bracketed one is a guest)
        "Sleeping With Sirens",
        "Soft Cell",
        "Ft. Lauderdale",  # (not at the start of a guest: it is the start of the credit)
        "Tyler, The Creator",
        "Simon & Garfunkel",
        "AC/DC",
        "Earth, Wind & Fire",
        "Feat",
        "Left",
        "Aftermath",
        "",
        "-M-",  # (a name that begins or ends with a sign is the name, when there are no guests to cut)
        "+44",
        "+/-",
        "&",
        "Kanye West &",
        "Kanye West,",
        "Kanye West -",
    ],
)
def test_a_credit_with_no_guests_is_itself(credit: str) -> None:
    assert names.primary(credit) == names.tidy(credit)


@pytest.mark.parametrize(
    ("credit", "artist"),
    [
        ("Denzel Curry/Kenny Beats", "Denzel Curry"),  # (ID3 version 2.3 names the artists of a song with a "/" between them)
        ("Denzel Curry/2 Chainz/Mike Dimes", "Denzel Curry"),
        ("Frédéric Chopin/Maurizio Pollini", "Frédéric Chopin"),
        ("Johann Sebastian Bach/Glenn Gould", "Johann Sebastian Bach"),
        ("¥$/Kanye West/Ty Dolla $ign", "¥$"),
        ("Kanye West / Rihanna", "Kanye West"),  # (spaces around it do not matter)
        ("Kanye West /Rihanna", "Kanye West"),
        ("Kanye West/ Rihanna", "Kanye West"),
        ("  Kanye  West/Rihanna ", "Kanye West"),
        ("Kanye West/Jay-Z feat. Rihanna", "Kanye West"),
        ("Kanye West feat. Jay-Z/Rihanna", "Kanye West"),
        ("Kanye West;Rihanna/Jay-Z", "Kanye West"),
        ("Kanye West (with Rihanna/Jay-Z)", "Kanye West"),
        ("Jay-Z/Kanye West/", "Jay-Z"),
        ("Kanye West/", "Kanye West"),
        ("Kanye West / ", "Kanye West"),
        ("Tyler, The Creator/Frank Ocean", "Tyler, The Creator"),  # (the comma is a name's own, the slash is not)
        ("AC/DC/Brian Johnson", "AC/DC"),  # (an artist whose name has a slash in it is kept whole, and the guests after it go)
        ("ac/dc/Brian Johnson", "ac/dc"),
        ("AC/DC feat. Axl Rose", "AC/DC"),
        ("AC/DC ; Axl Rose", "AC/DC"),
        ("M/A/R/R/S/Colonel Abrams", "M/A/R/R/S"),
        ("D/R/U/G/S/Someone", "D/R/U/G/S"),
    ],
)
def test_an_artist_before_a_slash_is_the_artist_and_the_ones_after_it_are_guests(credit: str, artist: str) -> None:
    assert names.lead(credit) == artist
    assert names.primary(credit) == artist


@pytest.mark.parametrize(
    "credit",
    [
        "AC/DC",  # (the artists that have a slash in their name)
        "ac/dc",
        "Ac/Dc",
        "M/A/R/R/S",
        "D/R/U/G/S",
        "+/-",  # (a slash that has no letter or digit on either side of it is part of the name)
        "-/+",
        "!/?",
        "/",
        "//",
        "/Rihanna",  # (nothing before it: the credit is only guests)
    ],
)
def test_a_name_with_a_slash_in_it_or_with_nothing_on_a_side_of_it_is_not_cut(credit: str) -> None:
    assert names.primary(credit) == names.tidy(credit)


@pytest.mark.parametrize(
    ("text", "first"),
    [
        ("A/B/C", "A"),
        ("A", "A"),
        ("", ""),
        ("AC/DC", "AC/DC"),
        ("AC/DC/B", "AC/DC"),
        ("AC/DCx/B", "AC"),  # (a name that only starts like one that has a slash is not it)
        ("+/-", "+/-"),
        ("A/+", "A"),
        ("+/A", "+"),  # (a name of signs only is a name when the other side has letters)
        ("/A", ""),  # (nothing before it: only guests)
        ("¥$/Kanye West", "¥$"),  # (a name of signs only is a name when the other side has letters)
        ("A / B", "A "),  # (the spaces are left to the one that tidies)
    ],
)
def test_the_first_artist_is_what_comes_before_the_first_slash_between_artists(text: str, first: str) -> None:
    assert names.first_artist(text) == first


def test_the_album_artist_the_library_keeps_for_a_credit_with_a_slash_is_its_first_artist() -> None:
    assert names.album_artist_of("Denzel Curry/Kenny Beats", "") == "Denzel Curry"
    assert names.album_artist_of("Denzel Curry/Kenny Beats", None) == "Denzel Curry"
    assert names.album_artist_of("Denzel Curry/Kenny Beats", "Denzel Curry") == "Denzel Curry"
    assert names.album_artist_of("Kenny Beats", "Denzel Curry/Kenny Beats") == "Denzel Curry"  # (an Album artist with guests is the artist before them)
    assert names.album_artist_of("AC/DC", "") == ""  # (it has no guests: nothing is made up)
    assert names.album_artist_of("AC/DC/Brian Johnson", "") == "AC/DC"


@pytest.mark.parametrize("credit", ["feat. Rihanna", "Feat Rihanna", "(feat. Rihanna)", "ft. Rihanna", "featuring Rihanna", "; Rihanna"])
def test_a_credit_that_is_only_guests_has_no_artist_before_them_and_stays_as_it_is(credit: str) -> None:
    assert names.lead(credit) == ""
    assert names.primary(credit) == names.tidy(credit)


def test_the_album_artist_the_library_keeps_is_the_one_the_file_names_without_its_guests() -> None:
    assert names.album_artist_of("Kanye West feat. Rihanna", "") == "Kanye West"
    assert names.album_artist_of("Kanye West feat. Rihanna", None) == "Kanye West"
    assert names.album_artist_of("Kanye West feat. Rihanna", "Kanye West") == "Kanye West"
    assert names.album_artist_of("Kanye West", "Kanye West feat. Rihanna") == "Kanye West"  # (an Album artist with guests is the artist before them)
    assert names.album_artist_of("Rihanna", "Kanye West") == "Kanye West"  # (the file's own choice)
    assert names.album_artist_of("Kanye West", "Various Artists") == "Various Artists"
    assert names.album_artist_of("Kanye West ", " Kanye West") == "Kanye West"


def test_nothing_is_made_up_for_a_file_that_names_no_album_artist_and_has_no_guests() -> None:
    assert names.album_artist_of("Kanye West", "") == ""
    assert names.album_artist_of("Kanye West, Rihanna", "") == ""
    assert names.album_artist_of("", "") == ""
    assert names.album_artist_of(None, None) == ""
    assert names.album_artist_of("feat. Rihanna", "") == ""

"""The year of an album when its songs say one that cannot be right (ingest/years.py): which years cannot be, and what the songs of an album should have."""

from __future__ import annotations

from datetime import date

import pytest

from musictoolkit.ingest.years import Asked, Decision, decide, last_year, plausible, suspect, year_of

LAST = 2027  # (a year that can be right is one up to next year's)


# ============================================================================================================================== which years


@pytest.mark.parametrize("year", [1970, 1899, 1800, 1, -5, 2028, 3000, 9999])
def test_a_year_that_cannot_be_right_is_the_epochs_or_before_there_were_records_or_not_yet(year: int) -> None:
    assert suspect(year, LAST) is True and plausible(year, LAST) is False


@pytest.mark.parametrize("year", [1900, 1901, 1969, 1971, 1992, 2005, 2026, 2027])
def test_any_other_year_can_be_right(year: int) -> None:
    assert suspect(year, LAST) is False and plausible(year, LAST) is True


@pytest.mark.parametrize("year", [0, None])
def test_no_year_is_neither_wrong_nor_right(year: int | None) -> None:
    assert suspect(year, LAST) is False and plausible(year, LAST) is False


def test_the_latest_year_a_song_can_have_is_next_years() -> None:
    assert last_year(date(2026, 12, 3)) == 2027 and last_year(date(2000, 1, 1)) == 2001
    assert last_year() == date.today().year + 1


# ============================================================================================================================== nothing wrong


@pytest.mark.parametrize(
    "years",
    [[], [0], [None, 0], [1992], [1992, 1992, 1992], [1992, 1995, 2001], [1992, 0, None, 1992], [1900, 2027]],
)
def test_an_album_with_no_year_that_cannot_be_right_has_nothing_to_decide(years: list) -> None:
    assert decide(years, None, LAST) == Decision()
    assert decide(years, Asked(1985), LAST) == Decision()  # (nor does what MusicBrainz says matter)


# ============================================================================================================================== the songs decide


def test_most_of_the_songs_have_a_year_that_can_be_right_and_the_others_are_given_it() -> None:
    assert decide([1992] * 9 + [1970], None, LAST) == Decision(1992, "songs")
    assert decide([1970, 1992, 1992], None, LAST) == Decision(1992, "songs")
    assert decide([1992, 1992, 1970, 0, None], None, LAST) == Decision(1992, "songs")  # (a song with no year does not count either way)
    assert decide([1992, 1992, 1899], None, LAST) == Decision(1992, "songs")
    assert decide([1992, 1992, 2099], None, LAST) == Decision(1992, "songs")


def test_the_songs_decide_whatever_musicbrainz_says_or_has_not_been_asked() -> None:
    assert decide([1992, 1992, 1970], Asked(1985), LAST) == Decision(1992, "songs")
    assert decide([1992, 1992, 1970], Asked(None), LAST) == Decision(1992, "songs")


def test_the_year_most_of_the_songs_have_is_the_year_of_the_album_and_not_the_earliest() -> None:
    assert decide([1992] * 8 + [1990, 1970], None, LAST) == Decision(1992, "songs")
    assert decide([1990, 1970] + [1995] * 9, None, LAST) == Decision(1995, "songs")


def test_four_in_five_of_the_songs_that_have_a_year_must_have_the_same() -> None:
    assert decide([1992] * 4 + [1995] + [1970], None, LAST) == Decision(1992, "songs")  # (exactly 80 percent)
    assert decide([1992] * 3 + [1995] + [1970], None, LAST) == Decision(why="the songs of this album say different years (1992, 1995)")  # (75 percent)


def test_a_compilation_whose_songs_have_each_their_own_year_is_left_alone_and_told() -> None:
    assert decide([1975, 1980, 1985, 1990, 1970], Asked(1995), LAST).why == "the songs of this album say different years (1975, 1980, 1985, 1990)"
    assert decide([1975, 1980, 1985, 1990, 1970], Asked(1995), LAST).year is None


def test_more_songs_with_the_year_of_the_epoch_than_with_a_year_that_can_be_right_are_not_decided_by_the_few() -> None:
    assert decide([1992, 1992, 1970, 1970, 1970], None, LAST).ask is True  # (an album of 1970 with two songs added later is not an album of 1992)
    assert decide([1992, 1970, 1970], None, LAST).ask is True
    assert decide([1992, 1970], None, LAST) == Decision(why="nothing in its songs says what year it is, and MusicBrainz has not been asked", ask=True)  # (one of two is not most)


# ============================================================================================================================== musicbrainz decides


def test_when_the_songs_do_not_say_musicbrainz_is_asked_and_the_album_says_so() -> None:
    nothing = decide([1970, 1970, 1970], None, LAST)

    assert nothing == Decision(why="nothing in its songs says what year it is, and MusicBrainz has not been asked", ask=True)
    assert decide([1970, 0, None], None, LAST).ask is True
    assert decide([1899], None, LAST).ask is True and decide([2099, 2100], None, LAST).ask is True


def test_the_year_musicbrainz_gives_is_the_year_of_the_album() -> None:
    assert decide([1970, 1970, 1970], Asked(1992), LAST) == Decision(1992, "musicbrainz")
    assert decide([1970, 0, None], Asked(1979), LAST) == Decision(1979, "musicbrainz")
    assert decide([1899, 2099], Asked(1900), LAST) == Decision(1900, "musicbrainz")
    assert decide([1970], Asked(2027), LAST) == Decision(2027, "musicbrainz")


def test_when_musicbrainz_was_asked_and_has_nothing_the_album_says_so() -> None:
    assert decide([1970, 1970], Asked(None), LAST) == Decision(why="nothing in its songs says what year it is, and MusicBrainz does not know the album")
    assert decide([1970, 1970], Asked(0), LAST).why.endswith("does not know the album")


def test_an_album_of_1970_is_a_real_album_when_musicbrainz_says_so() -> None:
    assert decide([1970, 1970, 1970], Asked(1970), LAST) == Decision()
    assert decide([1970, 1970, 1969], Asked(1970), LAST) == Decision()  # (a song of 1969 can be right, and the others are what MusicBrainz says)
    assert decide([1970, 1970, 2099], Asked(1970), LAST) == Decision(1970, "musicbrainz")  # (it is the song of 2099 that is wrong)


def test_a_year_from_musicbrainz_that_cannot_be_right_is_not_written() -> None:
    assert decide([1970, 1970], Asked(1850), LAST) == Decision(why="MusicBrainz gives the year 1850, which cannot be right either")
    assert decide([1970, 1970], Asked(2099), LAST).why == "MusicBrainz gives the year 2099, which cannot be right either"


def test_when_musicbrainz_and_the_few_songs_that_can_be_right_do_not_agree_nothing_is_written() -> None:
    assert decide([1992, 1970, 1970, 1970], Asked(1985), LAST) == Decision(why="MusicBrainz says 1985 and its songs say 1992")
    assert decide([1992, 1970, 1970, 1970], Asked(1992), LAST) == Decision(1992, "musicbrainz")  # (they agree: it is written)
    assert decide([1992, 1993, 1970, 1970, 1970, 1970], Asked(1993), LAST) == Decision(1993, "musicbrainz")


# ============================================================================================================================== the date musicbrainz gives


@pytest.mark.parametrize(("text", "year"), [("1992-09-29", 1992), ("1992-09", 1992), ("1992", 1992), (" 1992 ", 1992), ("0001", 1), ("", None), (None, None), ("92", None), ("abcd", None), ("19x2", None)])
def test_the_year_of_a_date_is_its_first_four_digits(text: object, year: int | None) -> None:
    assert year_of(text) == year

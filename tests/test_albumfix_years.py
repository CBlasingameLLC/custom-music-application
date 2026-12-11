"""The years kind of Fix albums: the songs whose year cannot be right are given the year of their album (what its other songs say, or what MusicBrainz was asked and said)."""

from __future__ import annotations

import itertools
from dataclasses import replace
from datetime import date

import pytest

from musictoolkit.ingest import albumfix, yearcache
from musictoolkit.ingest.albumfix import Song, analyze
from musictoolkit.ingest.years import Asked

BAND = "Alice In Chains"
TODAY = date(2026, 12, 3)
_ids = itertools.count(1)


def song(album: str, year: int, *, artist: str = BAND, track: int = 0, title: str | None = None, album_artist: str = "", ext: str = "mp3", folder: str = "/music/one") -> Song:
    number = next(_ids)
    return Song(number, f"{folder}/{number:04d}.{ext}", title if title is not None else f"Song {number}", artist, album_artist, album, track, 0, ext == "mp3", year)


def album(name: str, years: list[int], **kwargs) -> list[Song]:
    return [song(name, year, track=number, **kwargs) for number, year in enumerate(years, start=1)]


def asked(artist: str, name: str, year: int | None) -> dict:
    return {yearcache.keys(artist, name): Asked(year)}


def edits_of(report: albumfix.Report, kind: str = "years") -> dict[int, dict]:
    return {song_id: changes for fix in report.fixes if fix.kind == kind for song_id, changes in fix.edits}


# ============================================================================================================================== the songs decide


def test_the_one_song_of_1970_on_an_album_of_1992_is_given_1992() -> None:
    songs = album("Dirt", [1992] * 9 + [1970])

    report = analyze(songs, today=TODAY)

    (fix,) = report.fixes
    assert (fix.kind, fix.album, fix.artist, fix.year, fix.year_set, fix.source, fix.songs, fix.changed) == ("years", "Dirt", BAND, 1992, 1, "songs", 10, 1)
    assert fix.sources == [("1970", 1)] and fix.edits == [(songs[9].id, {"year": 1992})]
    assert (fix.artist_set, fix.album_set, fix.disc_set, fix.named) == (0, 0, 0, 0)
    assert fix.rows[0]["year_from"] == 1970 and fix.rows[0]["year_to"] == 1992 and fix.rows[0]["album_from"] == fix.rows[0]["album_to"] == "Dirt"
    assert report.left == [] and report.ask_years == [] and report.summary()["kinds"]["years"] == 1 and report.edited_songs == 1


def test_every_song_that_cannot_be_right_is_given_it_and_the_others_are_left() -> None:
    songs = album("Dirt", [1992, 1970, 1992, 1899, 1992, 2099, 1992, 0])

    (fix,) = analyze(songs, today=TODAY).fixes

    assert fix.year == 1992 and sorted(song_id for song_id, _ in fix.edits) == [songs[1].id, songs[3].id, songs[5].id]
    assert fix.sources == [("1970", 1), ("1899", 1), ("2099", 1)] and fix.songs == 8  # (the song with no year has no year to be wrong, and keeps none)


def test_a_song_whose_year_is_what_the_album_has_is_never_written() -> None:
    songs = album("Dirt", [1992, 1992, 1992])

    assert analyze(songs, today=TODAY).fixes == []


def test_an_album_whose_songs_say_different_years_is_left_alone_and_told() -> None:
    songs = album("Now That's What I Call Music", [1975, 1980, 1985, 1990, 1970], artist="Various Artists")

    report = analyze(songs, today=TODAY)

    assert report.fixes == [] and report.ask_years == []
    assert [(left.album, left.songs) for left in report.left] == [("Now That's What I Call Music", 1)]
    assert report.left[0].why == "the songs of this album say different years (1975, 1980, 1985, 1990) (the album is by Various Artists)"


# ============================================================================================================================== musicbrainz decides


def test_an_album_of_1970_that_nothing_says_the_year_of_is_one_that_musicbrainz_may_be_asked_about() -> None:
    songs = album("Dirt", [1970] * 4)

    report = analyze(songs, today=TODAY)

    assert report.fixes == [] and report.ask_years == [(BAND, "Dirt")] and report.summary()["years_to_ask"] == 1
    assert [(left.album, left.songs, left.why) for left in report.left] == [("Dirt", 4, "nothing in its songs says what year it is, and MusicBrainz has not been asked (the album is by Alice In Chains)")]


def test_the_year_musicbrainz_gave_is_written_to_every_song_that_cannot_be_right() -> None:
    songs = album("Dirt", [1970] * 4)

    report = analyze(songs, years=asked(BAND, "Dirt", 1992), today=TODAY)

    (fix,) = report.fixes
    assert (fix.year, fix.source, fix.year_set, fix.songs) == (1992, "musicbrainz", 4, 4) and fix.sources == [("1970", 4)]
    assert report.ask_years == [] and report.left == []


def test_the_answer_is_found_by_the_album_without_its_edition_and_the_artist_folded() -> None:
    songs = album("Dirt (2022 Remaster)", [1970] * 3, artist="ALICE IN CHAINS")

    (fix,) = analyze(songs, years=asked(BAND, "dirt", 1992), today=TODAY).fixes

    assert fix.year == 1992 and fix.album == "Dirt (2022 Remaster)"


def test_an_edition_with_more_songs_has_a_fix_of_its_own_for_its_years_and_is_asked_about_with_its_album() -> None:
    songs = [*album("Dirt", [1970] * 3), *album("Dirt (Deluxe Edition)", [1970] * 3)]

    report = analyze(songs, years=asked(BAND, "Dirt", 1992), today=TODAY)

    fixes = {fix.album: fix for fix in report.fixes if fix.kind == "years"}
    assert {name: (fix.year, fix.songs) for name, fix in fixes.items()} == {"Dirt": (1992, 3), "Dirt (Deluxe Edition)": (1992, 3)}  # (the year of the album: one answer for both)
    assert len({fix.key for fix in fixes.values()}) == 2  # (two albums, two cards to tick)
    assert analyze(songs, today=TODAY).ask_years == [(BAND, "Dirt")]  # (one question for the two)


def test_when_musicbrainz_had_nothing_the_album_is_told_so_and_not_asked_again_at_once() -> None:
    songs = album("Dirt", [1970] * 4)

    report = analyze(songs, years=asked(BAND, "Dirt", None), today=TODAY)

    assert report.fixes == [] and report.ask_years == []
    assert report.left[0].why == "nothing in its songs says what year it is, and MusicBrainz does not know the album (the album is by Alice In Chains)"


def test_an_album_of_1970_is_a_real_album_when_musicbrainz_says_so() -> None:
    songs = album("Paranoid", [1970] * 8, artist="Black Sabbath")

    report = analyze(songs, years=asked("Black Sabbath", "Paranoid", 1970), today=TODAY)

    assert report.fixes == [] and report.left == [] and report.ask_years == []


def test_the_songs_that_already_have_the_year_of_the_album_are_not_written_even_when_it_is_1970() -> None:
    songs = album("Paranoid", [1970, 1970, 2099], artist="Black Sabbath")

    (fix,) = analyze(songs, years=asked("Black Sabbath", "Paranoid", 1970), today=TODAY).fixes

    assert (fix.year, fix.year_set, fix.changed, fix.songs, fix.source) == (1970, 1, 1, 3, "musicbrainz") and fix.edits == [(songs[2].id, {"year": 1970})]


def test_the_few_songs_that_can_be_right_do_not_decide_for_an_album_of_1970() -> None:
    songs = album("Let It Be", [1970] * 10 + [1991, 1991], artist="The Beatles")

    report = analyze(songs, today=TODAY)

    assert report.fixes == [] and report.ask_years == [("The Beatles", "Let It Be")]  # (two songs of a reissue are not what the album is dated by)
    assert analyze(songs, years=asked("The Beatles", "Let It Be", 1970), today=TODAY).fixes == []


def test_musicbrainz_and_the_few_songs_that_can_be_right_must_agree() -> None:
    songs = album("Dirt", [1970, 1970, 1970, 1992])

    assert analyze(songs, years=asked(BAND, "Dirt", 1985), today=TODAY).left[0].why == "MusicBrainz says 1985 and its songs say 1992 (the album is by Alice In Chains)"
    (fix,) = analyze(songs, years=asked(BAND, "Dirt", 1992), today=TODAY).fixes
    assert (fix.year, fix.source, fix.year_set) == (1992, "musicbrainz", 3)


# ============================================================================================================================== which album


def test_the_songs_of_no_album_and_of_no_artist_are_not_one_album() -> None:
    songs = [song("", 1970, artist="A"), song("", 1970, artist="B"), song("Dirt", 1970, artist=""), song("Dirt", 1970, artist="")]

    report = analyze(songs, today=TODAY)

    assert report.fixes == [] and report.left == [] and report.ask_years == []


def test_the_albums_are_the_albums_the_library_will_have_once_the_other_fixes_are_written() -> None:
    plain = album("Dirt", [1992] * 3)
    remastered = [song("Dirt (2022 Remaster)", 1970, track=number + 4) for number in range(2)]

    report = analyze([*plain, *remastered], today=TODAY)

    assert [fix.kind for fix in report.fixes] == ["join", "years"]  # (the edition is taken out of the name first, and then there is one album with a year)
    assert edits_of(report) == {one.id: {"year": 1992} for one in remastered} and report.fixes[1].songs == 5
    assert report.edited_songs == 2 and sum(fix.changed for fix in report.fixes) == 4  # (two songs, written twice over)


def test_a_compilation_that_is_joined_is_one_album_of_the_songs_that_have_each_their_own_year() -> None:
    songs = [song("Now 54", year, artist=f"Artist {number}", track=number, title=f"Hit {number}") for number, year in enumerate([2003, 2003, 2003, 2003, 1970], start=1)]

    report = analyze(songs, today=TODAY)

    assert [fix.kind for fix in report.fixes] == ["compilation", "years"]
    assert report.fixes[1].artist == "Various Artists" and edits_of(report) == {songs[4].id: {"year": 2003}}


# ============================================================================================================================== the rest


def test_a_song_whose_format_cannot_be_written_is_counted_and_left() -> None:
    songs = [*album("Dirt", [1992] * 3), song("Dirt", 1970, track=4, ext="wma")]

    report = analyze(songs, today=TODAY)

    assert report.fixes == [] and report.unwritable == 1


def test_the_latest_year_there_can_be_is_the_one_after_the_year_of_today() -> None:
    songs = album("Dirt", [2027, 2027, 2028])

    assert analyze(songs, today=date(2026, 12, 3)).fixes[0].year == 2027  # (2028 has not been announced yet)
    assert analyze(songs, today=date(2027, 12, 3)).fixes == []  # (a year later it can be)


def test_what_is_written_is_what_the_albums_have_and_nothing_is_left_to_fix() -> None:
    songs = [*album("Dirt", [1992] * 3 + [1970]), *album("Facelift", [1970] * 3, folder="/music/two")]
    report = analyze(songs, years=asked(BAND, "Facelift", 1990), today=TODAY)

    written = {song_id: changes for fix in report.fixes for song_id, changes in fix.edits}
    after = [replace(one, year=written[one.id]["year"]) if one.id in written else one for one in songs]

    assert sorted(fix.year for fix in report.fixes) == [1990, 1992]
    assert analyze(after, years=asked(BAND, "Facelift", 1990), today=TODAY).fixes == []
    assert [one.year for one in after] == [1992] * 4 + [1990] * 3


def test_the_fixes_of_the_years_are_listed_after_the_albums_and_before_the_titles_and_the_names() -> None:
    songs = [*album("Dirt", [1992, 1992, 1970]), song("Giant", 1970, artist="Some Band", track=1, title="Giant")]
    assert [kind for kind in albumfix.KINDS] == ["artists", "join", "compilation", "years", "titles", "names"]

    report = analyze(songs, today=TODAY)

    assert [fix.kind for fix in report.fixes] == ["years"] and report.fixes[0].key == "year|aliceinchains|dirt"


@pytest.mark.parametrize("years", [[1970], [1970, 1970], [0, 1970]])
def test_an_album_with_nothing_to_go_by_is_asked_about_once_however_many_of_its_songs_say_1970(years: list[int]) -> None:
    report = analyze(album("Dirt", years), today=TODAY)

    assert report.ask_years == [(BAND, "Dirt")]

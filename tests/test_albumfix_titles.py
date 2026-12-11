"""The numbered kind of Fix albums: a title that starts with the song's own track number ("01 - Intro" at track 1) is written without it, once a person has looked at the titles as they
are and as they would be. The rule is `tracklists.song_title`'s (the one Complete albums and Find duplicates read a title by); here it is told as a change to write."""

from __future__ import annotations

import itertools
from dataclasses import replace

import pytest

from musictoolkit.ingest import albumfix, tracklists
from musictoolkit.ingest.albumfix import SHOWN_TITLES, Song, analyze, clean_title

_ids = itertools.count(1)


def song(title: str, track: int, *, album: str = "Hits", artist: str = "Band", album_artist: str = "", disc: int = 0, folder: str = "/music/one", ext: str = "mp3") -> Song:
    number = next(_ids)
    return Song(number, f"{folder}/{number:04d}.{ext}", title, artist, album_artist, album, track, disc, ext in ("mp3", "flac", "m4a", "ogg", "opus"))


def numbered(report: albumfix.Report) -> list[albumfix.Fix]:
    return [fix for fix in report.fixes if fix.kind == "numbered"]


# ============================================================================================================================== the rule


@pytest.mark.parametrize(
    ("title", "track", "clean"),
    [
        ("01 - Intro", 1, "Intro"),  # (the title the person saw in the spreadsheet)
        ("1 - Intro", 1, "Intro"),
        ("001 - Intro", 1, "Intro"),
        ("0007 - Intro", 7, "Intro"),  # (leading zeros are not digits that count)
        ("12 - Intro", 12, "Intro"),
        ("123 - Intro", 123, "Intro"),  # (three digits are the most)
        ("007 – Intro", 7, "Intro"),  # an en dash
        ("07 — Intro", 7, "Intro"),  # an em dash
        ("7) Intro", 7, "Intro"),
        ("12. Intro", 12, "Intro"),
        ("01   -   Intro", 1, "Intro"),
        ("  01 - Intro", 1, "Intro"),
        ("01 - Intro - Live", 1, "Intro - Live"),  # (only the number at the front goes)
        ("01 - 02 - Intro", 1, "02 - Intro"),  # (and only once: this is a title that starts with another number)
        ("05 - 5 Years", 5, "5 Years"),
        ("01 - 99 Problems", 1, "99 Problems"),
    ],
)
def test_the_number_a_title_starts_with_is_taken_out_when_it_is_the_songs_own_track_number(title: str, track: int, clean: str) -> None:
    assert clean_title(title, track) == clean


@pytest.mark.parametrize(
    ("title", "track"),
    [
        ("99 Problems", 99),  # (a number that nothing marks off is the title's own, even at the track of that number)
        ("99 Problems", 1),
        ("7 Rings", 7),
        ("7 Rings", 1),
        ("1234 - Intro", 1234),  # (more than three digits is a year or a code, never a track)
        ("1234 - Intro", 1),
        ("2112 - Overture", 2112),
        ("01 - Intro", 2),  # (a number that is not the song's own)
        ("01 - Intro", 10),
        ("10 - Intro", 1),
        ("01 - Intro", 0),  # (a song with no track number has no number of its own)
        ("0 - Intro", 0),
        ("00 - Intro", 0),
        ("1-800-273-8255", 1),
        ("01-Intro", 1),  # (the mark is followed by a space, or it is a part of the title)
        ("01.Intro", 1),
        ("01 -", 1),  # (nothing would be left)
        ("01 - ", 1),
        ("01 -   ", 1),
        ("01", 1),
        ("   ", 1),
        ("", 1),
        ("Intro", 1),
        ("Intro - 01", 1),
        ("Song 01 - Intro", 1),
        ("(01) Intro", 1),
        ("#1 Intro", 1),
    ],
)
def test_a_title_that_does_not_start_with_the_songs_own_number_is_left_as_it_is(title: str, track: int) -> None:
    assert clean_title(title, track) is None


def test_it_is_the_rule_that_complete_albums_and_find_duplicates_read_a_title_by() -> None:
    cases = [("01 - Intro", 1), ("01 - Intro", 2), ("99 Problems", 99), ("7 Rings", 7), ("1234 - x", 1234), ("007 – Intro", 7), ("12. Intro", 12), ("Intro", 1), ("", 0), ("01 - ", 1)]

    for title, track in cases:
        clean = tracklists.song_title(title, track)
        assert clean_title(title, track) == (None if clean == title else clean), (title, track)


def test_a_title_that_nothing_is_left_of_is_never_offered(monkeypatch: pytest.MonkeyPatch) -> None:
    """With the rule as it is that cannot happen (a number is taken out only when something follows it); a change of the rule must not be able to give a song an empty title."""
    monkeypatch.setattr(albumfix, "song_title", lambda title, track: "")
    assert clean_title("01 - Intro", 1) is None

    monkeypatch.setattr(albumfix, "song_title", lambda title, track: "  \t ")
    assert clean_title("01 - Intro", 1) is None

    monkeypatch.setattr(albumfix, "song_title", lambda title, track: "Intro")
    assert clean_title("01 - Intro", 1) == "Intro"


def test_such_a_song_is_not_a_fix_either(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(albumfix, "song_title", lambda title, track: "")

    assert analyze([song("01 - Intro", 1), song("02 - Middle", 2)]).fixes == []


# ============================================================================================================================== the fix


def test_the_songs_of_an_album_that_start_with_their_own_number_are_one_fix_that_writes_the_clean_title() -> None:
    songs = [song("01 - Intro", 1), song("02 - Middle", 2), song("Outro", 3), song("04 - Bonus", 0)]

    report = analyze(songs)

    (fix,) = report.fixes
    assert (fix.kind, fix.album, fix.artist, fix.songs, fix.changed, fix.title_set) == ("numbered", "Hits", "Band", 4, 2, 2)
    assert fix.edits == [(songs[0].id, {"title": "Intro"}), (songs[1].id, {"title": "Middle"})]  # (the song with no track number has no number of its own)
    assert (fix.artist_set, fix.album_set, fix.disc_set, fix.named, fix.year_set, fix.track_set, fix.copies, fix.year, fix.source, fix.sources) == (0, 0, 0, 0, 0, 0, 0, 0, "", [])
    assert fix.suggested is False and fix.key == "title|Band|Hits" and fix.folders == ["one"]
    assert report.summary()["kinds"]["numbered"] == 1 and report.summary()["fixes"] == 1 and report.edited_songs == 2 and report.named_songs == 0
    assert report.left == [] and report.unwritable == 0


def test_each_row_has_the_title_the_song_has_and_the_one_it_would_have() -> None:
    songs = [song("01 - Intro", 1), song("02 - Middle", 2), song("Outro", 3)]

    (fix,) = analyze(songs).fixes

    assert [(row["id"], row["title_from"], row["title_to"], row["track_from"]) for row in fix.rows] == [(songs[0].id, "01 - Intro", "Intro", 1), (songs[1].id, "02 - Middle", "Middle", 2)]
    assert fix.rows[0] == {
        "id": songs[0].id, "title": "01 - Intro", "file": f"{songs[0].id:04d}.mp3", "title_from": "01 - Intro", "title_to": "Intro", "artist_from": "Band", "artist_to": "Band",
        "album_from": "Hits", "album_to": "Hits", "disc_to": 0, "track_from": 1, "track_to": 0, "year_from": 0, "year_to": 0, "plays": 0, "also": [], "named_by": "",
    }


def test_the_songs_that_start_with_their_own_number_are_listed_in_the_order_of_the_album() -> None:
    third = song("03 - Three", 3, disc=2)
    second = song("01 - One", 1, disc=2)  # (made after the third: the order of the album is not the order they were made in)
    first = song("02 - Two", 2, disc=1)
    loose = song("05 - Five", 5)  # (no disc is the first disc: this one is after the second song of it)

    (fix,) = analyze([third, second, first, loose]).fixes

    assert [song_id for song_id, _ in fix.edits] == [first.id, loose.id, second.id, third.id] and [row["id"] for row in fix.rows] == [song_id for song_id, _ in fix.edits]
    assert [changes["title"] for _, changes in fix.edits] == ["Two", "Five", "One", "Three"]


def test_two_songs_that_have_the_same_number_are_listed_in_the_order_they_were_made() -> None:
    earlier = song("01 - Intro", 1)
    later = song("01 - Intro (Live)", 1)

    (fix,) = analyze([later, earlier]).fixes

    assert [song_id for song_id, _ in fix.edits] == [earlier.id, later.id] and [row["id"] for row in fix.rows] == [earlier.id, later.id]


def test_a_number_that_the_files_track_number_does_not_back_is_part_of_the_title() -> None:
    songs = [song("99 Problems", 99), song("7 Rings", 7), song("1234 - Intro", 1), song("01 - Intro", 2), song("1-800-273-8255", 1), song("Intro", 1)]

    assert analyze(songs).fixes == []


def test_an_album_whose_titles_say_nothing_of_the_number_is_not_a_fix() -> None:
    report = analyze([song("Intro", 1), song("Middle", 2)])

    assert report.fixes == [] and report.summary()["kinds"]["numbered"] == 0 and report.edited_songs == 0


def test_a_title_that_is_written_is_not_offered_again() -> None:
    songs = [song("01 - Intro", 1), song("02 - Middle", 2)]
    (fix,) = analyze(songs).fixes

    written = [replace(one, title=dict(fix.edits)[one.id]["title"]) for one in songs]

    assert [one.title for one in written] == ["Intro", "Middle"] and analyze(written).fixes == []


def test_the_number_is_the_one_the_file_has_now_and_not_one_that_another_fix_would_write() -> None:
    songs = [song("01 - Intro", 0)]

    assert analyze(songs).fixes == []


# ============================================================================================================================== which album


def test_two_albums_are_two_fixes_and_the_one_with_more_titles_is_first() -> None:
    small = [song("01 - Intro", 1, album="Small")]
    big = [song("01 - Intro", 1, album="Big"), song("02 - Middle", 2, album="Big")]

    report = analyze(small + big)

    assert [(fix.album, fix.changed, fix.songs, fix.key) for fix in report.fixes] == [("Big", 2, 2, "title|Band|Big"), ("Small", 1, 1, "title|Band|Small")]
    assert [fix.id for fix in report.fixes] == [0, 1]


def test_the_same_album_name_of_two_artists_is_two_albums() -> None:
    mine = [song("01 - Intro", 1, artist="Band"), song("02 - Middle", 2, artist="Band")]
    yours = [song("01 - Intro", 1, artist="Other Band", folder="/music/two")]

    report = analyze(mine + yours)

    assert [(fix.artist, fix.album, fix.changed, fix.key) for fix in numbered(report)] == [("Band", "Hits", 2, "title|Band|Hits"), ("Other Band", "Hits", 1, "title|Other Band|Hits")]
    assert len({fix.key for fix in report.fixes}) == len(report.fixes)


def test_the_album_artist_is_what_an_album_is_filed_under() -> None:
    songs = [song("01 - Intro", 1, artist="Guest", album_artist="Band"), song("02 - Middle", 2, artist="Other Guest", album_artist="Band")]

    (fix,) = analyze(songs).fixes

    assert (fix.artist, fix.album, fix.songs, fix.changed) == ("Band", "Hits", 2, 2)


def test_a_song_with_no_album_or_artist_is_listed_as_the_albums_list_files_it() -> None:
    (fix,) = analyze([song("01 - Intro", 1, album="", artist="")]).fixes

    assert (fix.artist, fix.album, fix.key, fix.changed) == ("Unknown Artist", "Unknown Album", "title|Unknown Artist|Unknown Album", 1)
    assert fix.rows[0]["album_from"] == "" and fix.rows[0]["artist_from"] == ""  # (what the song has is what the file says)


def test_the_songs_are_filed_under_the_album_they_are_given_by_the_other_fixes() -> None:
    songs = [song("01 - Intro", 1, artist="A"), song("Two", 2, artist="A"), song("Three", 3, artist="A"), song("04 - Four", 4, artist="A feat. B")]

    report = analyze(songs)

    assert [(fix.kind, fix.artist, fix.album, fix.songs, fix.changed) for fix in report.fixes] == [("join", "A", "Hits", 4, 1), ("numbered", "A", "Hits", 4, 2)]
    assert report.albums_before == 2 and report.albums_after == 1
    assert dict(albumfix.merged(report.fixes)) == {songs[3].id: {"album_artist": "A", "title": "Four"}, songs[0].id: {"title": "Intro"}}  # (one edit for a song, with both)


def test_the_album_is_the_one_the_disc_in_its_name_is_taken_out_of() -> None:
    songs = [song("Hey You", 1, album="The Wall", artist="Pink Floyd", album_artist="Pink Floyd"), song("Comfortably Numb", 2, album="The Wall", artist="Pink Floyd", album_artist="Pink Floyd"),
             song("01 - In the Flesh", 1, album="the wall [Disc 2]", artist="Pink Floyd feat. X")]

    report = analyze(songs)

    assert [(fix.kind, fix.artist, fix.album, fix.songs, fix.changed) for fix in report.fixes] == [("join", "Pink Floyd", "The Wall", 3, 1), ("numbered", "Pink Floyd", "The Wall", 3, 1)]
    assert numbered(report)[0].rows[0]["album_from"] == "the wall [Disc 2]" and numbered(report)[0].rows[0]["album_to"] == "the wall [Disc 2]"  # (this fix writes the title, and only that)


def test_it_changes_nothing_of_how_many_albums_there_are() -> None:
    songs = [song("01 - Intro", 1, album="One"), song("01 - Intro", 1, album="Two"), song("Solo", 1, album="Three")]

    report = analyze(songs)

    assert (report.albums_before, report.albums_after, report.one_song_before, report.one_song_after) == (3, 3, 3, 3) and len(report.fixes) == 2


# ============================================================================================================================== what cannot be written


def test_a_song_whose_format_cannot_be_written_is_told_and_left_as_it_is() -> None:
    writable = song("01 - Intro", 1)
    unwritable = song("02 - Middle", 2, ext="wma")

    report = analyze([writable, unwritable])

    (fix,) = report.fixes
    assert fix.edits == [(writable.id, {"title": "Intro"})] and fix.changed == fix.title_set == 1 and fix.songs == 2 and [row["id"] for row in fix.rows] == [writable.id]
    assert report.unwritable == 1 and report.edited_songs == 1


def test_an_album_of_songs_that_cannot_be_written_is_no_fix_and_is_told() -> None:
    report = analyze([song("01 - Intro", 1, ext="aac"), song("02 - Middle", 2, ext="wav")])

    assert report.fixes == [] and report.unwritable == 2


def test_a_song_that_two_fixes_cannot_write_to_is_told_once() -> None:
    songs = [song("Intro", 1, artist="A"), song("Two", 2, artist="A"), song("Three", 3, artist="A"), song("04 - Four", 4, artist="A feat. B", ext="wma")]

    report = analyze(songs)

    assert report.fixes == [] and report.unwritable == 1  # (the join cannot write the artist of the fourth, and its title cannot be written either)


def test_a_song_that_has_nothing_to_write_is_not_told() -> None:
    report = analyze([song("Intro", 1, ext="wma"), song("99 Problems", 99, ext="wma")])

    assert report.fixes == [] and report.unwritable == 0


# ============================================================================================================================== how many are told


def test_every_title_that_is_written_is_listed_up_to_a_hundred_of_them_and_the_rest_are_counted() -> None:
    assert SHOWN_TITLES == 100
    songs = [song(f"{number:02d} - Song {number}", number) for number in range(1, SHOWN_TITLES + 6)]
    songs.reverse()

    (fix,) = analyze(songs).fixes

    assert fix.changed == fix.title_set == len(fix.edits) == SHOWN_TITLES + 5 and fix.songs == SHOWN_TITLES + 5
    assert len(fix.rows) == SHOWN_TITLES and fix.rows[0]["title_to"] == "Song 1" and fix.rows[-1]["title_to"] == f"Song {SHOWN_TITLES}"


def test_a_few_titles_are_all_listed() -> None:
    songs = [song(f"{number:02d} - Song {number}", number) for number in range(1, 9)]

    (fix,) = analyze(songs).fixes

    assert len(fix.rows) == len(fix.edits) == 8  # (every one, and not the first few that the other fixes show)


def test_the_folders_of_the_songs_that_are_written_are_told_by_name_without_repeats() -> None:
    songs = [song("01 - A", 1, folder="/m/A/Hits"), song("02 - B", 2, folder="/m/A/Hits"), song("03 - C", 3, folder="/m/A/Hits [2]"), song("04 - D", 4, folder="/m/other/disc3"),
             song("05 - E", 5, folder="/m/other/disc4")]

    (fix,) = analyze(songs).fixes

    assert fix.folders == ["Hits", "Hits [2]", "disc3"]


def test_a_fix_of_titles_is_told_as_a_plain_dictionary() -> None:
    songs = [song("01 - Intro", 1), song("02 - Middle", 2)]
    (fix,) = analyze(songs).fixes

    told = fix.to_dict()

    assert told["kind"] == "numbered" and told["title_set"] == 2 and told["changed"] == 2 and told["songs"] == 2 and told["rows"] == fix.rows
    assert (told["artist_set"], told["album_set"], told["disc_set"], told["named"], told["year_set"], told["track_set"], told["suggested"], told["sources"]) == (0, 0, 0, 0, 0, 0, False, [])
    assert list(albumfix.KINDS).index("numbered") == list(albumfix.KINDS).index("years") + 1 and albumfix.KINDS[-1] == "names"

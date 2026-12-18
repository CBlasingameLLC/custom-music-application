"""The titles kind of Fix albums: a title that starts with the song's own number ("01 - Intro" on track 1, what a program that names files by number leaves in the tag) is written without it.

The rule is `tracklists.song_title`'s, which matching with a tracklist and Find duplicates have read titles by since 0.38.0; what is new is that it is written. Over HTTP and in the browser: see
test_web_fixalbums_titles.py and e2e/test_fix_albums.py."""

from __future__ import annotations

import itertools
from dataclasses import replace
from datetime import date

import pytest

from musictoolkit.ingest import albumfix, tracklists
from musictoolkit.ingest.albumfix import SHOWN_FOLDERS, SHOWN_SONGS, SHOWN_TITLES, Song, analyze, numbered_title
from musictoolkit.ingest.albumnames import Name

_ids = itertools.count(1)
WRITABLE = ("mp3", "flac", "m4a", "mp4", "ogg", "oga", "opus")


def song(
    title: str, track: int, *, artist: str = "Kanye West", album: str = "Late Registration", album_artist: str = "", disc: int = 0, ext: str = "mp3", folder: str | None = None, year: int = 0,
) -> Song:
    """A song in the folder of its album, unless it is said to be elsewhere (the songs of one folder that share an album and no artist are a compilation: albums of one name are not in one folder)."""
    number = next(_ids)
    where = folder or f"/music/{artist}/{album}"
    return Song(number, f"{where}/{number:04d}.{ext}", title, artist, album_artist, album, track, disc, ext in WRITABLE, year)


def numbered(count: int, **kwargs) -> list[Song]:
    """An album whose every title starts with its own number: "01 - Song 1", "02 - Song 2" ..."""
    return [song(f"{n:02d} - Song {n}", n, **kwargs) for n in range(1, count + 1)]


def titles(report: albumfix.Report) -> list[albumfix.Fix]:
    return [fix for fix in report.fixes if fix.kind == "titles"]


# ============================================================================================================================== the rule


@pytest.mark.parametrize(
    ("title", "track", "written"),
    [
        ("01 - Intro", 1, "Intro"),
        ("1 - Intro", 1, "Intro"),
        ("001 - Intro", 1, "Intro"),  # (the number is the song's whatever the zeros before it)
        ("12 - Intro", 12, "Intro"),
        ("123 - Intro", 123, "Intro"),  # (three digits are the most)
        ("01. Intro", 1, "Intro"),
        ("01) Intro", 1, "Intro"),
        ("01 – Intro", 1, "Intro"),  # (an en dash)
        ("01 — Intro", 1, "Intro"),  # (an em dash)
        ("  03 - Intro  ", 3, "Intro"),
        ("01 -    Intro", 1, "Intro"),
        ("01 - 02 - Intro", 1, "02 - Intro"),  # (one number is taken out, as matching reads it: a second is part of what is left)
        ("01 - 99 Problems", 1, "99 Problems"),
        ("01 - Intro  Part 2", 1, "Intro Part 2"),  # (written as every title the library keeps: spaces made one each)
        ("01 - Intro​", 1, "Intro"),  # (and with nothing in it that cannot be seen)
    ],
)
def test_a_title_that_starts_with_the_number_of_the_song_is_written_without_it(title: str, track: int, written: str) -> None:
    assert numbered_title(song(title, track)) == written


@pytest.mark.parametrize(
    ("title", "track"),
    [
        ("99 Problems", 99),  # (a number that is part of the title has nothing after it that separates it: even on track 99)
        ("99 Problems", 4),
        ("7 Rings", 7),
        ("7 Rings", 3),
        ("2 Chainz", 2),
        ("1234 - x", 1234),  # (more than three digits is not a number of a song)
        ("1234 - x", 1),
        ("02 - Intro", 1),  # (a number that is not the song's own is part of the title)
        ("01 - Intro", 2),
        ("10 - Intro", 1),
        ("01 - Intro", 10),
        ("01 - Intro", 0),  # (a song with no number has no number of its own)
        ("Intro", 1),
        ("", 1),
        ("1", 1),
        ("#01 - Intro", 1),
        ("-01 - Intro", 1),
        ("Intro 01 - Two", 1),
        ("1.5 Intro", 1),
    ],
)
def test_a_title_is_left_as_it_is_when_the_number_it_starts_with_is_not_the_number_of_the_song(title: str, track: int) -> None:
    assert numbered_title(song(title, track)) is None


@pytest.mark.parametrize("title", ["01 - ", "01 -", "01 - ​", "01 - ﻿", "01 - ​​ ", "01 - ­"])
def test_a_title_with_nothing_left_of_it_once_the_number_is_out_is_never_written(title: str) -> None:
    assert numbered_title(song(title, 1)) is None
    assert analyze([song(title, 1), song("Something", 2)]).fixes == []


def test_a_title_that_would_be_empty_is_not_written_whatever_the_pattern_that_found_the_number(monkeypatch: pytest.MonkeyPatch) -> None:
    for left in ("", "   ", "​"):
        monkeypatch.setattr(albumfix, "song_title", lambda title, track, left=left: left)

        assert numbered_title(song("01 - Intro", 1)) is None
        assert analyze([song("01 - Intro", 1)]).fixes == []


@pytest.mark.parametrize(
    ("title", "track"), [("01 - Intro", 1), ("07 – Rooster", 7), ("99 Problems", 99), ("7 Rings", 7), ("02 - Intro", 1), ("Intro", 1), ("01 - Intro", 0), ("12. Twelve", 12), ("1234 - x", 1234)]
)
def test_what_is_written_is_the_title_that_matching_and_find_duplicates_already_read(title: str, track: int) -> None:
    """One rule for the three: a title is written as `tracklists.song_title` says it is (nothing, where it says it is the title as it is)."""
    written = numbered_title(song(title, track))

    assert written == (tracklists.song_title(title, track) if tracklists.song_title(title, track) != title else None)


# ============================================================================================================================== the fixes


def test_the_songs_of_an_album_whose_titles_start_with_their_number_are_one_fix_that_writes_the_titles_and_nothing_else() -> None:
    songs = [*numbered(3), song("Hidden Track", 4), song("99 Problems", 5), song("07 - Not Seven", 6)]

    report = analyze(songs)

    (fix,) = report.fixes
    assert (fix.kind, fix.album, fix.artist, fix.songs, fix.changed, fix.title_set) == ("titles", "Late Registration", "Kanye West", 6, 3, 3)
    assert fix.edits == [(songs[0].id, {"title": "Song 1"}), (songs[1].id, {"title": "Song 2"}), (songs[2].id, {"title": "Song 3"})]
    assert (fix.artist_set, fix.album_set, fix.disc_set, fix.named, fix.track_set, fix.year_set, fix.copies, fix.year, fix.source, fix.sources) == (0, 0, 0, 0, 0, 0, 0, 0, "", [])
    assert fix.suggested is False and fix.folders == ["Late Registration"]
    assert (report.edited_songs, report.unwritable, report.left, report.ask_years, report.ask_found) == (3, 0, [], [], [])
    assert (report.albums_before, report.albums_after, report.one_song_before, report.one_song_after) == (1, 1, 0, 0)  # (no album is joined, or split)
    assert report.summary()["kinds"] == {"artists": 0, "join": 0, "compilation": 0, "years": 0, "titles": 1, "names": 0} and report.summary()["fixes"] == 1


def test_an_album_whose_titles_are_what_they_should_be_has_no_fix() -> None:
    songs = [song("Intro", 1), song("99 Problems", 99), song("7 Rings", 3), song("02 - Not Its Number", 1), song("01 - Number Of A Song With None", 0)]

    assert analyze(songs).fixes == []


def test_a_row_says_the_title_the_song_has_and_the_one_it_will_have() -> None:
    one = song("07 - Rooster", 7, artist="Alice In Chains", album="Dirt")

    (fix,) = titles(analyze([one]))

    assert fix.rows == [{
        "id": one.id, "title": "07 - Rooster", "file": f"{one.id:04d}.mp3", "title_from": "07 - Rooster", "title_to": "Rooster", "artist_from": "Alice In Chains", "artist_to": "Alice In Chains",
        "album_from": "Dirt", "album_to": "Dirt", "disc_to": 0, "track_from": 7, "track_to": 0, "year_from": 0, "year_to": 0, "plays": 0, "also": [], "named_by": "",
    }]
    assert fix.to_dict()["title_set"] == 1 and fix.to_dict()["rows"] == fix.rows and fix.to_dict()["kind"] == "titles" and fix.to_dict()["suggested"] is False


def test_each_album_has_its_own_fix_and_the_bigger_comes_first() -> None:
    small = numbered(2, artist="Beck", album="Odelay")
    big = numbered(4, artist="Kanye West", album="Graduation")
    clean = [song("Intro", 1, artist="Nirvana", album="Nevermind")]

    report = analyze(small + clean + big)

    assert [(fix.kind, fix.artist, fix.album, fix.songs, fix.changed) for fix in report.fixes] == [("titles", "Kanye West", "Graduation", 4, 4), ("titles", "Beck", "Odelay", 2, 2)]
    assert [fix.id for fix in report.fixes] == [0, 1] and report.edited_songs == 6


def test_albums_with_as_many_songs_to_write_are_listed_in_the_order_of_the_letters_of_their_names_whichever_letters_they_are() -> None:
    songs = [*numbered(2, artist="Beck", album="\u00c9xito"), *numbered(2, artist="Beck", album="apple"), *numbered(2, artist="Beck", album="Zebra")]

    expected = ["Zebra", "apple", "\u00c9xito"]  # (one order that is the same on every run, by the letters as they are written: not by how a program would spell an accent in a key)

    assert [fix.album for fix in titles(analyze(songs))] == expected
    assert [fix.album for fix in titles(analyze(list(reversed(songs))))] == expected


def test_the_key_of_a_fix_is_the_album_exactly_as_the_library_files_it_and_no_two_are_alike() -> None:
    songs = [
        *numbered(2, artist="Kanye West", album="Graduation"), *numbered(2, artist="Beck", album="Graduation"),  # (one name, two artists)
        *numbered(2, artist="A|B", album="C"), *numbered(2, artist="A", album="B|C"),  # (what a separator between the two would run together)
        *[song("01 - Hits", 1, artist="Queen", album="Hits"), song("02 - Hits Two", 2, artist="Queen", album="Hits")],
        *[song("01 - Other", 1, artist="Queen", album="HITS"), song("02 - Other Two", 2, artist="Queen", album="HITS")],  # (clash with the other: the library keeps them as two)
    ]

    keys = [fix.key for fix in titles(analyze(songs))]

    assert len(keys) == 6 and len(set(keys)) == 6
    assert all(key.startswith("title|") for key in keys)
    assert analyze(songs).fixes[0].key == analyze(list(reversed(songs))).fixes[0].key  # (the same whatever order the songs come in)


def test_a_song_is_listed_under_the_album_it_will_be_on_once_the_other_fixes_are_written() -> None:
    songs = [song("01 - One", 1, artist="A", album="Hits"), song("02 - Two", 2, artist="A", album="Hits"), song("03 - Three", 3, artist="A feat. B", album="Hits")]

    report = analyze(songs)

    assert [fix.kind for fix in report.fixes] == ["join", "titles"]
    (fix,) = titles(report)
    assert (fix.artist, fix.album, fix.songs, fix.changed) == ("A", "Hits", 3, 3)  # (the three songs are one album once the join is written: one card, not two)
    assert [row["title_to"] for row in fix.rows] == ["One", "Two", "Three"]


def test_a_song_that_a_join_and_a_title_both_write_to_is_one_edit_with_both() -> None:
    songs = [song("01 - One", 1, artist="A", album="Hits"), song("02 - Two", 2, artist="A", album="Hits"), song("03 - Three", 3, artist="A feat. B", album="Hits")]

    report = analyze(songs)

    assert dict(albumfix.merged(report.fixes)) == {songs[0].id: {"title": "One"}, songs[1].id: {"title": "Two"}, songs[2].id: {"album_artist": "A", "title": "Three"}}
    assert report.edited_songs == 3 and albumfix.written_songs(titles(report)) == 3 and albumfix.written_songs([fix for fix in report.fixes if fix.kind == "join"]) == 1
    assert dict(albumfix.merged(titles(report))) == {songs[0].id: {"title": "One"}, songs[1].id: {"title": "Two"}, songs[2].id: {"title": "Three"}}  # (the titles alone write the titles alone)


def test_a_row_says_the_credit_of_the_song_as_the_file_has_it_even_when_the_artists_fix_respells_it() -> None:
    songs = [song("01 - One", 1, artist="Metallica", album="Ride"), song("02 - Two", 2, artist="Metallica", album="Ride"), song("03 - Three", 3, artist="Metallica", album="Ride"),
             song("04 - Four", 4, artist="Metallica\U0001f918", album="Ride")]

    report = analyze(songs)

    assert [fix.kind for fix in report.fixes] == ["artists", "titles"]
    (fix,) = titles(report)
    assert (fix.artist, fix.album, fix.songs, fix.changed) == ("Metallica", "Ride", 4, 4)  # (the album is looked at once the artist is spelled as the others have it: one card of four)
    assert [(row["artist_from"], row["artist_to"]) for row in fix.rows] == [("Metallica", "Metallica")] * 3 + [("Metallica\U0001f918", "Metallica\U0001f918")]  # (this card writes no artist: the other does)
    assert dict(albumfix.merged(report.fixes))[songs[3].id] == {"artist": "Metallica", "title": "Four"}


def test_the_songs_of_an_album_are_listed_in_its_order_by_disc_and_number_whether_the_disc_is_in_its_tag_or_in_its_name() -> None:
    in_names = [
        *[song(f"{n:02d} - Two {n}", n, artist="Pink Floyd", album_artist="Pink Floyd", album="The Wall [Disc 2]") for n in (2, 1)],
        *[song(f"{n:02d} - One {n}", n, artist="Pink Floyd", album_artist="Pink Floyd", album="The Wall [Disc 1]") for n in (2, 1)],
    ]
    in_tags = [
        *[song(f"{n:02d} - Two {n}", n, artist="Pink Floyd", album_artist="Pink Floyd", album="The Wall", disc=2) for n in (2, 1)],
        *[song(f"{n:02d} - One {n}", n, artist="Pink Floyd", album_artist="Pink Floyd", album="The Wall", disc=1) for n in (2, 1)],
    ]

    for songs in (in_names, in_tags):
        (fix,) = titles(analyze(songs))

        assert (fix.album, fix.artist, fix.songs, fix.changed) == ("The Wall", "Pink Floyd", 4, 4)
        assert [row["title_to"] for row in fix.rows] == ["One 1", "One 2", "Two 1", "Two 2"]


def test_a_song_with_no_disc_is_listed_with_the_songs_of_the_first_disc() -> None:
    songs = [song("03 - C", 3, disc=1), song("02 - B", 2), song("01 - A", 1, disc=1), song("01 - Z", 1, disc=2)]

    (fix,) = titles(analyze(songs))

    assert [row["title_to"] for row in fix.rows] == ["A", "B", "C", "Z"]


def test_a_card_lists_every_song_up_to_a_box_set_and_counts_the_rest() -> None:
    assert (SHOWN_TITLES, SHOWN_SONGS, SHOWN_FOLDERS) == (100, 6, 3)  # (a card of titles replaces what is there, so a person sees each song: not the first six)

    for count, shown in ((3, 3), (7, 7), (99, 99), (100, 100), (101, 100), (105, 100)):
        (fix,) = titles(analyze(numbered(count)))

        assert (fix.songs, fix.changed, fix.title_set, len(fix.edits), len(fix.rows)) == (count, count, count, count, shown)
        assert [row["track_from"] for row in fix.rows] == list(range(1, shown + 1))


def test_the_folders_of_a_card_are_the_folders_of_the_songs_it_writes_to_without_repeats() -> None:
    songs = [
        song("01 - A", 1, folder="/m/x/Hits"), song("02 - B", 2, folder="/m/x/Hits"), song("03 - C", 3, folder="/m/y/Hits [2]"), song("04 - D", 4, folder="/m/z/d3"), song("05 - E", 5, folder="/m/w/d4"),
        song("Clean", 6, folder="/m/never/listed"),
    ]

    (fix,) = titles(analyze(songs))

    assert fix.folders == ["Hits", "Hits [2]", "d3"] and len(fix.folders) == SHOWN_FOLDERS


def test_the_fixes_are_the_same_whatever_order_the_songs_come_in() -> None:
    songs = [*numbered(4), *numbered(3, album="Graduation"), *numbered(2, artist="Beck", album="Odelay"), song("Clean", 1, artist="Nirvana", album="Nevermind")]

    forward = analyze(songs)
    backward = analyze(list(reversed(songs)))

    told = lambda report: [(fix.id, fix.key, fix.album, fix.artist, fix.songs, fix.changed, sorted(fix.edits), [row["id"] for row in fix.rows]) for fix in report.fixes]  # noqa: E731
    assert told(forward) == told(backward) and len(forward.fixes) == 3


def test_two_songs_with_the_same_disc_and_number_are_listed_in_the_order_of_their_ids_whatever_order_they_come_in() -> None:
    first, second, third = song("01 - Intro", 1), song("01 - Intro", 1), song("02 - Next", 2)  # (a copy of a song in its folder has the same disc, number and title)

    for songs in ([first, second, third], [second, third, first], [third, second, first], [second, first, third]):
        (fix,) = titles(analyze(songs))

        assert [row["id"] for row in fix.rows] == [first.id, second.id, third.id]


def test_what_is_written_is_what_the_albums_have_and_nothing_is_left_to_fix() -> None:
    songs = [*numbered(4), *numbered(3, album="Graduation"), song("99 Problems", 99), song("01 - 01 - Twice", 1, album="Odelay", artist="Beck")]
    report = analyze(songs)

    written = {song_id: changes for fix in report.fixes for song_id, changes in fix.edits}
    after = [replace(one, **written[one.id]) if one.id in written else one for one in songs]

    assert [one.title for one in after if one.id in written][:4] == ["Song 1", "Song 2", "Song 3", "Song 4"]
    assert [one.title for one in after if one.album == "Odelay"] == ["01 - Twice"]  # (one number is taken out, and what is left says what it says)
    again = analyze([one for one in after if one.album != "Odelay"])
    assert again.fixes == [] and again.unwritable == 0


def test_a_fix_never_writes_what_is_already_there() -> None:
    songs = [*numbered(5), *numbered(2, album="Graduation")]

    for fix in titles(analyze(songs)):
        by_id = {one.id: one for one in songs}
        for song_id, changes in fix.edits:
            assert set(changes) == {"title"} and changes["title"] != by_id[song_id].title and changes["title"]


def test_the_titles_are_listed_after_the_years_and_before_the_albums_that_the_history_names() -> None:
    dirt = [song(f"{n:02d} - Dirt {n}", n, artist="Alice In Chains", album="Dirt", year=1992 if n < 4 else 1970) for n in range(1, 5)]
    lost = song("Lithium", 0, artist="Nirvana", album="Lithium")

    report = analyze([*dirt, lost], {lost.id: Name("Nevermind", 5)}, today=date(2026, 12, 3))

    assert [fix.kind for fix in report.fixes] == ["years", "titles", "names"] and [fix.id for fix in report.fixes] == [0, 1, 2]
    assert [fix.kind for fix in report.fixes] == sorted((fix.kind for fix in report.fixes), key=albumfix.KINDS.index)
    assert albumfix.merged(report.fixes)[0] == (dirt[3].id, {"year": 1992, "title": "Dirt 4"})  # (the song whose year and title are both written: one edit)


# ============================================================================================================================== formats that cannot be written


def test_a_song_whose_format_cannot_be_written_is_told_and_is_not_in_the_fix() -> None:
    songs = [song("01 - One", 1), song("02 - Two", 2, ext="wma"), song("03 - Three", 3, ext="flac"), song("04 - Four", 4, ext="wav")]

    report = analyze(songs)

    (fix,) = titles(report)
    assert [song_id for song_id, _ in fix.edits] == [songs[0].id, songs[2].id]
    assert (fix.songs, fix.changed, fix.title_set, report.unwritable, report.edited_songs) == (4, 2, 2, 2, 2)
    assert [row["title_from"] for row in fix.rows] == ["01 - One", "03 - Three"]


def test_an_album_whose_numbered_songs_cannot_be_written_has_no_card_and_they_are_told() -> None:
    report = analyze([song("01 - One", 1, ext="wma"), song("02 - Two", 2, ext="ape"), song("Three", 3)])

    assert report.fixes == [] and report.unwritable == 2


def test_a_song_that_cannot_be_written_is_told_once_whichever_fixes_would_have_written_to_it() -> None:
    songs = [song("01 - One", 1, artist="A", album="Hits"), song("02 - Two", 2, artist="A", album="Hits"), song("03 - Three", 3, artist="A feat. B", album="Hits", ext="wma")]

    report = analyze(songs)

    assert [fix.kind for fix in report.fixes] == ["titles"] and report.unwritable == 1  # (the join would write to it, and so would the title: it is the same song)
    (fix,) = titles(report)
    assert (fix.songs, fix.changed) == (2, 2)  # (the join cannot write to the song, so it stays under its own artist: it is not on this album as the library will have it)


def test_a_song_that_has_nothing_to_write_is_not_told_to_be_unwritable() -> None:
    report = analyze([song("Intro", 1, ext="wma"), song("99 Problems", 99, ext="wma"), song("01 - Intro", 0, ext="wma")])

    assert report.fixes == [] and report.unwritable == 0


def test_a_song_that_a_person_placed_in_its_album_by_hand_is_not_written_to_and_is_told_as_placed_and_not_as_unwritable() -> None:
    """A song moved to its album in *Mark and fix by hand* is where its person wants it: no fix writes to it (`Song.placed`, which makes it not `writable` too), and the titles are no exception."""
    songs = [song("01 - One", 1), replace(song("02 - Two", 2), writable=False, placed=True), song("03 - Three", 3, ext="wma"), song("04 - Four", 4)]

    report = analyze(songs)

    (fix,) = titles(report)
    assert [song_id for song_id, _ in fix.edits] == [songs[0].id, songs[3].id]
    assert (fix.songs, fix.changed, fix.title_set, report.edited_songs) == (4, 2, 2, 2)
    assert (report.by_hand, report.unwritable) == (1, 1)  # (the one that a person placed, and the one whose format cannot be written: told apart)
    assert [row["title_from"] for row in fix.rows] == ["01 - One", "04 - Four"]


def test_an_album_whose_numbered_songs_were_all_placed_by_hand_has_no_card_and_they_are_told_as_placed() -> None:
    report = analyze([replace(song(f"{n:02d} - Song {n}", n), writable=False, placed=True) for n in (1, 2)])

    assert report.fixes == [] and (report.by_hand, report.unwritable) == (2, 0)


def test_a_placed_song_whose_title_has_nothing_to_write_is_not_told_to_be_placed_by_hand() -> None:
    report = analyze([replace(song("Intro", 1), writable=False, placed=True), replace(song("99 Problems", 99), writable=False, placed=True)])

    assert report.fixes == [] and (report.by_hand, report.unwritable) == (0, 0)

"""Albums that the library holds in pieces: how credits are compared, which songs are one album, what is written to join them (and what is left alone, and why), and what the
albums list will show afterwards. The library's own grouping and real files are in test_albumfix_library.py."""

from __future__ import annotations

import itertools

import pytest

from musictoolkit.ingest import albumfix
from musictoolkit.ingest.albumfix import (
    MIN_COMPILATION, SHARE, SHOWN_FOLDERS, SHOWN_SONGS, SHOWN_SOURCES, VARIOUS, Fix, Report, Song, _artist_of, _commonest, analyze, has_credit, lead, pieces, split_disc,
)
from musictoolkit.ingest.albumnames import Name

_ids = itertools.count(1)


def song(artist: str, album: str, *, title: str | None = None, track: int = 0, disc: int = 0, album_artist: str = "", folder: str = "/music/one", ext: str = "mp3") -> Song:
    number = next(_ids)
    return Song(number, f"{folder}/{number:04d}.{ext}", title if title is not None else f"Song {number}", artist, album_artist, album, track, disc, ext in ("mp3", "flac", "m4a", "ogg", "opus"))


def album_of(artists: list[str], album: str, **kwargs) -> list[Song]:
    return [song(artist, album, track=number, **kwargs) for number, artist in enumerate(artists, start=1)]


def edits_of(report: Report) -> dict[int, dict]:
    return {song_id: changes for fix in report.fixes for song_id, changes in fix.edits}


# ============================================================================================================================== credits


@pytest.mark.parametrize(
    ("credit", "names"),
    [
        ("Kanye West", ("kanyewest",)),
        ("Kanye West, Rihanna", ("kanyewest", "rihanna")),
        ("Kanye West feat. Jamie Foxx", ("kanyewest", "jamiefoxx")),
        ("Kanye West ft Jamie Foxx", ("kanyewest", "jamiefoxx")),
        ("Kanye West featuring Jamie Foxx", ("kanyewest", "jamiefoxx")),
        ("Kanye West (feat. JAY-Z)", ("kanyewest", "jayz")),
        ("Kanye West [with Rihanna]", ("kanyewest", "rihanna")),
        ("Kanye West (Rihanna)", ("kanyewest", "rihanna")),
        ("Kanye West [Rihanna]", ("kanyewest", "rihanna")),
        ("A & B", ("a", "b")),
        ("A and B", ("a", "b")),
        ("A x B", ("a", "b")),
        ("A vs. B", ("a", "b")),
        ("A; B", ("a", "b")),
        ("A / B", ("a", "b")),
        ("A + B", ("a", "b")),
        ("Tyler, The Creator", ("tyler", "thecreator")),
        ("Earth, Wind & Fire", ("earth", "wind", "fire")),
        ("Alexander", ("alexander",)),  # (an x inside a name does not split it)
        ("Panic! at the Disco", ("panicatthedisco",)),
        ("BEYONCÉ", ("beyonce",)),
        ("", ()),
        ("  ,  ", ()),
    ],
)
def test_a_credit_is_the_list_of_the_names_in_it(credit: str, names: tuple[str, ...]) -> None:
    assert pieces(credit) == names


@pytest.mark.parametrize(
    ("credit", "artist", "expected"),
    [
        ("Kanye West", "Kanye West", True),
        ("kanye  west", "KANYE WEST", True),
        ("Kanye West, Rihanna", "Kanye West", True),
        ("Rihanna, Kanye West", "Kanye West", True),
        ("Kanye West feat. JAY-Z", "Kanye West", True),
        ("Jay-Z & Kanye West", "Kanye West", True),
        ("BEYONCÉ, Jay-Z", "beyonce", True),
        ("Kanye", "Kanye West", False),  # (a name that is only part of the artist's)
        ("Kanye West Jr", "Kanye West", False),  # (the artist is not a part of another name)
        ("Kanye Westbrook", "Kanye West", False),
        ("West", "Kanye West", False),
        ("", "Kanye West", False),
        ("Kanye West", "", False),
        ("Simon & Garfunkel", "Simon & Garfunkel", True),
        ("Simon & Garfunkel feat. X", "Simon & Garfunkel", True),
        ("Simon", "Simon & Garfunkel", False),
        ("Garfunkel & Simon", "Simon & Garfunkel", False),  # (the names are in the order they are said)
        ("Simon, Someone, Garfunkel", "Simon & Garfunkel", False),  # (and are next to each other)
    ],
)
def test_a_credit_names_an_artist_when_the_artists_names_are_in_it_whole_and_in_a_row(credit: str, artist: str, expected: bool) -> None:
    assert has_credit(credit, artist) is expected


@pytest.mark.parametrize(
    ("credit", "expected"),
    [
        ("Kanye West feat. Jamie Foxx", "Kanye West"),
        ("Kanye West Feat. Jamie Foxx", "Kanye West"),
        ("Kanye West (feat. JAY-Z)", "Kanye West"),
        ("Kanye West [ft. JAY-Z]", "Kanye West"),
        ("Kanye West ft. Jamie Foxx", "Kanye West"),
        ("Kanye West featuring Jamie Foxx", "Kanye West"),
        ("Kanye West with Jamie Foxx", "Kanye West"),
        ("Kanye West, feat. Jamie Foxx", "Kanye West"),
        ("Kanye West ; feat. Jamie Foxx", "Kanye West"),
        ("Kanye West & feat. Jamie Foxx", "Kanye West"),
        ("Kanye West + feat. Jamie Foxx", "Kanye West"),
        ("Kanye West / feat. Jamie Foxx", "Kanye West"),
        ("Kanye West - feat. Jamie Foxx", "Kanye West"),
        ("  Kanye  West  feat. Jamie Foxx", "Kanye  West"),  # (a credit is made of single spaces before it gets here: the lead is what is before the guests)
        ("Kanye West, Rihanna", "Kanye West, Rihanna"),  # (no guests are said: it is the whole credit)
        ("Kanye West", "Kanye West"),
        ("feat. Jamie Foxx", ""),
        ("With Confidence", ""),
        ("", ""),
    ],
)
def test_the_lead_of_a_credit_is_what_comes_before_its_guests(credit: str, expected: str) -> None:
    assert lead(credit) == expected


@pytest.mark.parametrize(
    ("album", "expected"),
    [
        ("The Wall [Disc 1]", ("The Wall", 1)),
        ("The Wall [Disc 2]", ("The Wall", 2)),
        ("The Wall (Disc 2)", ("The Wall", 2)),
        ("The Wall [disc 02]", ("The Wall", 2)),
        ("The Wall [Disk 2]", ("The Wall", 2)),
        ("The Wall (CD2)", ("The Wall", 2)),
        ("The Wall [CD 2]", ("The Wall", 2)),
        ("The Wall - Disc 2", ("The Wall", 2)),
        ("The Wall – Disc 2", ("The Wall", 2)),
        ("The Wall — Disc 2", ("The Wall", 2)),
        ("The Wall- Disc 2", ("The Wall", 2)),
        ("The Wall–Disc 2", ("The Wall", 2)),
        ("The Wall —CD 2", ("The Wall", 2)),
        ("The Wall, Disc 2", ("The Wall", 2)),
        ("The Wall: CD2", ("The Wall", 2)),
        ("The Wall Disc 2", ("The Wall", 2)),
        ("The Wall CD2", ("The Wall", 2)),
        ("Hits Vol. 2 CD 1", ("Hits Vol. 2", 1)),
        ("The Wall [Disc 10]", ("The Wall", 10)),
        ("  The   Wall  [Disc 1] ", ("The Wall", 1)),
        ("The Wall", ("The Wall", 0)),
        ("Abbey Road (Remastered)", ("Abbey Road (Remastered)", 0)),
        ("Pop Disc", ("Pop Disc", 0)),  # (no number)
        ("The Wall [Disc 1 of 2]", ("The Wall [Disc 1 of 2]", 0)),
        ("Disc 1", ("Disc 1", 0)),  # (an album that is nothing but a disc has no name to keep)
        ("[Disc 1]", ("[Disc 1]", 0)),
        ("The Wall [Disc 0]", ("The Wall [Disc 0]", 0)),
        ("The Wall - Disc 02", ("The Wall", 2)),
        ("The Wall - Disk 2", ("The Wall", 2)),
        ("The Wall Disc 0", ("The Wall Disc 0", 0)),
        ("The Wall Disc 123", ("The Wall Disc 123", 0)),
        ("The Wall [Disc 1", ("The Wall [Disc 1", 0)),  # (a bracket that is not closed)
        ("The Wall (Disc 1) Live", ("The Wall (Disc 1) Live", 0)),  # (the disc is at the end of the name)
        ("The Wall Disc 1 Live", ("The Wall Disc 1 Live", 0)),
        ("The Wall [Disc 123]", ("The Wall [Disc 123]", 0)),
        ("XCD2", ("XCD2", 0)),  # (a disc is told after a space or a bracket)
        ("", ("", 0)),
    ],
)
def test_the_disc_that_an_album_names_is_taken_out_of_its_name(album: str, expected: tuple[str, int]) -> None:
    assert split_disc(album) == expected


def test_of_two_spellings_the_commoner_wins_then_the_one_that_is_not_all_capitals_or_small_letters_then_the_first() -> None:
    assert _commonest(["Graduation", "graduation", "graduation"]) == "graduation"
    assert _commonest(["graduation", "Graduation"]) == "Graduation"
    assert _commonest(["GRADUATION", "Graduation"]) == "Graduation"
    assert _commonest(["Graduation", "graduation", "GRADUATION"]) == "Graduation"
    assert _commonest(["Beta", "Alpha"]) == "Alpha"
    assert _commonest(["Beta"]) == "Beta"
    assert _commonest(["1 abc", "2 Abc"]) == "2 Abc"  # (small letters are not preferred: nor are capitals)
    assert _commonest(["1 ABC", "2 Abc"]) == "2 Abc"


# ============================================================================================================================== the artist of an album


def test_an_artist_is_chosen_when_at_least_seventy_percent_of_the_songs_have_it() -> None:
    assert SHARE == 70
    seven_of_ten = ["A"] * 5 + ["A feat. G"] * 2 + ["B"] * 3
    six_of_ten = ["A"] * 4 + ["A feat. G"] * 2 + ["B"] * 4

    assert _artist_of(seven_of_ten) == "A"
    assert _artist_of(six_of_ten) is None


@pytest.mark.parametrize(
    ("songs", "has", "chosen"),
    [
        (10, 7, "A"), (10, 6, None), (14, 10, "A"), (14, 9, None), (3, 3, "A"), (3, 2, None), (2, 2, "A"), (2, 1, None), (1, 1, None), (20, 14, "A"), (20, 13, None),
        (100, 70, "A"), (100, 69, None),
    ],
)
def test_the_share_is_rounded_up_and_a_lone_song_is_never_enough(songs: int, has: int, chosen: str | None) -> None:
    credits = ["A"] * ((has + 1) // 2) + ["A feat. G"] * (has // 2) + ["B"] * (songs - has)  # (`has` of them name A, some with a guest)

    assert _artist_of(credits) == chosen


def test_of_two_artists_that_are_enough_the_one_on_more_songs_is_chosen() -> None:
    assert _artist_of(["A, B"] * 4 + ["A"]) == "A"  # (A is on five songs, "A, B" on four)


def test_the_artist_can_be_one_the_songs_only_have_before_their_guests() -> None:
    assert _artist_of(["A feat. B"] * 5 + ["A feat. C"] * 5) == "A"
    assert _artist_of(["A (with B)", "A (with C)", "A ft. D"]) == "A"


def test_an_artist_that_is_only_part_of_other_names_is_not_one() -> None:
    assert _artist_of(["Kanye West"] * 5 + ["Kanye West Jr"] * 5) is None


def test_of_the_artists_that_are_enough_the_one_on_most_songs_then_the_one_that_is_exactly_the_credit_then_the_shorter_wins() -> None:
    assert _artist_of(["A"] * 3 + ["A, B"] * 3 + ["B"] * 1) == "A"  # (A is on six, B on four)
    assert _artist_of(["A feat. B"] * 4) == "A feat. B"  # (A and "A feat. B" are on four: the credit that is there is chosen)
    assert _artist_of(["Sleeping With Sirens"] * 3) == "Sleeping With Sirens"  # (not "Sleeping")
    assert _artist_of(["Simon & Garfunkel"] * 3) == "Simon & Garfunkel"


def test_various_artists_and_the_unknown_are_not_artists() -> None:
    assert _artist_of(["Various Artists"] * 5) is None
    assert _artist_of(["Various"] * 5) is None
    assert _artist_of(["VA"] * 5) is None
    assert _artist_of(["Unknown Artist"] * 5) is None
    assert _artist_of(["Unknown"] * 5) is None
    assert _artist_of(["???"] * 5) == "???"  # (a name that is all symbols is a name)
    assert _artist_of([]) is None


# ============================================================================================================================== guests split an album


def test_an_album_whose_songs_name_their_guests_is_one_album_again_by_giving_each_the_album_artist() -> None:
    songs = album_of(["Kanye West", "Kanye West", "Kanye West", "Kanye West feat. Jamie Foxx", "Kanye West, Adam Levine"], "Late Registration")

    report = analyze(songs)

    assert len(report.fixes) == 1
    fix = report.fixes[0]
    assert (fix.kind, fix.album, fix.artist, fix.songs, fix.changed) == ("join", "Late Registration", "Kanye West", 5, 2)
    assert (fix.artist_set, fix.album_set, fix.disc_set, fix.named) == (2, 0, 0, 0)
    assert fix.edits == [(songs[3].id, {"album_artist": "Kanye West"}), (songs[4].id, {"album_artist": "Kanye West"})]
    assert dict(fix.sources) == {"Kanye West feat. Jamie Foxx": 1, "Kanye West, Adam Levine": 1}
    assert (report.albums_before, report.one_song_before, report.albums_after, report.one_song_after) == (3, 2, 1, 0)
    assert report.left == []


def test_the_songs_that_already_have_the_artist_are_not_written_to() -> None:
    songs = album_of(["Kanye West"] * 3, "Graduation", album_artist="Kanye West") + [song("Kanye West feat. Lupe", "Graduation", track=4)]

    fix = analyze(songs).fixes[0]

    assert [song_id for song_id, _ in fix.edits] == [songs[3].id]


def test_an_album_artist_that_is_only_spelt_another_way_is_made_the_same() -> None:
    songs = album_of(["Kanye West"] * 4, "Graduation", album_artist="Kanye West") + [song("Kanye West", "Graduation", track=5, album_artist="KANYE WEST ")]

    report = analyze(songs)

    assert edits_of(report) == {songs[4].id: {"album_artist": "Kanye West"}}
    assert (report.albums_before, report.albums_after) == (2, 1)


def test_the_artist_is_the_credit_of_the_songs_and_not_what_a_guest_made_it_into() -> None:
    songs = album_of(["Jay-Z", "Jay-Z", "Jay-Z", "Jay-Z feat. Alicia Keys"], "The Blueprint 3")

    assert analyze(songs).fixes[0].artist == "Jay-Z"


def test_a_song_whose_credits_name_the_artist_in_its_middle_is_given_the_artist() -> None:
    songs = album_of(["Kanye West"] * 4, "Late Registration") + [song("Jamie Foxx, Kanye West & Twista", "Late Registration", track=5)]

    assert edits_of(analyze(songs)) == {songs[4].id: {"album_artist": "Kanye West"}}


def test_an_album_that_the_library_already_has_as_one_is_left_alone() -> None:
    songs = album_of(["Kanye West", "Kanye West feat. Lupe", "Kanye West, Rihanna"], "Graduation", album_artist="Kanye West")

    report = analyze(songs)

    assert report.fixes == [] and report.left == []
    assert (report.albums_before, report.albums_after) == (1, 1)


# ============================================================================================================================== spellings and editions


def test_the_spellings_of_an_album_name_are_made_the_commonest_one() -> None:
    songs = album_of(["Kanye West"] * 5, "Graduation", album_artist="Kanye West") + [
        song("Kanye West", "GRADUATION", track=6, album_artist="Kanye West"), song("Kanye West", "graduation ", track=7, album_artist="Kanye West"),
    ]

    report = analyze(songs)

    assert edits_of(report) == {songs[5].id: {"album": "Graduation"}, songs[6].id: {"album": "Graduation"}}
    fix = report.fixes[0]
    assert (fix.album_set, fix.artist_set, fix.changed, fix.songs) == (2, 0, 2, 7)
    assert fix.sources == []  # (no credit is replaced: only the spelling of the name)
    assert (report.albums_before, report.albums_after) == (3, 1)


def test_accents_spaces_and_punctuation_do_not_make_another_album() -> None:
    songs = album_of(["Björk"] * 3, "Homogénic", album_artist="Björk") + [song("Björk", "Homogenic ", track=4, album_artist="Björk")]

    assert edits_of(analyze(songs)) == {songs[3].id: {"album": "Homogénic"}}


def test_another_edition_is_another_album() -> None:
    songs = album_of(["Kanye West"] * 5, "Graduation", album_artist="Kanye West") + album_of(["Kanye West"] * 3, "Graduation (Deluxe)", album_artist="Kanye West")

    report = analyze(songs)

    assert report.fixes == [] and (report.albums_before, report.albums_after) == (2, 2)


def test_an_album_with_other_words_is_another_album() -> None:
    songs = album_of(["Queen"] * 3, "Greatest Hits", album_artist="Queen") + album_of(["Queen"] * 3, "Greatest Hits II", album_artist="Queen")

    assert analyze(songs).fixes == []


def test_songs_with_no_album_are_never_joined_to_anything() -> None:
    songs = [song("A", ""), song("B", ""), song("C", "   "), song("A", "")]

    report = analyze(songs)

    assert report.fixes == [] and report.left == []


def test_a_song_that_is_alone_in_its_album_is_left_alone() -> None:
    assert analyze([song("A", "Only One")]).fixes == []


def test_nothing_is_proposed_for_no_songs() -> None:
    report = analyze([])

    assert (report.songs, report.fixes, report.left) == (0, [], []) and (report.albums_before, report.albums_after) == (0, 0)


# ============================================================================================================================== songs that do not belong


def test_a_song_whose_credit_does_not_name_the_artist_is_left_alone_even_with_another_spelling_of_the_album() -> None:
    queen = album_of(["Queen"] * 5 + ["Queen & David Bowie"] * 2, "Greatest Hits", folder="/music/queen")
    abba = [song("ABBA", "greatest hits", track=number, folder="/music/abba") for number in (1, 2, 3)]

    report = analyze(queen + abba)

    assert edits_of(report) == {queen[5].id: {"album_artist": "Queen"}, queen[6].id: {"album_artist": "Queen"}}
    assert report.fixes[0].songs == 10  # (the album that the name makes is all ten, the three are in it but not written to)


def test_the_share_decides_whether_songs_are_one_album_when_they_are_spread_over_many_folders() -> None:
    def spread(artists: list[str]) -> list[Song]:
        return [song(artist, "Greatest Hits", track=number, folder=f"/music/f{number}") for number, artist in enumerate(artists, start=1)]

    assert analyze(spread(["A"] * 5 + ["A feat. G"] * 2 + ["B"] * 3)).fixes[0].artist == "A"
    assert analyze(spread(["A"] * 4 + ["A feat. G"] * 2 + ["B"] * 4)).fixes == []


# ============================================================================================================================== numbers that clash


def test_two_songs_with_one_disc_and_track_number_mean_more_than_one_album_so_nothing_is_joined() -> None:
    songs = [song("A", "Hits", track=1), song("A feat. B", "Hits", track=2), song("A", "Hits", track=3), song("A, C", "Hits", track=1)]

    report = analyze(songs)

    assert report.fixes == []
    assert len(report.left) == 1
    assert report.left[0].album == "Hits" and report.left[0].songs == 4
    assert report.left[0].why == "two of the songs have the same disc and track number and are not the same song, so this may be two albums with one name"


def test_the_same_song_twice_is_a_copy_and_not_a_clash_so_the_album_is_joined_with_its_copies() -> None:
    songs = [song("A", "Hits", title=f"Tune {n}", track=n) for n in (1, 2, 3)] + [song("A feat. B", "Hits", title="Tune 2", track=2), song("A", "Hits", title="TUNE 3!", track=3)]

    report = analyze(songs)

    assert report.left == [] and len(report.fixes) == 1
    fix = report.fixes[0]
    assert (fix.album, fix.artist, fix.songs, fix.changed, fix.copies) == ("Hits", "A", 5, 1, 2), "the album is joined, and two songs are told to be copies"
    assert fix.to_dict()["copies"] == 2


def test_two_different_songs_with_one_number_are_still_a_clash_though_a_copy_is_there_too() -> None:
    songs = [song("A", "Hits", title="One", track=1), song("A feat. B", "Hits", title="Other", track=1), song("A", "Hits", title="One", track=1), song("A", "Hits", title="Two", track=2)]

    report = analyze(songs)

    assert report.fixes == [] and len(report.left) == 1 and "are not the same song" in report.left[0].why


def test_three_different_songs_with_one_number_are_a_clash_too() -> None:
    songs = [song("A", "Hits", title=title, track=1) for title in ("One", "Other", "Another")] + [song("A feat. B", "Hits", title="Two", track=2)]

    report = analyze(songs)

    assert report.fixes == [] and len(report.left) == 1 and "are not the same song" in report.left[0].why


def test_the_copies_of_an_album_are_told_only_by_a_fix_that_joins_it() -> None:
    owned = [song("A", "Hits", title=f"Tune {n}", track=n, album_artist="A") for n in (1, 2, 3)] + [song("A", "Hits", title="Tune 2", track=2, album_artist="A")]
    weak = song("A", "Single", title="Single")

    report = analyze(owned + [weak], {weak.id: Name("Hits", 3)})

    assert [(fix.kind, fix.copies) for fix in report.fixes] == [("names", 0)], "the fix names a song; it does not join the copies, so it does not tell them"


def test_two_songs_that_have_no_title_and_one_number_may_be_one_song_or_two_and_clash() -> None:
    songs = [song("A", "Hits", title="", track=1), song("A feat. B", "Hits", title="", track=1), song("A", "Hits", title="Two", track=2)]

    report = analyze(songs)

    assert report.fixes == [] and len(report.left) == 1


def test_a_copy_on_another_disc_or_with_another_number_is_no_copy() -> None:
    songs = [song("A", "Hits", title="Tune", track=1, disc=1), song("A feat. B", "Hits", title="Tune", track=1, disc=2), song("A", "Hits", title="Tune", track=2, disc=1)]

    report = analyze(songs)

    assert len(report.fixes) == 1 and report.fixes[0].copies == 0


def test_an_album_that_was_downloaded_twice_into_two_folders_is_one_album_with_a_copy_of_each_song() -> None:
    first = [song("A", "Hits", title=f"Tune {n}", track=n, folder="/music/Hits") for n in (1, 2, 3)]
    second = [song("A feat. B", "Hits", title=f"Tune {n}", track=n, folder="/music/Hits (1)") for n in (1, 2, 3)]

    report = analyze(first + second)

    assert report.left == [] and len(report.fixes) == 1
    assert (report.fixes[0].changed, report.fixes[0].copies) == (3, 3)


def test_the_same_numbers_on_different_discs_are_not_a_clash() -> None:
    songs = [song("A", "Hits", track=1, disc=1), song("A feat. B", "Hits", track=1, disc=2), song("A", "Hits", track=2, disc=1), song("A, C", "Hits", track=2, disc=2)]

    report = analyze(songs)

    assert len(report.fixes) == 1 and report.left == []


def test_a_song_with_no_disc_is_on_the_first_disc() -> None:
    songs = [song("A", "Hits", track=1, disc=0), song("A feat. B", "Hits", track=1, disc=1), song("A", "Hits", track=2)]

    assert analyze(songs).fixes == [] and len(analyze(songs).left) == 1


def test_songs_with_no_track_number_do_not_clash() -> None:
    songs = [song("A", "Hits"), song("A feat. B", "Hits"), song("A, C", "Hits"), song("A", "Hits")]

    assert len(analyze(songs).fixes) == 1


def test_an_album_that_clashes_but_is_one_album_already_is_not_told() -> None:
    songs = [song("A", "Hits", track=1, album_artist="A"), song("A", "Hits", track=1, album_artist="A")]

    report = analyze(songs)

    assert report.fixes == [] and report.left == []


# ============================================================================================================================== compilations


def test_songs_of_one_folder_with_one_album_and_no_artist_in_common_are_a_compilation() -> None:
    songs = [song(artist, "Now 54", track=number, folder="/music/now") for number, artist in enumerate(["Ed Sheeran", "Adele", "Dua Lipa", "Drake"], start=1)]

    report = analyze(songs)

    assert len(report.fixes) == 1
    fix = report.fixes[0]
    assert (fix.kind, fix.album, fix.artist, fix.songs, fix.changed, fix.artist_set) == ("compilation", "Now 54", VARIOUS, 4, 4, 4)
    assert all(changes == {"album_artist": VARIOUS} for _, changes in fix.edits)
    assert (report.albums_before, report.one_song_before, report.albums_after, report.one_song_after) == (4, 4, 1, 0)


def test_it_takes_at_least_three_songs_to_be_a_compilation_and_the_two_that_are_fewer_are_told() -> None:
    assert MIN_COMPILATION == 3
    two = [song("A", "Now 54", track=1), song("B", "Now 54", track=2)]
    three = [song("A", "Now 54", track=1), song("B", "Now 54", track=2), song("C", "Now 54", track=3)]

    report = analyze(two)

    assert report.fixes == [] and [(left.album, left.songs) for left in report.left] == [("Now 54", 2)]
    assert report.left[0].why == "fewer than 3 songs of this folder have this name and no artist is on enough of them, so they may be more than one album"
    assert len(analyze(three).fixes) == 1


def test_songs_of_another_folder_are_not_made_part_of_a_compilation() -> None:
    here = [song(artist, "Hits", track=number, folder="/music/here") for number, artist in enumerate(["A", "B", "C"], start=1)]
    there = [song("D", "Hits", track=1, folder="/music/there"), song("E", "Hits", track=2, folder="/music/there")]

    report = analyze(here + there)

    assert {song_id for song_id in edits_of(report)} == {s.id for s in here}
    assert [left.songs for left in report.left] == [2]


def test_each_folder_that_has_an_artist_in_common_is_the_album_of_that_artist() -> None:
    queen = album_of(["Queen"] * 4 + ["Queen feat. X"], "Greatest Hits", folder="/music/queen")
    abba = album_of(["ABBA"] * 4 + ["ABBA, Y"], "Greatest Hits", folder="/music/abba")

    report = analyze(queen + abba)

    assert sorted((fix.artist, fix.changed) for fix in report.fixes) == [("ABBA", 1), ("Queen", 1)]
    assert edits_of(report) == {queen[4].id: {"album_artist": "Queen"}, abba[4].id: {"album_artist": "ABBA"}}


def test_two_folders_that_would_each_be_the_compilation_of_one_name_are_checked_against_each_other() -> None:
    first = [song(artist, "Soundtrack", track=number, folder="/music/cd1") for number, artist in enumerate(["A", "B", "C"], start=1)]
    second = [song(artist, "Soundtrack", track=number, folder="/music/cd2") for number, artist in enumerate(["D", "E", "F"], start=1)]
    later = [song(artist, "Soundtrack", track=number, folder="/music/cd2") for number, artist in enumerate(["D", "E", "F"], start=4)]

    clash = analyze(first + second)
    fine = analyze(first + later)

    assert clash.fixes == [] and len(clash.left) == 2
    assert len(fine.fixes) == 2 and {fix.artist for fix in fine.fixes} == {VARIOUS}
    assert len({fix.key for fix in fine.fixes}) == 2  # (told apart by their folders)


def test_a_compilation_that_already_has_various_artists_on_some_songs_is_written_on_the_rest_only() -> None:
    songs = [song("A", "Now 54", track=1, album_artist=VARIOUS), song("B", "Now 54", track=2, album_artist=VARIOUS), song("C", "Now 54", track=3), song("D", "Now 54", track=4, album_artist="VA")]

    report = analyze(songs)

    assert edits_of(report) == {songs[2].id: {"album_artist": VARIOUS}, songs[3].id: {"album_artist": VARIOUS}}
    assert (report.albums_after, report.one_song_after) == (1, 0)


def test_the_numbers_of_a_compilation_must_not_clash() -> None:
    songs = [song("A", "Now 54", track=1), song("B", "Now 54", track=2), song("C", "Now 54", track=2)]

    report = analyze(songs)

    assert report.fixes == [] and "same disc and track number" in report.left[0].why


# ============================================================================================================================== discs in the name


def test_the_discs_of_one_album_are_one_album_with_a_disc_number_each() -> None:
    songs = [
        song("Pink Floyd", "The Wall [Disc 1]", track=1, album_artist="Pink Floyd"), song("Pink Floyd", "The Wall [Disc 1]", track=2, album_artist="Pink Floyd"),
        song("Pink Floyd", "The Wall [Disc 2]", track=1, album_artist="Pink Floyd"), song("Pink Floyd", "The Wall [Disc 2]", track=2, album_artist="Pink Floyd"),
    ]

    report = analyze(songs)

    assert edits_of(report) == {
        songs[0].id: {"album": "The Wall", "disc_number": 1}, songs[1].id: {"album": "The Wall", "disc_number": 1},
        songs[2].id: {"album": "The Wall", "disc_number": 2}, songs[3].id: {"album": "The Wall", "disc_number": 2},
    }
    fix = report.fixes[0]
    assert (fix.kind, fix.album, fix.album_set, fix.disc_set, fix.artist_set) == ("join", "The Wall", 4, 4, 0)
    assert (report.albums_before, report.albums_after) == (2, 1)


def test_a_disc_number_that_a_song_has_is_kept() -> None:
    songs = [
        song("Pink Floyd", "The Wall [Disc 1]", track=1, disc=1, album_artist="Pink Floyd"), song("Pink Floyd", "The Wall [Disc 2]", track=1, disc=2, album_artist="Pink Floyd"),
        song("Pink Floyd", "The Wall [Disc 2]", track=2, disc=1, album_artist="Pink Floyd"),
    ]

    edits = edits_of(analyze(songs))

    assert edits[songs[0].id] == {"album": "The Wall"} and edits[songs[1].id] == {"album": "The Wall"} and edits[songs[2].id] == {"album": "The Wall"}


def test_a_disc_that_is_named_is_part_of_the_numbers_that_must_not_clash() -> None:
    songs = [song("A", "Hits [Disc 1]", track=1, album_artist="A"), song("A", "Hits [Disc 1]", track=1, album_artist="A"), song("A", "Hits [Disc 2]", track=1, album_artist="A")]

    report = analyze(songs)

    assert report.fixes == [] and "same disc and track number" in report.left[0].why


def test_an_album_whose_discs_are_all_in_its_name_the_same_way_is_one_album_and_left_alone() -> None:
    songs = album_of(["Pink Floyd"] * 3, "The Wall [Disc 1]", album_artist="Pink Floyd")

    report = analyze(songs)

    assert report.fixes == [] and (report.albums_before, report.albums_after) == (1, 1)


def test_a_disc_in_the_name_joins_the_album_that_has_no_disc_in_its_name() -> None:
    songs = album_of(["Pink Floyd"] * 2, "The Wall", album_artist="Pink Floyd") + [song("Pink Floyd", "The Wall [Disc 2]", track=1, album_artist="Pink Floyd")]

    assert edits_of(analyze(songs)) == {songs[2].id: {"album": "The Wall", "disc_number": 2}}


# ============================================================================================================================== formats that cannot be written


def test_a_song_whose_format_cannot_be_written_is_not_written_and_the_album_stays_in_two_pieces() -> None:
    songs = album_of(["A", "A", "A"], "Hits") + [song("A feat. B", "Hits", track=4, ext="wma"), song("A feat. C", "Hits", track=5)]

    report = analyze(songs)

    assert edits_of(report) == {songs[4].id: {"album_artist": "A"}}
    assert report.unwritable == 1
    assert (report.albums_before, report.albums_after) == (3, 2)


def test_a_fix_that_would_only_have_unwritable_songs_is_not_one() -> None:
    songs = album_of(["A", "A", "A"], "Hits") + [song("A feat. B", "Hits", track=4, ext="wma")]

    report = analyze(songs)

    assert report.fixes == [] and report.unwritable == 1


# ============================================================================================================================== names from the history


def test_a_song_named_by_the_history_is_given_that_album_and_joins_the_albums_songs() -> None:
    owned = album_of(["Dead Kennedys"] * 3, "Give Me Convenience or Give Me Death", album_artist="Dead Kennedys")
    weak = song("Dead Kennedys", "Life Sentence", title="Life Sentence", track=1)

    report = analyze(owned + [weak], {weak.id: Name("Give Me Convenience or Give Me Death", 4)})

    assert edits_of(report) == {weak.id: {"album": "Give Me Convenience or Give Me Death"}}
    fix = report.fixes[0]
    assert (fix.kind, fix.named, fix.album_set, fix.artist_set, fix.songs, fix.changed) == ("names", 1, 0, 0, 4, 1)
    assert (report.albums_before, report.one_song_before, report.albums_after, report.one_song_after) == (2, 1, 1, 0)
    assert report.named_songs == 1


def test_the_track_number_of_a_song_named_by_the_history_is_that_of_its_single_and_does_not_clash() -> None:
    owned = album_of(["Dead Kennedys"] * 3, "Give Me Convenience or Give Me Death", album_artist="Dead Kennedys")
    weak = song("Dead Kennedys", "Life Sentence", title="Life Sentence", track=1)  # (the first song of the single, as the album's first song is)

    report = analyze(owned + [weak], {weak.id: Name("Give Me Convenience or Give Me Death", 4)})

    assert len(report.fixes) == 1 and report.left == []


def test_a_song_named_by_the_history_whose_credit_has_the_guests_is_given_the_album_artist_too() -> None:
    owned = album_of(["Dead Kennedys"] * 3, "Give Me Convenience or Give Me Death", album_artist="Dead Kennedys")
    weak = song("Dead Kennedys feat. Someone", "Life Sentence", title="Life Sentence")

    report = analyze(owned + [weak], {weak.id: Name("Give Me Convenience or Give Me Death", 4)})

    assert edits_of(report) == {weak.id: {"album": "Give Me Convenience or Give Me Death", "album_artist": "Dead Kennedys"}}
    fix = report.fixes[0]
    assert (fix.kind, fix.named, fix.artist_set) == ("join", 1, 1)


def test_a_song_named_by_the_history_that_no_other_song_has_is_an_album_of_one() -> None:
    weak = song("JPEGMAFIA", "Life Sentence", title="Life Sentence")

    report = analyze([weak], {weak.id: Name("LP!", 2)})

    fix = report.fixes[0]
    assert (fix.kind, fix.album, fix.artist, fix.songs, fix.changed, fix.named) == ("names", "LP!", "", 1, 1, 1)
    assert fix.edits == [(weak.id, {"album": "LP!"})]
    assert (report.albums_before, report.albums_after, report.one_song_after) == (1, 1, 1)


def test_songs_named_by_the_history_with_one_album_become_that_album() -> None:
    weak = [song("Dead Kennedys", "", title=f"Song {n}", track=n) for n in (1, 2, 3)]

    report = analyze(weak, {s.id: Name("Plastic Surgery Disasters", 3) for s in weak})

    assert [(fix.kind, fix.songs, fix.changed, fix.named) for fix in report.fixes] == [("names", 3, 3, 3)]
    assert (report.albums_before, report.albums_after) == (1, 1)  # (all three had no album: one "Unknown Album" of the artist, now it has the name)


def test_the_library_spelling_of_an_album_is_kept_over_the_one_of_the_history() -> None:
    owned = album_of(["Dead Kennedys"] * 3, "Give Me Convenience Or Give Me Death", album_artist="Dead Kennedys")
    weak = song("Dead Kennedys", "Life Sentence", title="Life Sentence")

    report = analyze(owned + [weak], {weak.id: Name("Give Me Convenience or Give Me Death", 4)})

    assert edits_of(report) == {weak.id: {"album": "Give Me Convenience Or Give Me Death"}}


def test_a_song_named_by_the_history_is_named_even_when_the_other_songs_of_the_album_clash_in_numbers() -> None:
    twice = [song("A", "Hits", track=1, album_artist="A"), song("A", "Hits", track=1, album_artist="A")]
    weak = song("A", "Single", title="Single")

    report = analyze(twice + [weak], {weak.id: Name("Hits", 3)})

    assert edits_of(report) == {weak.id: {"album": "Hits"}}


def test_a_song_named_by_the_history_is_not_written_to_when_its_format_cannot_be() -> None:
    weak = song("A", "Single", title="Single", ext="wma")

    report = analyze([weak], {weak.id: Name("Hits", 3)})

    assert report.fixes == [] and report.unwritable == 1


def test_the_songs_the_history_names_are_in_the_rows_with_the_plays_and_the_other_albums() -> None:
    weak = song("JPEGMAFIA", "Life Sentence", title="Life Sentence", track=1)

    row = analyze([weak], {weak.id: Name("LP!", 2, (("Greatest Hits", 9),))}).fixes[0].rows[0]

    assert row == {
        "id": weak.id, "title": "Life Sentence", "file": f"{weak.id:04d}.mp3", "title_from": "Life Sentence", "title_to": "Life Sentence", "artist_from": "JPEGMAFIA", "artist_to": "JPEGMAFIA",
        "album_from": "Life Sentence", "album_to": "LP!", "disc_to": 0, "track_from": 1, "track_to": 0, "year_from": 0, "year_to": 0, "plays": 2, "also": [{"album": "Greatest Hits", "plays": 9}],
        "named_by": "history",
    }


# ============================================================================================================================== what is told


def test_a_fix_lists_the_first_songs_in_the_order_of_the_album_and_how_many_there_are() -> None:
    assert (SHOWN_SONGS, SHOWN_SOURCES, SHOWN_FOLDERS) == (6, 6, 3)
    songs = [song("Artist", "Hits", title=f"T{n}", track=n) for n in range(1, 3)] + [song(f"Artist feat. G{n}", "Hits", title=f"T{n + 2}", track=n + 2) for n in range(1, 11)]
    songs.reverse()

    fix = analyze(songs).fixes[0]

    assert fix.songs == 12 and len(fix.edits) == fix.changed == 10 and len(fix.rows) == SHOWN_SONGS  # (the two that need nothing are not listed)
    assert [row["title"] for row in fix.rows] == ["T3", "T4", "T5", "T6", "T7", "T8"]
    assert len(fix.sources) == SHOWN_SOURCES
    assert fix.rows[0]["artist_from"] == "Artist feat. G1" and fix.rows[0]["artist_to"] == "Artist"


def test_a_row_says_what_the_song_has_and_what_it_will_have() -> None:
    songs = album_of(["Pink Floyd"] * 2, "The Wall", album_artist="Pink Floyd") + [song("Pink Floyd feat. X", "the wall [Disc 2]", title="Hey You", track=1, ext="flac")]

    row = analyze(songs).fixes[0].rows[0]

    assert row == {
        "id": songs[2].id, "title": "Hey You", "file": f"{songs[2].id:04d}.flac", "title_from": "Hey You", "title_to": "Hey You", "artist_from": "Pink Floyd feat. X", "artist_to": "Pink Floyd",
        "album_from": "the wall [Disc 2]", "album_to": "The Wall", "disc_to": 2, "track_from": 1, "track_to": 0, "year_from": 0, "year_to": 0, "plays": 0, "also": [], "named_by": "",
    }


def test_a_song_with_no_title_is_told_by_its_file_name() -> None:
    songs = album_of(["A", "A", "A"], "Hits") + [song("A feat. B", "Hits", title="", track=4)]

    row = analyze(songs).fixes[0].rows[0]

    assert row["title"] == f"{songs[3].id:04d}.mp3"


def test_the_folders_of_an_album_are_told_by_name_without_repeats() -> None:
    songs = [song("A", "Hits", track=1, folder="/m/A/Hits"), song("A", "Hits", track=2, folder="/m/A/Hits"), song("A feat. B", "Hits", track=3, folder="/m/A/Hits [2]"),
             song("A feat. C", "Hits", track=4, folder="/m/other/disc3"), song("A feat. D", "Hits", track=5, folder="/m/other/disc4")]

    assert analyze(songs).fixes[0].folders == ["Hits", "Hits [2]", "disc3"]


def test_the_fixes_are_in_the_order_of_their_kind_then_the_most_songs_written_and_are_numbered_from_zero() -> None:
    compilation = [song(a, "Now 54", track=n, folder="/m/now") for n, a in enumerate(["A", "B", "C"], start=1)]
    small = album_of(["Zed"] * 3 + ["Zed feat. Y"], "Small")
    big = album_of(["Yes"] * 3 + ["Yes feat. A", "Yes feat. B", "Yes feat. C"], "Big")
    weak = song("Nirvana", "Lithium", title="Lithium")

    report = analyze(compilation + small + big + [weak], {weak.id: Name("Nevermind", 5)})

    assert [(fix.kind, fix.album) for fix in report.fixes] == [("join", "Big"), ("join", "Small"), ("compilation", "Now 54"), ("names", "Nevermind")]
    assert [fix.id for fix in report.fixes] == [0, 1, 2, 3]
    assert len({fix.key for fix in report.fixes}) == 4


def test_the_report_tells_its_figures_and_the_kinds() -> None:
    songs = album_of(["A"] * 3 + ["A feat. B"], "Hits")

    summary = analyze(songs).summary()

    assert summary == {
        "songs": 4, "albums_before": 2, "albums_after": 1, "one_song_before": 1, "one_song_after": 0, "unwritable": 0, "by_hand": 0, "fixes": 1, "edited_songs": 1, "named_songs": 0,
        "left": 0, "years_to_ask": 0, "found_to_ask": 0, "kinds": {"artists": 0, "join": 1, "compilation": 0, "years": 0, "titles": 0, "names": 0},
    }


def test_a_fix_and_what_is_left_are_told_as_plain_dictionaries() -> None:
    songs = album_of(["A"] * 3 + ["A feat. B"], "Hits")
    report = analyze(songs)

    told = report.fixes[0].to_dict()

    assert told == {
        "id": 0, "album": "Hits", "artist": "A", "kind": "join", "songs": 4, "changed": 1, "artist_set": 1, "album_set": 0, "disc_set": 0, "named": 0, "folders": ["one"],
        "rows": report.fixes[0].rows, "sources": [{"credit": "A feat. B", "songs": 1}], "copies": 0, "year": 0, "year_set": 0, "source": "", "track_set": 0, "title_set": 0,
        "suggested": False,
    }
    assert albumfix.Left("Hits", 2, "why").to_dict() == {"album": "Hits", "songs": 2, "why": "why"}
    assert isinstance(report.fixes[0], Fix)


def test_the_albums_left_alone_are_told_the_biggest_first() -> None:
    small = [song("A", "Small", track=1), song("A feat. B", "Small", track=1)]
    big = [song("A", "Big", track=1), song("A feat. B", "Big", track=1), song("A", "Big", track=2)]

    report = analyze(small + big)

    assert [(left.album, left.songs) for left in report.left] == [("Big", 3), ("Small", 2)]


def test_a_report_is_the_same_whatever_order_the_songs_come_in() -> None:
    songs = album_of(["A"] * 3 + ["A feat. B", "A, C"], "Hits") + [song(a, "Now", track=n, folder="/m/now") for n, a in enumerate(["X", "Y", "Z"], start=1)]

    forward = analyze(songs)
    backward = analyze(list(reversed(songs)))

    assert [(f.kind, f.album, f.artist, sorted(f.edits)) for f in forward.fixes] == [(f.kind, f.album, f.artist, sorted(f.edits)) for f in backward.fixes]
    assert forward.summary() == backward.summary()


# ============================================================================================================================== what was added after the mutation checks


def test_songs_that_have_no_track_number_come_last_in_the_order_of_their_titles_whatever_the_capitals() -> None:
    songs = [song(f"A feat. G{n}", "Hits", title=title, track=track, disc=disc) for n, (title, track, disc) in enumerate(
        [("Zebra", 0, 0), ("apple", 0, 0), ("Banana", 0, 0), ("Two on two", 2, 2), ("One on one", 1, 1), ("Two on one", 2, 1), ("One on two", 1, 2), ("No disc", 3, 0)], start=1)]
    songs += [song("A", "Hits", title="Home", track=7, album_artist="A"), song("A", "Hits", title="Home again", track=8, album_artist="A")]

    rows = analyze(songs).fixes[0].rows

    assert [row["title"] for row in rows] == ["One on one", "Two on one", "No disc", "One on two", "Two on two", "apple"]
    wide = analyze(songs).fixes[0]
    assert wide.changed == 8 and len(wide.edits) == 8


def test_songs_with_the_same_title_and_no_number_are_listed_in_the_order_they_were_added() -> None:
    songs = [song(f"A feat. G{n}", "Hits", title="Same") for n in range(1, 5)] + [song("A", "Hits", title="Other", album_artist="A")]
    ids = [s.id for s in songs[:4]]

    fix = analyze(songs[::-1]).fixes[0]

    assert [row["id"] for row in fix.rows] == ids


def test_a_folder_that_has_no_artist_in_common_and_is_too_small_says_so_when_other_folders_of_the_name_clash() -> None:
    first = [song(artist, "Soundtrack", track=number, folder="/music/cd1") for number, artist in enumerate(["A", "B", "C"], start=1)]
    second = [song(artist, "Soundtrack", track=number, folder="/music/cd2") for number, artist in enumerate(["D", "E", "F"], start=1)]
    small = [song("G", "Soundtrack", track=9, folder="/music/small"), song("H", "Soundtrack", track=8, folder="/music/small")]

    report = analyze(first + second + small)

    assert report.fixes == []
    assert sorted((left.songs, left.why.split(",")[0]) for left in report.left) == [
        (2, "fewer than 3 songs of this folder have this name and no artist is on enough of them"), (3, "two of the songs have the same disc and track number and are not the same song"),
        (3, "two of the songs have the same disc and track number and are not the same song"),
    ]


def test_the_albums_the_library_makes_of_songs_with_no_artist_and_no_album_are_those_it_calls_unknown() -> None:
    songs = [song("Unknown Artist", "Mix"), song("", "Mix"), song("A", "Unknown Album"), song("A", ""), song("B", "")]

    report = analyze(songs)

    assert (report.albums_before, report.one_song_before) == (3, 1)  # (Unknown Artist / Mix, A / Unknown Album, B / Unknown Album)


def test_of_two_artists_that_are_on_as_many_songs_the_first_in_the_alphabet_is_chosen() -> None:
    assert _artist_of(["Alpha, Beta", "Alpha, Beta", "Beta", "Alpha"]) == "Alpha"
    assert _artist_of(["Beta, Alpha", "Beta, Alpha", "Alpha", "Beta"]) == "Alpha"


def test_the_name_that_the_history_gives_is_made_of_single_spaces() -> None:
    weak = song("JPEGMAFIA", "Life Sentence", title="Life Sentence")

    fix = analyze([weak], {weak.id: Name("  LP!   Two ", 1)}).fixes[0]

    assert fix.album == "LP! Two" and fix.edits == [(weak.id, {"album": "LP! Two"})]


def test_a_song_named_by_the_history_keeps_the_disc_it_has() -> None:
    owned = album_of(["Dead Kennedys"] * 3, "Frankenchrist", album_artist="Dead Kennedys")
    weak = song("Dead Kennedys", "Life Sentence", title="Life Sentence", disc=2, track=1)

    report = analyze(owned + [weak], {weak.id: Name("Frankenchrist", 2)})

    assert edits_of(report) == {weak.id: {"album": "Frankenchrist"}}


def test_an_album_that_is_left_alone_counts_the_songs_that_may_be_its_own_and_not_the_others() -> None:
    songs = [song("A", "Hits", track=1), song("A feat. B", "Hits", track=1), song("A", "Hits", track=2), song("A, C", "Hits", track=3), song("Someone Else", "Hits", track=1)]

    report = analyze(songs)

    assert [(left.album, left.songs) for left in report.left] == [("Hits", 4)]


def test_the_albums_left_alone_with_as_many_songs_are_told_in_the_order_of_their_names() -> None:
    def clashing(name: str) -> list[Song]:
        return [song("A", name, track=1), song("A feat. B", name, track=1)]

    report = analyze(clashing("zeta") + clashing("alpha") + clashing("Beta"))

    assert [left.album for left in report.left] == ["alpha", "Beta", "zeta"]  # (capitals do not put a name first)


def test_the_albums_that_are_fixed_with_as_many_songs_are_told_in_the_order_of_their_names() -> None:
    songs = [song(artist, name, track=number) for name in ("zeta", "Alpha", "beta") for number, artist in enumerate(["A", "A", "A feat. B"], start=1)]

    report = analyze(songs)

    assert [fix.album for fix in report.fixes] == ["Alpha", "beta", "zeta"]


def test_a_song_named_by_the_history_in_an_album_whose_other_songs_clash_is_named_and_the_fix_has_no_artist() -> None:
    twice = [song("A", "Hits", track=1, album_artist="A"), song("A", "Hits", track=1, album_artist="A")]
    weak = song("A", "Single", title="Single")

    fix = analyze(twice + [weak], {weak.id: Name("Hits", 3)}).fixes[0]

    assert (fix.kind, fix.artist, fix.songs, fix.changed) == ("names", "", 3, 1)


def test_the_credits_that_are_told_have_their_spaces_made_single() -> None:
    songs = album_of(["A"] * 3, "Hits") + [song("A  feat.   B", "Hits", track=4)]

    fix = analyze(songs).fixes[0]

    assert fix.sources == [("A feat. B", 1)] and fix.rows[0]["artist_from"] == "A  feat.   B"


def test_the_library_keeps_its_spelling_of_an_album_even_when_the_history_names_more_songs_than_the_library_has() -> None:
    owned = [song("Dead Kennedys", "Give Me Convenience Or Give Me Death", track=1, album_artist="Dead Kennedys")]
    weak = [song("Dead Kennedys", f"Song {n}", title=f"Song {n}", track=n) for n in (2, 3)]

    report = analyze(owned + weak, {s.id: Name("Give Me Convenience or Give Me Death", 4) for s in weak})

    assert {changes["album"] for _, changes in report.fixes[0].edits} == {"Give Me Convenience Or Give Me Death"}


def test_a_folder_with_too_few_songs_of_its_own_is_not_taken_for_a_compilation_that_the_other_folder_could_clash_with() -> None:
    clean = [song(artist, "Soundtrack", track=number, folder="/music/cd1") for number, artist in enumerate(["A", "B", "C"], start=1)]
    mostly_named = [song("D", "Soundtrack", track=1, folder="/music/cd2"), song("E", "Single E", title="Single E", folder="/music/cd2"), song("F", "Single F", title="Single F", folder="/music/cd2")]
    names = {mostly_named[1].id: Name("Soundtrack", 2), mostly_named[2].id: Name("Soundtrack", 2)}

    report = analyze(clean + mostly_named, names)

    compilations = [fix for fix in report.fixes if fix.kind == "compilation"]
    assert [(fix.album, fix.changed) for fix in compilations] == [("Soundtrack", 3)] and all(len(fix.edits) == 3 for fix in compilations)


def test_songs_of_a_folder_most_of_which_have_no_track_number_are_not_an_album_but_single_songs() -> None:
    unnumbered = [song(artist, "Singles", folder="/music/singles") for artist in ["A", "B", "C", "D"]]
    one_numbered = [song("A", "Singles", track=1, folder="/music/singles"), song("B", "Singles", folder="/music/singles"), song("C", "Singles", folder="/music/singles")]

    for songs in (unnumbered, one_numbered):
        report = analyze(songs)

        assert report.fixes == []
        assert [left.why for left in report.left] == ["most of the songs have no track number, so this may be a folder of single songs and not one album"]


def test_two_thirds_of_the_songs_with_a_track_number_are_enough_for_a_compilation() -> None:
    def folder(numbers: list[int]) -> list[Song]:
        return [song(artist, "Now 54", track=number, folder="/music/now") for artist, number in zip("ABCDEF", numbers)]

    assert len(analyze(folder([1, 2, 0])).fixes) == 1  # (two of three)
    assert len(analyze(folder([1, 2, 3, 4, 0, 0])).fixes) == 1  # (four of six)
    assert analyze(folder([1, 2, 3, 0, 0, 0])).fixes == []  # (three of six)
    assert analyze(folder([1, 0, 0])).fixes == []  # (one of three)


def test_the_track_numbers_of_the_songs_the_history_names_do_not_make_a_folder_of_single_songs_an_album() -> None:
    singles = [song(artist, "Singles", folder="/music/singles") for artist in ["A", "B", "C"]]
    named = [song(artist, f"{artist} single", title=f"{artist} single", track=1, folder="/music/singles") for artist in ["D", "E"]]

    report = analyze(singles + named, {s.id: Name("Singles", 2) for s in named})

    assert [fix.kind for fix in report.fixes] == ["names"]  # (the two are given the name; nothing is made of the three)
    assert [left.why for left in report.left] == ["most of the songs have no track number, so this may be a folder of single songs and not one album"]

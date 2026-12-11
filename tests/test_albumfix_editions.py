"""A re-release in the name of an album is not part of it: "Dirt" and "Dirt (2022 Remaster)" are one album (the "join" kind of Fix albums writes the name most songs use to the rest). An edition
with more songs is an album of its own: "Dirt (Deluxe Edition)" is not joined to "Dirt", and the songs that they share are on both (the album page says so)."""

from __future__ import annotations

import pytest

from musictoolkit.ingest import albumfix
from musictoolkit.ingest.albumfix import analyze
from tests.test_albumfix_artists import edits_of, only, song

BAND = "Alice In Chains"


def album(name: str, count: int, *, first: int = 1, artist: str = BAND, folder: str = "/music/one") -> list:
    """`count` songs of one album with their own titles and the track numbers `first` and on."""
    return [song(artist, name, track=first + number, title=f"{name}: song {first + number}", folder=folder) for number in range(count)]


# ============================================================================================================================== what is one album


def test_the_same_album_with_and_without_an_edition_in_its_name_is_one_album() -> None:
    plain, remastered = album("Dirt", 3), album("Dirt (2022 Remaster)", 2, first=4)

    report = analyze([*plain, *remastered])

    (fix,) = report.fixes
    assert (fix.kind, fix.album, fix.songs, fix.changed, fix.album_set, fix.artist_set) == ("join", "Dirt", 5, 2, 2, 0)
    assert edits_of(report) == {one.id: {"album": "Dirt"} for one in remastered}
    assert (report.albums_before, report.albums_after) == (2, 1)
    assert [row["album_to"] for row in fix.rows] == ["Dirt", "Dirt"] and [row["album_from"] for row in fix.rows] == ["Dirt (2022 Remaster)"] * 2


@pytest.mark.parametrize(
    "edition",
    [
        " (Remastered)", " (Remaster)", " (2022 Remaster)", " (Remastered 2011)", " [Remastered]", " - Remastered", " - 2022 Remaster", " (Digital Remaster)", " (Mono)", " (Stereo)",
        " (Explicit)", " (Clean)", " – Remastered", " (REMASTERED)", " (Standard Edition)", " (Reissue)", " - 2022 - Remaster", " [Mono Version]",
    ],
)
def test_every_way_of_naming_a_re_release_is_the_same_album(edition: str) -> None:
    songs = [*album("Dirt", 3), *album(f"Dirt{edition}", 1, first=4)]

    report = analyze(songs)

    assert [(fix.kind, fix.album) for fix in report.fixes] == [("join", "Dirt")]
    assert edits_of(report) == {songs[3].id: {"album": "Dirt"}}


@pytest.mark.parametrize(
    "edition",
    [
        " (Deluxe)", " (Deluxe Edition)", " [Deluxe Version]", " (Expanded Edition)", " (Anniversary Edition)", " (30th Anniversary Edition)", " (Bonus Track Version)", " (Special Edition)",
        " (Legacy Edition)", " (Collector's Edition)", " - Deluxe", " (Platinum Edition)", " (Deluxe Remastered Edition)",
    ],
)
def test_an_edition_with_more_songs_is_an_album_of_its_own_and_is_not_joined_to_the_plain_one(edition: str) -> None:
    songs = [*album("Dirt", 3), *album(f"Dirt{edition}", 3)]

    report = analyze(songs)

    assert report.fixes == [] and report.left == []
    assert (report.albums_before, report.albums_after) == (2, 2)


def test_the_songs_of_a_deluxe_edition_that_are_spelt_two_ways_are_one_album_and_the_plain_one_is_left_as_it_is() -> None:
    songs = [*album("Dirt", 3), *album("Dirt (Deluxe Edition)", 2, first=1), *album("Dirt [Deluxe]", 1, first=3)]

    report = analyze(songs)

    (fix,) = report.fixes
    assert (fix.kind, fix.album, fix.songs, fix.changed) == ("join", "Dirt (Deluxe Edition)", 3, 1)  # (the spelling that most of its songs use)
    assert edits_of(report) == {songs[-1].id: {"album": "Dirt (Deluxe Edition)"}}


def test_a_deluxe_edition_that_says_it_is_remastered_too_is_the_same_deluxe_edition() -> None:
    songs = [*album("Dirt (Deluxe Edition)", 3), *album("Dirt (Deluxe Remastered Edition)", 1, first=4)]

    report = analyze(songs)

    (fix,) = report.fixes
    assert (fix.kind, fix.album) == ("join", "Dirt (Deluxe Edition)") and edits_of(report) == {songs[3].id: {"album": "Dirt (Deluxe Edition)"}}


def test_a_deluxe_edition_and_a_super_deluxe_edition_are_two_albums() -> None:
    songs = [*album("Dirt (Deluxe Edition)", 3), *album("Dirt (Super Deluxe Edition)", 3)]

    assert analyze(songs).fixes == []


@pytest.mark.parametrize(
    "other",
    [" (Live)", " (Demo)", " (Acoustic)", " (Unplugged)", " II", " Remixes", " Live at the Moore", " (Instrumental)", " (Rarities)", ": The Sessions", " (Original Soundtrack)"],
)
def test_an_album_with_something_else_after_its_name_is_another_album(other: str) -> None:
    songs = [*album("Dirt", 3), *album(f"Dirt{other}", 3)]

    report = analyze(songs)

    assert report.fixes == [] and report.left == []
    assert (report.albums_before, report.albums_after) == (2, 2)


def test_the_edition_is_taken_out_of_the_name_of_an_album_that_has_a_disc_too() -> None:
    first, second = album("Dirt [Disc 1]", 3), album("Dirt (2022 Remaster) [Disc 2]", 2, first=1)

    report = analyze([*first, *second])

    (fix,) = report.fixes
    assert fix.album == "Dirt" and (fix.album_set, fix.disc_set) == (5, 5)  # (the name of every song changes, and the disc is in the name of every song and in the number of none)
    assert edits_of(report)[first[0].id] == {"album": "Dirt", "disc_number": 1}
    assert edits_of(report)[second[0].id] == {"album": "Dirt", "disc_number": 2}


# ============================================================================================================================== which name


def test_the_name_most_songs_have_is_the_one_written() -> None:
    songs = [*album("Dirt (Remastered)", 3), *album("Dirt", 1, first=4)]

    report = analyze(songs)

    assert only(report, "join")[0].album == "Dirt (Remastered)"
    assert edits_of(report) == {songs[3].id: {"album": "Dirt (Remastered)"}}


def test_of_as_many_songs_each_the_name_without_an_edition_is_the_one_written() -> None:
    songs = [*album("Dirt (2022 Remaster)", 2), *album("Dirt", 2, first=3), *album("Dirt - Remastered", 2, first=5)]

    report = analyze(songs)

    assert only(report, "join")[0].album == "Dirt"  # (the first of them in the alphabet, and a name that ends where the edition begins comes first)
    assert len(edits_of(report)) == 4


def test_the_fix_of_a_deluxe_edition_has_a_key_of_its_own() -> None:
    plain = only(analyze([*album("Dirt", 3), *album("Dirt (Remastered)", 1, first=4)]), "join")[0].key
    deluxe = only(analyze([*album("Dirt (Deluxe)", 3), *album("Dirt [Deluxe Edition]", 1, first=4)]), "join")[0].key

    assert plain != deluxe and plain.startswith("dirt|") and deluxe.startswith("dirtdeluxe|")


def test_the_key_of_the_fix_is_the_album_and_not_the_spelling_that_wins() -> None:
    more_plain = [*album("Dirt", 3), *album("Dirt (Remastered)", 1, first=4)]
    more_marked = [*album("Dirt (Remastered)", 3), *album("Dirt", 1, first=4)]

    assert only(analyze(more_plain), "join")[0].key == only(analyze(more_marked), "join")[0].key


# ============================================================================================================================== what is left alone


def test_two_re_releases_that_number_their_songs_differently_are_left_alone_and_told() -> None:
    standard = [song(BAND, "Dirt", track=number, title=f"Standard {number}") for number in range(1, 4)]
    remastered = [song(BAND, "Dirt (2011 Remaster)", track=number, title=f"Other {number}") for number in range(1, 4)]

    report = analyze([*standard, *remastered])

    assert report.fixes == []
    assert [(left.album, left.songs) for left in report.left] == [("Dirt", 6)] and "same disc and track number" in report.left[0].why


def test_a_deluxe_edition_that_numbers_its_songs_differently_is_not_a_clash_because_it_is_another_album() -> None:
    standard = [song(BAND, "Dirt", track=number, title=f"Standard {number}") for number in range(1, 4)]
    deluxe = [song(BAND, "Dirt (Deluxe)", track=number, title=f"Deluxe {number}") for number in range(1, 4)]

    report = analyze([*standard, *deluxe])

    assert report.fixes == [] and report.left == [] and (report.albums_before, report.albums_after) == (2, 2)


def test_two_whole_editions_are_joined_with_their_copies_and_the_copies_are_told() -> None:
    plain = [song(BAND, "Dirt", track=number, title=f"Song {number}") for number in range(1, 4)]
    remastered = [song(BAND, "Dirt (2022 Remaster)", track=number, title=f"Song {number}") for number in range(1, 4)]

    report = analyze([*plain, *remastered])

    (fix,) = report.fixes
    assert (fix.album, fix.songs, fix.changed, fix.copies) == ("Dirt", 6, 3, 3)
    assert edits_of(report) == {one.id: {"album": "Dirt"} for one in remastered}


def test_the_albums_of_two_artists_that_have_one_name_but_for_the_edition_are_not_joined() -> None:
    mine = album("Greatest Hits", 3, artist=BAND, folder="/music/a")
    theirs = album("Greatest Hits (Remastered)", 3, artist="Pearl Jam", folder="/music/b")

    assert analyze([*mine, *theirs]).fixes == []


def test_an_album_that_is_an_edition_and_nothing_else_keeps_its_name() -> None:
    songs = [song(BAND, "(Deluxe Edition)", track=number, title=f"Song {number}") for number in range(1, 4)]

    assert analyze(songs).fixes == []
    assert analyze(songs).albums_before == 1


def test_two_albums_that_are_each_an_edition_and_nothing_else_are_two_albums() -> None:
    songs = [*[song(BAND, "(Deluxe Edition)", track=number, title=f"Song {number}") for number in (1, 2)], *[song(BAND, "(Remastered)", track=number, title=f"Other {number}") for number in (3, 4)]]

    report = analyze(songs)

    assert report.fixes == [] and report.left == [] and (report.albums_before, report.albums_after) == (2, 2)  # (a name that is only an edition has nothing else to be one album by)


def test_an_album_written_one_way_has_nothing_to_write_whatever_its_name_says() -> None:
    assert analyze(album("Dirt (2022 Remaster)", 4)).fixes == []


# ============================================================================================================================== with the other kinds


def test_the_artist_is_written_where_the_edition_is_and_the_albums_are_looked_at_as_they_will_be() -> None:
    songs = [*album("Dirt", 3), *[song("Alice In Chains\U0001f918", "Dirt (2022 Remaster)", track=4, title="Hunted")]]

    report = analyze(songs)

    assert [fix.kind for fix in report.fixes] == ["artists", "join"]  # (the artist is one spelling first, and then the albums are one)
    assert [dict(fix.edits) for fix in report.fixes] == [{songs[3].id: {"artist": "Alice In Chains"}}, {songs[3].id: {"album": "Dirt"}}]
    assert (report.albums_before, report.albums_after) == (2, 1)
    assert report.edited_songs == 1 and sum(fix.changed for fix in report.fixes) == 2  # (one song, written twice over: its artist and its album)


def test_what_is_written_is_what_the_library_files_the_songs_under_and_nothing_is_left_to_fix() -> None:
    songs = [*album("Dirt", 2), *album("Dirt (2022 Remaster)", 2, first=3), *album("Facelift (Remastered)", 2, folder="/music/two"), *album("Facelift", 1, first=3, folder="/music/two")]
    written = edits_of(analyze(songs))

    after = [song_with(one, written.get(one.id, {})) for one in songs]

    assert analyze(after).fixes == []


def song_with(one, changes: dict):
    from dataclasses import replace  # noqa: PLC0415

    return replace(one, **{"album": changes["album"]} if "album" in changes else {})


def test_the_same_fixes_are_found_in_whatever_order_the_songs_come() -> None:
    songs = [*album("Dirt", 2), *album("Dirt (2022 Remaster)", 2, first=3), *album("Dirt (Deluxe)", 1, first=5)]

    first = analyze(songs)
    second = analyze(list(reversed(songs)))

    assert [(fix.key, fix.album, sorted(fix.edits)) for fix in first.fixes] == [(fix.key, fix.album, sorted(fix.edits)) for fix in second.fixes]
    assert albumfix.KINDS == ("artists", "join", "compilation", "years", "numbered", "names")


def test_a_song_that_two_fixes_write_to_is_one_song() -> None:
    songs = [
        *album("Dirt", 3), song("Alice In Chains\U0001f918", "Dirt (2022 Remaster)", track=4, title="Hunted"), song("ALICE IN CHAINS", "Dirt (Mono)", track=5, title="Rooster"),
        *[song("Pearl Jam", "Ten", track=number, title=f"Ten {number}", folder="/music/ten") for number in (1, 2)],
        song("Pearl Jam\U0001f918", "Ten (Remastered)", track=3, title="Ten 3", folder="/music/ten"),
    ]

    report = analyze(songs)

    assert [fix.kind for fix in report.fixes] == ["artists", "artists", "join", "join"]
    assert report.edited_songs == 3 and sum(fix.changed for fix in report.fixes) == 6
    assert albumfix.written_songs(report.fixes) == 3 and albumfix.written_songs([report.fixes[0], report.fixes[2]]) == 2 and albumfix.written_songs([report.fixes[0], report.fixes[3]]) == 3
    assert albumfix.written_songs([]) == 0


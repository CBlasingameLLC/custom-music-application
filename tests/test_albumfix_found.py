"""Songs that MusicBrainz names an album for (ingest/albumfix.py with the albums of ingest/realalbum.py): what is written besides the album (the number of the song on it, its disc, the year the
album came out), when it is not, and what says that it is a suggestion. The albums that the history names are in test_albumfix.py."""

from __future__ import annotations

from dataclasses import replace

import pytest

from musictoolkit.ingest import albumfix, realalbum
from musictoolkit.ingest.albumfix import Fix, analyze, edits_for
from musictoolkit.ingest.albumnames import Name
from tests.test_albumfix import album_of, edits_of, song

BRAIN = "musicbrainz"


def named(album: str = "LP!", *, year: int = 0, track: int = 0, disc: int = 0, source: str = BRAIN) -> Name:
    return Name(album, 0, (), source, year, track, disc)


def yearcache_asked():
    from musictoolkit.ingest import years as yearsmod

    return yearsmod.Asked(1992)


def lost(artist: str = "JPEGMAFIA", **changes):
    return replace(song(artist, "Life Sentence", title="Life Sentence", track=1), **changes)


# ============================================================================================================================== what is written


def test_a_song_that_musicbrainz_names_is_given_the_album_the_number_on_it_and_the_year() -> None:
    weak = lost()

    report = analyze([weak], {weak.id: named(year=2018, track=7, disc=1)})

    assert edits_of(report) == {weak.id: {"album": "LP!", "track_number": 7, "year": 2018}}  # (the first disc is what a song with no disc is on: nothing to say)
    (fix,) = report.fixes
    assert (fix.kind, fix.source, fix.suggested, fix.named, fix.track_set, fix.year, fix.year_set, fix.disc_set) == ("names", BRAIN, True, 1, 1, 2018, 1, 0)
    (row,) = fix.rows
    assert (row["album_from"], row["album_to"], row["track_from"], row["track_to"], row["disc_to"], row["year_from"], row["year_to"], row["named_by"], row["plays"]) == (
        "Life Sentence", "LP!", 1, 7, 0, 0, 2018, BRAIN, 0
    )


@pytest.mark.parametrize(("has", "says", "written"), [(0, 2, 2), (1, 2, 2), (2, 2, None), (3, 2, 2), (0, 1, None), (0, 0, None), (2, 1, None), (2, 0, None)])
def test_the_disc_is_written_when_the_album_has_the_song_on_a_disc_after_the_first_that_it_is_not_on(has: int, says: int, written: int | None) -> None:
    weak = lost(disc=has)

    changes = edits_of(analyze([weak], {weak.id: named(disc=says)}))[weak.id]

    assert changes.get("disc_number") == written
    assert analyze([weak], {weak.id: named(disc=says)}).fixes[0].disc_set == (0 if written is None else 1)


@pytest.mark.parametrize(("has", "says", "written"), [(1, 7, 7), (7, 7, None), (0, 7, 7), (1, 0, None), (0, 0, None)])
def test_the_number_of_the_song_is_written_when_the_album_says_one_that_the_song_does_not_have(has: int, says: int, written: int | None) -> None:
    weak = lost(track=has)

    changes = edits_of(analyze([weak], {weak.id: named(track=says)}))[weak.id]

    assert changes.get("track_number") == written


@pytest.mark.parametrize(("has", "written"), [(0, 2018), (1970, 2018), (1850, 2018), (2005, None), (2018, None), (1993, None)])
def test_the_year_is_written_when_the_song_has_none_or_one_that_cannot_be_right_and_never_over_one_that_can(has: int, written: int | None) -> None:
    weak = lost(year=has)

    changes = edits_of(analyze([weak], {weak.id: named(year=2018)}))[weak.id]

    assert changes.get("year") == written


def test_a_card_says_the_year_most_of_its_songs_are_given_and_counts_them_all() -> None:
    songs = [lost("A"), lost("A"), lost("A")]

    report = analyze(songs, {songs[0].id: named(year=2001), songs[1].id: named(year=2001), songs[2].id: named(year=2002)})

    (fix,) = report.fixes
    assert (fix.year, fix.year_set, fix.changed) == (2001, 3, 3)


def test_an_album_that_has_no_year_gives_the_song_none() -> None:
    weak = lost(year=1970)

    assert "year" not in edits_of(analyze([weak], {weak.id: named(year=0)}))[weak.id]


@pytest.mark.parametrize("source", ["history", ""])
def test_only_a_name_from_musicbrainz_gives_the_number_and_the_year(source: str) -> None:
    weak = lost()

    changes = edits_of(analyze([weak], {weak.id: named(year=1999, track=3, source=source)}))[weak.id]

    assert changes == {"album": "LP!"}


def test_a_song_named_by_musicbrainz_joins_the_songs_that_the_library_has_of_the_album() -> None:
    owned = album_of(["Kanye West"] * 3, "Late Registration", album_artist="Kanye West")
    weak = lost("Kanye West feat. Jamie Foxx")

    report = analyze(owned + [weak], {weak.id: named("Late Registration", year=2005, track=5, disc=1)})

    assert edits_of(report) == {weak.id: {"album": "Late Registration", "album_artist": "Kanye West", "track_number": 5, "year": 2005}}
    (fix,) = report.fixes
    assert (fix.kind, fix.suggested, fix.named, fix.songs, fix.changed) == ("join", True, 1, 4, 1)  # (a join, with a suggestion in it)


def test_the_year_of_an_album_that_musicbrainz_gives_is_the_year_its_songs_will_have_so_it_is_not_asked_for_again() -> None:
    weak = lost(year=1970)

    report = analyze([weak], {weak.id: named(year=2018)})

    assert report.ask_years == [] and [fix.kind for fix in report.fixes] == ["names"]


def test_a_song_that_no_name_has_a_year_for_leaves_the_album_to_be_asked_for_its_year() -> None:
    weak = lost(year=1970)

    report = analyze([weak], {weak.id: named(year=0)})

    assert report.ask_years == [("JPEGMAFIA", "LP!")]


# ============================================================================================================================== one year for an album


def album_with_years(years: list[int], name: str = "Dookie", artist: str = "Green Day") -> list:
    return [replace(song(artist, name, title=f"{name} {number}", track=number, album_artist=artist), year=year) for number, year in enumerate(years, start=1)]


def single(title: str, artist: str = "Green Day") -> object:
    return replace(song(artist, title, title=title, track=1), year=1970)


def test_the_songs_that_musicbrainz_names_for_an_album_take_the_year_that_the_other_songs_of_it_say() -> None:
    album = album_with_years([1994] * 6)
    first, second = single("Basket Case"), single("Burnout")

    report = analyze([*album, first, second], {first.id: named("Dookie", year=1995, track=5), second.id: named("Dookie", year=2025, track=9)})

    assert (edits_of(report)[first.id]["year"], edits_of(report)[second.id]["year"]) == (1994, 1994)  # (not the year of the release each song was found on)
    (fix,) = report.fixes
    assert (fix.year, fix.year_set) == (1994, 2)


def test_the_songs_that_musicbrainz_names_for_an_album_whose_other_songs_have_no_year_that_can_be_right_take_the_first_year_it_says() -> None:
    album = album_with_years([1970] * 4)
    singles = [single("A Song"), single("B Song"), single("C Song")]

    report = analyze([*album, *singles], {one.id: named("Dookie", year=year, track=number) for number, (one, year) in enumerate(zip(singles, (1995, 1994, 2025)), start=1)})

    assert {edits_of(report)[one.id]["year"] for one in singles} == {1994}  # (the album came out when its first song did)


def test_a_year_that_the_history_names_is_not_the_year_of_the_album() -> None:
    album = album_with_years([1970] * 3)
    by_history, by_brain = single("Basket Case"), single("Burnout")

    report = analyze([*album, by_history, by_brain], {by_history.id: named("Dookie", year=1990, track=5, source="history"), by_brain.id: named("Dookie", year=2001, track=9)})

    assert edits_of(report)[by_brain.id]["year"] == 2001 and "year" not in edits_of(report)[by_history.id]  # (what MusicBrainz says is what the album came out as)


def test_each_song_that_musicbrainz_names_has_its_own_year_when_the_other_songs_of_the_album_do_not_agree() -> None:
    album = album_with_years([1990, 1990, 2000, 2000])  # (a collection: each song has the year of its own)
    first, second = single("Old Song"), single("New Song")

    report = analyze([*album, first, second], {first.id: named("Dookie", year=1985, track=5), second.id: named("Dookie", year=2005, track=6)})

    assert (edits_of(report)[first.id]["year"], edits_of(report)[second.id]["year"]) == (1985, 2005)


def test_a_song_that_musicbrainz_names_alone_has_the_year_musicbrainz_says() -> None:
    lone = single("Only Song")

    report = analyze([lone], {lone.id: named("Some Album", year=2003, track=2)})

    assert edits_of(report)[lone.id]["year"] == 2003


def test_the_year_that_the_songs_of_the_album_say_is_not_asked_of_a_year_that_cannot_be_right() -> None:
    album = album_with_years([1970, 1970, 1994, 1994, 1994])  # (the 1970 are what a program writes when it does not know)
    lone = single("Basket Case")

    report = analyze([*album, lone], {lone.id: named("Dookie", year=1995, track=5)})

    assert edits_of(report)[lone.id]["year"] == 1994


def test_a_song_whose_year_can_be_right_keeps_it_whatever_the_album_says() -> None:
    album = album_with_years([1994] * 5)
    kept = replace(single("Basket Case"), year=2001)

    report = analyze([*album, kept], {kept.id: named("Dookie", year=1995, track=5)})

    assert "year" not in edits_of(report)[kept.id]


# ============================================================================================================================== what is a suggestion


def test_a_card_is_a_suggestion_when_a_song_of_it_is_named_by_musicbrainz_and_not_when_the_history_names_it_or_the_card_is_one_of_years() -> None:
    by_brain, by_history = lost("A"), lost("B")
    both = [lost("C"), lost("C")]

    report = analyze(
        [by_brain, by_history, *both],
        {by_brain.id: named("One"), by_history.id: named("Two", source="history"), both[0].id: named("Three"), both[1].id: named("Three", source="history")},
    )

    cards = {fix.album: (fix.source, fix.suggested) for fix in report.fixes}
    assert cards == {"One": (BRAIN, True), "Two": ("history", False), "Three": ("both", True)}


def test_a_card_of_the_years_is_not_a_suggestion_whatever_gives_the_year() -> None:
    songs = album_of(["A"] * 3, "Dirt", album_artist="A")
    songs = [replace(one, year=1970) for one in songs]

    report = analyze(songs, years={("a", "dirt"): yearcache_asked()})

    years = [fix for fix in report.fixes if fix.kind == "years"]
    assert [(fix.source, fix.suggested) for fix in years] == [("musicbrainz", False)]


def test_a_card_that_is_asked_to_be_told_says_whether_it_is_a_suggestion() -> None:
    weak = lost()

    told = analyze([weak], {weak.id: named(year=2018, track=7)}).fixes[0].to_dict()

    assert told["suggested"] is True and told["source"] == BRAIN and told["track_set"] == 1 and told["year"] == 2018


# ============================================================================================================================== what is asked for, and what is only a song's own edits


def test_the_songs_that_have_lost_their_album_are_told_to_be_asked_about_once_each_and_not_when_the_history_or_musicbrainz_has_named_them() -> None:
    known, unknown, by_history = lost("A"), lost("B"), lost("C")
    held = {realalbum.keys("A", "Life Sentence"): realalbum.Asked([{"id": "r", "ms": 0, "credit": "A", "releases": [
        {"id": "x", "album": "Known LP", "by": "", "date": "2001-01-01", "kind": "album", "other": [], "disc": 1, "track": 2}]}])}

    report = analyze([known, unknown, by_history], {by_history.id: named("From Spotify", source="history")}, found=held)

    assert report.ask_found == [("B", "Life Sentence")]
    assert report.summary()["found_to_ask"] == 1
    assert {fix.album: fix.source for fix in report.fixes} == {"Known LP": BRAIN, "From Spotify": "history"}
    assert edits_of(report)[known.id] == {"album": "Known LP", "track_number": 2, "year": 2001}


def test_the_history_comes_before_what_musicbrainz_says() -> None:
    weak = lost()
    held = {realalbum.keys("JPEGMAFIA", "Life Sentence"): realalbum.Asked([{"id": "r", "ms": 0, "credit": "JPEGMAFIA", "releases": [
        {"id": "x", "album": "Database LP", "by": "", "date": "2001", "kind": "album", "other": [], "disc": 1, "track": 2}]}])}

    report = analyze([weak], {weak.id: Name("Spotify LP", 5)}, found=held)

    assert [(fix.album, fix.source) for fix in report.fixes] == [("Spotify LP", "history")] and report.ask_found == []


def fix_of(*edits: tuple[int, dict]) -> Fix:
    return Fix(key=str(edits), album="A", artist="", kind="names", songs=len(edits), changed=len(edits), artist_set=0, album_set=0, disc_set=0, named=0, sources=[], folders=[], rows=[], edits=list(edits))


def test_the_edits_of_some_songs_are_what_the_fixes_write_to_those_songs_merged_and_to_no_other() -> None:
    first = fix_of((1, {"album": "A"}), (2, {"album": "A", "year": 2001}))
    second = fix_of((2, {"track_number": 3}), (3, {"album": "B"}))

    assert edits_for([first, second], {2}) == [(2, {"album": "A", "year": 2001, "track_number": 3})]
    assert edits_for([first, second], {1, 3}) == [(1, {"album": "A"}), (3, {"album": "B"})]
    assert edits_for([first, second], set()) == [] and edits_for([], {1}) == []
    assert albumfix.merged([first, second]) == [(1, {"album": "A"}), (2, {"album": "A", "year": 2001, "track_number": 3}), (3, {"album": "B"})]

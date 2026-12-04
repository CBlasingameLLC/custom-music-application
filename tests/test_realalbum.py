"""The real album of a song that has lost its own, from MusicBrainz (ingest/realalbum.py): which recordings are the song, which release is its album, and the answers kept."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import pytest
from musicbrainzngs import mbxml

from musictoolkit.db.connection import connect
from musictoolkit.ingest import realalbum
from musictoolkit.ingest.albumfix import Song
from musictoolkit.ingest.albumnames import Name

LAST = 2027


@pytest.fixture
def conn(tmp_path: Path):
    connection = connect(tmp_path / "library.db")
    yield connection
    connection.close()


def release(title: str = "First Light", date: str = "1993-04-06", *, status: str = "Official", kind: str = "Album", other: tuple[str, ...] = (), by: str = "", id: str = "", disc: int = 1,
            number: str = "3") -> dict[str, Any]:
    """A release as musicbrainzngs gives it inside a recording of a search."""
    found: dict[str, Any] = {
        "id": id or f"r-{title}-{date}", "title": title, "status": status, "date": date,
        "release-group": {"id": f"g-{title}", "type": kind, "primary-type": kind, **({"secondary-type-list": list(other)} if other else {})},
        "medium-list": [{"position": str(disc), "format": "CD", "track-list": [{"number": number, "title": "Sweat"}]}],
    }
    if by:
        found["artist-credit-phrase"] = by
    return found


def recording(title: str = "Sweat", artist: str = "Northern Lights", *releases: dict, score: int = 100, length: int | None = 189000, id: str = "rec1") -> dict[str, Any]:
    found: dict[str, Any] = {"id": id, "ext:score": str(score), "title": title, "artist-credit-phrase": artist, "release-list": list(releases)}
    if length is not None:
        found["length"] = str(length)
    return found


class Asking:
    """MusicBrainz as far as the question goes: the recordings it answers with, and what it was asked."""

    def __init__(self, *recordings: dict) -> None:
        self.recordings = list(recordings)
        self.asked: list[tuple[str, str]] = []

    def search_recordings(self, artist: str, title: str) -> list[dict]:
        self.asked.append((artist, title))
        return self.recordings


def song(id: int = 1, title: str = "Sweat", artist: str = "Northern Lights", album: str = "Sweat", *, album_artist: str = "", length: float = 189.0, writable: bool = True) -> Song:
    return Song(id, f"/music/{artist}/{title}/{title}.mp3", title, artist, album_artist, album, 0, 0, writable, 1970, length)


# ============================================================================================================================== which recordings are the song


def test_a_recording_that_is_the_song_is_kept_with_the_releases_that_are_an_album() -> None:
    answer = [recording("Sweat", "Northern Lights", release("First Light"), release("Greatest Hits", "2001", other=("Compilation",)), release("Sweat", "1992-05-01", kind="Single"))]

    (found,) = realalbum.candidates_from(answer, "Northern Lights", "Sweat")

    assert (found["id"], found["ms"], found["credit"]) == ("rec1", 189000, "Northern Lights")
    assert [(one["album"], one["date"], one["kind"], one["disc"], one["track"]) for one in found["releases"]] == [("First Light", "1993-04-06", "album", 1, 3)]


@pytest.mark.parametrize("score", [90, 91, 95, 100])
def test_a_recording_that_musicbrainz_is_at_least_ninety_percent_sure_of_is_the_song(score: int) -> None:
    assert len(realalbum.candidates_from([recording("Sweat", "Northern Lights", release(), score=score)], "Northern Lights", "Sweat")) == 1


def test_a_recording_with_no_score_is_not_the_song() -> None:
    answer = recording("Sweat", "Northern Lights", release())
    del answer["ext:score"]

    assert realalbum.candidates_from([answer], "Northern Lights", "Sweat") == []


@pytest.mark.parametrize(
    "credit",
    [
        "Someone & Northern Lights", "Northern Lights & Someone", "Someone and Northern Lights", "Northern Lights x Someone", "Someone + Northern Lights", "Someone vs. Northern Lights", "Someone VS Northern Lights",
        "Someone & Northern Lights feat. Another", "Northern Lights & Someone (with Another)",  # (a pair, and a guest of the pair after it)
    ],
)
def test_each_of_a_pair_of_artists_has_the_song_of_the_pair(credit: str) -> None:
    assert len(realalbum.candidates_from([recording("Sweat", credit, release())], "Northern Lights", "Sweat")) == 1


@pytest.mark.parametrize("credit", ["Someone & Another feat. Northern Lights", "Someone & Another with Northern Lights", "Northern Lightsx & Someone", "Anderson & Someone"])
def test_a_guest_of_a_pair_and_a_name_that_only_looks_like_the_artist_are_not_the_artist(credit: str) -> None:
    assert realalbum.candidates_from([recording("Sweat", credit, release())], "Northern Lights", "Sweat") == []


def test_an_artist_whose_name_has_an_and_is_the_artist_of_the_credit_that_is_the_whole_name() -> None:
    assert len(realalbum.candidates_from([recording("Sweat", "Earth, Wind & Fire", release())], "Earth, Wind & Fire", "Sweat")) == 1
    assert len(realalbum.candidates_from([recording("Sweat", "Simon & Garfunkel", release())], "Simon & Garfunkel", "Sweat")) == 1


@pytest.mark.parametrize(
    ("title", "artist", "score"),
    [
        ("Sweat", "Northern Lights", 89),  # (MusicBrainz is not sure enough)
        ("Sweat It Out", "Northern Lights", 100),  # (another song)
        ("Sweat", "Southern Lights", 100),  # (another artist)
        ("Sweat", "", 100),  # (no artist)
    ],
)
def test_a_recording_that_is_not_the_song_is_not_kept(title: str, artist: str, score: int) -> None:
    assert realalbum.candidates_from([recording(title, artist, release(), score=score)], "Northern Lights", "Sweat") == []


@pytest.mark.parametrize(
    ("asked_title", "heard_title"),
    [
        ("SWEAT", "Sweat"),  # (case)
        ("Sweat (feat. Someone)", "Sweat"),  # (a bracketed guest)
        ("Sweat - Remastered 2011", "Sweat"),  # (a version)
        ("Sweat", "Sweat (Remastered)"),
        ("Sweät", "Sweat"),  # (accents)
        ("Sweat!", "Sweat"),  # (punctuation)
    ],
)
def test_a_title_is_the_songs_own_whatever_its_case_accents_punctuation_or_version(asked_title: str, heard_title: str) -> None:
    assert len(realalbum.candidates_from([recording(heard_title, "Northern Lights", release())], "Northern Lights", asked_title)) == 1


@pytest.mark.parametrize("credit", ["Northern Lights feat. Someone", "Northern Lights, Someone", "Northern Lights; Someone", "Northern Lights with Someone", "Northern Lights/Someone", "northern lights"])
def test_the_artist_is_the_one_before_the_guests_of_the_credit(credit: str) -> None:
    assert len(realalbum.candidates_from([recording("Sweat", credit, release())], "Northern Lights", "Sweat")) == 1


@pytest.mark.parametrize("credit", ["Someone feat. Northern Lights", "Someone, Northern Lights", "Someone with Northern Lights", "Someone/Northern Lights"])
def test_a_recording_that_has_the_artist_only_for_a_guest_is_the_song_of_another_artist(credit: str) -> None:
    assert realalbum.candidates_from([recording("Sweat", credit, release())], "Northern Lights", "Sweat") == []


def test_a_recording_with_no_release_that_is_an_album_is_not_kept() -> None:
    answer = [recording("Sweat", "Northern Lights", release("Sweat", kind="Single"), release("Live", other=("Live",)), release("Bootleg", status="Bootleg"))]

    assert realalbum.candidates_from(answer, "Northern Lights", "Sweat") == []


@pytest.mark.parametrize(
    ("kwargs", "kept"),
    [
        ({}, True),
        ({"kind": "EP"}, True),
        ({"kind": "ep"}, True),
        ({"status": "official"}, True),
        ({"other": ("Mixtape/Street",)}, True),  # (the album of an artist who releases mixtapes)
        ({"status": "Promotion"}, False),
        ({"status": "Bootleg"}, False),
        ({"status": ""}, False),
        ({"kind": "Single"}, False),
        ({"kind": "Broadcast"}, False),
        ({"kind": "Other"}, False),
        ({"other": ("Compilation",)}, False),
        ({"other": ("Live",)}, False),
        ({"other": ("Soundtrack",)}, False),
        ({"other": ("Remix",)}, False),
        ({"other": ("DJ-mix",)}, False),
        ({"other": ("Demo",)}, False),
        ({"other": ("Mixtape/Street", "Live")}, False),
        ({"by": "Various Artists"}, False),
        ({"by": "various artists"}, False),
        ({"by": "Northern Lights"}, True),
    ],
)
def test_which_releases_are_an_album_of_the_song(kwargs: dict, kept: bool) -> None:
    assert bool(realalbum.candidates_from([recording("Sweat", "Northern Lights", release("First Light", **kwargs))], "Northern Lights", "Sweat")) is kept


def test_a_release_with_no_group_or_no_medium_is_kept_with_what_there_is_not_known() -> None:
    bare = {"id": "r1", "title": "First Light", "status": "Official", "release-group": {"primary-type": "Album"}}

    (found,) = realalbum.candidates_from([recording("Sweat", "Northern Lights", bare)], "Northern Lights", "Sweat")

    assert found["releases"] == [{"id": "r1", "album": "First Light", "by": "", "date": "", "kind": "album", "other": [], "disc": 0, "track": 0}]


@pytest.mark.parametrize(
    ("group", "kept"),
    [
        ({"primary-type": "Album"}, True),  # (what the service says now)
        ({"type": "Album"}, True),  # (what it said before it had primary and secondary types: an answer from an older server)
        ({"type": "Single", "primary-type": "Album"}, True),  # (the primary type is the one that counts when both are there)
        ({"type": "Album", "primary-type": "Single"}, False),
        ({"primary-type": "EP"}, True),
        ({"type": "EP"}, True),
        ({"type": "Single"}, False),
        ({}, False),  # (a release group that says nothing of its type is not an album)
    ],
)
def test_the_type_of_a_release_group_is_the_primary_one_and_the_older_one_when_there_is_no_primary(group: dict, kept: bool) -> None:
    bare = {"id": "r1", "title": "First Light", "status": "Official", "release-group": group}

    assert bool(realalbum.candidates_from([recording("Sweat", "Northern Lights", bare)], "Northern Lights", "Sweat")) is kept


@pytest.mark.parametrize(("number", "track"), [("3", 3), ("03", 3), ("12", 12), ("A4", 0), ("", 0), ("x", 0), ("2-5", 2), ("1234", 1234), ("12345", 0), (" 7", 7), ("7a", 0)])
def test_the_number_of_the_song_is_the_number_the_track_says_and_none_when_it_says_none(number: str, track: int) -> None:
    (found,) = realalbum.candidates_from([recording("Sweat", "Northern Lights", release(number=number))], "Northern Lights", "Sweat")

    assert found["releases"][0]["track"] == track


def test_what_musicbrainz_answers_is_read_as_it_comes_from_the_service() -> None:
    xml = b"""<?xml version="1.0" encoding="UTF-8"?>
<metadata xmlns="http://musicbrainz.org/ns/mmd-2.0#" xmlns:ext="http://musicbrainz.org/ns/ext#-2.0">
 <recording-list count="2" offset="0">
  <recording id="rec-a" ext:score="100">
   <title>Sweat</title><length>189000</length>
   <artist-credit><name-credit><artist id="ar1"><name>Northern Lights</name><sort-name>Northern Lights</sort-name></artist></name-credit></artist-credit>
   <release-list>
    <release id="rel-single"><title>Sweat</title><status id="s1">Official</status>
     <release-group id="g-single" type="Single"><primary-type>Single</primary-type></release-group><date>1992-05-01</date><country>US</country>
     <medium-list><track-count>1</track-count><medium><position>1</position><format>CD</format><track-list count="1" offset="0"><track id="t1"><number>1</number><title>Sweat</title><length>189000</length></track></track-list></medium></medium-list>
    </release>
    <release id="rel-album"><title>First Light</title><status id="s1">Official</status>
     <release-group id="g-album" type="Album"><primary-type>Album</primary-type></release-group><date>1993-04-06</date><country>US</country>
     <medium-list><track-count>12</track-count><medium><position>1</position><format>CD</format><track-list count="12" offset="2"><track id="t2"><number>3</number><title>Sweat</title><length>189000</length></track></track-list></medium></medium-list>
    </release>
    <release id="rel-hits"><title>Greatest Hits</title><status id="s1">Official</status>
     <artist-credit><name-credit><artist id="va"><name>Various Artists</name></artist></name-credit></artist-credit>
     <release-group id="g-hits" type="Album"><primary-type>Album</primary-type><secondary-type-list><secondary-type>Compilation</secondary-type></secondary-type-list></release-group><date>2001</date>
     <medium-list><track-count>20</track-count><medium><position>2</position><track-list count="20" offset="7"><track id="t3"><number>8</number><title>Sweat</title></track></track-list></medium></medium-list>
    </release>
   </release-list>
  </recording>
  <recording id="rec-b" ext:score="63"><title>Sweat</title><artist-credit><name-credit><artist id="ar2"><name>Someone Else</name></artist></name-credit></artist-credit></recording>
 </recording-list>
</metadata>"""
    answer = mbxml.parse_message(xml)["recording-list"]

    (found,) = realalbum.candidates_from(answer, "Northern Lights", "Sweat")

    assert (found["id"], found["ms"], found["credit"]) == ("rec-a", 189000, "Northern Lights")
    assert found["releases"] == [{"id": "rel-album", "album": "First Light", "by": "", "date": "1993-04-06", "kind": "album", "other": [], "disc": 1, "track": 3}]
    name = realalbum.choose([found], "Sweat", 189.0, LAST)
    assert name == Name("First Light", 0, (), "musicbrainz", 1993, 3, 1)


# ============================================================================================================================== which release is its album


def candidates(*releases: dict, ms: int = 189000, credit: str = "Northern Lights") -> list[dict]:
    return [{"id": "rec1", "ms": ms, "credit": credit, "releases": list(releases)}]


def kept(album: str, date: str = "1993-04-06", *, kind: str = "album", other: tuple[str, ...] = (), by: str = "", disc: int = 1, track: int = 3, id: str | None = None) -> dict:
    return {"id": id or f"{album}-{date}", "album": album, "by": by, "date": date, "kind": kind, "other": list(other), "disc": disc, "track": track}


def test_the_album_is_the_earliest_of_the_albums_the_song_is_on() -> None:
    name = realalbum.choose(candidates(kept("Reissue", "2008-09-01"), kept("First Light", "1993-04-06"), kept("Second Wind", "1996")), "Sweat", 189.0, LAST)

    assert name == Name("First Light", 0, (), "musicbrainz", 1993, 3, 1)


@pytest.mark.parametrize(
    ("early", "late"),
    [
        (("A", "1993-04-06"), ("B", "1993-04-07")),  # (the day)
        (("A", "1993-04-30"), ("B", "1993-05-01")),  # (the month)
        (("A", "1993-12-31"), ("B", "1994")),  # (the year)
        (("A", "1993-04"), ("B", "1993")),  # (a month is before the end of its year)
        (("A", "1993-04-06"), ("B", "1993-04")),  # (a day is before the end of its month)
        (("A", "1993"), ("B", "")),  # (a release with no date is after any that has one)
    ],
)
def test_the_earlier_date_wins_to_the_day_and_a_missing_part_is_the_end(early: tuple, late: tuple) -> None:
    for order in ((early, late), (late, early)):
        assert realalbum.choose(candidates(*(kept(album, date) for album, date in order)), "Sweat", 189.0, LAST).album == "A"


def test_of_two_albums_of_one_day_an_album_comes_before_an_ep_and_before_a_mixtape_and_then_the_first_id() -> None:
    assert realalbum.choose(candidates(kept("EP", kind="ep", id="1"), kept("Album", id="2")), "Sweat", 189.0, LAST).album == "Album"
    assert realalbum.choose(candidates(kept("Mixtape", other=("mixtape/street",), id="1"), kept("Album", id="2")), "Sweat", 189.0, LAST).album == "Album"
    assert realalbum.choose(candidates(kept("B", id="b"), kept("A", id="a")), "Sweat", 189.0, LAST).album == "A"


def test_of_two_albums_of_one_day_the_plain_edition_comes_before_the_deluxe_one_and_a_deluxe_one_that_is_earlier_still_wins() -> None:
    same_day = candidates(kept("First Light (Deluxe Edition)", id="a"), kept("First Light", id="z"))
    assert realalbum.choose(same_day, "Sweat", 189.0, LAST).album == "First Light"
    assert realalbum.choose(list(reversed(same_day)), "Sweat", 189.0, LAST).album == "First Light"
    earlier = candidates(kept("First Light (Deluxe Edition)", "1993-04-05"), kept("First Light", "1993-04-06"))
    assert realalbum.choose(earlier, "Sweat", 189.0, LAST).album == "First Light (Deluxe Edition)"  # (a song that is only on the deluxe edition is on the deluxe edition)
    assert realalbum.choose(candidates(kept("First Light (2011 Remaster)", id="a"), kept("First Light", id="z")), "Sweat", 189.0, LAST).album == "First Light (2011 Remaster)"  # (a remaster is no expansion)


def test_a_release_with_a_date_that_cannot_be_right_comes_after_one_that_can_and_gives_no_year() -> None:
    assert realalbum.choose(candidates(kept("Odd", "1850"), kept("Right", "1999")), "Sweat", 189.0, LAST).album == "Right"
    odd = realalbum.choose(candidates(kept("Odd", "1850")), "Sweat", 189.0, LAST)
    assert (odd.album, odd.year) == ("Odd", 0)
    assert realalbum.choose(candidates(kept("Undated", "")), "Sweat", 189.0, LAST).year == 0


def test_an_album_that_only_repeats_the_title_says_nothing_and_is_not_the_album() -> None:
    assert realalbum.choose(candidates(kept("Sweat", "1992"), kept("First Light", "1993")), "Sweat", 189.0, LAST).album == "First Light"
    assert realalbum.choose(candidates(kept("Sweat - EP", "1992", kind="ep")), "Sweat", 189.0, LAST) is None
    assert realalbum.choose(candidates(kept("", "1992")), "Sweat", 189.0, LAST) is None
    assert realalbum.choose([], "Sweat", 189.0, LAST) is None
    assert realalbum.choose(candidates(), "Sweat", 189.0, LAST) is None


@pytest.mark.parametrize(("song_length", "found"), [(189.0, True), (183.5, True), (195.0, True), (182.9, False), (195.1, False), (260.0, False), (0.0, True)])
def test_a_recording_that_is_not_about_the_length_of_the_file_is_not_the_song(song_length: float, found: bool) -> None:
    assert (realalbum.choose(candidates(kept("First Light")), "Sweat", song_length, LAST) is not None) is found


def test_when_the_length_of_the_recording_is_not_known_every_recording_is_taken() -> None:
    assert realalbum.choose(candidates(kept("First Light"), ms=0), "Sweat", 260.0, LAST) is not None


def test_of_two_recordings_the_one_that_is_about_the_length_of_the_file_gives_the_album() -> None:
    both = [
        {"id": "radio", "ms": 150000, "credit": "Northern Lights", "releases": [kept("Radio Hits", "1990")]},
        {"id": "album", "ms": 189000, "credit": "Northern Lights", "releases": [kept("First Light", "1993")]},
    ]

    assert realalbum.choose(both, "Sweat", 189.0, LAST).album == "First Light"
    assert realalbum.choose(both, "Sweat", 150.0, LAST).album == "Radio Hits"
    assert realalbum.choose(both, "Sweat", 0.0, LAST).album == "Radio Hits"  # (no length to go by: the earliest of all)


# ============================================================================================================================== which songs, and which are asked about


def test_a_song_that_has_lost_its_album_is_given_the_album_and_the_songs_not_asked_about_are_told() -> None:
    songs = [song(1), song(2, "Hush", album="Hush"), song(3, "Intro", album="Real Album"), song(4, "Other", album="")]
    held = {realalbum.keys("Northern Lights", "Sweat"): realalbum.Asked(candidates(kept("First Light")))}

    named, to_ask = realalbum.propose(songs, {}, held, LAST)

    assert named == {1: Name("First Light", 0, (), "musicbrainz", 1993, 3, 1)}
    assert to_ask == [("Northern Lights", "Hush"), ("Northern Lights", "Other")]  # (a song of a real album is not a single)


def test_a_song_that_two_songs_spell_two_ways_is_asked_once_with_the_first_spelling() -> None:
    songs = [song(1, "Sweat", album="Sweat"), song(2, "SWEAT!", album="SWEAT!"), song(3, "Sweat (Remastered)", album="Sweat (Remastered)")]

    named, to_ask = realalbum.propose(songs, {}, {}, LAST)

    assert named == {} and to_ask == [("Northern Lights", "Sweat")]


def test_a_song_the_history_has_named_is_left_to_it() -> None:
    held = {realalbum.keys("Northern Lights", "Sweat"): realalbum.Asked(candidates(kept("First Light")))}

    named, to_ask = realalbum.propose([song(1)], {1: Name("From Spotify", 5)}, held, LAST)

    assert named == {} and to_ask == []


def test_a_song_that_cannot_be_written_to_is_not_asked_about() -> None:
    assert realalbum.propose([song(1, writable=False)], {}, {}, LAST) == ({}, [])


def test_a_song_with_no_artist_to_ask_by_is_not_asked_about() -> None:
    assert realalbum.propose([song(1, artist=""), song(2, artist="Various Artists"), song(3, artist="Unknown Artist")], {}, {}, LAST) == ({}, [])


def test_a_song_that_two_files_spell_two_ways_is_asked_about_once() -> None:
    songs = [song(1, "Sweat", "Northern Lights"), song(2, "SWEAT (Remastered)", "northern lights", album="SWEAT (Remastered)"), song(3, "Sweat", "Northern Lights feat. Someone", album="Sweat")]

    named, to_ask = realalbum.propose(songs, {}, {}, LAST)

    assert named == {} and to_ask == [("Northern Lights", "Sweat")]


def test_a_song_is_asked_by_the_artist_before_its_guests_and_the_album_artist_of_the_file_comes_first() -> None:
    assert realalbum.propose([song(1, artist="Northern Lights/Someone")], {}, {}, LAST)[1] == [("Northern Lights", "Sweat")]
    assert realalbum.propose([song(1, artist="Someone", album_artist="Northern Lights")], {}, {}, LAST)[1] == [("Northern Lights", "Sweat")]


def test_each_song_is_chosen_for_by_its_own_length() -> None:
    both = [
        {"id": "radio", "ms": 150000, "credit": "Northern Lights", "releases": [kept("Radio Hits", "1990")]},
        {"id": "album", "ms": 189000, "credit": "Northern Lights", "releases": [kept("First Light", "1993")]},
    ]
    held = {realalbum.keys("Northern Lights", "Sweat"): realalbum.Asked(both)}

    named, _ = realalbum.propose([song(1, length=189.0), song(2, length=150.0, album="Sweat")], {}, held, LAST)

    assert (named[1].album, named[2].album) == ("First Light", "Radio Hits")


def test_a_song_that_was_asked_about_and_has_no_album_is_not_asked_again_and_not_named() -> None:
    held = {realalbum.keys("Northern Lights", "Sweat"): realalbum.Asked([])}

    assert realalbum.propose([song(1)], {}, held, LAST) == ({}, [])


# ============================================================================================================================== the question


def test_the_question_is_the_artist_and_the_title_without_what_says_which_version() -> None:
    asking = Asking(recording("Sweat", "Northern Lights", release("First Light")))

    found = realalbum.look_up(asking, "Northern Lights", "Sweat (feat. Someone) - Remastered 2011")

    assert asking.asked == [("Northern Lights", "Sweat")] and len(found) == 1


def test_nothing_that_fits_is_an_empty_answer() -> None:
    assert realalbum.look_up(Asking(), "Northern Lights", "Sweat") == []
    assert realalbum.look_up(Asking(recording("Sweat", "Someone Else", release())), "Northern Lights", "Sweat") == []


# ============================================================================================================================== what was asked, kept


def test_an_answer_is_kept_by_the_names_of_the_song_folded(conn) -> None:
    realalbum.save(conn, "Northern Lights", "Sweat (feat. Someone)", candidates(kept("First Light")))
    conn.commit()

    held = realalbum.read_all(conn)

    assert list(held) == [("northernlights", "sweat")]
    assert held[("northernlights", "sweat")].candidates == candidates(kept("First Light"))
    assert realalbum.keys("NORTHERN LIGHTS feat. Someone", "sweat") == ("northernlights", "sweat")
    row = conn.execute("SELECT * FROM song_albums").fetchone()
    assert (row["artist"], row["title"], row["status"]) == ("Northern Lights", "Sweat (feat. Someone)", "found")


def test_a_new_answer_takes_the_place_of_the_old_one(conn) -> None:
    realalbum.save(conn, "Northern Lights", "Sweat", candidates(kept("First Light")))
    realalbum.save(conn, "northern lights", "SWEAT", candidates(kept("Second Wind")))

    assert conn.execute("SELECT COUNT(*) FROM song_albums").fetchone()[0] == 1
    assert realalbum.read_all(conn)[("northernlights", "sweat")].candidates[0]["releases"][0]["album"] == "Second Wind"


def test_an_answer_with_nothing_in_it_is_kept_as_none_and_asked_again_after_a_month(conn) -> None:
    then = datetime(2026, 12, 1, tzinfo=timezone.utc)
    realalbum.save(conn, "Northern Lights", "Sweat", [], when=then.isoformat())

    assert conn.execute("SELECT status FROM song_albums").fetchone()[0] == "none"
    assert realalbum.read_all(conn, then + timedelta(days=29, hours=23)) == {("northernlights", "sweat"): realalbum.Asked([])}
    assert realalbum.read_all(conn, then + timedelta(days=30)) == {}


def test_an_answer_with_albums_in_it_is_not_asked_again_however_old_it_is(conn) -> None:
    then = datetime(2020, 1, 1, tzinfo=timezone.utc)
    realalbum.save(conn, "Northern Lights", "Sweat", candidates(kept("First Light")), when=then.isoformat())

    assert len(realalbum.read_all(conn, then + timedelta(days=4000))) == 1


@pytest.mark.parametrize("stamp", ["", "yesterday", "2026-13-45"])
def test_an_answer_with_no_date_that_can_be_read_is_asked_again(conn, stamp: str) -> None:
    realalbum.save(conn, "Northern Lights", "Sweat", [])
    conn.execute("UPDATE song_albums SET fetched_at = ?", (stamp,))

    assert realalbum.read_all(conn) == {}


def test_an_answer_with_a_date_that_has_no_zone_is_taken_for_one_of_the_clock_that_the_library_keeps(conn) -> None:
    realalbum.save(conn, "Northern Lights", "Sweat", [], when="2026-12-01T00:00:00")

    assert realalbum.read_all(conn, datetime(2026, 12, 20, tzinfo=timezone.utc)) != {}
    assert realalbum.read_all(conn, datetime(2027, 1, 1, tzinfo=timezone.utc)) == {}


def test_an_answer_that_cannot_be_read_is_asked_again(conn) -> None:
    realalbum.save(conn, "Northern Lights", "Sweat", candidates(kept("First Light")))
    conn.execute("UPDATE song_albums SET candidates = 'not json'")
    realalbum.save(conn, "Northern Lights", "Hush", candidates(kept("First Light")))
    conn.execute("UPDATE song_albums SET candidates = '{\"a\": 1}' WHERE title = 'Hush'")

    held = realalbum.read_all(conn)

    assert ("northernlights", "sweat") not in held and held[("northernlights", "hush")].candidates == []


def test_a_song_can_be_forgotten_and_the_answers_counted(conn) -> None:
    realalbum.save(conn, "Northern Lights", "Sweat", candidates(kept("First Light")))
    realalbum.save(conn, "Northern Lights", "Hush", [])
    assert realalbum.summary(conn) == {"asked": 2, "found": 1, "none": 1}

    realalbum.forget(conn, "NORTHERN LIGHTS", "sweat")

    assert realalbum.summary(conn) == {"asked": 1, "found": 0, "none": 1}

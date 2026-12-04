"""Album tracklists, the part that needs no network and no database: which release group is the album, which edition to take the tracklist of, how a release is read, and which song is which track."""

from __future__ import annotations

import pytest

from musictoolkit.ingest import tracklists as T
from musictoolkit.ingest.tracklists import Have, Track, Tracklist

WALL = ["In the Flesh?", "The Thin Ice", "Another Brick in the Wall, Part 1", "The Happiest Days of Our Lives", "Another Brick in the Wall, Part 2", "Mother"]


def group(title: str = "The Wall", artist: str = "Pink Floyd", *, score: int = 100, kind: str = "Album", others: tuple[str, ...] = (), releases: int = 96, aliases: tuple[str, ...] = (), id: str = "") -> dict:
    """A release group as a search of MusicBrainz gives it."""
    return {
        "id": id or f"rg-{title}-{artist}-{score}-{kind}", "title": title, "ext:score": str(score), "primary-type": kind, "type": kind, "secondary-type-list": list(others),
        "artist-credit": [{"name": artist, "artist": {"id": f"ar-{artist}", "name": artist, "alias-list": [{"alias": alias} for alias in aliases]}}], "artist-credit-phrase": artist, "release-count": releases,
    }


def edition(id: str, *discs: int, status: str = "Official", date: str = "1979-11-30") -> dict:
    """A release as the browse of a release group gives it: how many tracks each of its discs has."""
    return {"id": id, "status": status, "date": date, "medium-list": [{"position": str(number), "track-count": tracks, "track-list": []} for number, tracks in enumerate(discs, start=1)]}


def full(id: str, *discs: list[str], date: str = "1979", title: str = "The Wall", artist: str = "Pink Floyd") -> dict:
    """A release with its discs and their tracks, as a lookup with recordings gives it."""
    return {
        "id": id, "title": title, "date": date, "artist-credit-phrase": artist,
        "medium-list": [
            {"position": str(number), "track-count": len(titles), "track-list": [{"id": f"t{number}-{place}", "position": str(place), "number": str(place), "length": str(180_000 + place), "recording": {"id": f"rec-{number}-{place}", "title": title_, "length": "1"}} for place, title_ in enumerate(titles, start=1)]}
            for number, titles in enumerate(discs, start=1)
        ],
    }


def tracklist(*discs: list[str]) -> Tracklist:
    return T.parse_release(full("r1", *discs), "g1")  # type: ignore[return-value]


def songs(*titles: str) -> list[Have]:
    return [Have(number, title) for number, title in enumerate(titles, start=1)]


# ============================================================================================================================== what MusicBrainz is asked


def test_the_name_of_an_album_is_asked_for_without_its_disc_and_its_edition() -> None:
    assert T.search_title("The Wall [Disc 1]") == "The Wall"
    assert T.search_title("The Wall (Disc 2)") == "The Wall"
    assert T.search_title("The Wall CD2") == "The Wall"
    assert T.search_title("Graduation (Deluxe Edition)") == "Graduation"
    assert T.search_title("Abbey Road [2019 Remaster]") == "Abbey Road"


def test_a_bracket_that_is_part_of_the_name_stays() -> None:
    assert T.search_title("Songs (Of Innocence)") == "Songs (Of Innocence)"
    assert T.search_title("  Two   Spaces ") == "Two Spaces"


def test_a_name_that_is_nothing_but_an_edition_is_kept_as_it_is() -> None:
    assert T.search_title("(Deluxe Edition)") == "(Deluxe Edition)"
    assert T.search_title("") == ""


def test_the_query_names_the_release_group_and_the_artist() -> None:
    assert T.query_for("Pink Floyd", "The Wall") == 'releasegroup:"The Wall" AND artist:"Pink Floyd"'


def test_quotes_and_backslashes_in_a_name_are_escaped() -> None:
    assert T.query_for('Say "Hi"', "A\\B") == 'releasegroup:"A\\\\B" AND artist:"Say \\"Hi\\""'


def test_an_album_by_many_is_asked_for_with_the_artist_that_musicbrainz_has_for_those() -> None:
    for artist in ("Various Artists", "various", "VA", "Unknown Artist", ""):
        assert T.query_for(artist, "Now 54") == f"releasegroup:\"Now 54\" AND arid:{T.VARIOUS_ARTISTS}"


# ============================================================================================================================== which release group is the album


def test_the_album_of_the_name_comes_before_an_ep_that_a_stranger_made_with_the_same_name() -> None:
    ep = group(kind="EP", releases=1, id="ep")
    album = group(releases=96, id="album")

    assert [g["id"] for g in T.rank_groups([ep, album], "Pink Floyd", "The Wall")] == ["album", "ep"]


def test_an_album_comes_before_an_ep_before_a_single() -> None:
    single, ep, album = group(kind="Single", id="single"), group(kind="EP", id="ep"), group(kind="Album", id="album")

    assert [g["id"] for g in T.rank_groups([single, ep, album], "Pink Floyd", "The Wall")] == ["album", "ep", "single"]


def test_a_live_album_or_a_compilation_comes_after_a_studio_album_of_the_same_name() -> None:
    live, compilation, studio = group(others=("Live",), id="live"), group(others=("Compilation",), id="comp"), group(id="studio")

    assert [g["id"] for g in T.rank_groups([live, compilation, studio], "Pink Floyd", "The Wall")] == ["studio", "live", "comp"]


def test_a_compilation_is_the_album_when_nothing_else_has_its_name() -> None:
    greatest = group("Greatest Hits", others=("Compilation",), id="greatest")

    assert [g["id"] for g in T.rank_groups([greatest], "Pink Floyd", "Greatest Hits")] == ["greatest"]


def test_the_score_and_then_the_number_of_releases_tell_two_albums_of_one_name_apart() -> None:
    low, high, popular = group(score=80, releases=500, id="low"), group(score=100, releases=2, id="high"), group(score=100, releases=40, id="popular")

    assert [g["id"] for g in T.rank_groups([low, high, popular], "Pink Floyd", "The Wall")] == ["popular", "high", "low"]


def test_a_release_group_of_the_exact_name_comes_before_one_that_is_only_alike() -> None:
    near, exact = group("The Wal", id="near"), group("The Wall", id="exact")

    assert [g["id"] for g in T.rank_groups([near, exact], "Pink Floyd", "The Wall")] == ["exact", "near"]


def test_a_name_that_is_not_alike_enough_is_not_the_album() -> None:
    assert T.rank_groups([group("Behind The Wall"), group("Off the Wall")], "Pink Floyd", "The Wall") == []


def test_the_edition_in_a_name_is_not_a_difference() -> None:
    assert [g["id"] for g in T.rank_groups([group("The Wall", id="a")], "Pink Floyd", "The Wall (Deluxe Edition)")] == ["a"]
    assert [g["id"] for g in T.rank_groups([group("Graduation (Deluxe)", id="a")], "Kanye West", "Graduation")] == []  # (a group's own edition word is not taken away, only the library's)


def test_the_case_and_the_punctuation_of_a_name_are_not_a_difference() -> None:
    assert [g["id"] for g in T.rank_groups([group("the wall!", id="a")], "Pink Floyd", "THE WALL")] == ["a"]


def test_another_artists_album_of_the_name_is_not_the_album() -> None:
    assert T.rank_groups([group("The Wall", "Someone Else")], "Pink Floyd", "The Wall") == []


def test_an_alias_of_the_artist_is_the_artist() -> None:
    assert [g["id"] for g in T.rank_groups([group("OK Computer", "Radiohead", aliases=("Radio Head",), id="a")], "Radio Head", "OK Computer")] == ["a"]


def credited(group_: dict, *, name: str = "", artist: str = "", aliases: tuple[str, ...] = (), phrase: str = "") -> dict:
    """The names a release group has for its artist, each as only one place gives it."""
    group_["artist-credit"] = [{"name": name, "artist": {"id": "x", "name": artist, "alias-list": [{"alias": alias} for alias in aliases]}}]
    group_["artist-credit-phrase"] = phrase
    return group_


def test_the_name_as_it_is_credited_is_a_name_of_the_artist() -> None:
    only = credited(group(id="a"), name="P. Floyd", artist="Somebody Else")

    assert [g["id"] for g in T.rank_groups([only], "P. Floyd", "The Wall")] == ["a"]


def test_the_name_of_the_artist_is_a_name_of_the_artist_whatever_the_credit_says() -> None:
    only = credited(group(id="a"), name="Credited As", artist="Pink Floyd")

    assert [g["id"] for g in T.rank_groups([only], "Pink Floyd", "The Wall")] == ["a"]
    assert T.rank_groups([only], "Roger", "The Wall") == []


def test_an_alias_of_the_artist_is_a_name_of_the_artist_when_no_other_name_is_alike() -> None:
    only = credited(group("Abbey Road", id="a"), name="The Beatles", artist="The Beatles", aliases=("The Fab Four",))

    assert [g["id"] for g in T.rank_groups([only], "Fab Four", "Abbey Road")] == ["a"]
    assert T.rank_groups([only], "Fab Five", "Abbey Road") == []


def test_the_credit_as_a_phrase_is_a_name_of_the_artist() -> None:
    only = credited(group("Bridge Over Troubled Water", id="a"), name="Simon", artist="Simon", phrase="Simon & Garfunkel")

    assert [g["id"] for g in T.rank_groups([only], "Simon & Garfunkel", "Bridge Over Troubled Water")] == ["a"]


def test_a_release_group_with_no_artist_at_all_is_not_an_album_by_many() -> None:
    nobody = group("Now 54", id="a")
    nobody["artist-credit"], nobody["artist-credit-phrase"] = [], ""

    assert T.rank_groups([nobody], "Various Artists", "Now 54") == []


def test_the_words_between_two_artists_of_a_credit_are_not_artists() -> None:
    duo = group("Bridge Over Troubled Water", "Simon", id="a")
    duo["artist-credit"] = [{"name": "Simon", "artist": {"id": "1", "name": "Simon"}}, " & ", {"name": "Garfunkel", "artist": {"id": "2", "name": "Garfunkel"}}]
    duo["artist-credit-phrase"] = "Simon & Garfunkel"

    assert [g["id"] for g in T.rank_groups([duo], "Garfunkel", "Bridge Over Troubled Water")] == ["a"]


def test_an_album_by_many_is_the_one_whose_artist_is_various_artists_whatever_it_is_called() -> None:
    various = credited(group("Now 54", id="a"), name="Varios Artistas", artist="Varios Artistas")
    various["artist-credit"][0]["artist"]["id"] = T.VARIOUS_ARTISTS

    assert [g["id"] for g in T.rank_groups([various], "Various Artists", "Now 54")] == ["a"]


def test_the_type_of_a_group_may_be_given_in_its_first_place_only() -> None:
    only_primary = group()
    del only_primary["type"]

    assert T.group_value(only_primary, "Pink Floyd", "The Wall")[1] == 4  # type: ignore[index]


def test_the_in_front_of_an_artists_name_is_not_a_difference() -> None:
    assert [g["id"] for g in T.rank_groups([group("Abbey Road", "The Beatles", id="a")], "Beatles", "Abbey Road")] == ["a"]


def test_an_album_by_many_is_the_one_by_various_artists() -> None:
    various = group("Now 54", "Various Artists", id="various")
    various["artist-credit"][0]["artist"]["id"] = T.VARIOUS_ARTISTS
    stranger = group("Now 54", "Someone", id="stranger")

    assert [g["id"] for g in T.rank_groups([stranger, various], "Various Artists", "Now 54")] == ["various"]


def test_an_album_by_many_is_also_the_one_whose_credit_is_named_so() -> None:
    assert [g["id"] for g in T.rank_groups([group("Now 54", "Various Artists", id="a")], "VA", "Now 54")] == ["a"]


def test_a_release_group_with_no_id_is_left_out() -> None:
    nameless = group()
    del nameless["id"]

    assert T.rank_groups([nameless], "Pink Floyd", "The Wall") == []


def test_a_release_group_with_no_title_or_an_album_with_no_name_is_nothing() -> None:
    assert T.rank_groups([group("")], "Pink Floyd", "The Wall") == []
    assert T.rank_groups([group("The Wall")], "Pink Floyd", "") == []


def test_equal_groups_stay_in_the_order_they_came_in() -> None:
    first, second = group(id="first"), group(id="second")

    assert [g["id"] for g in T.rank_groups([second, first], "Pink Floyd", "The Wall")] == ["second", "first"]


def test_a_group_is_worth_what_its_name_its_type_its_score_and_its_releases_say() -> None:
    assert T.group_value(group(score=90, releases=7), "Pink Floyd", "The Wall") == (1, 4, 1, 90, 7)
    assert T.group_value(group("The Wal", kind="EP", others=("Live",), score=80, releases=3), "Pink Floyd", "The Wall") == (0, 3, 0, 80, 3)
    assert T.group_value(group(kind="Weird"), "Pink Floyd", "The Wall")[1] == 0  # type: ignore[index]
    assert T.group_value({"id": "x", "title": "The Wall", "artist-credit": group()["artist-credit"]}, "Pink Floyd", "The Wall") == (1, 0, 1, 0, 0)


def test_the_type_of_a_group_may_be_in_either_of_its_two_places() -> None:
    only_type = group()
    del only_type["primary-type"]

    assert T.group_value(only_type, "Pink Floyd", "The Wall")[1] == 4  # type: ignore[index]


# ============================================================================================================================== which edition


def test_the_edition_most_are_is_the_one_whose_tracklist_is_taken() -> None:
    releases = [edition("cd1", 13, 13), edition("cd2", 13, 13), edition("deluxe", 20, 20), edition("odd", 12)]

    assert [r["id"] for r in T.pick_releases(releases, 10)][0] in {"cd1", "cd2"}


def test_of_the_editions_that_most_are_the_earliest_is_taken() -> None:
    releases = [edition("late", 26, date="2012-02-27"), edition("early", 26, date="1979-11-30"), edition("middle", 26, date="1994")]

    assert T.pick_releases(releases, 26)[0]["id"] == "early"


def test_an_edition_with_no_date_comes_after_one_with_a_date() -> None:
    releases = [edition("undated", 12, date=""), edition("dated", 12, date="2001")]

    assert T.pick_releases(releases, 12)[0]["id"] == "dated"


def test_of_two_counts_that_most_editions_are_equally_the_smaller_is_the_usual() -> None:
    assert [r["id"] for r in T.pick_releases([edition("big", 18), edition("small", 12)], 10)][0] == "small"
    assert [r["id"] for r in T.pick_releases([edition("small", 12), edition("big", 18)], 10)][0] == "small"


def test_an_edition_that_holds_exactly_the_songs_the_library_has_is_wanted_first() -> None:
    releases = [edition("usual1", 12), edition("usual2", 12), edition("deluxe", 18)]

    assert [r["id"] for r in T.pick_releases(releases, 18)] == ["deluxe", "usual1"]


def test_of_the_other_editions_the_nearest_in_size_comes_second_and_the_smaller_of_two_as_near() -> None:
    ties = [edition("u1", 14), edition("u2", 14), edition("l", 16), edition("s", 12)]

    assert [r["id"] for r in T.pick_releases(ties, 14)] == ["u1", "s"]
    assert [r["id"] for r in T.pick_releases(list(reversed(ties)), 14)] == ["u1", "s"]


def test_the_id_settles_two_editions_of_one_date() -> None:
    releases = [edition("b", 12, date="2001"), edition("a", 12, date="2001")]

    assert T.pick_releases(releases, 12)[0]["id"] == "a"


def test_when_the_library_holds_more_songs_than_the_usual_edition_has_the_smallest_edition_that_holds_them_is_first() -> None:
    releases = [edition("usual1", 12), edition("usual2", 12), edition("deluxe", 18), edition("huge", 30)]

    assert [r["id"] for r in T.pick_releases(releases, 17)] == ["deluxe", "usual1"]


def test_when_nothing_holds_as_many_as_the_library_has_the_usual_edition_is_first() -> None:
    releases = [edition("usual1", 12), edition("usual2", 12), edition("short", 8)]

    assert [r["id"] for r in T.pick_releases(releases, 40)] == ["usual1", "short"]


def test_the_second_edition_is_the_one_closest_to_what_the_library_has() -> None:
    releases = [edition("usual1", 12), edition("usual2", 12), edition("a", 8), edition("b", 11), edition("c", 30)]

    assert [r["id"] for r in T.pick_releases(releases, 10)] == ["usual1", "b"]


def test_an_edition_that_is_not_official_is_left_out_unless_there_is_no_other() -> None:
    releases = [edition("official", 12), edition("bootleg", 12, status="Bootleg"), edition("promo", 14, status="Promotion")]

    assert [r["id"] for r in T.pick_releases(releases, 12)] == ["official"]
    assert [r["id"] for r in T.pick_releases([edition("bootleg", 12, status="Bootleg")], 12)] == ["bootleg"]


def test_the_status_may_be_in_any_case() -> None:
    assert [r["id"] for r in T.pick_releases([edition("a", 12, status="official"), edition("b", 9, status="Bootleg")], 12)] == ["a"]


def test_an_edition_with_no_id_or_no_tracks_is_no_edition() -> None:
    nameless = edition("", 12)
    empty = edition("empty", 0)
    bare = {"id": "bare", "status": "Official"}

    assert T.pick_releases([nameless, empty, bare], 12) == []
    assert T.pick_releases([], 12) == []


def test_how_many_tracks_a_release_has_is_those_of_all_its_discs() -> None:
    assert T.release_tracks(edition("a", 13, 13)) == 26
    assert T.release_tracks({}) == 0
    assert T.release_tracks({"medium-list": [{"track-count": "7"}, {"track-count": "x"}]}) == 7


def test_at_most_two_editions_are_offered_each_with_a_number_of_tracks_of_its_own() -> None:
    releases = [edition("a", 10), edition("b", 10), edition("c", 11), edition("d", 12), edition("e", 13)]

    picked = T.pick_releases(releases, 12)

    assert len(picked) == 2 and len({T.release_tracks(r) for r in picked}) == 2


# ============================================================================================================================== how a release is read


def test_a_release_is_read_into_its_tracks_by_disc_and_place() -> None:
    read = T.parse_release(full("r1", ["One", "Two"], ["Three"], date="1979-11-30", title="The Wall", artist="Pink Floyd"), "g1")

    assert read is not None
    assert (read.release, read.group, read.title, read.artist, read.year) == ("r1", "g1", "The Wall", "Pink Floyd", 1979)
    assert [(t.disc, t.position, t.title, t.length_ms, t.recording) for t in read.tracks] == [(1, 1, "One", 180_001, "rec-1-1"), (1, 2, "Two", 180_002, "rec-1-2"), (2, 1, "Three", 180_001, "rec-2-1")]


def test_the_title_of_a_track_is_its_own_when_it_has_one_and_the_recordings_when_it_has_not() -> None:
    release = full("r1", ["Recording Title"])
    assert T.parse_release(release)is not None and T.parse_release(release).tracks[0].title == "Recording Title"  # type: ignore[union-attr]
    release["medium-list"][0]["track-list"][0]["title"] = "Track Title"

    assert T.parse_release(release).tracks[0].title == "Track Title"  # type: ignore[union-attr]


def test_the_length_of_a_track_is_its_own_or_its_recordings() -> None:
    release = full("r1", ["A"])
    track = release["medium-list"][0]["track-list"][0]
    del track["length"]
    track["recording"]["length"] = "4242"

    assert T.parse_release(release).tracks[0].length_ms == 4242  # type: ignore[union-attr]
    del track["recording"]["length"]
    assert T.parse_release(release).tracks[0].length_ms == 0  # type: ignore[union-attr]


def test_spaces_in_a_title_are_tidied() -> None:
    assert T.parse_release(full("r1", ["  Two   Spaces "])).tracks[0].title == "Two Spaces"  # type: ignore[union-attr]


def test_a_track_with_no_title_is_left_out_and_the_others_keep_their_places() -> None:
    release = full("r1", ["A", "B", "C"])
    release["medium-list"][0]["track-list"][1]["recording"]["title"] = ""

    assert [(t.position, t.title) for t in T.parse_release(release).tracks] == [(1, "A"), (3, "C")]  # type: ignore[union-attr]


def test_a_track_or_disc_with_no_position_is_numbered_by_where_it_is() -> None:
    release = full("r1", ["A", "B"], ["C"])
    for medium in release["medium-list"]:
        del medium["position"]
        for track in medium["track-list"]:
            del track["position"]

    assert [t.place for t in T.parse_release(release).tracks] == [(1, 1), (1, 2), (2, 1)]  # type: ignore[union-attr]


def test_a_disc_is_the_number_that_it_says_it_is() -> None:
    release = full("r1", ["A"])
    release["medium-list"][0]["position"] = "2"

    assert T.parse_release(release).tracks[0].place == (2, 1)  # type: ignore[union-attr]


def test_a_track_is_the_place_that_it_says_it_is() -> None:
    release = full("r1", ["A", "B"])
    release["medium-list"][0]["track-list"][0]["position"] = "10"
    release["medium-list"][0]["track-list"][1]["position"] = "20"

    assert [t.place for t in T.parse_release(release).tracks] == [(1, 10), (1, 20)]  # type: ignore[union-attr]


def test_the_limit_of_tracks_holds_over_all_the_discs(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(T, "MAX_TRACKS", 3)

    assert len(T.parse_release(full("r1", ["A", "B"], ["C", "D"], ["E", "F"])).tracks) == 3  # type: ignore[union-attr]


def test_a_release_with_no_tracks_is_not_a_tracklist() -> None:
    assert T.parse_release({"id": "r1", "medium-list": []}) is None
    assert T.parse_release({}) is None
    assert T.parse_release(full("r1", [""])) is None


def test_the_year_is_the_start_of_the_date_and_none_when_there_is_none() -> None:
    assert T.parse_release(full("r1", ["A"], date="2012")).year == 2012  # type: ignore[union-attr]
    assert T.parse_release(full("r1", ["A"], date="")).year is None  # type: ignore[union-attr]
    assert T.parse_release(full("r1", ["A"], date="x")).year is None  # type: ignore[union-attr]


def test_no_album_has_more_tracks_than_the_limit(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(T, "MAX_TRACKS", 3)

    assert len(T.parse_release(full("r1", [f"T{n}" for n in range(10)])).tracks) == 3  # type: ignore[union-attr]


# ============================================================================================================================== which song is which track


def test_a_song_is_the_track_that_has_its_title() -> None:
    result = T.match(songs("The Thin Ice", "In the Flesh?"), tracklist(WALL))

    assert {sid: t.title for sid, t in result.placed.items()} == {1: "The Thin Ice", 2: "In the Flesh?"}
    assert [t.title for t in result.missing] == WALL[2:]
    assert result.extra == []


def test_the_case_the_punctuation_and_the_edition_of_a_title_are_not_a_difference() -> None:
    result = T.match([Have(1, "in the flesh"), Have(2, "THE THIN ICE (2011 Remaster)"), Have(3, "Mother!")], tracklist(WALL))

    assert {sid: t.title for sid, t in result.placed.items()} == {1: "In the Flesh?", 2: "The Thin Ice", 3: "Mother"}


def test_a_song_that_is_no_track_is_an_extra_and_the_tracks_that_no_song_is_are_missing() -> None:
    result = T.match(songs("The Thin Ice", "Something Else Entirely"), tracklist(["The Thin Ice", "Mother", "Goodbye"]))

    assert list(result.placed) == [1]
    assert result.extra == [2]
    assert [t.title for t in result.missing] == ["Mother", "Goodbye"]


def test_a_title_that_is_alike_is_the_track() -> None:
    result = T.match([Have(1, "Another Brick in the Wall Part 1"), Have(2, "Hapiest Days of Our Lives")], tracklist(WALL))

    assert {sid: t.title for sid, t in result.placed.items()} == {1: "Another Brick in the Wall, Part 1", 2: "The Happiest Days of Our Lives"}


def test_a_title_that_is_a_little_alike_is_the_track_when_it_is_where_the_track_is() -> None:
    alike = Have(1, "Thin Icy", disc=1, track=2)
    far = Have(2, "Thin Icy")

    assert T.match([alike], tracklist(WALL)).placed[1].title == "The Thin Ice"
    assert 2 not in T.match([far], tracklist(WALL)).placed


def test_a_title_that_is_not_alike_is_not_the_track_even_where_the_track_is() -> None:
    result = T.match([Have(1, "Completely Different", disc=1, track=2)], tracklist(WALL))

    assert result.placed == {} and result.extra == [1]


def test_two_tracks_of_one_title_are_told_apart_by_the_place_of_the_song() -> None:
    twice = tracklist(["Intro", "Song", "Intro"])

    placed = T.match([Have(1, "Intro", track=3)], twice).placed

    assert placed[1].place == (1, 3)


def test_a_song_with_no_number_is_the_first_of_the_tracks_that_have_its_title() -> None:
    twice = tracklist(["Intro", "Song", "Intro"])

    assert T.match([Have(1, "Intro")], twice).placed[1].place == (1, 1)


def test_a_song_with_no_disc_is_on_the_first_disc() -> None:
    two_discs = tracklist(["A", "Intro"], ["Intro", "B"])

    assert T.match([Have(1, "Intro", disc=0, track=2)], two_discs).placed[1].place == (1, 2)
    assert T.match([Have(1, "Intro", disc=2, track=1)], two_discs).placed[1].place == (2, 1)


def test_two_songs_of_one_title_are_two_tracks_when_there_are_two_and_one_track_and_a_copy_when_there_is_one() -> None:
    two = T.match([Have(1, "Intro"), Have(2, "Intro")], tracklist(["Intro", "Song", "Intro"]))
    one = T.match([Have(1, "Mother"), Have(2, "Mother")], tracklist(["Mother", "Song"]))

    assert {sid: t.place for sid, t in two.placed.items()} == {1: (1, 1), 2: (1, 3)}
    assert {sid: t.place for sid, t in one.placed.items()} == {1: (1, 1)} and one.extra == [2]


def test_a_track_is_one_songs_only() -> None:
    result = T.match([Have(1, "The Thin Ice"), Have(2, "The Thin Ice")], tracklist(["The Thin Ice"]))

    assert len(result.placed) == 1 and result.extra == [2]


def test_the_song_that_comes_first_in_the_album_is_given_the_track_when_two_are_alike() -> None:
    result = T.match([Have(5, "Mother", track=2), Have(9, "Mother", track=1)], tracklist(["Mother"]))

    assert list(result.placed) == [9]
    assert result.extra == [5]


def test_the_best_alike_pair_is_taken_first() -> None:
    songs_ = [Have(1, "Goodbye Blue Skies"), Have(2, "Goodbye Blue Sky")]

    result = T.match(songs_, tracklist(["Goodbye Blue Sky"]))

    assert result.placed[2].title == "Goodbye Blue Sky"  # (the exact title is a track before an alike one is looked at)
    assert result.extra == [1]


def test_two_alike_songs_and_one_track_give_the_track_to_the_one_that_is_most_alike() -> None:
    result = T.match([Have(1, "Goodbye Blue Skyy"), Have(2, "Goodbye Blue Sky!!x")], tracklist(["Goodbye Blue Sky 2"]))

    assert len(result.placed) == 1
    assert list(result.placed)[0] == 1


def test_a_track_that_is_at_the_place_of_the_song_is_taken_before_one_that_is_not_when_they_are_as_alike() -> None:
    result = T.match([Have(1, "Part", disc=1, track=2)], tracklist(["Part A", "Part B"]))

    assert result.placed[1].place == (1, 2)


def test_nothing_in_the_library_makes_every_track_missing_and_no_songs_makes_no_share() -> None:
    result = T.match([], tracklist(WALL))

    assert result.placed == {} and len(result.missing) == len(WALL) and result.extra == []
    assert result.share(0) == 0.0


def test_the_share_is_how_many_of_the_songs_are_a_track() -> None:
    result = T.match(songs("The Thin Ice", "Mother", "Nope", "Nada"), tracklist(WALL))

    assert result.share(4) == 0.5


def test_the_missing_tracks_are_in_the_order_of_the_album() -> None:
    result = T.match(songs("Mother"), tracklist(["A", "B"], ["C", "Mother", "D"]))

    assert [t.place for t in result.missing] == [(1, 1), (1, 2), (2, 1), (2, 3)]


def test_two_songs_of_one_title_with_no_numbers_are_given_the_tracks_by_which_came_first_whatever_the_order_given() -> None:
    twice = tracklist(["Intro", "Song", "Intro"])
    low, high = Have(1, "Intro"), Have(2, "Intro")

    assert {sid: t.place for sid, t in T.match([low, high], twice).placed.items()} == {1: (1, 1), 2: (1, 3)}
    assert {sid: t.place for sid, t in T.match([high, low], twice).placed.items()} == {1: (1, 1), 2: (1, 3)}


def test_a_title_that_is_just_alike_enough_is_the_track_and_one_that_is_just_short_of_it_is_not() -> None:
    track = "a" * 41 + "c" * 9
    just = "a" * 41 + "b" * 9  # (41 letters in common of 100: 0.82, which is what the limit is)
    short = "a" * 40 + "b" * 10

    assert 1 in T.match([Have(1, just)], tracklist([track])).placed
    assert 1 not in T.match([Have(1, short)], tracklist([track])).placed


def test_a_song_whose_title_is_alike_is_a_track_and_not_an_extra() -> None:
    result = T.match([Have(1, "Hapiest Days of Our Lives"), Have(2, "Nothing Like It")], tracklist(WALL))  # (a title with a letter missing: alike, and not the same)

    assert {sid: t.title for sid, t in result.placed.items()} == {1: "The Happiest Days of Our Lives"} and result.extra == [2]
    assert [t.title for t in result.missing] == [title for title in WALL if title != "The Happiest Days of Our Lives"]


def test_a_song_that_has_the_title_of_a_track_is_not_a_song_that_is_only_alike_and_is_found_without_comparing_titles_one_by_one(monkeypatch: pytest.MonkeyPatch) -> None:
    names = [f"Track number {number}" for number in range(1, 41)]
    given = [Have(number, name.upper() + "!", 1, number) for number, name in enumerate(names, start=1)]  # (the same titles, in capitals and with a mark: not the letters the tracks have, but the same title)
    compared: list[tuple[str, str]] = []
    real = T._like
    monkeypatch.setattr(T, "_like", lambda a, b: (compared.append((a, b)), real(a, b))[1])

    result = T.match(given, tracklist(names))

    assert {sid: t.title for sid, t in result.placed.items()} == {number: name for number, name in enumerate(names, start=1)}
    assert compared == []  # (a song of an album of five hundred tracks is not held against each of them)


def test_the_matching_does_not_depend_on_the_order_the_songs_are_given_in() -> None:
    given = [Have(3, "Mother", track=3), Have(1, "The Thin Ice", track=1), Have(2, "Hapiest Days of Our Lives", track=2)]

    first = T.match(given, tracklist(WALL))
    second = T.match(list(reversed(given)), tracklist(WALL))

    assert {sid: t.place for sid, t in first.placed.items()} == {sid: t.place for sid, t in second.placed.items()}


def test_titles_that_are_only_symbols_are_still_titles() -> None:
    result = T.match([Have(1, "!!!")], tracklist(["!!!", "Other"]))

    assert result.placed[1].title == "!!!"


def test_a_song_with_no_title_is_no_track() -> None:
    result = T.match([Have(1, "")], tracklist(WALL))

    assert result.placed == {} and result.extra == [1]


def test_an_album_is_every_track_with_the_song_that_is_it_or_none() -> None:
    layout = T.outline(songs("Mother", "The Thin Ice"), tracklist(WALL))

    assert [(row.track.title, row.song) for row in layout.rows] == [(title, {"Mother": 1, "The Thin Ice": 2}.get(title)) for title in WALL]
    assert (layout.have, layout.total, layout.extra) == (2, 6, [])


def test_the_songs_that_are_no_track_of_the_album_follow_it() -> None:
    layout = T.outline(songs("Mother", "Nothing Like It"), tracklist(WALL))

    assert layout.extra == [2] and layout.have == 1


def test_the_songs_are_put_in_the_order_of_the_album_when_it_holds_four_in_five_of_them() -> None:
    four = T.outline(songs("Mother", "The Thin Ice", "In the Flesh?", "Goodbye", "Nope"), tracklist(WALL + ["Goodbye"]))
    three = T.outline(songs("Mother", "The Thin Ice", "In the Flesh?", "Nope", "Nada"), tracklist(WALL))

    assert four.have == 4 and four.ordered is True
    assert three.have == 3 and three.ordered is False


def test_an_album_of_no_songs_is_not_put_in_an_order() -> None:
    assert T.outline([], tracklist(WALL)).ordered is False


# ============================================================================================================================== the whole way: from a name to a tracklist


class Fake:
    """MusicBrainz, as far as `look_up` asks of it."""

    def __init__(self, groups: list[dict], releases: dict[str, list[dict]], full_releases: dict[str, dict]) -> None:
        self.groups, self.releases, self.full_releases, self.asked = groups, releases, full_releases, []

    def search_groups(self, query: str) -> list[dict]:
        self.asked.append(("search", query))
        return self.groups

    def releases_of(self, group_id: str) -> list[dict]:
        self.asked.append(("editions", group_id))
        return self.releases.get(group_id, [])

    def release(self, release_id: str) -> dict | None:
        self.asked.append(("release", release_id))
        return self.full_releases.get(release_id)


def test_the_tracklist_of_an_album_is_found_by_its_name() -> None:
    fake = Fake([group(id="g1")], {"g1": [edition("r1", 6)]}, {"r1": full("r1", WALL)})

    found = T.look_up(fake, "Pink Floyd", "The Wall", songs("Mother", "The Thin Ice"))

    assert found is not None
    assert (found.tracklist.release, found.tracklist.group, len(found.tracklist.tracks)) == ("r1", "g1", 6)
    assert len(found.match.placed) == 2 and len(found.match.missing) == 4
    assert fake.asked == [("search", 'releasegroup:"The Wall" AND artist:"Pink Floyd"'), ("editions", "g1"), ("release", "r1")]


def test_another_edition_is_tried_when_the_first_does_not_hold_the_songs() -> None:
    other = ["Alpha", "Beta", "Gamma", "Delta", "Epsilon", "Zeta"]
    fake = Fake([group(id="g1")], {"g1": [edition("usual", 6), edition("usual2", 6), edition("odd", 6 + 1, date="2001")]}, {"usual": full("usual", other), "usual2": full("usual2", other), "odd": full("odd", WALL + ["Hey You"])})

    found = T.look_up(fake, "Pink Floyd", "The Wall", songs("Mother", "The Thin Ice", "Hey You"))

    assert found is not None and found.tracklist.release == "odd"


def test_the_edition_that_holds_as_many_songs_as_the_library_has_is_the_one_that_is_looked_at_first() -> None:
    deluxe = WALL + ["Hey You", "Comfortably Numb"]
    fake = Fake([group(id="g1")], {"g1": [edition("usual1", 6), edition("usual2", 6), edition("deluxe", 8)]}, {"usual1": full("usual1", WALL), "deluxe": full("deluxe", deluxe)})

    found = T.look_up(fake, "Pink Floyd", "The Wall", songs(*deluxe))

    assert found is not None and found.tracklist.release == "deluxe" and found.match.share(8) == 1.0
    assert [call for call in fake.asked if call[0] == "release"] == [("release", "deluxe")]


def test_the_next_release_group_is_tried_when_the_first_is_not_the_album() -> None:
    fake = Fake(
        [group(id="g1", releases=50), group(id="g2", releases=10)], {"g1": [edition("r1", 3)], "g2": [edition("r2", 6)]},
        {"r1": full("r1", ["Alpha", "Beta", "Gamma"]), "r2": full("r2", WALL)},
    )

    found = T.look_up(fake, "Pink Floyd", "The Wall", songs("Mother", "The Thin Ice"))

    assert found is not None and found.tracklist.group == "g2"


def test_nothing_is_found_when_no_tracklist_holds_half_of_the_songs() -> None:
    fake = Fake([group(id="g1")], {"g1": [edition("r1", 3)]}, {"r1": full("r1", ["Alpha", "Beta", "Gamma"])})

    assert T.look_up(fake, "Pink Floyd", "The Wall", songs("Mother", "The Thin Ice")) is None


def test_exactly_half_of_the_songs_is_enough_and_less_is_not() -> None:
    fake = Fake([group(id="g1")], {"g1": [edition("r1", 6)]}, {"r1": full("r1", WALL)})

    assert T.look_up(fake, "Pink Floyd", "The Wall", songs("Mother", "Nope")) is not None
    assert T.look_up(fake, "Pink Floyd", "The Wall", songs("Mother", "Nope", "Nada")) is None


def test_nothing_is_found_when_no_release_group_is_the_album() -> None:
    fake = Fake([group("Another Album")], {}, {})

    assert T.look_up(fake, "Pink Floyd", "The Wall", songs("Mother")) is None
    assert fake.asked == [("search", 'releasegroup:"The Wall" AND artist:"Pink Floyd"')]


def test_only_the_best_two_release_groups_are_looked_into() -> None:
    groups = [group(id=f"g{n}", releases=100 - n) for n in range(5)]
    fake = Fake(groups, {f"g{n}": [edition(f"r{n}", 1)] for n in range(5)}, {f"r{n}": full(f"r{n}", ["Nope"]) for n in range(5)})

    assert T.look_up(fake, "Pink Floyd", "The Wall", songs("Mother")) is None
    assert [call for call in fake.asked if call[0] == "editions"] == [("editions", "g0"), ("editions", "g1")]


def test_a_release_that_musicbrainz_does_not_have_or_that_has_no_tracks_is_passed_over() -> None:
    fake = Fake([group(id="g1")], {"g1": [edition("gone", 6), edition("empty", 5, date="2001")]}, {"empty": {"id": "empty", "medium-list": []}})

    assert T.look_up(fake, "Pink Floyd", "The Wall", songs("Mother")) is None


def test_a_failure_of_the_network_is_not_hidden() -> None:
    class Down(Fake):
        def search_groups(self, query: str) -> list[dict]:
            raise OSError("no network")

    with pytest.raises(OSError):
        T.look_up(Down([], {}, {}), "Pink Floyd", "The Wall", songs("Mother"))


# ============================================================================================================================== a song on more than one album


def other(id: int, title: str, album: str = "The Collection", length: float = 0.0) -> T.Other:
    return T.Other(id, title, album, length)


def test_a_title_that_starts_with_the_songs_own_number_is_matched_without_it() -> None:
    assert T.song_title("01 - Intro", 1) == "Intro"
    assert T.song_title("07. Intro", 7) == "Intro" and T.song_title("7) Intro", 7) == "Intro" and T.song_title("007 \u2013 Intro", 7) == "Intro"
    assert T.song_title("01 - Intro", 2) == "01 - Intro" and T.song_title("01 - Intro", 0) == "01 - Intro"  # (a number that is not the song's own is part of its title)
    assert T.song_title("99 Problems", 99) == "99 Problems" and T.song_title("7 Rings", 7) == "7 Rings"  # (a number and a space only is a title that starts with a number)
    assert T.song_title("", 1) == "" and T.song_title("1 - ", 1) == "1 - "
    assert T.song_title("12 - Intro", 12) == "Intro" and T.song_title("123 - Intro", 123) == "Intro"  # (a track number of two and of three digits)
    assert T.song_title("1234 - Intro", 1234) == "1234 - Intro"  # (a year or a code, not a track)
    assert T.have(5, "05 - Mother", 1, 5) == Have(5, "Mother", 1, 5)


def test_a_song_that_carries_its_number_in_its_title_is_the_track() -> None:
    layout = T.outline([T.have(1, "01 - In the Flesh?", 0, 1), T.have(2, "02 - The Thin Ice", 0, 2)], tracklist(WALL))

    assert [row.song for row in layout.rows[:2]] == [1, 2] and layout.have == 2


def test_a_second_copy_of_a_song_is_held_by_the_tracklist_and_does_not_count_against_it() -> None:
    first = songs(*WALL)
    copies = [Have(10 + number, title) for number, title in enumerate(WALL)]

    result = T.match(first + copies, tracklist(WALL))

    assert sorted(result.extra) == sorted(copy.id for copy in copies) and sorted(result.copies) == sorted(result.extra)
    assert result.share(12) == 1.0
    assert T.outline(first + copies, tracklist(WALL)).ordered is True


def test_a_song_that_is_no_track_and_no_copy_of_one_is_not_held() -> None:
    result = T.match(songs("Mother", "The Thin Ice", "Nope"), tracklist(WALL))

    assert result.copies == [] and result.extra == [3] and result.share(3) == pytest.approx(2 / 3)


def test_a_track_that_no_song_of_the_album_is_but_a_song_of_another_album_is_has_that_song() -> None:
    elsewhere = other(50, "The Thin Ice", "Best Of", 180.002)

    layout = T.outline(songs("Mother"), tracklist(WALL), [elsewhere])

    assert (layout.have, layout.elsewhere, layout.owned, layout.total) == (1, 1, 2, 6)
    assert [(row.track.title, row.song, row.also) for row in layout.rows if row.song is None and row.also is not None] == [("The Thin Ice", None, elsewhere)]
    assert [row.track.title for row in layout.rows if row.song is None and row.also is None] == [title for title in WALL if title not in ("Mother", "The Thin Ice")]


def test_a_song_of_the_album_is_never_given_a_track_by_a_song_of_another() -> None:
    layout = T.outline(songs("Mother"), tracklist(WALL), [other(50, "Mother", length=180.001)])

    assert layout.rows[WALL.index("Mother")].song == 1 and layout.rows[WALL.index("Mother")].also is None and layout.elsewhere == 0


def test_the_version_of_a_title_does_not_tell_songs_apart_but_the_length_does() -> None:
    track = tracklist(["Mother"]).tracks[0]  # (180.001 seconds)

    assert T.borrow([track], [other(1, "Mother (Remastered 2011)", length=181.0)]) == {track.place: other(1, "Mother (Remastered 2011)", length=181.0)}
    assert T.borrow([track], [other(1, "Mother", length=track.length_ms / 1000 + T.ELSEWHERE_SLACK)]) != {}
    assert T.borrow([track], [other(1, "Mother", length=track.length_ms / 1000 + T.ELSEWHERE_SLACK + 0.01)]) == {}  # (an edit or a live take is another recording)
    assert T.borrow([track], [other(1, "Mother", length=track.length_ms / 1000 - T.ELSEWHERE_SLACK - 0.01)]) == {}
    assert T.borrow([track], [other(1, "Mother - Live", length=180.0)]) == {}


def test_the_numbers_of_the_rule_are_ten_seconds_and_eight_letters() -> None:
    track = Track(1, 1, "Mother", 180_000)

    assert T.borrow([track], [other(1, "Mother", length=190.0)]) != {} and T.borrow([track], [other(1, "Mother", length=170.0)]) != {}  # (ten seconds, to the second)
    assert T.borrow([track], [other(1, "Mother", length=190.5)]) == {} and T.borrow([track], [other(1, "Mother", length=169.5)]) == {}
    assert T.borrow([track], [other(1, "Mother", length=210.0)]) == {}  # (a live take, half a minute longer)
    assert T.borrow([track], [other(1, "Mother", length=185.0)]) != {}
    eight, seven = Track(1, 1, "Paranoid"), Track(1, 2, "Pinball")  # (no length: the title has to say enough)
    assert T.borrow([eight], [other(1, "Paranoid")]) != {} and T.borrow([seven], [other(1, "Pinball")]) == {}
    assert T.borrow([Track(1, 3, "A.B.C.D.E.F.G.H")], [other(1, "ABCDEFGH")]) != {}  # (letters, not the marks between them)


def test_a_song_whose_length_is_not_known_is_taken_for_a_track_only_when_its_title_says_enough() -> None:
    long_title, short_title = Track(1, 1, "Another Brick in the Wall"), Track(1, 2, "Intro")  # (no length)

    assert T.borrow([long_title], [other(1, "Another Brick in the Wall")]) != {}
    assert T.borrow([long_title], [other(1, "Another Brick in the Wall", length=100.0)]) != {}
    assert T.borrow([short_title], [other(1, "Intro")]) == {}
    assert T.borrow([Track(1, 3, "Intro", 180_000)], [other(1, "Intro")]) == {}  # (the song has no length)
    assert T.borrow([Track(1, 3, "Intro", 180_000)], [other(1, "Intro", length=181.0)]) != {}  # (a short title is enough when both lengths agree)


def test_a_song_stands_for_one_track_of_an_album_only() -> None:
    tracks = tracklist(["Mother", "Mother"]).tracks

    assert list(T.borrow(tracks, [other(1, "Mother", length=180.001)])) == [(1, 1)]
    assert list(T.borrow(tracks, [other(1, "Mother", length=180.001), other(2, "Mother", length=180.002)])) == [(1, 1), (1, 2)]


def test_of_two_songs_that_could_be_the_track_the_one_nearest_in_length_is() -> None:
    track = tracklist(["Mother"]).tracks[0]
    near, far = other(2, "Mother", length=181.0), other(1, "Mother", length=185.0)

    assert T.borrow([track], [far, near])[track.place] == near
    assert T.borrow([track], [other(9, "Mother", length=181.0), other(8, "Mother", length=181.0)])[track.place].id == 8  # (equally near: the first song of the library)


def test_a_song_with_no_title_is_not_a_track_of_another_album() -> None:
    assert T.borrow(tracklist(WALL).tracks, [other(1, "", length=180.0), other(2, "  ", length=180.0)]) == {}
    assert T.borrow([], [other(1, "Mother", length=180.0)]) == {}


def test_an_album_that_is_named_the_larger_edition_takes_the_one_with_the_most_tracks() -> None:
    editions = [edition("a", 12), edition("b", 12), edition("c", 20, date="2010")]

    assert [one["id"] for one in T.pick_releases(editions, 2)][0] == "a"
    assert [one["id"] for one in T.pick_releases(editions, 2, larger=True)] == ["c", "a"]
    assert [one["id"] for one in T.pick_releases([edition("a", 12), edition("b", 12)], 2, larger=True)] == ["a"]  # (when none is larger, the usual one)


def test_the_tracklist_of_an_album_that_says_it_is_the_deluxe_edition_is_the_deluxe_one_even_when_the_library_has_only_its_extra_songs() -> None:
    deluxe = WALL + ["Hey You", "Comfortably Numb"]
    fake = Fake([group(id="g1")], {"g1": [edition("usual1", 6), edition("usual2", 6), edition("deluxe", 8)]}, {"usual1": full("usual1", WALL), "deluxe": full("deluxe", deluxe)})

    found = T.look_up(fake, "Pink Floyd", "The Wall (Deluxe Edition)", songs("Hey You", "Comfortably Numb"))

    assert found is not None and found.tracklist.release == "deluxe" and found.match.share(2) == 1.0
    assert [call for call in fake.asked if call[0] == "release"] == [("release", "deluxe")]
    assert fake.asked[0] == ("search", 'releasegroup:"The Wall" AND artist:"Pink Floyd"')  # (the name asked for is the album's, whatever edition)

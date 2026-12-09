"""Albums that were cut into pieces (ingest/workalbums.py): a work of many parts whose every part is an album of one song, proposed as the albums they are."""

from __future__ import annotations

from dataclasses import replace

import pytest

from musictoolkit.ingest import workalbums
from musictoolkit.ingest.albumfix import Song

ARTIST = "Composer A/Performer One"


def song(number: int, title: str, album: str | None = None, *, artist: str = ARTIST, credit: str = "Composer A", track: int = 0, disc: int = 0, writable: bool = True) -> Song:
    return Song(number, f"/music/{number}.flac", title, artist, credit, title if album is None else album, track, disc, writable)


def etudes(opus: int, count: int, start: int = 100, **more: object) -> list[Song]:
    return [song(start + n, f"{count} Études, Op. {opus}: No. {n} in C Major", **more) for n in range(1, count + 1)]  # type: ignore[arg-type]


def after(songs: list[Song], proposal: workalbums.Proposal) -> list[Song]:
    """The songs as they would be once the edits are written."""
    edits = {song_id: changes for album in proposal.albums for song_id, changes in album.edits}
    out = []
    for each in songs:
        changes = edits.get(each.id, {})
        out.append(replace(each, album=changes.get("album", each.album), track=changes.get("track_number", each.track), disc=changes.get("disc_number", each.disc)))
    return out


@pytest.mark.parametrize(
    ("title", "expected"),
    [
        ("12 Études, Op. 10: No. 1 in C Major", ("12 Études, Op. 10", "No. 1 in C Major")),
        ('The Four Seasons: Concerto No. 1 in E Major, RV 269 "La primavera": I. Allegro', ('The Four Seasons: Concerto No. 1 in E Major, RV 269 "La primavera"', "I. Allegro")),
        ("Work :   Part", ("Work", "Part")),
        ("  Work:  Part  of it ", ("Work", "Part of it")),
        ("No colon at all", None),
        ("A:B", None),
        ("A: Part", None),
        ("Ab: P", ("Ab", "P")),
        ("Time: 3:45", ("Time", "3:45")),
        (": Part", None),
        ("W: ", None),
        ("", None),
        (None, None),
    ],
)
def test_a_title_is_work_and_part_at_its_last_colon_and_space(title: object, expected: object) -> None:
    assert workalbums.split_title(title) == expected


def test_the_parts_of_a_work_are_in_the_order_they_say() -> None:
    parts = ["No. 10 in A-Flat Major", "No. 2 in A Minor", "No. 1 in C Major", "No. 12 in C Minor"]
    assert sorted(parts, key=workalbums.part_key) == ["No. 1 in C Major", "No. 2 in A Minor", "No. 10 in A-Flat Major", "No. 12 in C Minor"], "numbers, not letters: 10 after 2"
    movements = ["IV. Finale", "II. Largo", "I. Allegro", "III. Presto", "ix. Coda"]
    assert sorted(movements, key=workalbums.part_key)[:4] == ["I. Allegro", "II. Largo", "III. Presto", "IV. Finale"], "roman numerals"
    assert workalbums.part_key("ix. Coda")[1] == 9 and workalbums.part_key("IV. Finale")[1] == 4 and workalbums.part_key("XIV. Presto")[1] == 14
    assert workalbums.part_key("3. Presto")[1] == 3 and workalbums.part_key("3) Presto")[1] == 3 and workalbums.part_key("3 - Presto")[1] == 3
    goldberg = ["Variatio 10 a 1 Clav.", "Aria da Capo", "Variatio 2 a 1 Clav.", "Aria", "Variatio 1 a 1 Clav."]
    assert sorted(goldberg, key=workalbums.part_key) == ["Aria", "Variatio 1 a 1 Clav.", "Variatio 2 a 1 Clav.", "Variatio 10 a 1 Clav.", "Aria da Capo"], "an Aria first, a da Capo last"
    preludes = ["Prelude in E Minor, BWV 941", "Prelude in A Minor, BWV 942", "Prelude in C Major, BWV 939"]
    assert sorted(preludes, key=workalbums.part_key)[0] == "Prelude in C Major, BWV 939", "the first number in a name that has one"
    assert workalbums.part_key("Theme")[0] == 0 and workalbums.part_key("Theme 3")[0] == 1, "an opening word only opens a part that has no number"
    assert workalbums.part_key("Finale")[0] == 2 and workalbums.part_key("Reprise of it")[0] == 2 and workalbums.part_key("Plain")[0] == 1
    assert workalbums.part_key("")[2] == "" and workalbums.part_key(None)[1] == 10**9


def test_every_part_of_a_work_that_is_an_album_of_one_song_becomes_one_album_in_order() -> None:
    songs = etudes(10, 12) + etudes(25, 12, start=200)
    songs = songs[::-1]  # (not in the order of the work)
    proposal = workalbums.propose(songs)
    assert (proposal.songs, proposal.albums_now, proposal.one_song_now, proposal.albums_after, proposal.saved, proposal.untouched) == (24, 24, 24, 2, 22, 0)
    first, second = proposal.albums
    assert (first.name, first.credit, first.performer, first.named_from, len(first.rows), first.was_albums) == ("12 Études, Op. 10", "Composer A", ARTIST, "work", 12, 12)
    assert second.name == "12 Études, Op. 25" and len(second.rows) == 12
    assert [row.track for row in first.rows] == list(range(1, 13)) and [row.id for row in first.rows] == list(range(101, 113)), "in the order of the numbers, whatever the order they came in"
    assert [row.part for row in first.rows][:3] == ["No. 1 in C Major", "No. 2 in C Major", "No. 3 in C Major"]
    assert (first.id, second.id) == (1, 2) and first.key != second.key
    edits = dict(first.edits)
    assert edits[101] == {"album": "12 Études, Op. 10", "track_number": 1} and edits[112]["track_number"] == 12, "the songs have no disc number, and none is written"
    assert first.changed == 12 and sum(a.changed for a in proposal.albums) == 24


def test_a_work_spelt_two_ways_is_one_work_and_takes_the_commonest_spelling() -> None:
    songs = [song(n, f"24 Préludes, Op. 28: No. {n} in C") for n in range(1, 6)] + [song(6, "24 Preludes, Op. 28: No. 6 in B Minor"), song(7, "24 PRÉLUDES,  Op. 28: No. 7 in A")]
    proposal = workalbums.propose(songs)
    assert [album.name for album in proposal.albums] == ["24 Préludes, Op. 28"]
    assert len(proposal.albums[0].rows) == 7


def test_the_album_that_the_songs_already_have_is_the_name_when_they_agree_on_it() -> None:
    aria = song(1, "Goldberg Variations, BWV 988: Aria", "Bach: The Goldberg Variations, BWV 988")
    others = [song(10 + n, f"Goldberg Variations, BWV 988: Variatio {n} a 1 Clav.") for n in range(1, 4)]
    da_capo = song(50, "Goldberg Variations, BWV 988: Aria da Capo")
    proposal = workalbums.propose([da_capo, *others[::-1], aria])
    (album,) = proposal.albums
    assert (album.name, album.named_from) == ("Bach: The Goldberg Variations, BWV 988", "album")
    assert [row.part for row in album.rows] == ["Aria", "Variatio 1 a 1 Clav.", "Variatio 2 a 1 Clav.", "Variatio 3 a 1 Clav.", "Aria da Capo"]
    assert [row.track for row in album.rows] == [1, 2, 3, 4, 5]
    assert 1 not in dict(album.edits) or "album" not in dict(album.edits)[1], "the song that has the album already is not written its name again"
    assert dict(album.edits)[50]["album"] == "Bach: The Goldberg Variations, BWV 988"


def test_two_real_names_in_one_work_are_no_name_and_the_work_is_used() -> None:
    songs = [song(1, "Suite, BWV 1: Prelude", "Record A"), song(2, "Suite, BWV 1: Allemande", "Record B"), song(3, "Suite, BWV 1: Courante")]
    (album,) = workalbums.propose(songs).albums
    assert (album.name, album.named_from) == ("Suite, BWV 1", "work")


def test_every_work_is_named_after_itself_when_the_names_are_not_to_be_used() -> None:
    songs = [song(1, "Suite, BWV 1: Prelude", "Some Record"), song(2, "Suite, BWV 1: Allemande"), song(3, "Other, BWV 2: Prelude", "Some Record"), song(4, "Other, BWV 2: Fugue")]
    named = workalbums.propose(songs, use_names=False)
    assert sorted(album.name for album in named.albums) == ["Other, BWV 2", "Suite, BWV 1"]
    assert all(album.named_from == "work" for album in named.albums)
    used = workalbums.propose(songs)
    assert [album.name for album in used.albums] == ["Some Record"] and len(used.albums[0].rows) == 4, "the two works that one record has are that one record"


def test_two_works_of_a_record_that_the_songs_name_are_one_album_in_the_order_of_the_works() -> None:
    songs = [song(n, f"12 Études, Op. 25: No. {n} in C", "Études Opp. 10 & 25" if n == 1 else None, track=0) for n in range(1, 4)]
    songs += [song(10 + n, f"12 Études, Op. 10: No. {n} in C", "Études Opp. 10 & 25" if n == 2 else None) for n in range(1, 4)]
    (album,) = workalbums.propose(songs).albums
    assert album.name == "Études Opp. 10 & 25" and album.works == ["12 Études, Op. 10", "12 Études, Op. 25"]
    assert [row.title for row in album.rows] == [f"12 Études, Op. 10: No. {n} in C" for n in (1, 2, 3)] + [f"12 Études, Op. 25: No. {n} in C" for n in (1, 2, 3)]
    assert [row.track for row in album.rows] == [1, 2, 3, 4, 5, 6], "numbered across the works"


def test_a_work_with_one_song_and_a_title_with_no_colon_are_left_as_they_are() -> None:
    songs = [song(1, "Lone Work, Op. 1: Allegro"), song(2, "Nocturne No. 19 in E Minor, Op. 72"), *etudes(10, 3)]
    proposal = workalbums.propose(songs)
    assert [album.name for album in proposal.albums] == ["3 Études, Op. 10"]
    assert proposal.untouched == 2 and proposal.left_albums == 2 and proposal.albums_now == 5 and proposal.albums_after == 3 and proposal.saved == 2
    touched = {song_id for album in proposal.albums for song_id, _ in album.edits}
    assert touched == {101, 102, 103}


def test_a_song_of_a_work_of_one_song_joins_the_album_of_its_own_name_that_its_performer_has_here() -> None:
    songs = [song(1, "Suite, BWV 1: Prelude", "Record A"), song(2, "Suite, BWV 1: Allemande", "Record A"), song(3, "Other, BWV 2: Gigue", "Record A")]
    (album,) = workalbums.propose(songs).albums
    assert album.name == "Record A" and len(album.rows) == 3
    assert sorted(row.part for row in album.rows) == ["Allemande", "Gigue", "Prelude"]
    alone = [song(1, "Suite, BWV 1: Prelude", "Record A"), song(2, "Suite, BWV 1: Allemande", "Record A"), song(3, "Other, BWV 2: Gigue", "Record B")]
    (album,) = workalbums.propose(alone).albums
    assert len(album.rows) == 2, "not into an album of another name"


def test_two_performers_of_one_work_are_two_albums_and_are_named_apart() -> None:
    one = [song(n, f"Sonata, Op. 1: Movement {n}", artist="Composer A/Pianist One") for n in range(1, 4)]
    two = [song(10 + n, f"Sonata, Op. 1: Movement {n}", artist="Composer A/Pianist Two") for n in range(1, 4)]
    proposal = workalbums.propose(one + two)
    assert sorted(album.name for album in proposal.albums) == ["Sonata, Op. 1 (Pianist One)", "Sonata, Op. 1 (Pianist Two)"]
    assert all("album" in changes and changes["album"].startswith("Sonata, Op. 1 (Pianist") for album in proposal.albums for _, changes in album.edits)
    assert len({album.key for album in proposal.albums}) == 2
    assert workalbums.performer_of("Composer A/Pianist One/Orchestra X") == "Pianist One, Orchestra X" and workalbums.performer_of("Only") == "Only" and workalbums.performer_of("") == ""
    assert [album.name for album in workalbums.propose(one).albums] == ["Sonata, Op. 1"], "one performer is not told apart from anybody"


def test_the_numbers_the_songs_have_are_kept_when_every_song_has_its_own() -> None:
    songs = [song(n, f"Suite, BWV 1: Movement {n}", track=n * 2, disc=1) for n in range(1, 4)]
    (album,) = workalbums.propose(songs).albums
    assert [row.track for row in album.rows] == [2, 4, 6]
    assert all("track_number" not in changes and "disc_number" not in changes for _, changes in album.edits), "only the album name is written"
    doubled = [song(1, "Suite, BWV 1: A", track=1), song(2, "Suite, BWV 1: B", track=1), song(3, "Suite, BWV 1: C", track=3)]
    assert [row.track for row in workalbums.propose(doubled).albums[0].rows] == [1, 2, 3], "two songs with one number: all are numbered again"
    some = [song(1, "Suite, BWV 1: A", track=1), song(2, "Suite, BWV 1: B"), song(3, "Suite, BWV 1: C", track=3)]
    assert [row.track for row in workalbums.propose(some).albums[0].rows] == [1, 2, 3]


def test_a_disc_number_is_written_only_where_the_songs_of_an_album_do_not_say_one_disc() -> None:
    none = [song(n, f"Suite, BWV 1: Movement {n}") for n in range(1, 4)]
    one = [song(n, f"Suite, BWV 1: Movement {n}", disc=1) for n in range(1, 4)]
    mixed = [song(1, "Suite, BWV 1: A"), song(2, "Suite, BWV 1: B", disc=1), song(3, "Suite, BWV 1: C", disc=2)]
    discs = lambda songs: [changes.get("disc_number") for _, changes in workalbums.propose(songs).albums[0].edits]  # noqa: E731
    assert discs(none) == [None, None, None] and discs(one) == [None, None, None], "no disc at all, and disc 1 for all, are one disc: nothing to write"
    assert discs(mixed) == [1, None, 1], "discs that differ are all made disc 1 (the one that is already is left alone)"


def test_the_albums_say_how_many_songs_are_given_each_thing() -> None:
    songs = [
        song(1, "Suite, BWV 1: A", track=1, disc=1),  # (its album is a copy of its title: the name is written)
        song(2, "Suite, BWV 1: B", "Suite, BWV 1", disc=1),  # (its album is right; its number is not)
        song(3, "Suite, BWV 1: C", "Suite, BWV 1", disc=1),
    ]
    (album,) = workalbums.propose(songs).albums
    said = album.to_dict()
    assert (said["changed"], said["album_set"], said["track_set"], said["disc_set"]) == (3, 1, 2, 0)
    assert dict(album.edits) == {1: {"album": "Suite, BWV 1"}, 2: {"track_number": 2}, 3: {"track_number": 3}}
    mixed = [song(n, f"Suite, BWV 1: Movement {n}", track=n, disc=n) for n in range(1, 4)]
    said = workalbums.propose(mixed).albums[0].to_dict()
    assert (said["changed"], said["album_set"], said["track_set"], said["disc_set"]) == (3, 3, 0, 2), "discs 2 and 3 are made disc 1; the song that is on it is left"


def test_a_song_that_cannot_be_written_to_is_counted_and_not_edited() -> None:
    songs = [song(1, "Suite, BWV 1: A"), song(2, "Suite, BWV 1: B", writable=False), song(3, "Suite, BWV 1: C")]
    (album,) = workalbums.propose(songs).albums
    assert album.unwritable == 1 and {song_id for song_id, _ in album.edits} == {1, 3} and album.changed == 2
    assert len(album.rows) == 3 and album.to_dict()["unwritable"] == 1


def test_what_is_written_is_what_the_albums_then_are_and_nothing_is_proposed_again() -> None:
    songs = etudes(10, 4) + etudes(25, 4, start=200) + [song(300, "Plain title")]
    first = workalbums.propose(songs)
    written = after(songs, first)
    second = workalbums.propose(written)
    assert [(album.name, len(album.rows)) for album in second.albums] == [(album.name, len(album.rows)) for album in first.albums]
    assert all(not album.edits for album in second.albums), "every song is as it should be"
    assert (second.albums_now, second.albums_after, second.saved) == (3, 3, 0)


def test_the_page_is_told_the_albums_and_how_many_songs_each_lists() -> None:
    proposal = workalbums.propose(etudes(10, 100))
    (album,) = proposal.albums
    assert len(album.rows) == 100 and len(album.to_dict()["rows"]) == workalbums.SHOWN_SONGS and album.to_dict()["songs"] == 100
    shown = proposal.to_dict()
    assert (shown["artist"], shown["songs"], shown["albums_now"], shown["albums_after"], shown["saved"], shown["untouched"]) == ("Composer A", 100, 100, 1, 99, 0)
    assert shown["albums"][0]["album"] == "100 Études, Op. 10" and shown["albums"][0]["rows"][0]["part"] == "No. 1 in C Major" and shown["albums"][0]["rows"][0]["was"].startswith("100 Études")


def test_the_artists_that_were_cut_into_pieces_are_found_and_the_others_are_not() -> None:
    classical = etudes(10, 12) + etudes(25, 12, start=200)
    other = [song(500 + n, f"Rock Song {n}", artist="Band", credit="Band") for n in range(30)]
    with_colons = [song(600 + n, f"Intro: Part {n}", f"Real Album {n // 3}", artist="Colon Band", credit="Colon Band") for n in range(9)]
    found = workalbums.candidates(classical + other + with_colons)
    assert [proposal.artist for proposal in found] == ["Composer A"] and found[0].saved == 22
    small = etudes(10, 4)
    assert workalbums.candidates(small) == [], "three albums fewer is not enough to be offered"
    assert [p.artist for p in workalbums.candidates(etudes(10, 5))] == ["Composer A"]
    assert workalbums.candidates([]) == []


def test_the_songs_of_an_artist_are_the_songs_filed_under_that_credit_before_its_guests() -> None:
    songs = [song(1, "A: b"), song(2, "C: d", credit="Composer A feat. Guest"), song(3, "E: f", credit="The Composer A"), song(4, "G: h", credit="Other", artist="Other/Someone")]
    assert [each.id for each in workalbums.artist_songs(songs, "Composer A")] == [1, 2, 3]
    assert [each.id for each in workalbums.artist_songs(songs, "Composer A/Performer")] == [1, 2, 3]
    assert workalbums.artist_songs(songs, "") == [] and workalbums.artist_songs(songs, "Nobody") == []


# ------------------------------------------------------------ what the mutants asked of the tests


def test_an_opening_is_first_only_when_a_part_starts_with_it_and_has_no_number() -> None:
    assert workalbums.part_key("Aria")[0] == 0 and workalbums.part_key("Theme and Variations")[0] == 0
    assert workalbums.part_key("Zeta Theme")[0] == 1 and workalbums.part_key("Variation on a Theme")[0] == 1
    assert workalbums.part_key("1. Aria")[0] == 1, "an opening that is numbered is where its number puts it"
    assert workalbums.part_key("Allegro da Capo")[0] == 2 and workalbums.part_key("Allegro")[0] == 1
    songs = [song(1, "Suite, BWV 1: Zeta Theme"), song(2, "Suite, BWV 1: Alpha")]
    assert [row.part for row in workalbums.propose(songs).albums[0].rows] == ["Alpha", "Zeta Theme"]


def test_the_songs_of_an_album_are_in_the_order_of_their_parts_whatever_order_or_numbers_they_came_with() -> None:
    songs = [song(1, "Suite, BWV 1: III. Gigue"), song(2, "Suite, BWV 1: I. Prelude"), song(3, "Suite, BWV 1: II. Allemande")]
    (album,) = workalbums.propose(songs).albums
    assert [row.part for row in album.rows] == ["I. Prelude", "II. Allemande", "III. Gigue"] and [row.track for row in album.rows] == [1, 2, 3]
    assert dict(album.edits)[2]["track_number"] == 1 and dict(album.edits)[1]["track_number"] == 3
    unnumbered = [song(1, "Suite, BWV 1: B"), song(2, "Suite, BWV 1: A")]
    assert [row.part for row in workalbums.propose(unnumbered).albums[0].rows] == ["A", "B"], "by name where there is no number, whatever their ids"
    tied = [song(5, "Suite, BWV 1: Allegro"), song(3, "Suite, BWV 1: Allegro"), song(4, "Suite, BWV 1: Adagio")]
    assert [row.id for row in workalbums.propose(tied).albums[0].rows] == [4, 3, 5], "the same part twice: the lower id first"


def test_the_works_of_a_record_and_the_albums_are_in_the_order_of_their_numbers_not_their_letters() -> None:
    songs = [song(1, "Sonata No. 10: Allegro"), song(2, "Sonata No. 10: Adagio"), song(3, "Sonata No. 9: Allegro"), song(4, "Sonata No. 9: Adagio")]
    assert [album.name for album in workalbums.propose(songs).albums] == ["Sonata No. 9", "Sonata No. 10"]
    record = [song(1, "Op. 10: x", "Études"), song(2, "Op. 10: y", "Études"), song(3, "Op. 9: x", "Études"), song(4, "Op. 9: y", "Études")]
    (album,) = workalbums.propose(record).albums
    assert album.works == ["Op. 9", "Op. 10"]


def test_no_name_is_the_songs_of_no_artist() -> None:
    nameless = [song(n, f"Suite, BWV 1: Part {n}", credit="", artist="") for n in range(1, 4)]
    assert workalbums.artist_songs(nameless, "") == [] and workalbums.artist_songs(nameless, "  ") == []


def test_the_artist_of_a_look_is_the_commonest_credit_and_the_albums_now_are_counted_by_credit_and_name_in_any_case() -> None:
    songs = [song(1, "Suite, BWV 1: A", "Alpha", credit="Z Composer"), song(2, "Suite, BWV 1: B", "ALPHA", credit="Z Composer"), song(3, "Other", "Alpha", credit="Composer A"),
             song(4, "Other 2", "Beta", credit="Composer A"), song(5, "Other 3", "Beta", credit="Composer A"), song(6, "Other 4", "Gamma", credit="Composer A")]
    proposal = workalbums.propose(songs)
    assert proposal.artist == "Composer A", "the credit that most songs have, not the first"
    assert (proposal.albums_now, proposal.one_song_now) == (4, 2), "(Z Composer, alpha), (Composer A, alpha), (Composer A, beta) and (Composer A, gamma); the first of these is two songs, beta is two, so only two albums have one"


def test_an_album_that_is_only_the_name_of_the_work_is_not_a_name_of_its_own() -> None:
    songs = [song(1, "Suite, BWV 1: A", "Suite, BWV 1"), song(2, "Suite, BWV 1: B", "Suite, BWV 1")]
    (album,) = workalbums.propose(songs).albums
    assert (album.name, album.named_from) == ("Suite, BWV 1", "work")


def test_a_song_whose_album_is_its_own_title_does_not_join_an_album_of_that_name() -> None:
    work = [song(1, "Suite, BWV 1: A", "Odd: Piece"), song(2, "Suite, BWV 1: B", "Odd: Piece")]  # a real album, named "Odd: Piece"
    single = song(3, "Odd: Piece")  # its album is its title: a work of one song ("Odd")
    proposal = workalbums.propose(work + [single])
    assert [album.name for album in proposal.albums] == ["Odd: Piece"] and len(proposal.albums[0].rows) == 2 and proposal.untouched == 1


def test_a_song_of_a_work_of_one_song_joins_the_album_that_it_names_only_when_the_names_are_used() -> None:
    work = [song(1, "Suite, BWV 1: A"), song(2, "Suite, BWV 1: B")]
    single = song(3, "Other: Part", "Suite, BWV 1")  # its album is the name that the work has
    with_names = workalbums.propose(work + [single])
    without = workalbums.propose(work + [single], use_names=False)
    assert [(album.name, len(album.rows)) for album in with_names.albums] == [("Suite, BWV 1", 3)] and with_names.untouched == 0
    assert [(album.name, len(album.rows)) for album in without.albums] == [("Suite, BWV 1", 2)] and without.untouched == 1


@pytest.mark.parametrize("by_album_first", [True, False])
def test_two_works_that_end_up_with_one_name_are_one_album_named_from_the_album_when_any_of_them_names_it(by_album_first: bool) -> None:
    by_name = [song(n, f"Études: Part {n}") for n in (1, 2)]  # named after the work
    by_album = [song(n, f"Other Work: Part {n}", "Études") for n in (3, 4)]  # a real album of that name
    (album,) = workalbums.propose(by_album + by_name if by_album_first else by_name + by_album).albums
    assert (album.name, album.named_from, len(album.rows)) == ("Études", "album", 4)
    both_by_name = workalbums.propose([song(1, "Études: Part 1"), song(2, "Études: Part 2"), song(3, "Etudes: Part 3"), song(4, "Etudes: Part 4")]).albums
    assert [(a.named_from, len(a.rows)) for a in both_by_name] == [("work", 4)]


def test_the_name_of_an_album_that_two_works_share_is_its_commonest_spelling_and_its_credit_and_performer_are_the_commonest_too() -> None:
    songs = [
        song(1, "Op. 1: a", "Etudes", credit="Z", artist=ARTIST.lower()), song(2, "Op. 1: b", "Etudes", credit="Z", artist=ARTIST.lower()),
        song(3, "Op. 2: a", "Études", credit="Composer A", artist=ARTIST), song(4, "Op. 2: b", "Études", credit="Composer A", artist=ARTIST), song(5, "Op. 2: c", "Études", credit="Composer A", artist=ARTIST),
    ]
    (album,) = workalbums.propose(songs).albums
    assert (album.name, album.credit, album.performer, len(album.rows)) == ("Études", "Composer A", ARTIST, 5)
    assert album.works == ["Op. 1", "Op. 2"]


def test_an_album_says_how_many_albums_its_songs_are_on_now_and_what_each_song_is_on_now() -> None:
    one = [song(1, "Suite, BWV 1: A", "Real"), song(2, "Suite, BWV 1: B", "Real")]
    (album,) = workalbums.propose(one).albums
    assert album.was_albums == 1 and [row["was"] for row in album.to_dict()["rows"]] == ["Real", "Real"]
    many = [song(1, "Suite, BWV 1: A"), song(2, "Suite, BWV 1: B"), song(3, "Suite, BWV 1: C")]
    (album,) = workalbums.propose(many).albums
    assert album.was_albums == 3 and [row["was"] for row in album.to_dict()["rows"]] == ["Suite, BWV 1: A", "Suite, BWV 1: B", "Suite, BWV 1: C"]


def test_works_of_another_credit_that_have_the_same_name_are_not_told_apart_by_their_performers() -> None:
    first = [song(n, "Sonata, Op. 1: Part", credit="Composer A", artist="Composer A/Pianist One") for n in (1, 2)]
    second = [song(n, "Sonata, Op. 1: Part", credit="Composer B", artist="Composer B/Pianist Two") for n in (3, 4)]
    proposal = workalbums.propose(first + second)
    assert [album.name for album in proposal.albums] == ["Sonata, Op. 1", "Sonata, Op. 1"] and len({album.key for album in proposal.albums}) == 2


def test_a_performer_whose_name_is_in_the_name_of_the_album_is_not_added_to_it() -> None:
    one = [song(n, f"Sonata, Op. 1: Part {n}", "Pianist One plays Sonata", artist="Composer A/Pianist One") for n in (1, 2)]
    two = [song(n, f"Sonata, Op. 1: Part {n}", "Pianist One plays Sonata", artist="Composer A/Pianist Two") for n in (3, 4)]
    assert sorted(album.name for album in workalbums.propose(one + two).albums) == ["Pianist One plays Sonata", "Pianist One plays Sonata (Pianist Two)"]


def test_blank_parts_of_an_artist_are_not_performers() -> None:
    assert workalbums.performer_of("Composer A//Pianist One") == "Pianist One" and workalbums.performer_of("/Pianist One/ ") == "Pianist One"
    assert workalbums.performer_of("Composer A/Pianist One/Orchestra X") == "Pianist One, Orchestra X"


def test_no_more_than_eighty_songs_of_an_album_are_listed_and_it_says_how_many_it_has() -> None:
    songs = [song(n, f"Symphony: Part {n:03d}") for n in range(1, 86)]
    (album,) = workalbums.propose(songs).albums
    said = album.to_dict()
    assert len(album.rows) == 85 and said["songs"] == 85 and len(said["rows"]) == 80 == workalbums.SHOWN_SONGS


def test_songs_with_no_artist_are_not_offered_as_an_artist_whose_albums_are_in_pieces() -> None:
    nameless = [song(n, f"Suite: Part {n}", artist="", credit="") for n in range(1, 9)]
    assert workalbums.candidates(nameless) == []
    named = [song(n, f"Suite: Part {n}", credit="Composer A") for n in range(1, 9)]
    assert [found.artist for found in workalbums.candidates(nameless + named)] == ["Composer A"]


def test_the_artists_with_most_albums_to_save_come_first() -> None:
    small = [song(n, f"Suite: Part {n}", credit="Composer A", artist="Composer A/X") for n in range(1, 6)]  # five albums become one: four saved
    large = [song(100 + n, f"Symphony: Part {n}", credit="Composer B", artist="Composer B/Y") for n in range(1, 9)]  # eight become one: seven saved
    assert [found.artist for found in workalbums.candidates(small + large)] == ["Composer B", "Composer A"]
    assert [found.artist for found in workalbums.candidates(large + small)] == ["Composer B", "Composer A"]


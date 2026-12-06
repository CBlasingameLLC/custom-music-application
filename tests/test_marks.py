"""What a person says is wrong with an artist, an album or a song (ingest/marks.py), and that the mixes take their word above everything else (recommend/facets.py, ingest/mixfacts.py)."""

from __future__ import annotations

from pathlib import Path

import pytest

from musictoolkit.db.connection import connect
from musictoolkit.ingest import artistgenres, marks, mixfacts
from musictoolkit.recommend import facets
from musictoolkit.web import mixes


@pytest.fixture
def conn(tmp_path: Path):
    mixfacts.forget()
    db = connect(tmp_path / "library.db")
    yield db
    db.close()


def add(conn, title: str, artist: str = "Band", genre: str | None = None, year: int | None = None, album: str = "Album", album_artist: str | None = None) -> int:
    cursor = conn.execute(
        "INSERT INTO tracks (file_path, title, artist, album_artist, album, genre, year, duration_seconds) VALUES (?, ?, ?, ?, ?, ?, ?, 200)",
        (f"/music/{artist}/{album}/{title}.mp3", title, artist, album_artist, album, genre, year),
    )
    conn.commit()
    return cursor.lastrowid


def song(number: int, artist: str = "Band", album: str = "Album", album_artist: str = "") -> facets.Song:
    return facets.Song(number, artist, album_artist, album, f"Song {number}", "", 0)


# ------------------------------------------------------------ what can be said


@pytest.mark.parametrize(
    ("field", "value", "kept"),
    [
        ("family", "metal", "metal"), ("family", "  Hip-Hop ", "hip-hop"), ("family", "NONE", "none"), ("family", "none", "none"), ("family", "grunge", None), ("family", "", None), ("family", None, None),
        ("year", "1999", "1999"), ("year", 1999, "1999"), ("year", " 1970 ", "1970"), ("year", "none", "none"), ("year", "None", "none"), ("year", "1899", None), ("year", "2999", None),
        ("year", "nineteen", None), ("year", "", None), ("year", "19.5", None), ("year", None, None), ("colour", "red", None),
    ],
)
def test_a_kind_of_music_a_year_or_none_can_be_said(field: str, value: object, kept: str | None) -> None:
    assert marks.clean(field, value, last=2026) == kept


def test_the_last_year_that_can_be_said_is_the_last_that_can_be_right() -> None:
    assert marks.clean("year", "2026", last=2026) == "2026" and marks.clean("year", "2027", last=2026) is None
    assert marks.clean("year", "1900", last=2026) == "1900" and marks.clean("year", "1899", last=2026) is None


def test_the_subjects_are_named_as_the_library_names_them() -> None:
    assert marks.artist_subject("The Band feat. Guest") == ("band", "The Band")
    assert marks.artist_subject("Composer A/Performer One") == ("composera", "Composer A")
    assert marks.artist_subject("  ") == ("", "")
    assert marks.artist_subject("  Some    Band  ")[1] == "Some Band", "spaces made one, and none at the ends"
    assert marks.album_key_of("Band", "Graduation") != marks.album_key_of("Band", "Graduation (Deluxe Edition)"), "a deluxe edition is an album of its own"
    assert marks.album_key_of("Band", "Dirt") == marks.album_key_of("Band", "Dirt (2022 Remaster)"), "a remaster is the same album"
    assert marks.album_key_of("The Band", "Album") == marks.album_key_of("band feat. Guest", "ALBUM")
    assert marks.album_subject("Band", " Some   Album ") == (marks.album_key_of("Band", "Some Album"), "Band: Some Album")


# ------------------------------------------------------------ what is kept


def test_a_mark_is_kept_said_again_replaces_it_and_it_can_be_taken_back(conn) -> None:
    first = marks.save(conn, "artist", "band", "Band", "family", "rock")
    again = marks.save(conn, "artist", "band", "The Band", "family", "Jazz")
    assert again.id == first.id and (again.value, again.label) == ("jazz", "The Band")
    other = marks.save(conn, "artist", "band", "Band", "year", "1999")
    assert other.id != first.id and other.said == 1999 and again.said == "jazz"
    assert marks.save(conn, "song", "7", "", "year", "none").label == "7" and marks.save(conn, "song", "7", "", "year", "none").said == "none"
    assert len(marks.read_all(conn)) == 3
    assert marks.remove(conn, first.id) is True and marks.remove(conn, first.id) is False
    assert len(marks.read_all(conn)) == 2
    assert marks.summary(conn) == {"marks": 2, "artist_family": 0, "artist_year": 1, "album_family": 0, "album_year": 0, "song_family": 0, "song_year": 1}


@pytest.mark.parametrize(
    ("kind", "key", "field", "value", "problem"),
    [("playlist", "x", "family", "rock", "kind must be"), ("artist", "x", "colour", "red", "field must be"), ("artist", "", "family", "rock", "nothing to mark"), ("artist", " | ", "family", "rock", "nothing to mark"),
     ("artist", "x", "family", "grunge", "not a kind of music"), ("artist", "x", "year", "1066", "not a year")],
)
def test_what_cannot_be_marked_is_refused_and_nothing_is_kept(conn, kind: str, key: str, field: str, value: str, problem: str) -> None:
    with pytest.raises(ValueError, match=problem):
        marks.save(conn, kind, key, "Label", field, value)
    assert marks.read_all(conn) == []


def test_a_long_label_is_cut_and_the_newest_mark_comes_first(conn) -> None:
    long = marks.save(conn, "artist", "a", "x " * 400, "family", "rock")
    assert len(long.label) == marks.MAX_LABEL
    conn.execute("UPDATE marks SET created_at = '2020-01-01T00:00:00+00:00'")
    newer = marks.save(conn, "artist", "b", "B", "family", "rock")
    assert [m.id for m in marks.read_all(conn)] == [newer.id, long.id]


# ------------------------------------------------------------ whom a mark reaches


def test_a_mark_of_an_artist_reaches_all_its_songs_and_not_another_artists(conn) -> None:
    marks.save(conn, "artist", "band", "Band", "family", "rock")
    songs = [song(1, "Band"), song(2, "Band feat. Guest"), song(3, "The Band"), song(4, "Other Band"), song(5, "Guest/Band")]
    assert marks.overrides(conn, songs) == {1: {"family": "rock"}, 2: {"family": "rock"}, 3: {"family": "rock"}}


def test_a_mark_of_an_album_reaches_the_songs_of_that_album_of_that_artist_only(conn) -> None:
    key, label = marks.album_subject("Band", "Graduation")
    marks.save(conn, "album", key, label, "year", "2007")
    songs = [song(1, "Band", "Graduation"), song(2, "Band", "graduation"), song(3, "Band", "Graduation (Deluxe Edition)"), song(4, "Band", "Other"), song(5, "Other", "Graduation"), song(6, "Band feat. X", "Graduation"),
             song(7, "Band", "Graduation (2022 Remaster)"), song(8, "Singer", "Graduation", album_artist="Band")]
    assert sorted(marks.overrides(conn, songs)) == [1, 2, 6, 7, 8], "its songs, its remaster and the songs filed under its album artist; not its deluxe edition, not another album, not another artist's"
    assert marks.overrides(conn, songs)[1] == {"year": 2007}


def test_a_mark_of_a_song_reaches_that_song_only(conn) -> None:
    marks.save(conn, "song", "2", "Song 2", "family", "jazz")
    assert marks.overrides(conn, [song(1), song(2), song(3)]) == {2: {"family": "jazz"}}


def test_the_most_particular_word_wins_and_what_is_not_contradicted_stands(conn) -> None:
    key, label = marks.album_subject("Band", "Album")
    marks.save(conn, "artist", "band", "Band", "family", "rock")
    marks.save(conn, "artist", "band", "Band", "year", "1990")
    marks.save(conn, "album", key, label, "family", "jazz")
    marks.save(conn, "song", "2", "Song 2", "year", "none")
    marks.save(conn, "song", "2", "Song 2", "family", "none")
    said = marks.overrides(conn, [song(1), song(2), song(3, album="Elsewhere")])
    assert said[1] == {"family": "jazz", "year": 1990}, "the album over the artist, and the artist's year stands"
    assert said[2] == {"family": "none", "year": "none"}, "the song over all"
    assert said[3] == {"family": "rock", "year": 1990}


def test_no_marks_say_nothing(conn) -> None:
    assert marks.overrides(conn, [song(1)]) == {} and marks.summary(conn)["marks"] == 0


# ------------------------------------------------------------ the facets take their word


def build(**overrides: object) -> facets.Facet:
    plain = facets.Song(1, "Band", "", "Album", "Title", "Alternative Rock", 1994)
    others = [facets.Song(n, "Band", "", "Album", f"T{n}", "Alternative Rock", 1994) for n in range(2, 6)]
    return facets.build([plain, *others], asked_artists={"band": "jazz"}, overrides={1: overrides}, last=2026).facets[1]  # type: ignore[arg-type]


def test_a_kind_of_music_that_was_said_is_above_the_tag_the_artist_and_musicbrainz() -> None:
    assert build() == facets.Facet("rock", "tag", 1994, "tag")
    said = build(family="metal")
    assert (said.family, said.family_source) == ("metal", "mark")


def test_none_leaves_a_song_out_of_the_mixes_of_a_kind_of_music_and_says_why() -> None:
    left = build(family="none")
    assert (left.family, left.family_source) == ("", "none")
    assert build(family="grunge").family == "rock", "not a kind of music: not heard"


def test_a_year_that_was_said_is_above_the_tag_and_none_leaves_a_song_out_of_the_mixes_of_a_decade() -> None:
    said = build(year=1983)
    assert (said.year, said.year_source, said.decade) == (1983, "mark", 1980)
    left = build(year="none")
    assert (left.year, left.year_source, left.decade) == (0, "none", 0)
    assert build(year=1066).year == 1994, "a year that cannot be right is not heard"
    assert build(year=1970).year == 1970, "a person may say 1970: it is the year then"


def test_the_coverage_counts_what_was_said_and_what_was_left_out() -> None:
    songs = [facets.Song(n, "Band", "", "Album", f"T{n}", "Rock", 1994) for n in range(1, 5)]
    index = facets.build(songs, overrides={1: {"family": "jazz", "year": 1980}, 2: {"family": "none", "year": "none"}}, last=2026)
    coverage = index.coverage()
    assert (coverage["family"], coverage["family_mark"], coverage["decade"], coverage["decade_mark"]) == (3, 1, 3, 1)
    assert 2 not in index.by_decade.get(1990, []) and 2 not in index.by_family.get("rock", [])


# ------------------------------------------------------------ in the mixes


def test_a_mark_changes_what_the_library_places_at_once(conn) -> None:
    ids = [add(conn, f"T{n}", "Band", "Rock", 1994) for n in range(1, 4)]
    before = mixfacts.index(conn)
    assert before.facets[ids[0]].family == "rock"
    marks.save(conn, "artist", "band", "Band", "family", "jazz")
    marks.save(conn, "song", str(ids[1]), "T2", "year", "1975")
    conn.commit()
    after = mixfacts.index(conn)
    assert after is not before
    assert [after.facets[i].family for i in ids] == ["jazz", "jazz", "jazz"]
    assert (after.facets[ids[1]].year, after.facets[ids[1]].year_source) == (1975, "mark")
    marks.save(conn, "artist", "band", "Band", "family", "metal")  # (the same length, another word)
    conn.commit()
    assert mixfacts.index(conn).facets[ids[0]].family == "metal"
    assert mixfacts.index(conn) is mixfacts.index(conn)
    marks.remove(conn, marks.read_all(conn)[-1].id)
    conn.commit()
    assert mixfacts.index(conn).facets[ids[0]].family in ("rock", "metal")


def test_the_signature_of_the_library_moves_when_a_mark_changes(conn) -> None:
    add(conn, "T", "Band", "Rock", 1994)
    one = tuple(conn.execute(mixfacts.SIGNATURE).fetchone())
    marks.save(conn, "artist", "band", "Band", "family", "metal")
    conn.commit()
    two = tuple(conn.execute(mixfacts.SIGNATURE).fetchone())
    marks.save(conn, "artist", "band", "Band", "family", "rock")
    conn.commit()
    three = tuple(conn.execute(mixfacts.SIGNATURE).fetchone())
    assert len({one, two, three}) == 3, "said, and said another way with as many letters"


def test_the_songs_of_a_kind_and_of_a_decade_are_those_that_were_said_and_not_those_left_out(conn) -> None:
    rock = [add(conn, f"R{n}", f"Rocker {n % 3}", "Rock", 1990 + n % 10) for n in range(14)]
    wrong, left = add(conn, "Wrong", "Mixed Up", "Rock", 1991), add(conn, "Left Out", "Mixed Up Too", "Rock", 1992)
    marks.save(conn, "song", str(wrong), "Wrong", "family", "jazz")
    marks.save(conn, "song", str(left), "Left Out", "family", "none")
    conn.commit()
    placed = mixfacts.index(conn)
    assert wrong in placed.by_family["jazz"] and wrong not in placed.by_family["rock"]
    assert left not in placed.by_family["rock"] and not any(left in ids for ids in placed.by_family.values())
    assert set(placed.by_family["rock"]) == set(rock), "the rest of the artist's kind is what it was"
    assert left in placed.by_decade[1990], "left out of the kinds, not of the decades"
    marks.save(conn, "song", str(left), "Left Out", "year", "none")
    conn.commit()
    assert not any(left in ids for ids in mixfacts.index(conn).by_decade.values())


def test_a_mix_of_a_kind_of_music_holds_what_was_said_and_not_what_was_left_out(conn) -> None:
    rock = [add(conn, f"R{n}", f"Rocker {n % 3}", "Rock", 1990 + n) for n in range(14)]
    jazz = [add(conn, f"J{n}", "Jazzer", "Jazz", 1960 + n) for n in range(11)]
    wrong, left = add(conn, "Wrong", "Mixed Up", "Rock", 1991), add(conn, "Left Out", "Mixed Up Too", "Rock", 1992)
    marks.save(conn, "song", str(wrong), "Wrong", "family", "jazz")
    marks.save(conn, "song", str(left), "Left Out", "family", "none")
    conn.commit()

    def members(mix_id: str) -> set[int]:
        found = mixes.build(conn, mix_id, size=100, seed=3)
        assert found is not None, mix_id
        return {track["id"] for track in found["tracks"]}

    jazz_mix, rock_mix = members("family-jazz"), members("family-rock")
    assert jazz_mix == {*jazz, wrong}, "twelve songs make a mix, and all of them are in it"
    assert wrong not in rock_mix and left not in rock_mix and rock_mix <= set(rock)
    assert artistgenres.read_all(conn) == {}



def test_a_mark_said_again_has_the_date_of_the_new_saying_and_marks_of_one_second_come_newest_first(conn, monkeypatch: pytest.MonkeyPatch) -> None:
    clock = iter(["2026-12-05T10:00:00+00:00", "2026-12-05T10:00:00+00:00", "2026-12-05T10:00:05+00:00"])
    monkeypatch.setattr(marks, "_now", lambda: next(clock))
    first = marks.save(conn, "artist", "a", "A", "family", "rock")
    second = marks.save(conn, "artist", "b", "B", "family", "rock")
    assert [m.id for m in marks.read_all(conn)] == [second.id, first.id], "the same second: the one said last comes first"
    again = marks.save(conn, "artist", "a", "A", "family", "jazz")
    assert again.created_at == "2026-12-05T10:00:05+00:00" and [m.id for m in marks.read_all(conn)] == [first.id, second.id]


def test_the_overrides_given_to_load_replace_the_marks_and_none_given_reads_them(conn) -> None:
    ids = [add(conn, f"T{n}", "Band", "Rock", 1994) for n in range(1, 4)]
    marks.save(conn, "artist", "band", "Band", "family", "jazz")
    conn.commit()
    assert mixfacts.load(conn).facets[ids[0]].family == "jazz", "none given: what was said"
    assert mixfacts.load(conn, {ids[0]: {"family": "metal"}}).facets[ids[0]].family == "metal"
    assert mixfacts.load(conn, {}).facets[ids[0]].family == "rock", "given none at all, the marks are not read"


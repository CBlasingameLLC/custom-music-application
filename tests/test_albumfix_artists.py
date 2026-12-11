"""One artist, one spelling (the "artists" kind of Fix albums): an artist that is written two ways is two artists to the library, and the spelling most songs use is written to the rest."""

from __future__ import annotations

import itertools
from dataclasses import replace
from pathlib import Path

import pytest

from musictoolkit.ingest import albumfix, tagedit
from musictoolkit.ingest.albumfix import Song, analyze
from tests.conftest import build_web, make_track, scan
from tests.test_albumfix_library import library_albums, plan_of, tags

_ids = itertools.count(1)


def song(artist: str, album: str = "Ride the Lightning", *, album_artist: str = "", track: int = 0, title: str | None = None, ext: str = "mp3", folder: str = "/music/one") -> Song:
    number = next(_ids)
    return Song(number, f"{folder}/{number:04d}.{ext}", title if title is not None else f"Song {number}", artist, album_artist, album, track, 0, ext == "mp3")


def only(report: albumfix.Report, kind: str = "artists") -> list[albumfix.Fix]:
    return [fix for fix in report.fixes if fix.kind == kind]


def edits_of(report: albumfix.Report) -> dict[int, dict]:
    return {song_id: changes for fix in report.fixes for song_id, changes in fix.edits}


# ============================================================================================================================== which spelling


def test_an_artist_written_with_a_mark_after_it_gets_the_spelling_the_others_have() -> None:
    songs = [song("Metallica", track=1), song("Metallica", track=2), song("Metallica", track=3), song("Metallica\U0001f918", track=4)]

    report = analyze(songs)

    (fix,) = report.fixes
    assert (fix.kind, fix.album, fix.artist, fix.songs, fix.changed, fix.artist_set, fix.album_set, fix.disc_set, fix.named) == ("artists", "Metallica", "Metallica", 4, 1, 1, 0, 0, 0)
    assert fix.sources == [("Metallica\U0001f918", 1)]
    assert edits_of(report) == {songs[3].id: {"artist": "Metallica"}}  # (it has no Album artist: the Artist is what it is filed under)
    assert fix.rows[0]["artist_from"] == "Metallica\U0001f918" and fix.rows[0]["artist_to"] == "Metallica"


def test_a_song_that_has_an_album_artist_is_written_the_album_artist() -> None:
    songs = [song("Metallica", album_artist="Metallica", track=1), song("Metallica", album_artist="Metallica", track=2), song("Metallica", album_artist="Metallica\U0001f918", track=3)]

    report = analyze(songs)

    assert edits_of(report) == {songs[2].id: {"album_artist": "Metallica"}}  # (its Artist is right: it is not written)


def test_a_song_that_has_both_wrong_is_written_both() -> None:
    songs = [song("Metallica", track=1), song("Metallica", track=2), song("Metallica\U0001f918", album_artist="Metallica\U0001f918", track=3)]

    assert edits_of(analyze(songs)) == {songs[2].id: {"album_artist": "Metallica", "artist": "Metallica"}}


def test_the_spelling_most_songs_use_is_the_one_written() -> None:
    songs = [song("Beyonce", track=1), song("Beyoncé", track=2), song("Beyoncé", track=3), song("Beyoncé", track=4)]

    report = analyze(songs)

    assert only(report)[0].artist == "Beyoncé"
    assert edits_of(report) == {songs[0].id: {"artist": "Beyoncé"}}


def test_a_spelling_with_a_symbol_at_its_end_is_never_the_one_written_even_when_most_songs_have_it() -> None:
    songs = [song("Metallica\U0001f918", track=number) for number in range(1, 6)] + [song("Metallica", track=6)]

    report = analyze(songs)

    assert only(report)[0].artist == "Metallica"
    assert len(edits_of(report)) == 5


def test_a_symbol_at_the_start_is_stray_too() -> None:
    songs = [song("♪ Metallica", track=1), song("♪ Metallica", track=2), song("Metallica", track=3)]

    assert only(analyze(songs))[0].artist == "Metallica"


def test_a_name_with_a_symbol_inside_it_is_not_stray_so_the_songs_decide() -> None:
    songs = [song("A$AP Rocky", track=1), song("A$AP Rocky", track=2), song("AAP Rocky", track=3)]
    assert only(analyze(songs))[0].artist == "A$AP Rocky"  # (the spelling most songs use)

    songs = [song("A$AP Rocky", track=1), song("AAP Rocky", track=2), song("AAP Rocky", track=3)]
    assert only(analyze(songs))[0].artist == "AAP Rocky"


def test_of_two_spellings_with_as_many_songs_the_one_that_is_not_all_capitals_or_all_small_is_written() -> None:
    songs = [song("METALLICA", track=1), song("Metallica", track=2)]

    assert only(analyze(songs))[0].artist == "Metallica"
    songs = [song("metallica", track=1), song("Metallica", track=2)]
    assert only(analyze(songs))[0].artist == "Metallica"


def test_of_two_spellings_with_as_many_songs_each_the_first_in_the_alphabet_is_written_so_that_the_choice_is_the_same_every_time() -> None:
    songs = [song("Guns N' Roses", track=1), song("Guns N Roses", track=2)]

    assert only(analyze(songs))[0].artist == "Guns N Roses"
    assert only(analyze(list(reversed(songs))))[0].artist == "Guns N Roses"


# ============================================================================================================================== what is not an artist written two ways


def test_an_artist_that_is_spelt_another_way_only_in_the_artist_of_a_song_whose_album_artist_agrees_is_left_alone() -> None:
    songs = [song("METALLICA", album_artist="Metallica", track=1), song("Metallica", album_artist="Metallica", track=2), song("Metallica", album_artist="Metallica", track=3)]

    assert analyze(songs).fixes == []  # (they are filed under one name: what is left is the Artist of one song, which does not split anything)


def test_the_artist_of_a_song_is_written_only_when_it_is_the_same_artist() -> None:
    songs = [song("Metallica", track=1), song("Metallica", track=2), song("Metallica\U0001f918", album_artist="Metallica\U0001f918", track=3)]
    guest = song("Someone Else", album_artist="Metallica\U0001f918", track=4)

    report = analyze([*songs, guest])

    assert edits_of(report)[guest.id] == {"album_artist": "Metallica"}  # (a song of someone else, on the album: its Artist is its own)
    assert edits_of(report)[songs[2].id] == {"album_artist": "Metallica", "artist": "Metallica"}


def test_a_credit_with_guests_is_a_spelling_of_the_artist_before_them() -> None:
    songs = [song("Metallica", track=1), song("Metallica", track=2), song("Metallica", album_artist="Metallica\U0001f918 feat. Someone", track=3)]

    report = analyze(songs)

    assert [fix.kind for fix in report.fixes] == ["artists"]  # (it is a spelling of Metallica, not a third artist that the album then has to join)
    assert edits_of(report) == {songs[2].id: {"album_artist": "Metallica"}}


def test_an_album_artist_that_has_guests_is_left_when_the_artist_before_them_is_the_spelling_that_is_right() -> None:
    songs = [song("Metallica", track=1), song("Metallica", track=2), song("Metallica", album_artist="Metallica feat. Someone", track=3), song("Metallica\U0001f918", track=4)]

    (fix,) = only(analyze(songs))

    assert fix.edits == [(songs[3].id, {"artist": "Metallica"})]  # (nothing is written to the song that has the guests: its artist is the right one already)
    assert (fix.songs, fix.changed, fix.artist_set) == (4, 1, 1)


def test_two_artists_are_not_one_because_they_start_alike() -> None:
    songs = [song("Metallica", "Master of Puppets", track=1), song("Metallica", "Master of Puppets", track=2), song("Metal Church", "The Dark", track=1), song("Megadeth", "Rust in Peace", track=1)]

    assert analyze(songs).fixes == []


def test_the_key_of_an_artist_fix_is_the_artist_so_it_is_the_same_whichever_spelling_wins() -> None:
    beyonce_with_accent = [song("Beyoncé", track=1), song("Beyoncé", track=2), song("Beyonce", track=3)]
    beyonce_without = [song("Beyonce", track=1), song("Beyonce", track=2), song("Beyoncé", track=3)]

    assert only(analyze(beyonce_with_accent))[0].artist == "Beyoncé" and only(analyze(beyonce_without))[0].artist == "Beyonce"
    assert only(analyze(beyonce_with_accent))[0].key == only(analyze(beyonce_without))[0].key == "artist|beyonce"


def test_an_artist_written_one_way_has_nothing_to_write() -> None:
    songs = [song("Metallica", track=number) for number in range(1, 5)]

    assert analyze(songs).fixes == []


def test_guests_are_not_a_spelling() -> None:
    songs = [song("Kanye West", track=1), song("Kanye West feat. Rihanna", track=2), song("Kanye West (with Jay-Z)", track=3)]

    report = analyze(songs)

    assert only(report) == []  # (they are filed under Kanye West as the file is read; what is left of them is the album's, and "join" says it)


@pytest.mark.parametrize("name", ["", "Unknown Artist", "Various Artists", "VA", "Unknown", "Various"])
def test_what_is_not_an_artist_is_never_written(name: str) -> None:
    songs = [song(name, track=1), song(name.upper() if name else "?", track=2)]

    assert only(analyze(songs)) == []


def test_a_name_that_is_nothing_but_symbols_is_still_a_name() -> None:
    songs = [song("!!!", track=1), song("!!!", track=2), song("???", track=3)]

    assert only(analyze(songs)) == []


def test_songs_in_a_format_that_cannot_be_written_are_counted_and_left() -> None:
    songs = [song("Metallica", track=1), song("Metallica", track=2), song("Metallica\U0001f918", track=3, ext="wma")]

    report = analyze(songs)

    assert only(report) == [] and report.unwritable == 1  # (once: the album would be written to as well, and it is the same song)


# ============================================================================================================================== with the albums


def test_the_albums_are_looked_at_once_the_artists_are_as_they_will_be() -> None:
    songs = [song("Metallica", track=1), song("Metallica", track=2), song("Metallica\U0001f918", track=3)]

    report = analyze(songs)

    assert [fix.kind for fix in report.fixes] == ["artists"]  # (the album is whole once the artist is written: there is no "join" for it)
    assert (report.albums_before, report.albums_after, report.one_song_before, report.one_song_after) == (2, 1, 1, 0)
    assert report.edited_songs == 1


def test_a_song_is_counted_under_the_album_artist_it_has_and_a_written_artist_does_not_move_it() -> None:
    held = song("METALLICA", album_artist="Metallica feat. Someone", track=1)
    other = song("Metallica", album_artist="Metallica", track=2)

    assert albumfix._groups([held, other], {}) == (2, 2)
    assert albumfix._groups([held, other], {held.id: {"artist": "Metallica"}}) == (2, 2)  # (the Album artist hides the Artist: the song stays where it is)
    assert albumfix._groups([held, other], {held.id: {"album_artist": "Metallica"}}) == (1, 0)
    bare, plain = song("Metallica\U0001f918", track=1), song("Metallica", track=2)
    assert albumfix._groups([bare, plain], {}) == (2, 2)
    assert albumfix._groups([bare, plain], {bare.id: {"artist": "Metallica"}}) == (1, 0)  # (a song that has no Album artist is where its Artist is)


def test_an_album_that_is_in_pieces_in_more_than_one_way_has_a_fix_for_each_and_no_song_in_two() -> None:
    songs = [song("Metallica", track=1), song("Metallica", track=2), song("Metallica\U0001f918", track=3), song("Metallica, James Hetfield", track=4)]

    report = analyze(songs)

    assert [fix.kind for fix in report.fixes] == ["artists", "join"]
    assert edits_of(report) == {songs[2].id: {"artist": "Metallica"}, songs[3].id: {"album_artist": "Metallica"}}
    assert sum(len(fix.edits) for fix in report.fixes) == len(edits_of(report))
    assert (report.albums_before, report.albums_after) == (3, 1)


def test_the_kinds_are_told_in_the_order_they_are_listed_and_counted() -> None:
    songs = [song("Metallica", track=1), song("Metallica", track=2), song("Metallica\U0001f918", track=3)]

    assert analyze(songs).summary()["kinds"] == {"artists": 1, "join": 0, "compilation": 0, "years": 0, "numbered": 0, "names": 0}
    assert albumfix.KINDS == ("artists", "join", "compilation", "years", "numbered", "names")


def test_what_is_written_is_what_the_library_files_the_songs_under_and_nothing_is_left_to_fix() -> None:
    songs = [
        song("Metallica", track=1), song("METALLICA", track=2), song("Metallica\U0001f918", album_artist="Metallica\U0001f918", track=3),
        song("Beyonce", "Lemonade", track=1), song("Beyoncé", "Lemonade", track=2), song("Beyoncé", "Lemonade", track=3),
    ]
    report = analyze(songs)
    written = edits_of(report)

    after = [replace(one, **written[one.id]) if one.id in written else one for one in songs]

    assert analyze(after).fixes == []
    assert (report.albums_before, report.albums_after) == (5, 2)  # (Metallica written three ways, and Beyoncé two)


def test_the_fixes_are_the_same_every_time_they_are_asked_for() -> None:
    songs = [song("Metallica", track=1), song("METALLICA", track=2), song("Metallica\U0001f918", track=3), song("Beyonce", "Lemonade", track=1), song("Beyoncé", "Lemonade", track=2)]

    first, second = analyze(songs), analyze(list(songs))

    assert [(fix.key, fix.edits, fix.sources) for fix in first.fixes] == [(fix.key, fix.edits, fix.sources) for fix in second.fixes]


def test_the_songs_of_an_artist_fix_are_listed_by_what_they_were_filed_under_and_only_a_few_are() -> None:
    songs = [song("Metallica", track=number) for number in range(1, 5)] + [song("Metallica" + mark, track=10 + number) for number, mark in enumerate("®™©℗♪♫♬", start=1)]

    (fix,) = only(analyze(songs))

    assert fix.changed == 7 and len(fix.rows) == albumfix.SHOWN_SONGS
    assert [row["artist_from"] for row in fix.rows] == sorted((row["artist_from"] for row in fix.rows), key=str.casefold)


def test_the_folders_of_an_artist_fix_are_named_and_only_a_few() -> None:
    songs = [song("Metallica", track=1, folder="/music/a")] + [song("Metallica\U0001f918", track=number, folder=f"/music/{name}") for number, name in enumerate("bcdef", start=2)]

    (fix,) = only(analyze(songs))

    assert fix.folders == ["b", "c", "d"] and len(fix.folders) == albumfix.SHOWN_FOLDERS


# ============================================================================================================================== real files


def library_of(tmp_path: Path) -> tuple:
    music = tmp_path / "music"
    files = {
        "Fade": make_track(music / "m", "01.mp3", title="Fade to Black", artist="Metallica", album="Ride the Lightning", tracknumber=1),
        "Creeping": make_track(music / "m", "02.mp3", title="Creeping Death", artist="Metallica", album="Ride the Lightning", tracknumber=2),
        "Odd": make_track(music / "m", "03.mp3", title="Ride the Lightning", artist="Metallica\U0001f918", album="Ride the Lightning", tracknumber=3),
        "Zero": make_track(music / "m", "04.mp3", title="The Call of Ktulu", artist="Metallica", album="Ride the Lightning", tracknumber=4),
    }
    web = build_web(tmp_path, music)
    scan(web)
    return web, files


def test_two_metallicas_are_one_after_the_fix_and_the_file_says_so(tmp_path: Path) -> None:
    web, files = library_of(tmp_path)
    with web.ctx.db() as conn:
        assert library_albums(conn) == (2, 1)
    report = plan_of(web)
    assert [(fix.kind, fix.artist, fix.changed) for fix in report.fixes] == [("artists", "Metallica", 1)]

    with web.ctx.db() as conn:
        result = tagedit.edit_each(conn, [edit for fix in report.fixes for edit in fix.edits])
        after = library_albums(conn)

    assert (result.edited, result.errors, after) == (1, [], (1, 0))
    assert tags(files["Odd"])["artist"] == "Metallica" and "albumartist" not in tags(files["Odd"])
    assert plan_of(web).fixes == []


def test_the_fix_is_undone_by_the_batch_undo(tmp_path: Path) -> None:
    web, files = library_of(tmp_path)
    report = plan_of(web)
    with web.ctx.db() as conn:
        batch = tagedit.edit_each(conn, [edit for fix in report.fixes for edit in fix.edits]).batch_id
        undone = tagedit.undo_batch(conn, batch)
        restored = library_albums(conn)

    assert undone.errors == [] and restored == (2, 1) and tags(files["Odd"])["artist"] == "Metallica\U0001f918"


def test_a_song_that_the_library_is_behind_on_is_not_offered_again_once_the_fix_is_written(tmp_path: Path) -> None:
    """The file says "Metallica" already; the library still has the old spelling (a program wrote the tags and kept the file's time, so a scan does not look again). The fix was offered
    for ever: the file needed nothing, so nothing was written, and the library was never told."""
    web, files = library_of(tmp_path)
    with web.ctx.db() as conn:
        conn.execute("UPDATE tracks SET artist = ? WHERE file_path = ?", ("Metallica\U0001f918", str(files["Zero"])))
        conn.commit()
    report = plan_of(web)
    assert [(fix.kind, fix.changed) for fix in report.fixes] == [("artists", 2)]

    with web.ctx.db() as conn:
        result = tagedit.edit_each(conn, [edit for fix in report.fixes for edit in fix.edits])

    assert (result.edited, result.unchanged, result.errors) == (1, 1, [])  # (one was written, and one had it already)
    assert plan_of(web).fixes == []
    with web.ctx.db() as conn:
        assert library_albums(conn) == (1, 0)


def test_a_song_with_guests_is_in_the_album_as_the_file_is_read_and_needs_no_fix(tmp_path: Path) -> None:
    music = tmp_path / "music"
    make_track(music, "01.mp3", title="Gold Digger", artist="Kanye West feat. Jamie Foxx", album="Late Registration", tracknumber=1)
    make_track(music, "02.mp3", title="Touch the Sky", artist="Kanye West", album="Late Registration", tracknumber=2)
    web = build_web(tmp_path, music)
    scan(web)

    assert plan_of(web).fixes == []
    with web.ctx.db() as conn:
        assert library_albums(conn) == (1, 0)


# ============================================================================================================================== artists joined with a slash


@pytest.mark.parametrize(
    ("credit", "artist"),
    [
        ("Denzel Curry/Kenny Beats", "Denzel Curry"),
        ("Denzel Curry / Kenny Beats", "Denzel Curry"),
        ("Denzel Curry/2 Chainz/Mike Dimes", "Denzel Curry"),
        ("Kanye West feat. Jay-Z/Rihanna", "Kanye West"),
        ("AC/DC", "AC/DC"),  # (a name that has a slash in it is the artist whole)
        ("AC/DC/Brian Johnson", "AC/DC"),
        ("/Rihanna", ""),  # (only guests)
        ("Denzel Curry", "Denzel Curry"),
    ],
)
def test_the_artist_before_the_guests_of_a_credit_is_the_artist_before_a_slash_too(credit: str, artist: str) -> None:
    assert albumfix.lead(credit) == artist


def test_an_album_whose_songs_have_other_guests_after_the_same_artist_is_one_album_by_that_artist() -> None:
    # (songs that the library has not read again since a slash was told of: no Album artist, an Artist that is a set of artists for each song)
    songs = [
        song("Denzel Curry/2 Chainz/Mike Dimes", "King of the Mischievous South Vol. 2", track=1),
        song("Denzel Curry/Maxo Kream", "King of the Mischievous South Vol. 2", track=2),
        song("Denzel Curry/Rick Ross", "King of the Mischievous South Vol. 2", track=3),
    ]

    report = analyze(songs)

    (fix,) = report.fixes
    assert (fix.kind, fix.artist, fix.songs, fix.changed, fix.artist_set) == ("join", "Denzel Curry", 3, 3, 3)
    assert edits_of(report) == {one.id: {"album_artist": "Denzel Curry"} for one in songs}
    assert report.albums_before == 3 and report.albums_after == 1


def test_songs_that_are_read_with_their_first_artist_as_their_album_artist_need_nothing() -> None:
    songs = [
        song("Denzel Curry/2 Chainz/Mike Dimes", "King of the Mischievous South Vol. 2", album_artist="Denzel Curry", track=1),
        song("Denzel Curry/Maxo Kream", "King of the Mischievous South Vol. 2", album_artist="Denzel Curry", track=2),
        song("Denzel Curry/Rick Ross", "King of the Mischievous South Vol. 2", album_artist="Denzel Curry", track=3),
    ]

    report = analyze(songs)

    assert report.fixes == [] and report.albums_before == 1 and report.albums_after == 1

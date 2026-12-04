"""The album a song with no album of its own is given from the listening history: which songs have none, how the history is read, and which of the albums a song was played on is chosen."""

from __future__ import annotations

from collections import Counter
from pathlib import Path
from types import SimpleNamespace

import pytest

from musictoolkit.db.connection import connect
from musictoolkit.ingest import albumnames
from musictoolkit.ingest.albumnames import Name, describe, is_weak, only_repeats, propose, read_history, tidy

_ids = iter(range(1, 1_000_000))


@pytest.fixture
def conn(tmp_path: Path):
    connection = connect(tmp_path / "library.db")
    yield connection
    connection.close()


def play(conn, artist, album, title, n=1, source="future_scrobble") -> None:
    conn.executemany(
        "INSERT INTO play_history (track_id, source, played_at_epoch, ms_played, raw_artist_name, raw_track_name, raw_album_name) VALUES (NULL, ?, ?, 180000, ?, ?, ?)",
        [(source, 1_700_000_000 + next(_ids), artist, title, album) for _ in range(n)],
    )
    conn.commit()


def song(title="Life Sentence", artist="Dead Kennedys", album="Life Sentence", album_artist="", id=None):
    return SimpleNamespace(id=id if id is not None else next(_ids), title=title, artist=artist, album_artist=album_artist, album=album)


def index_of(conn) -> albumnames.Index:
    return read_history(conn)


# ============================================================================================================================== which songs have no album of their own


@pytest.mark.parametrize(
    ("title", "album", "weak"),
    [
        ("Life Sentence", "Life Sentence", True),  # (the album is only the song's name)
        ("Life Sentence", "life sentence", True),
        ("Life Sentence", "LIFE  SENTENCE!", True),
        ("Life Sentence", "", True),
        ("Life Sentence", "   ", True),
        ("Life Sentence", "Life Sentence - Single", True),  # (a store's name for a single)
        ("Life Sentence", "Life Sentence (Single)", True),
        ("Life Sentence", "Life Sentence [EP]", True),
        ("Life Sentence", "Life Sentence - EP", True),
        ("Life Sentence", "Life Sentence \u2013 Single", True),
        ("Life Sentence", "Life Sentence \u2014 EP", True),
        ("Life Sentence", "Life Sentence [Single]", True),
        ("Life Sentence", "Life Sentence (EP)", True),
        ("Life Sentence", "Life Sentence - Singles", False),  # (another word)
        ("Life Sentence", "(Single) Life Sentence", False),  # (the single is at the end of the name)
        ("Life Sentence", "Life Sentence (Single) Live", False),
        ("Life Sentence - Remastered 2009", "Life Sentence", True),
        ("Life Sentence", "Life Sentence (Remastered)", True),
        ("Life Sentence - Single", "Life Sentence", True),
        ("THOT'S PRAYER - OG MIX", "THOT'S PRAYER - OG MIX", True),
        ("Life Sentence", "Give Me Convenience or Give Me Death", False),
        ("Life Sentence", "Life Sentence Live", False),
        ("Graduation", "Graduation (Deluxe)", False),  # (another album that has the name of the song)
        ("", "", False),  # (no name: there is nothing to look up)
        ("   ", "", False),
        ("", "Some Album", False),
        ("!!!", "!!!", True),  # (a name that is all symbols is still a name)
    ],
)
def test_a_song_has_no_album_of_its_own_when_the_album_is_empty_or_only_repeats_its_name(title: str, album: str, weak: bool) -> None:
    assert is_weak(title, album) is weak


def test_an_album_only_repeats_the_name_of_the_song_when_nothing_but_the_edition_is_added() -> None:
    assert only_repeats("Life Sentence - Single", "Life Sentence")
    assert only_repeats("Life Sentence", "Life Sentence (Remastered)")
    assert not only_repeats("Life Sentence", "")  # (an empty album repeats nothing: it is weak for another reason)
    assert not only_repeats("", "Life Sentence")
    assert not only_repeats("", "")
    assert not only_repeats("(Remastered)", "")  # (nothing is left of either)
    assert not only_repeats("Life Sentence", "Give Me Convenience")


def test_names_are_made_of_single_spaces_without_any_at_the_ends() -> None:
    assert tidy("  Give  Me\tConvenience \n") == "Give Me Convenience"
    assert tidy(None) == "" and tidy("") == ""


# ============================================================================================================================== reading the history


def test_the_history_says_on_which_albums_each_song_was_played_and_how_often(conn) -> None:
    play(conn, "Dead Kennedys", "Give Me Convenience or Give Me Death", "Life Sentence", n=4)
    play(conn, "Dead Kennedys", "Greatest Hits", "Life Sentence", n=1)

    index = read_history(conn)

    assert index[("deadkennedys", "lifesentence")] == Counter({"Give Me Convenience or Give Me Death": 4, "Greatest Hits": 1})


def test_a_song_is_found_by_the_artist_before_the_guests_and_by_the_whole_credit(conn) -> None:
    play(conn, "Kanye West feat. Jamie Foxx", "Late Registration", "Gold Digger", n=2)

    index = read_history(conn)

    assert set(index) == {("kanyewestfeatjamiefoxx", "golddigger"), ("kanyewest", "golddigger")}
    assert index[("kanyewest", "golddigger")] == Counter({"Late Registration": 2})


def test_the_edition_of_a_song_is_not_part_of_its_name(conn) -> None:
    play(conn, "The Beatles", "Abbey Road", "Come Together - Remastered 2009", n=3)

    assert ("beatles", "cometogether") in read_history(conn)


@pytest.mark.parametrize(
    ("artist", "title", "album"),
    [("A", "T", ""), ("A", "T", "   "), ("A", "T", None), ("A", "", "Album"), ("A", None, "Album"), ("", "T", "Album"), (None, "T", "Album"), ("  ", "T", "Album")],
)
def test_a_play_that_does_not_name_all_three_says_nothing(conn, artist, title, album) -> None:
    play(conn, artist, album, title)

    assert read_history(conn) == {}


def test_an_artist_that_is_not_one_makes_no_entry(conn) -> None:
    play(conn, "Various Artists", "Now 54", "Some Song")

    assert read_history(conn) == {}


def test_the_names_of_the_albums_are_kept_with_their_spaces_made_single(conn) -> None:
    play(conn, "A", "  Give  Me   Convenience ", "T")

    assert read_history(conn)[("a", "t")] == Counter({"Give Me Convenience": 1})


def test_how_much_history_there_is_is_told_in_plays_and_in_plays_with_an_album(conn) -> None:
    assert describe(conn) == {"plays": 0, "with_album": 0}
    play(conn, "A", "Album", "T", n=3)
    play(conn, "A", "", "U", n=2)
    play(conn, "A", None, "V")
    play(conn, "A", "   ", "W")

    assert describe(conn) == {"plays": 7, "with_album": 3}


# ============================================================================================================================== which album a song is given


def test_a_song_whose_album_is_its_own_name_gets_the_album_it_was_played_on(conn) -> None:
    play(conn, "Dead Kennedys", "Give Me Convenience or Give Me Death", "Life Sentence", n=4)
    weak = song()

    named = propose([weak], read_history(conn))

    assert named == {weak.id: Name("Give Me Convenience or Give Me Death", 4)}


def test_a_song_with_no_album_at_all_gets_one_too(conn) -> None:
    play(conn, "Dead Kennedys", "Give Me Convenience or Give Me Death", "Life Sentence")
    weak = song(album="")

    assert propose([weak], read_history(conn))[weak.id].album == "Give Me Convenience or Give Me Death"


def test_a_song_that_has_an_album_of_its_own_is_never_given_another(conn) -> None:
    play(conn, "Dead Kennedys", "Greatest Hits", "Life Sentence", n=9)

    assert propose([song(album="Give Me Convenience or Give Me Death")], read_history(conn)) == {}


def test_a_song_that_was_never_played_is_left_as_it_is(conn) -> None:
    play(conn, "Dead Kennedys", "Plastic Surgery Disasters", "Moon Over Marin")

    assert propose([song()], read_history(conn)) == {}


def test_a_song_with_no_title_cannot_be_looked_up(conn) -> None:
    play(conn, "Dead Kennedys", "Some Album", "")

    assert propose([song(title="", album="")], read_history(conn)) == {}


def test_an_album_that_only_repeats_the_song_is_no_news(conn) -> None:
    play(conn, "JPEGMAFIA", "THOT'S PRAYER - OG MIX", "THOT'S PRAYER - OG MIX", n=5)
    play(conn, "JPEGMAFIA", "THOT'S PRAYER - OG MIX - Single", "THOT'S PRAYER - OG MIX", n=2)

    assert propose([song("THOT'S PRAYER - OG MIX", "JPEGMAFIA", "THOT'S PRAYER - OG MIX")], read_history(conn)) == {}


def test_the_real_album_is_chosen_over_the_single_that_was_played_more(conn) -> None:
    play(conn, "JPEGMAFIA", "Life Sentence - Single", "Life Sentence", n=9)
    play(conn, "JPEGMAFIA", "LP!", "Life Sentence", n=2)

    named = propose([song(artist="JPEGMAFIA")], read_history(conn))

    assert next(iter(named.values())) == Name("LP!", 2)


def test_of_several_albums_the_one_the_library_already_has_songs_of_is_chosen_even_when_it_was_played_less(conn) -> None:
    play(conn, "Dead Kennedys", "Greatest Hits", "Life Sentence", n=9)
    play(conn, "Dead Kennedys", "Give Me Convenience or Give Me Death", "Life Sentence", n=2)
    owned = song("Too Drunk to Fuck", "Dead Kennedys", "Give Me Convenience or Give Me Death", "Dead Kennedys")
    weak = song()

    named = propose([owned, weak], read_history(conn))

    assert named == {weak.id: Name("Give Me Convenience or Give Me Death", 2, (("Greatest Hits", 9),))}


def test_an_album_the_library_has_only_a_song_with_no_album_of_is_not_held(conn) -> None:
    play(conn, "Dead Kennedys", "Greatest Hits", "Life Sentence", n=9)
    play(conn, "Dead Kennedys", "Give Me Convenience or Give Me Death", "Life Sentence", n=2)
    another_weak = song("Too Drunk to Fuck", "Dead Kennedys", "Too Drunk to Fuck")
    weak = song()

    named = propose([another_weak, weak], read_history(conn))

    assert named[weak.id].album == "Greatest Hits"


def test_the_artist_who_holds_the_album_is_the_songs_own_artist(conn) -> None:
    play(conn, "Dead Kennedys", "Greatest Hits", "Life Sentence", n=9)
    play(conn, "Dead Kennedys", "Give Me Convenience or Give Me Death", "Life Sentence", n=2)
    other_artists_album = song("Smells Like Teen Spirit", "Nirvana", "Give Me Convenience or Give Me Death", "Nirvana")  # (another artist's album of that name does not count)

    named = propose([other_artists_album, song()], read_history(conn))

    assert [name.album for name in named.values()] == ["Greatest Hits"]


def test_without_an_album_the_library_holds_the_most_played_album_is_chosen(conn) -> None:
    play(conn, "Dead Kennedys", "Greatest Hits", "Life Sentence", n=3)
    play(conn, "Dead Kennedys", "Give Me Convenience or Give Me Death", "Life Sentence", n=5)
    play(conn, "Dead Kennedys", "Another", "Life Sentence", n=1)

    named = next(iter(propose([song()], read_history(conn)).values()))

    assert named == Name("Give Me Convenience or Give Me Death", 5, (("Greatest Hits", 3), ("Another", 1)))


def test_albums_played_as_often_are_told_apart_by_the_shorter_name_then_by_the_name(conn) -> None:
    for name in ("Zeta", "Alpha Album", "Beta", "Gamma"):
        play(conn, "Dead Kennedys", name, "Life Sentence", n=2)

    named = next(iter(propose([song()], read_history(conn)).values()))

    assert named.album == "Beta"  # (as short as "Zeta" and before it in the alphabet)
    assert named.others == (("Zeta", 2), ("Gamma", 2), ("Alpha Album", 2))


def test_no_more_than_three_other_albums_are_told(conn) -> None:
    for number, name in enumerate(["A1", "A2", "A3", "A4", "A5", "A6"]):
        play(conn, "Dead Kennedys", name, "Life Sentence", n=10 - number)

    named = next(iter(propose([song()], read_history(conn)).values()))

    assert named.album == "A1" and [album for album, _ in named.others] == ["A2", "A3", "A4"] and albumnames.SHOWN_OTHERS == 3


def test_two_spellings_of_one_album_are_one_album_with_the_plays_of_both(conn) -> None:
    play(conn, "Kanye West", "Graduation", "Stronger", n=5)
    play(conn, "Kanye West", "graduation", "Stronger", n=2)
    play(conn, "Kanye West", "Greatest Hits", "Stronger", n=6)

    named = next(iter(propose([song("Stronger", "Kanye West", "Stronger")], read_history(conn)).values()))

    assert named == Name("Graduation", 7, (("Greatest Hits", 6),))


def test_a_play_is_counted_once_however_many_names_of_the_artist_find_it(conn) -> None:
    play(conn, "Kanye West feat. Jamie Foxx", "Late Registration", "Gold Digger", n=3)  # (it is kept under two names of the artist)

    named = next(iter(propose([song("Gold Digger", "Kanye West feat. Jamie Foxx", "Gold Digger")], read_history(conn)).values()))

    assert named.plays == 3


def test_the_song_is_found_whichever_way_the_artist_and_the_title_are_written(conn) -> None:
    play(conn, "Beyoncé", "Lemonade", "Hold Up", n=2)

    for artist, title in [("BEYONCE", "hold up"), ("Beyoncé feat. Jay-Z", "Hold Up (Remastered)"), ("The Beyoncé", "Hold Up - 2016 Remaster")]:
        weak = song(title, artist, title)
        assert propose([weak], read_history(conn))[weak.id].album == "Lemonade", (artist, title)


def test_the_album_artist_finds_the_song_too(conn) -> None:
    play(conn, "Dead Kennedys", "Give Me Convenience or Give Me Death", "Life Sentence")
    weak = song(artist="Jello Biafra", album_artist="Dead Kennedys")

    assert propose([weak], read_history(conn))[weak.id].album == "Give Me Convenience or Give Me Death"


def test_a_song_of_another_artist_with_the_same_title_is_not_given_the_album(conn) -> None:
    play(conn, "Dead Kennedys", "Give Me Convenience or Give Me Death", "Life Sentence")

    assert propose([song(artist="Some Cover Band")], read_history(conn)) == {}


def test_the_answer_has_only_the_songs_that_were_named(conn) -> None:
    play(conn, "Dead Kennedys", "Give Me Convenience or Give Me Death", "Life Sentence")
    play(conn, "Nirvana", "Nevermind", "Lithium")
    songs = [song(), song("Lithium", "Nirvana", "Nevermind"), song("Unplayed", "Nobody", "Unplayed")]

    named = propose(songs, read_history(conn))

    assert list(named) == [songs[0].id]


def test_a_name_is_told_as_a_plain_dictionary() -> None:
    plain = {"source": "history", "year": 0, "track": 0, "disc": 0}
    assert Name("LP!", 2, (("Greatest Hits", 9),)).to_dict() == {"album": "LP!", "plays": 2, "others": [{"album": "Greatest Hits", "plays": 9}], **plain}
    assert Name("LP!", 2).to_dict() == {"album": "LP!", "plays": 2, "others": [], **plain}
    found = Name("First Light", 0, (), "musicbrainz", 1993, 3, 1)
    assert found.to_dict() == {"album": "First Light", "plays": 0, "others": [], "source": "musicbrainz", "year": 1993, "track": 3, "disc": 1}


def test_the_songs_that_have_lost_their_album_are_those_with_a_title_and_an_album_that_is_empty_or_only_the_title() -> None:
    songs = [
        song("Sweat", "Northern Lights", "Sweat", id=1),  # (only its title)
        song("Hush", "Northern Lights", "", id=2),  # (no album)
        song("Intro", "Northern Lights", "First Light", id=3),  # (an album of its own)
        song("", "Northern Lights", "", id=4),  # (no title: nothing to look it up by)
        song("First Light", "Northern Lights", "First Light", id=5),  # (the title song of an album that another song is on)
        song("Sweat", "Southern Lights", "Sweat", id=6),  # (another artist's)
    ]

    assert [one.id for one in albumnames.lost(songs)] == [1, 2, 6]


def test_two_spellings_with_as_many_plays_are_told_by_their_letters(conn) -> None:
    play(conn, "Kanye West", "Graduation!", "Stronger", n=2)
    play(conn, "Kanye West", "Graduation", "Stronger", n=2)

    named = next(iter(propose([song("Stronger", "Kanye West", "Stronger")], read_history(conn)).values()))

    assert named == Name("Graduation", 4)  # (of the two, the first in the alphabet, which is not the longer)


def test_the_song_an_album_is_named_after_is_part_of_the_album_and_is_not_a_single(conn) -> None:
    play(conn, "Catherine Wheel", "Greatest Hits", "Adam and Eve", n=9)
    title_song = song("Adam and Eve", "Catherine Wheel", "Adam and Eve")
    others = [song(title, "Catherine Wheel", "Adam and Eve", "Catherine Wheel") for title in ("Phobia", "Delicious", "Future Boy")]

    named = propose([title_song, *others], read_history(conn))

    assert named == {}, "the library holds other songs of that album: the title song stays on it, whatever else the history says"


def test_the_title_song_with_a_guest_is_part_of_the_album_that_the_main_artist_holds(conn) -> None:
    play(conn, "Catherine Wheel", "Greatest Hits", "Adam and Eve", n=9)
    title_song = song("Adam and Eve", "Catherine Wheel feat. Someone Else", "Adam and Eve")
    others = [song(title, "Catherine Wheel", "Adam and Eve", "Catherine Wheel") for title in ("Phobia", "Delicious", "Future Boy")]

    named = propose([title_song, *others], read_history(conn))

    assert named == {}, "one of its artists holds the album: that is enough"


def test_the_title_song_of_an_album_that_nothing_else_of_is_held_is_still_a_single(conn) -> None:
    play(conn, "Catherine Wheel", "Greatest Hits", "Adam and Eve", n=9)
    title_song = song("Adam and Eve", "Catherine Wheel", "Adam and Eve")

    named = propose([title_song], read_history(conn))

    assert named[title_song.id].album == "Greatest Hits"


def test_an_album_of_the_same_name_by_another_artist_does_not_hold_the_title_song(conn) -> None:
    play(conn, "Catherine Wheel", "Greatest Hits", "Adam and Eve", n=9)
    title_song = song("Adam and Eve", "Catherine Wheel", "Adam and Eve")
    foreign = [song("Other", "Nirvana", "Adam and Eve", "Nirvana")]

    named = propose([title_song, *foreign], read_history(conn))

    assert named[title_song.id].album == "Greatest Hits"


def test_a_song_with_no_album_is_not_held_by_the_songs_that_have_none_either(conn) -> None:
    play(conn, "Dead Kennedys", "Greatest Hits", "Life Sentence", n=3)
    no_title = song("", "Dead Kennedys", "")  # (no title and no album: not a weak song, and it holds the empty album)
    weak = song("Life Sentence", "Dead Kennedys", "")

    named = propose([no_title, weak], read_history(conn))

    assert named[weak.id].album == "Greatest Hits"


def test_a_song_with_no_album_of_its_own_is_not_an_album_the_library_holds(conn) -> None:
    play(conn, "Dead Kennedys", "Greatest Hits", "Life Sentence", n=9)
    play(conn, "Dead Kennedys", "Frankenchrist", "Life Sentence", n=2)
    single = song("Frankenchrist", "Dead Kennedys", "Frankenchrist")  # (a single that is named after the album: no album of the library)
    weak = song()

    named = propose([single, weak], read_history(conn))

    assert named[weak.id].album == "Greatest Hits"


def test_of_two_albums_the_library_holds_the_one_it_has_more_songs_of_when_they_were_played_as_often(conn) -> None:
    play(conn, "Dead Kennedys", "Frankenchrist", "Life Sentence", n=3)
    play(conn, "Dead Kennedys", "Plastic Surgery Disasters", "Life Sentence", n=3)
    held = [song(f"Song {n}", "Dead Kennedys", "Plastic Surgery Disasters", "Dead Kennedys") for n in range(3)] + [song("Other", "Dead Kennedys", "Frankenchrist", "Dead Kennedys")]
    weak = song()

    named = propose([*held, weak], read_history(conn))

    assert named[weak.id] == Name("Plastic Surgery Disasters", 3, (("Frankenchrist", 3),))


def test_an_album_that_another_artist_has_is_not_one_the_library_holds_for_this_one(conn) -> None:
    play(conn, "Dead Kennedys", "A", "Life Sentence", n=3)
    play(conn, "Dead Kennedys", "B", "Life Sentence", n=3)
    foreign = [song(f"Song {n}", "Nirvana", "A", "Nirvana") for n in range(3)]
    weak = song()

    named = propose([*foreign, weak], read_history(conn))

    assert named[weak.id].album == "A"  # (as short and as often played as B, and first in the alphabet)

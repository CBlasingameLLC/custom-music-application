"""The genre family and the decade of every song (recommend/genres.py, recommend/facets.py): what a mix of one kind of music or one decade is made from, and what is left out of it."""

from __future__ import annotations

import itertools

import pytest

from musictoolkit.recommend import facets, genres
from musictoolkit.recommend.planner import artist_key, title_key

_ids = itertools.count(1)


def song(artist: str = "Band", genre: str = "", year: int = 0, album: str = "Album", title: str | None = None, album_artist: str = "") -> facets.Song:
    number = next(_ids)
    return facets.Song(number, artist, album_artist, album, title if title is not None else f"Song {number}", genre, year)


# ============================================================================================================================== the family of a genre name


@pytest.mark.parametrize(
    ("name", "family"),
    [
        ("General Hip-Hop/Rap", "hip-hop"), ("Conscious Hip-Hop/Rap", "hip-hop"), ("Contemporary Hip Hop", "hip-hop"), ("East Coast Rap", "hip-hop"), ("Midwestern Rap", "hip-hop"),
        ("Christian Rap", "hip-hop"), ("Hardcore Rap", "hip-hop"), ("Abstract", "hip-hop"), ("West Coast", "hip-hop"),
        ("Rap Metal", "metal"), ("Pop Metal", "metal"), ("Nu-Metal", "metal"), ("Thrash Metal", "metal"), ("Classic British Metal", "metal"),
        ("Hardcore", "punk"), ("Pop Punk", "punk"),
        ("General Hard Rock", "rock"), ("Alternative Rock", "rock"), ("Classic Rock", "rock"), ("Grunge", "rock"), ("General Mainstream Rock", "rock"), ("New Wave Pop", "rock"), ("Adult Alternative Rock", "rock"),
        ("Classical Solo Instrumental", "classical"), ("General Classical", "classical"), ("Post-Modern Art Music", "classical"), ("Other Classical Instrumental", "classical"),
        ("Pop Vocal", "pop"), ("Other Easy Listening", "pop"), ("Outlaw Country", "country"), ("Rockabilly", "country"), ("Japanese Contemporary Folk", "country"),
        ("Neo-Soul", "soul"), ("Urban Crossover", "soul"), ("Urban Crossover: Pop", "soul"), ("R&B", "soul"),
        ("Intelligent (IDM)", "electronic"), ("Deep House", "electronic"), ("Industrial", "electronic"), ("Alternative Dance", "electronic"),
        ("Fusion", "jazz"), ("Contemporary Jazz", "jazz"), ("Gospel Choir", "gospel"), ("General World", "world"), ("Dancehall", "world"), ("General Spoken Word", "spoken"),
        ("Rock; Pop", "rock"), ("Unknown; Jazz", "jazz"), ("Rock / Blues", "rock"),
        ("Pop; Classical", "pop"), ("Jazz / Classical", "jazz"),  # (the first name that has a family, not the family that comes first)
        ("West Coast Rock", "rock"),  # (a coast says something only when nothing else does)
    ],
)
def test_a_genre_name_belongs_to_the_family_its_words_say(name: str, family: str) -> None:
    assert genres.family_of(name) == family


@pytest.mark.parametrize("name", ["Unknown", "Other", "General", "  ", "", None, "Seen live", "00s"])
def test_a_name_with_no_word_of_any_family_belongs_to_none(name: object) -> None:
    assert genres.family_of(name) == ""


def test_every_family_has_a_name_to_show_and_the_names_are_all_different() -> None:
    assert [genres.label_of(key) for key in genres.KEYS] == [label for _, label, _ in genres.FAMILIES]
    assert len(set(genres.LABELS.values())) == len(genres.KEYS) == 15 and genres.label_of("nope") == ""


def test_the_tags_of_an_artist_at_musicbrainz_give_the_family_most_of_them_name() -> None:
    assert genres.family_of_tags([("hip hop", 12), ("seen live", 20), ("american", 8), ("east coast hip hop", 3), ("rock", 1)]) == "hip-hop"
    assert genres.family_of_tags([("seen live", 5), ("00s", 2)]) == ""  # (tags that name no family say nothing)
    assert genres.family_of_tags([("rock", 1)]) == ""  # (one vote is not enough)
    assert genres.family_of_tags([("rock", 3), ("pop", 3), ("jazz", 3), ("blues", 3)]) == ""  # (a quarter of the votes is not most)
    assert genres.family_of_tags([]) == ""


def test_the_votes_and_the_share_that_make_a_family_of_the_tags_of_an_artist_are_what_they_are() -> None:
    assert genres.family_of_tags([("rock", 2)]) == "rock", "two votes are enough"
    assert genres.family_of_tags([("rock", 3)]) == "rock" and genres.family_of_tags([("rock", 1), ("indie", 1)]) == "rock", "(and they may be from two tags)"
    assert genres.family_of_tags([("rock", 4), ("pop", 3), ("jazz", 3)]) == "rock", "four tenths of the votes are enough"
    assert genres.family_of_tags([("rock", 39), ("pop", 30), ("jazz", 31)]) == "", "and thirty-nine hundredths are not"
    assert genres.family_of_tags([("rock", 6), ("pop", 4)]) == "rock", "(six tenths is most)"
    assert genres.family_of_tags([("rock", 0), ("indie", 0)]) == "rock", "a tag that nobody has counted is one vote"
    assert genres.family_of_tags([("rock", None), ("indie", "x")]) == "rock"


def test_the_family_that_most_songs_of_an_artist_are_in_is_the_artists() -> None:
    assert genres.dominant(["hip-hop"] * 8 + ["gospel"]) == "hip-hop"
    assert genres.dominant(["rock", "pop"]) == "" and genres.dominant([""] * 5) == "" and genres.dominant(["metal"]) == ""  # (they disagree, none has a family, one song is no consensus)
    assert genres.dominant(["rock", "rock", "pop"], share=0.7) == "" and genres.dominant(["rock", "rock", "pop"], share=0.6) == "rock"
    assert genres.dominant(["metal"], minimum=1) == "metal"
    assert genres.dominant(["rock", "rock", "rock", "pop", "pop"], share=0.6) == "rock", "(exactly the share is enough)"
    assert genres.dominant(["rock", "pop"], minimum=2) == "" and genres.dominant(["rock", "rock"], minimum=2) == "rock", "(and exactly the number of songs)"


# ============================================================================================================================== the year of a song


def test_a_year_that_can_be_right_is_kept_and_every_other_is_not_a_year() -> None:
    assert facets.trusted_year(1994, "Dookie", 2027) == 1994
    assert facets.trusted_year(1970, "Dookie", 2027) == 0  # (what a program writes when it does not know the date)
    assert facets.trusted_year(0, "Dookie", 2027) == 0 and facets.trusted_year(None, "Dookie", 2027) == 0 and facets.trusted_year("x", "Dookie", 2027) == 0
    assert facets.trusted_year(1899, "Dookie", 2027) == 0 and facets.trusted_year(2028, "Dookie", 2027) == 0 and facets.trusted_year(2027, "Dookie", 2027) == 2027
    assert facets.trusted_year(2009, "The Metallica Collection", 2027) == 0  # (the year of the collection, not of the songs)


@pytest.mark.parametrize("album", ["Greatest Hits", "Chronicle: The 20 Greatest Hits", "The Metallica Collection", "The Best Of Men At Work", "4 Big Hits!", "Anthology", "Essential Mozart", "The Complete Works", "Rarities"])
def test_the_name_of_a_collection_says_so(album: str) -> None:
    assert facets.is_collection(album)


@pytest.mark.parametrize("album", ["Dookie", "Abbey Road (2019 Remaster)", "Donda [Deluxe]", "Wonder What's Next (Expanded Edition)", "Hit Me", "The Bestiary", "Hitsville", "Unessentials", "", None])
def test_the_name_of_a_remaster_or_a_deluxe_edition_is_not_a_collection(album: object) -> None:
    assert not facets.is_collection(album)  # (their tags usually say the year the album came out first)


@pytest.mark.parametrize(
    ("album", "title"),
    [("Abbey Road (2019 Remaster)", ""), ("Donda [Deluxe]", ""), ("Wonder What's Next (Expanded Edition)", ""), ("Hunky Dory (Anniversary Edition)", ""), ("Album", "Heroes - 2017 Remastered"),
     ("Reissued", ""), ("Special Edition", ""), ("The Collector's Set", ""), ("Legacy", ""), ("Songs", "Bonus Track")],
)
def test_the_name_of_a_later_release_of_an_older_album_says_so(album: str, title: str) -> None:
    assert facets.is_reissue(album, title)


@pytest.mark.parametrize(("album", "title"), [("Dookie", "Basket Case"), ("Remasteries", ""), ("Master of Puppets", "Leper Messiah"), ("Editions of You", ""), ("", ""), (None, None)])
def test_an_album_with_no_such_word_is_not_a_reissue(album: object, title: object) -> None:
    assert not facets.is_reissue(album, title)


# ============================================================================================================================== the genre family and the decade of the songs


def test_a_song_has_the_family_of_its_own_genre_when_the_artist_has_no_consensus() -> None:
    mixed = [song("Duo", "Rock", 1994), song("Duo", "Jazz", 1995)]
    index = facets.build(mixed)

    assert [index.facets[one.id].family for one in mixed] == ["rock", "jazz"] and {index.facets[one.id].family_source for one in mixed} == {"tag"}


def test_the_songs_of_an_artist_whose_songs_agree_have_its_family_whatever_their_own_genre_says() -> None:
    kanye = [song("Kanye West", genre, 2010) for genre in ["General Hip-Hop/Rap"] * 5 + ["Conscious Hip-Hop/Rap"] * 3 + ["Deep House", "Gospel Choir", "Pop Vocal", ""]]
    index = facets.build(kanye)

    assert {index.facets[one.id].family for one in kanye} == {"hip-hop"}
    assert [index.facets[one.id].family_source for one in kanye[-4:]] == ["artist"] * 4  # (the one that said house, the one that said gospel, the one that said pop, the one that said nothing)
    assert [index.facets[one.id].family_source for one in kanye[:8]] == ["tag"] * 8


def test_a_song_that_nothing_says_the_family_of_is_in_no_family() -> None:
    lone, other = song("Nobody", "Unknown"), song("Nobody", "")
    index = facets.build([lone, other, song("Somebody", "Rock")])

    assert index.facets[lone.id].family == "" and index.facets[other.id].family == "" and sum(len(ids) for ids in index.by_family.values()) == 1


def test_what_musicbrainz_says_of_an_artist_is_the_family_of_its_songs_that_have_none_and_never_beats_a_genre() -> None:
    plain, tagged = song("Nirvana"), song("Nirvana", "Jazz")
    key = artist_key("Nirvana")
    index = facets.build([plain, tagged], asked_artists={key: "rock"})

    assert (index.facets[plain.id].family, index.facets[plain.id].family_source) == ("rock", "musicbrainz")
    assert (index.facets[tagged.id].family, index.facets[tagged.id].family_source) == ("jazz", "tag")  # (one song with a genre is no consensus, and its own word is above MusicBrainz's)
    assert facets.build([plain], asked_artists={key: "nonsense"}).facets[plain.id].family == ""


def test_a_guest_does_not_make_an_artist_of_its_own() -> None:
    songs = [song("Kanye West", "Rap"), song("Kanye West feat. Jamie Foxx", "Rap"), song("Kanye West/Pusha T", "Hip-Hop"), song("Kanye West", "")]
    index = facets.build(songs)

    assert index.facets[songs[3].id].family == "hip-hop"  # (the artist before the guests: the four are one artist's songs)


def test_a_year_that_cannot_be_right_gives_no_decade_and_the_song_is_in_no_decade_mix() -> None:
    placeholder, blank, collection, real = song(year=1970), song(year=0), song(year=2009, album="The Metallica Collection"), song(year=1994, album="Dookie")
    index = facets.build([placeholder, blank, collection, real], last=2027)

    assert [index.facets[one.id].year for one in (placeholder, blank, collection, real)] == [0, 0, 0, 1994]
    assert dict(index.by_decade) == {1990: [real.id]}


def test_the_year_of_the_tag_is_the_source_when_musicbrainz_says_the_same() -> None:
    one = song(year=1994, title="Same")

    found = facets.build([one], original_years={(artist_key("Band"), title_key("Same")): 1994}, title_key=title_key, last=2027).facets[one.id]

    assert (found.year, found.year_source) == (1994, "tag")


def test_1970_is_a_year_when_musicbrainz_or_a_person_says_so_and_never_when_only_a_tag_does() -> None:
    tag = song(year=1970, title="Tag")
    database = song(year=1970, title="Database")
    person = song(year=0, title="Person")
    index = facets.build(
        [tag, database, person], original_years={(artist_key("Band"), title_key("Database")): 1970}, overrides={person.id: {"year": 1970}}, title_key=title_key, last=2027,
    )

    assert (index.facets[tag.id].year, index.facets[tag.id].year_source) == (0, "")
    assert (index.facets[database.id].year, index.facets[database.id].year_source) == (1970, "original")
    assert (index.facets[person.id].year, index.facets[person.id].year_source) == (1970, "mark") and index.by_decade[1970] == [database.id, person.id]


def test_a_year_that_a_person_gave_is_a_number_or_it_is_not_a_year() -> None:
    one = song(year=1994)

    found = facets.build([one], overrides={one.id: {"year": "1985"}}, last=2027).facets[one.id]

    assert (found.year, found.year_source) == (1994, "tag")


def test_the_artist_of_a_song_is_the_one_before_the_guests_and_the_album_artist_only_when_it_has_none() -> None:
    assert song("Band feat. Guest", album_artist="Various Artists").lead == "Band" and song("", album_artist="Main Band").lead == "Main Band"
    assert song("Band", album_artist="Various Artists").artist_key == artist_key("Band")


def test_the_year_that_musicbrainz_gave_replaces_a_year_that_cannot_be_right_and_a_later_one_but_never_an_earlier_one() -> None:
    wanted = {(artist_key("Band"), title_key("A")): 1988, (artist_key("Band"), title_key("B")): 1988, (artist_key("Band"), title_key("C")): 1988}
    a = song(year=1970, album="Greatest Hits", title="A")  # no year that can be right: MusicBrainz's
    b = song(year=2009, album="Album", title="B")  # the tag is a reissue's: MusicBrainz's is the first
    c = song(year=1985, album="Album", title="C")  # the tag is earlier than the first release that MusicBrainz knows: the tag stays
    index = facets.build([a, b, c], original_years=wanted, title_key=title_key, last=2027)

    assert [(index.facets[one.id].year, index.facets[one.id].year_source) for one in (a, b, c)] == [(1988, "original"), (1988, "original"), (1985, "tag")]
    assert facets.build([a], original_years={(artist_key("Band"), title_key("A")): 1850}, title_key=title_key, last=2027).facets[a.id].year == 0  # (a year that cannot be right is not one)


def test_what_a_person_said_of_a_song_is_above_everything() -> None:
    one = song("Kanye West", "Rap", 1994)
    others = [song("Kanye West", "Rap", 2004) for _ in range(3)]
    index = facets.build([one, *others], overrides={one.id: {"family": "gospel", "year": 1985}}, last=2027)

    assert (index.facets[one.id].family, index.facets[one.id].family_source, index.facets[one.id].year, index.facets[one.id].year_source) == ("gospel", "mark", 1985, "mark")
    assert index.facets[others[0].id].family == "hip-hop"
    ignored = facets.build([one], overrides={one.id: {"family": "nonsense", "year": 1500}}, last=2027).facets[one.id]
    assert (ignored.family, ignored.family_source, ignored.year, ignored.year_source) == ("hip-hop", "tag", 1994, "tag")  # (a word that is no family, a year that cannot be right: not taken)


def test_the_index_has_the_songs_of_each_family_and_decade_and_says_how_much_is_known() -> None:
    songs = [song("A", "Rap", 1994), song("A", "Rap", 1996), song("B", "Rock", 2004), song("C", "", 1970), song("D", "Rock", 0)]
    index = facets.build(songs, last=2027)

    assert {key: len(ids) for key, ids in index.by_family.items()} == {"hip-hop": 2, "rock": 2}
    assert {key: len(ids) for key, ids in index.by_decade.items()} == {1990: 2, 2000: 1}
    assert index.coverage() == {
        "songs": 5, "family": 4, "family_tag": 4, "family_artist": 0, "family_musicbrainz": 0, "family_mark": 0, "decade": 3, "decade_original": 0, "decade_mark": 0,
    }
    assert facets.counts(index) == {"hip-hop": 2, "rock": 2} and facets.Facet(year=1994).decade == 1990 and facets.Facet().decade == 0

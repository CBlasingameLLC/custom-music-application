"""Mixes and song radio: what each one asks of the library, and that a day's draw stays put."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path

from collections import Counter

import pytest

from musictoolkit.db.connection import connect
from musictoolkit.ingest import artistgenres, originalyear
from musictoolkit.web import mixes

NOW = datetime(2025, 6, 15, 12, tzinfo=timezone.utc)
DAY = 86400


def ago(days: float) -> int:
    return int((NOW - timedelta(days=days)).timestamp())


@pytest.fixture
def conn(tmp_path: Path):
    connection = connect(tmp_path / "mixes.db")
    yield connection
    connection.close()


def add(conn, title: str, artist: str = "Artist", genre: str | None = "Rock", year: int | None = 2005, favorite: int = 0, rating: int | None = None,
        added_days_ago: float = 400, missing: int = 0, album: str = "Album") -> int:
    added = (NOW - timedelta(days=added_days_ago)).strftime("%Y-%m-%d %H:%M:%S")
    cursor = conn.execute(
        "INSERT INTO tracks (file_path, title, artist, album, genre, year, favorite, rating, date_added, is_missing) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (f"/music/{artist}/{title}.mp3", title, artist, album, genre, year, favorite, rating, added, missing),
    )
    conn.commit()
    return cursor.lastrowid


def play(conn, track_id: int, days_ago: float, times: int = 1) -> None:
    for n in range(times):
        conn.execute(
            "INSERT INTO play_history (track_id, source, played_at_epoch, ms_played, raw_artist_name, raw_track_name) VALUES (?, 'future_scrobble', ?, 180000, 'a', 't')",
            (track_id, ago(days_ago) - n * 600),
        )
    conn.commit()


def ids(mix) -> list[int]:
    return [t["id"] for t in mix["tracks"]]


def offered_ids(conn, now: datetime = NOW) -> set[str]:
    """Every mix that has songs enough, on the shelf or not."""
    shelf, more = mixes.available_all(conn, now, minimum=1)
    return {m["id"] for m in [*shelf, *more]}


def everything(conn, mix_id: str, now: datetime = NOW) -> set[int]:
    """All the songs that can be in a mix of a kind of music or a decade (its pool: a day's draw holds some of them)."""
    spec = next((spec for spec in mixes._specs(conn, now, 0) if spec.id == mix_id), None)
    return set(spec.pool) if spec is not None and spec.pool is not None else set()


# ------------------------------------------------------------------------------------------- the mixes


def test_on_repeat_is_what_was_played_twice_or_more_in_the_last_month_most_first(conn) -> None:
    most, some, once, old = (add(conn, name) for name in ("most", "some", "once", "old"))
    play(conn, most, 3, times=5)
    play(conn, some, 10, times=2)
    play(conn, once, 4)
    play(conn, old, 90, times=9)

    assert ids(mixes.build(conn, "on-repeat", NOW)) == [most, some]


def test_rediscover_is_what_was_loved_and_has_gone_quiet(conn) -> None:
    played_a_lot_long_ago = add(conn, "worn")
    play(conn, played_a_lot_long_ago, 200, times=4)
    played_a_lot_lately = add(conn, "current")
    play(conn, played_a_lot_lately, 10, times=4)
    starred_and_quiet = add(conn, "starred", favorite=1)
    play(conn, starred_and_quiet, 100)
    starred_never_played = add(conn, "fresh star", favorite=1)
    barely_played = add(conn, "barely")
    play(conn, barely_played, 300, times=2)

    result = mixes.build(conn, "rediscover", NOW)

    assert sorted(ids(result)) == sorted([played_a_lot_long_ago, starred_and_quiet])
    assert starred_never_played not in ids(result)


def test_on_this_day_is_what_was_played_around_this_date_in_earlier_years(conn) -> None:
    last_year = add(conn, "a year ago")
    play(conn, last_year, 365 + 1)  # 14 June 2024
    two_years = add(conn, "two years ago")
    play(conn, two_years, 365 * 2 + 3)
    far = add(conn, "far from today")
    play(conn, far, 365 + 60)
    this_year = add(conn, "this year")
    play(conn, this_year, 1)  # 14 June 2025: not "earlier years"

    assert ids(mixes.build(conn, "on-this-day", NOW)) == [last_year, two_years], "equally played songs come in library order"


def test_new_arrivals_are_the_last_thirty_days_newest_first(conn) -> None:
    newest = add(conn, "newest", added_days_ago=1)
    newer = add(conn, "newer", added_days_ago=20)
    add(conn, "old", added_days_ago=45)

    assert ids(mixes.build(conn, "new-arrivals", NOW)) == [newest, newer]


def test_never_played_and_favorites_are_what_they_say(conn) -> None:
    heard = add(conn, "heard")
    play(conn, heard, 5)
    never = [add(conn, f"never {n}") for n in range(3)]
    loved = add(conn, "loved", favorite=1)

    assert sorted(ids(mixes.build(conn, "unheard", NOW))) == sorted([*never, loved])
    assert ids(mixes.build(conn, "favorites", NOW)) == [loved]


def test_a_mix_says_whether_its_songs_are_in_an_order_of_their_own_or_only_the_days_draw(conn) -> None:
    """The player shuffles a draw (there is no order in it worth keeping, and the same song would open it all day) and plays the others as they are."""
    for n in range(12):
        add(conn, f"folk {n}", artist=f"Folk Band {n}", genre="Folk", year=1991 + n % 9, added_days_ago=n + 1, favorite=1)
    repeated = add(conn, "repeated", genre="Jazz", year=1975)
    play(conn, repeated, 3, times=2)

    said = {mix_id: mixes.build(conn, mix_id, NOW) for mix_id in ("new-arrivals", "on-repeat", "unheard", "favorites", "decade-1990", "family-country")}

    assert {mix_id: found["ordered"] for mix_id, found in said.items()} == {
        "new-arrivals": True,  # newest first
        "on-repeat": True,  # most played first
        "unheard": False,
        "favorites": False,
        "decade-1990": False,
        "family-country": False,
    }


def test_a_mix_with_too_few_songs_is_not_offered_at_all(conn) -> None:
    for n in range(3):
        add(conn, f"new {n}", added_days_ago=2)

    assert [m["id"] for m in mixes.available(conn, NOW)] == []
    assert [m["id"] for m in mixes.available(conn, NOW, minimum=3) if m["id"] == "new-arrivals"] == ["new-arrivals"]


def test_an_id_that_an_earlier_version_made_for_one_exact_genre_still_opens_the_songs_with_that_genre(conn) -> None:
    kept = [add(conn, f"song {n}", genre="Rock/Pop & Soul?") for n in range(3)]
    add(conn, "other", genre="Rock")
    link = mixes.genre_id("Rock/Pop & Soul?")

    assert mixes.genre_of(link) == "Rock/Pop & Soul?" and mixes.genre_of("decade-1990") is None and mixes.genre_of("genre-!!!") is None
    assert all(c.isalnum() or c in "-_" for c in link), link
    opened = mixes.build(conn, link, NOW)
    assert sorted(ids(opened)) == sorted(kept) and opened["title"] == "Rock/Pop & Soul?"
    assert link not in {m["id"] for m in mixes.available(conn, NOW, minimum=1)}, "it is no longer on the shelf: a mix of a kind of music is by family"


def test_a_random_mix_is_the_same_all_day_and_a_new_draw_tomorrow(conn) -> None:
    for n in range(60):
        add(conn, f"song {n}")

    morning = ids(mixes.build(conn, "unheard", NOW, size=10))
    evening = ids(mixes.build(conn, "unheard", NOW + timedelta(hours=8), size=10))
    tomorrow = ids(mixes.build(conn, "unheard", NOW + timedelta(days=1), size=10))

    assert len(morning) == 10 and morning == evening and morning != tomorrow
    assert ids(mixes.build(conn, "unheard", NOW, size=10, seed=7)) != morning


def test_songs_whose_files_are_gone_are_never_in_a_mix_and_unknown_mixes_are_nothing(conn) -> None:
    gone = add(conn, "gone", favorite=1, missing=1)
    here = add(conn, "here", favorite=1)

    assert ids(mixes.build(conn, "favorites", NOW)) == [here] and gone not in ids(mixes.build(conn, "favorites", NOW))
    assert mixes.build(conn, "no-such-mix", NOW) is None
    assert mixes.build(conn, "new-arrivals", NOW) is None, "an empty mix is not a mix"


# ------------------------------------------------------------------------------------------- kinds of music and decades: only what is known


def test_a_mix_of_a_kind_of_music_holds_only_songs_known_to_be_of_it(conn) -> None:
    names = ("Hard Rock", "Classic Rock", "Alternative Rock", "Indie", "Rock")
    rock = {add(conn, f"rock {n}", artist=f"Rock Band {n}", genre=names[n % 5]) for n in range(15)}
    jazz = {add(conn, f"jazz {n}", artist=f"Jazz Band {n}", genre="Jazz") for n in range(15)}
    for n in range(15):
        add(conn, f"nameless {n}", artist=f"Nobody {n}", genre=None)
        add(conn, f"misc {n}", artist=f"Misc {n}", genre="Miscellaneous")

    assert everything(conn, "family-rock") == rock, "five names are one kind of music, and a song of no genre is not in it"
    assert everything(conn, "family-jazz") == jazz
    assert {i for i in offered_ids(conn) if i.startswith("family-")} == {"family-rock", "family-jazz"}, "songs of no known kind make no mix"
    assert mixes.build(conn, "family-rock", NOW)["title"] == "Rock Mix" and mixes.build(conn, "family-rock", NOW)["subtitle"] == "Only Rock, nothing else"


def test_the_songs_of_an_artist_with_no_genre_are_of_the_kind_most_of_the_artists_songs_are(conn) -> None:
    others = {add(conn, f"other {n}", artist=f"Band {n}", genre="Rock") for n in range(9)}
    tagged = {add(conn, f"tagged {n}", artist="The Band", genre="Rock") for n in range(3)}
    untagged = {add(conn, f"untagged {n}", artist="The Band", genre=None) for n in range(2)}
    split_rock = add(conn, "split rock", artist="Split", genre="Rock")
    split_jazz = add(conn, "split jazz", artist="Split", genre="Jazz")
    lone = add(conn, "lone", artist="Lone", genre=None)

    rock = everything(conn, "family-rock")

    assert rock == {*others, *tagged, *untagged, split_rock}, "an artist whose songs disagree has a kind for each song; an artist that nothing says is in none"
    assert split_jazz not in rock and lone not in rock
    assert "by an artist whose songs mostly are" in mixes.build(conn, "family-rock", NOW)["why"]


def test_what_musicbrainz_says_of_an_artist_places_its_songs_that_have_no_genre(conn) -> None:
    beats = {add(conn, f"beat {n}", artist="Beat Maker", genre=None) for n in range(12)}
    quiet = {add(conn, f"quiet {n}", artist="Unasked", genre=None) for n in range(12)}
    assert not {i for i in offered_ids(conn) if i.startswith("family-")}, "(nothing is known of them yet)"
    artistgenres.save(conn, "Beat Maker", [("hip hop", 30), ("seen live", 5)])
    conn.commit()

    assert everything(conn, "family-hip-hop") == beats and not quiet & everything(conn, "family-hip-hop")
    assert "MusicBrainz" in mixes.build(conn, "family-hip-hop", NOW)["why"]


def test_a_mix_of_a_decade_holds_only_songs_that_came_out_in_it(conn) -> None:
    nineties = {add(conn, f"nineties {n}", artist=f"Band {n}", year=1990 + n % 10) for n in range(14)}
    for n in range(14):
        add(conn, f"no date {n}", artist=f"Dateless {n}", year=1970)  # (1970 is what a program writes when it does not know the date)
        add(conn, f"collected {n}", artist=f"Collected {n}", year=1994, album="Greatest Hits")  # (the year of the collection, not of the songs)
    add(conn, "no year", artist="Nobody", year=None)

    assert everything(conn, "decade-1990") == nineties
    assert {i for i in offered_ids(conn) if i.startswith("decade-")} == {"decade-1990"}, "no 1970s mix of songs that only lack a date"
    assert all(t["year"] // 10 == 199 for t in mixes.build(conn, "decade-1990", NOW, size=mixes.MAX_SIZE)["tracks"])
    assert mixes.build(conn, "decade-1990", NOW)["title"] == "1990s Mix" and mixes.build(conn, "decade-1990", NOW)["subtitle"] == "Only songs from the 1990s"


def test_the_year_a_song_first_came_out_puts_a_reissue_in_its_own_decade(conn) -> None:
    reissued = {add(conn, f"reissue {n}", artist=f"Old Band {n}", year=2011, album=f"Remaster {n}") for n in range(14)}  # (the tags carry the year of the reissue)
    for n in range(14):
        originalyear.save(conn, f"Old Band {n}", f"reissue {n}", [{"id": f"r{n}", "ms": 0, "dates": ["1971-03-04", "2011-06-01"]}])
    conn.commit()

    assert everything(conn, "decade-1970") == reissued
    assert "decade-2010" not in offered_ids(conn)
    assert "by the date MusicBrainz gives" in mixes.build(conn, "decade-1970", NOW)["why"]


def test_a_kind_or_a_decade_with_too_few_songs_is_no_mix_and_a_personal_mix_says_no_more_than_its_subtitle(conn) -> None:
    for n in range(11):
        add(conn, f"almost {n}", artist=f"Band {n}", genre="Jazz", year=1955)
    add(conn, "heard", artist="Heard", genre=None, year=None)

    assert offered_ids(conn) == {"unheard"} and mixes.build(conn, "family-jazz", NOW) is None and mixes.build(conn, "decade-1950", NOW) is None
    assert mixes.build(conn, "unheard", NOW)["why"] == ""
    add(conn, "enough", artist="One More", genre="Jazz", year=1955)
    assert offered_ids(conn) == {"unheard", "family-jazz", "decade-1950"}, "twelve songs make a mix of a kind and a mix of a decade"


def test_the_mixes_of_a_kind_and_of_a_decade_come_the_biggest_first(conn) -> None:
    for kind, count in (("Jazz", 12), ("Blues", 15), ("Gospel", 13)):
        for n in range(count):
            add(conn, f"{kind} {n}", artist=f"{kind} Band {n}", genre=kind, year=None)
    for decade, count in ((1950, 12), (1960, 14), (1980, 13)):
        for n in range(count):
            add(conn, f"{decade} {n}", artist=f"Decade {decade} Band {n}", genre=None, year=decade + 1 + n % 8)

    shelf, more = mixes.available_all(conn, NOW, minimum=1)

    assert [m["id"] for m in [*shelf, *more] if m["id"].startswith("family-")] == ["family-blues", "family-gospel", "family-jazz"]
    assert [m["id"] for m in [*shelf, *more] if m["id"].startswith("decade-")] == ["decade-1960", "decade-1980", "decade-1950"]


def test_a_short_list_does_not_hide_a_big_mix_and_the_cover_is_one_of_its_songs(conn) -> None:
    add(conn, "first song of another kind", genre="Jazz")  # (it has the first id, so a cover of "song 1" is no cover of the mix)
    rock = {add(conn, f"rock {n}", artist=f"Band {n}", genre="Rock") for n in range(30)}

    shelf, more = mixes.available_all(conn, NOW, size=5, minimum=1)
    card = next(m for m in [*shelf, *more] if m["id"] == "family-rock")

    assert card["count"] == 5 and card["cover_track_id"] in rock


def test_a_mix_needs_the_songs_asked_for_it_of_its_own_and_not_of_the_library(conn) -> None:
    for n in range(15):
        add(conn, f"rock {n}", artist=f"Rock {n}", genre="Rock", year=None)
    for n in range(25):
        add(conn, f"loose {n}", artist=f"Loose {n}", genre=None, year=None)

    assert "family-rock" in {m["id"] for m in mixes.available_all(conn, NOW, minimum=12)[0]}
    shelf, more = mixes.available_all(conn, NOW, minimum=20)

    assert "family-rock" not in {m["id"] for m in [*shelf, *more]}, "fifteen songs of the kind are not twenty, whatever the library holds"
    assert "unheard" in {m["id"] for m in shelf}


def test_a_short_list_is_the_count_of_the_card_of_a_mix_that_is_not_of_a_kind_too(conn) -> None:
    for n in range(30):
        add(conn, f"song {n}", artist=f"Band {n}", genre=None, year=None)

    shelf, _ = mixes.available_all(conn, NOW, size=5)

    assert next(m["count"] for m in shelf if m["id"] == "unheard") == 5, "(eight songs are what a mix is worth, and five are what was asked for)"


def test_a_card_counts_the_songs_of_its_own_mix_and_not_those_of_the_library(conn) -> None:
    for n in range(12):
        add(conn, f"rock {n}", artist=f"Rock {n}", genre="Rock", year=1980 + n % 9)
        add(conn, f"jazz {n}", artist=f"Jazz {n}", genre="Jazz", year=None)
    for n in range(7):
        add(conn, f"loose {n}", artist=f"Loose {n}", genre=None, year=None)

    shelf, more = mixes.available_all(conn, NOW, size=50, minimum=1)

    assert {m["id"]: m["count"] for m in [*shelf, *more]} == {"family-rock": 12, "family-jazz": 12, "decade-1980": 12, "unheard": 31}


# ------------------------------------------------------------------------------------------- a new draw every day


def test_a_mix_of_a_kind_is_the_same_all_day_and_a_different_draw_each_day(conn) -> None:
    for n in range(80):
        add(conn, f"rock {n}", artist=f"Band {n}", genre="Rock")

    days = [ids(mixes.build(conn, "family-rock", NOW + timedelta(days=day), size=10)) for day in range(8)]

    assert all(len(drawn) == 10 and len(set(drawn)) == 10 for drawn in days)
    assert ids(mixes.build(conn, "family-rock", NOW + timedelta(hours=6), size=10)) == days[0], "the same all day"
    assert all(a != b for a, b in zip(days, days[1:])) and len({song for drawn in days for song in drawn}) >= 45, "a different set each day, and the days together reach much of the kind"


def test_what_was_drawn_the_day_before_comes_last(conn) -> None:
    for n in range(25):
        add(conn, f"rock {n}", artist=f"Band {n}", genre="Rock")
    spec = next(spec for spec in mixes._specs(conn, NOW, 0) if spec.id == "family-rock")
    seed = mixes.daily_seed(NOW)

    for day in range(8):
        yesterday = set(mixes._draw(conn, spec, 12, seed + day - 1))
        today = ids(mixes.build(conn, "family-rock", NOW + timedelta(days=day), size=12))
        assert len(today) == 12 and not yesterday & set(today), f"day {day}: thirteen songs were left"


def test_a_draw_is_longer_than_a_list_that_a_song_can_be_asked_for_never(conn) -> None:
    for n in range(400):
        add(conn, f"rock {n}", artist=f"Band {n}", genre="Rock")

    assert len(ids(mixes.build(conn, "family-rock", NOW, size=10_000))) == mixes.MAX_SIZE == 200
    assert len(ids(mixes.build(conn, "family-rock", NOW, size=0))) == 1, "a list of nothing is a list of one"


@pytest.mark.parametrize(("pool", "size", "length"), [(47, 50, 31), (12, 50, 12), (18, 50, 12), (19, 50, 12), (21, 50, 14), (300, 50, 50), (47, 20, 20), (47, 5, 5), (400, 200, 200)])
def test_a_draw_from_a_small_pool_holds_two_thirds_of_it_and_never_fewer_than_twelve(pool: int, size: int, length: int) -> None:
    assert mixes._length(pool, size) == length


def test_a_kind_with_few_songs_shows_some_of_them_each_day_so_that_the_days_differ_and_says_so(conn) -> None:
    for n in range(47):
        add(conn, f"classical {n}", artist=f"Composer {n % 9}", genre="Classical")

    days = [mixes.build(conn, "family-classical", NOW + timedelta(days=day)) for day in range(6)]

    assert all(len(ids(day)) == 31 and set(ids(day)) <= everything(conn, "family-classical") for day in days)
    assert all(set(ids(a)) != set(ids(b)) for a, b in zip(days, days[1:])), "not the same songs in another order"
    assert len({song for day in days for song in ids(day)}) >= 44, "a few days show nearly all of them"
    assert days[0]["why"].endswith("A song that is not known to be of this kind is not in it. Today's draw holds 31 of them.")
    assert next(m["count"] for m in mixes.available_all(conn, NOW, minimum=1)[0] if m["id"] == "family-classical") == 31


def test_a_kind_with_just_enough_songs_shows_them_all(conn) -> None:
    for n in range(12):
        add(conn, f"classical {n}", artist=f"Composer {n}", genre="Classical")

    mix = mixes.build(conn, "family-classical", NOW)

    assert len(ids(mix)) == 12 and "Today's draw" not in mix["why"]


def test_the_songs_of_a_draw_are_put_in_an_order_in_which_no_artist_comes_twice_in_a_row_when_that_can_be_done() -> None:
    assert mixes._apart([(1, "a"), (2, "a"), (3, "b"), (4, "b")]) == [(1, "a"), (3, "b"), (2, "a"), (4, "b")]
    assert mixes._apart([(1, "a"), (2, "a"), (3, "a")]) == [(1, "a"), (2, "a"), (3, "a")], "(when it cannot be done they come as they are)"
    assert mixes._apart([(1, "a"), (2, "b")]) == [(1, "a"), (2, "b")] and mixes._apart([]) == [], "(the first stays the first)"


def test_every_mix_has_a_draw_of_its_own_each_day_and_every_day_one_of_its_own() -> None:
    assert mixes._salt("family-rock", 20_000) != mixes._salt("decade-1990", 20_000)
    assert mixes._salt("family-rock", 20_000) != mixes._salt("family-rock", 20_001)
    assert mixes._salt("family-rock", 20_000) == mixes._salt("family-rock", 20_000)


def test_the_page_of_a_mix_says_in_words_how_many_of_its_songs_are_known_in_which_way(conn) -> None:
    for n in range(9):
        add(conn, f"other {n}", artist=f"Band {n}", genre="Rock")
    for n in range(2):
        add(conn, f"tagged {n}", artist="The Band", genre="Rock")
    add(conn, "untagged", artist="The Band", genre=None)

    assert mixes.build(conn, "family-rock", NOW)["why"] == "12 songs of your library are rock: 11 are tagged that way, 1 is by an artist whose songs mostly are. A song that is not known to be of this kind is not in it."


def test_the_page_of_a_mix_of_a_decade_says_how_many_of_its_songs_have_the_year_that_musicbrainz_gives(conn) -> None:
    for n in range(12):
        add(conn, f"song {n}", artist=f"Band {n}", genre=None, year=2011 if n < 3 else 1975 + n % 4)
    for n in range(3):
        originalyear.save(conn, f"Band {n}", f"song {n}", [{"id": f"r{n}", "ms": 0, "dates": ["1976-01-02"]}])
    conn.commit()

    why = mixes.build(conn, "decade-1970", NOW)["why"]

    assert why.startswith("12 songs of your library came out in the 1970s (3 by the date MusicBrainz gives for the song, the rest by the year in the tags). A song whose year is not known")


def test_the_first_mix_of_a_kind_says_its_number_of_songs_with_the_singular_and_the_plural(conn) -> None:
    for n in range(12):
        add(conn, f"jazz {n}", artist=f"Jazz Band {n}", genre="Jazz")

    assert mixes.build(conn, "family-jazz", NOW)["why"] == "12 songs of your library are jazz: 12 are tagged that way. A song that is not known to be of this kind is not in it."


def test_favorites_and_songs_that_were_played_come_up_more_often(conn) -> None:
    liked = {add(conn, f"liked {n}", artist=f"Liked {n}", genre="Rock", favorite=1) for n in range(8)}
    heard = {add(conn, f"heard {n}", artist=f"Heard {n}", genre="Rock") for n in range(8)}
    for song in heard:
        play(conn, song, 20)
    for n in range(64):
        add(conn, f"song {n}", artist=f"Band {n}", genre="Rock")

    seen = Counter(song for day in range(30) for song in ids(mixes.build(conn, "family-rock", NOW + timedelta(days=day), size=10)))

    assert sum(seen[song] for song in liked) >= 2 * 30, "a draw of ten of eighty holds a song one time in eight, and a favorite about three times in eight"
    assert sum(seen[song] for song in heard) >= 1.5 * 30


def test_no_artist_has_more_than_its_share_of_a_draw_and_none_comes_twice_in_a_row(conn) -> None:
    for n in range(40):
        add(conn, f"big {n}", artist="Big Band", genre="Rock")
        add(conn, f"other {n}", artist=f"Band {n % 20}", genre="Rock")

    for day in range(5):
        drawn = mixes.build(conn, "family-rock", NOW + timedelta(days=day), size=24)["tracks"]
        artists = [t["artist"] for t in drawn]
        assert len(drawn) == 24 and artists.count("Big Band") <= 3, artists
        assert all(a != b for a, b in zip(artists, artists[1:])), artists


def test_a_kind_with_one_artist_is_still_a_full_draw(conn) -> None:
    for n in range(30):
        add(conn, f"solo {n}", artist="Solo", genre="Rock")

    assert len(ids(mixes.build(conn, "family-rock", NOW, size=20))) == 20


def test_the_shelf_shows_a_few_kinds_and_decades_a_day_and_the_rest_are_for_the_page_of_mixes(conn) -> None:
    number = 0
    for kind in ("Rock", "Jazz", "Folk", "Hip-Hop", "Classical", "Reggae"):
        for n in range(12):
            add(conn, f"{kind} {n}", artist=f"{kind} Band {n}", genre=kind, year=1960 + 10 * (number % 5) + 3)
            number += 1

    shelf, more = mixes.available_all(conn, NOW, minimum=1)
    shown = [m["id"] for m in shelf]

    assert sum(i.startswith("family-") for i in shown) == mixes.SHELF_FAMILIES and sum(i.startswith("decade-") for i in shown) == mixes.SHELF_DECADES and "unheard" in shown
    assert len(more) == (6 - mixes.SHELF_FAMILIES) + (5 - mixes.SHELF_DECADES) and not set(shown) & {m["id"] for m in more}
    assert {m["id"] for m in mixes.available(conn, NOW, minimum=1)} == set(shown), "`available` is the shelf"
    assert mixes.available_all(conn, NOW + timedelta(hours=5), minimum=1)[0] == shelf, "the same all day"

    shelves = [tuple(m["id"] for m in mixes.available_all(conn, NOW + timedelta(days=day), minimum=1)[0]) for day in range(12)]
    assert len(set(shelves)) >= 4, "another shelf from day to day"
    assert {i for shelf_ in shelves for i in shelf_ if i.startswith("family-")} == {f"family-{k}" for k in ("rock", "jazz", "country", "hip-hop", "classical", "world")}, "each of them has its days"


def test_a_bigger_kind_is_on_the_shelf_on_more_days(conn) -> None:
    specs = [mixes.Mix(f"family-{name}", name, "", "1 = 1", pool=list(range(size))) for name, size in (("big", 2000), *[(f"small{n}", 12) for n in range(7)])]

    days = [{spec.id for spec in mixes._shelf(specs, seed)} for seed in range(20_000, 20_200)]

    assert sum("family-big" in day for day in days) >= 190
    for n in range(7):
        assert 30 <= sum(f"family-small{n}" in day for day in days) <= 150, n


# ------------------------------------------------------------------------------------------- song radio


def test_radio_starts_with_the_song_and_prefers_the_same_sitting_then_genre(conn) -> None:
    seed = add(conn, "seed", artist="Aurora", genre="Electronic", year=2019)
    same_sitting = add(conn, "same sitting", artist="Other", genre="Jazz", year=1960)
    same_genre = add(conn, "same genre", artist="Third", genre="Electronic", year=2018)
    unrelated = add(conn, "unrelated", artist="Fourth", genre="Country", year=1975)
    play(conn, seed, 5)
    play(conn, same_sitting, 5 - 0.005)  # a few minutes later

    order = ids({"tracks": mixes.radio(conn, seed, size=10)})

    assert order == [seed, same_sitting, same_genre], "the same sitting first, then the same genre and era; nothing in common, not at all"


def test_radio_does_not_play_one_artist_back_to_back_or_let_one_artist_take_over(conn) -> None:
    seed = add(conn, "seed", artist="Aurora", genre="Rock")
    own = [add(conn, f"own {n}", artist="Aurora", genre="Rock") for n in range(10)]
    others = [add(conn, f"other {n}", artist=f"Band {n % 4}", genre="Rock") for n in range(12)]

    result = mixes.radio(conn, seed, size=15, seed=3)
    artists = [t["artist"] for t in result]

    assert result[0]["id"] == seed and len(result) == 15
    assert all(a != b for a, b in zip(artists, artists[1:])), artists
    assert sum(1 for a in artists if a == "Aurora") <= 1 + 15 // 3
    assert set(ids({"tracks": result})) <= {seed, *own, *others}


def test_radio_is_repeatable_and_ignores_missing_files_and_unknown_seeds(conn) -> None:
    seed = add(conn, "seed", genre="Rock")
    for n in range(20):
        add(conn, f"song {n}", artist=f"Band {n}", genre="Rock")
    gone = add(conn, "gone", artist="Gone", genre="Rock", missing=1)

    first = ids({"tracks": mixes.radio(conn, seed, size=10, seed=1)})

    assert first == ids({"tracks": mixes.radio(conn, seed, size=10, seed=1)})
    assert gone not in first
    assert mixes.radio(conn, 99_999) == [] and mixes.radio(conn, gone) == []


def test_the_radio_of_a_song_of_a_known_kind_holds_only_that_kind_the_same_artist_and_the_same_sitting(conn) -> None:
    seed = add(conn, "seed", artist="Aurora", genre="Rock", year=1990)
    kin = {add(conn, f"kin {n}", artist=f"Band {n}", genre="Rock", year=1990 + n) for n in range(6)}
    stranger = add(conn, "stranger", artist="Country Act", genre="Country", year=1990, favorite=1)  # (as old and as liked as can be: nothing joins it to the seed)
    own_jazz = add(conn, "own jazz", artist="Aurora", genre="Jazz", year=1990)
    sitting = add(conn, "sitting", artist="Jazz Act", genre="Jazz", year=1960)
    play(conn, seed, 5)
    play(conn, sitting, 5 - 0.005)

    order = ids({"tracks": mixes.radio(conn, seed, size=30)})

    assert stranger not in order and set(order) == {seed, own_jazz, sitting, *kin}


def test_the_radio_prefers_the_same_time_and_takes_no_year_that_cannot_be_right_for_one(conn) -> None:
    seed = add(conn, "seed", artist="Aurora", genre="Rock", year=2000)
    near = add(conn, "near", artist="Near", genre="Rock", year=2002)
    mid = add(conn, "mid", artist="Mid", genre="Rock", year=2006)
    far = add(conn, "far", artist="Far", genre="Rock", year=2020)
    collected = add(conn, "collected", artist="Collected", genre="Rock", year=2001, album="Greatest Hits")  # (2001 is the year of the collection, not of the song)

    order = ids({"tracks": mixes.radio(conn, seed, size=10)})

    assert order[:3] == [seed, near, mid] and set(order[3:]) == {far, collected}


def test_the_radio_of_a_song_of_no_known_kind_goes_by_its_own_tags(conn) -> None:
    seed = add(conn, "seed", artist="Mystery", genre="Miscellaneous", year=1990)
    same_name = add(conn, "same name", artist="Other", genre="Miscellaneous", year=1990)
    near_year = add(conn, "near year", artist="Third", genre="Rock", year=1991)
    add(conn, "nothing in common", artist="Far", genre="Rock", year=2020)

    assert ids({"tracks": mixes.radio(conn, seed, size=10)}) == [seed, same_name, near_year]


def test_the_radio_ranks_the_songs_of_the_kind_by_how_near_their_year_is(conn) -> None:
    seed = add(conn, "seed", artist="Aurora", genre="Rock", year=2000)
    of_the_time = {add(conn, "a", artist="A", genre="Rock", year=2001), add(conn, "b", artist="B", genre="Rock", year=2003)}  # (one and three years: of the time)
    of_the_age = {add(conn, "c", artist="C", genre="Rock", year=2004), add(conn, "d", artist="D", genre="Rock", year=2008)}  # (four and eight years: of the age)
    of_neither = {add(conn, "e", artist="E", genre="Rock", year=2009), add(conn, "f", artist="F", genre="Rock", year=1990)}  # (nine and ten years)

    order = ids({"tracks": mixes.radio(conn, seed, size=10)})

    assert order[0] == seed and [set(order[1:3]), set(order[3:5]), set(order[5:7])] == [of_the_time, of_the_age, of_neither]


def test_the_radio_prefers_a_favorite_and_a_song_rated_four_or_more(conn) -> None:
    seed = add(conn, "seed", artist="Aurora", genre="Rock", year=2000)
    loved = add(conn, "loved", artist="L", genre="Rock", year=1960, favorite=1)
    rated = add(conn, "rated", artist="R", genre="Rock", year=1960, rating=4)
    middling = add(conn, "middling", artist="M", genre="Rock", year=1960, rating=3)
    plain = add(conn, "plain", artist="P", genre="Rock", year=1960)

    order = ids({"tracks": mixes.radio(conn, seed, size=10)})

    assert set(order[1:3]) == {loved, rated} and set(order[3:5]) == {middling, plain}


def test_the_radio_goes_to_the_songs_of_the_same_artist_of_another_kind_after_the_songs_of_the_kind(conn) -> None:
    seed = add(conn, "seed", artist="Aurora", genre="Rock", year=1990)
    liked = add(conn, "liked", artist="Band Two", genre="Rock", year=1950, favorite=1)  # (the kind and a favorite, not the time: four points)
    of_the_kind = add(conn, "of the kind", artist="Band", genre="Rock", year=1950)  # (the kind, not the time: three points)
    of_the_artist = add(conn, "of the artist", artist="Aurora", genre="Jazz", year=1950)  # (the artist, not the kind or the time: two and a half)

    # (and an artist is not played twice in a row: the song of the artist of the seed comes after the first song of another)
    assert ids({"tracks": mixes.radio(conn, seed, size=10)}) == [seed, liked, of_the_kind, of_the_artist]


def test_with_more_songs_of_the_kind_than_the_radio_looks_at_it_looks_at_those_nearest_in_time(conn) -> None:
    seed = add(conn, "seed", artist="Aurora", genre="Rock", year=2000)
    near = {add(conn, f"near {n}", artist=f"Near {n}", genre="Rock", year=2001 + n) for n in range(3)}
    for n in range(40):
        add(conn, f"far {n}", artist=f"Far {n}", genre="Rock", year=1951 + n % 9)

    order = ids({"tracks": mixes.radio(conn, seed, size=2)})  # (it looks at twelve songs for each place in it: twenty-four, of forty-three)

    assert len(order) == 2 and order[1] in near


def test_a_song_that_has_no_year_is_of_no_time_and_the_radio_does_not_say_that_two_of_them_are_of_the_same_time(conn) -> None:
    seed = add(conn, "seed", artist="Aurora", genre="Rock", year=1970)  # (1970: no date)
    nameless = add(conn, "nameless", artist="A", genre="Rock", year=1970)
    dated = [add(conn, f"dated {n}", artist=f"B{n}", genre="Rock", year=1995) for n in range(2)]

    firsts = {ids({"tracks": mixes.radio(conn, seed, size=2, seed=day)})[1] for day in range(30)}

    assert nameless in firsts and set(dated) <= firsts, "all three have the same score: each has its days"

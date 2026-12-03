"""The DJ's sets: a programme of short runs with an idea each (an album in its own order, more of one artist, a genre, a decade, what was played together, what was not heard in months, what was just added),
what keeps one set from being the one before it, and what it says of itself. Every rule is asked of it here, on a library built to show the rule."""

from __future__ import annotations

import sqlite3
from collections import Counter, deque
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

from musictoolkit.db.connection import connect
from musictoolkit.recommend import dj, djsets
from tests.test_dj import DAY, NOW, add, ago, ask, play, play_at, skip_at  # noqa: F401  (the library the DJ's tests are built from)

GENRES = ["Rock", "Pop", "Jazz", "Folk"]


@pytest.fixture
def conn(tmp_path):
    connection = connect(tmp_path / "dj.db")
    yield connection
    connection.close()


def album(conn: sqlite3.Connection, artist: str, name: str, songs: int = 8, *, genre: str | None = "Rock", year: int | None = 2000, added_days_ago: float = 400, numbers: bool = True, shuffled: bool = False,
          each: bool = False) -> list[int]:
    """The songs of an album, numbered, in the order of their numbers (`shuffled`: put in the library in another order than the album's; `each`: every song by another artist, on an album that is the artist's alone)."""
    added = (NOW - timedelta(days=added_days_ago)).strftime("%Y-%m-%d %H:%M:%S")
    order = list(range(songs, 0, -1)) if shuffled else list(range(1, songs + 1))
    found: dict[int, int] = {}
    for number in order:
        found[number] = conn.execute(
            "INSERT INTO tracks (file_path, title, artist, album_artist, album, track_number, disc_number, genre, year, date_added, is_missing, no_audio) VALUES (?, ?, ?, ?, ?, ?, 1, ?, ?, ?, 0, 0)",
            (f"/music/{artist}/{name}/{number:02d}.mp3", f"{name} song {number}", f"{artist} guest {number}" if each else artist, artist, name, number if numbers else None, genre, year, added),
        ).lastrowid
    conn.commit()
    return [found[number] for number in range(1, songs + 1)]


def library(conn: sqlite3.Connection) -> dict[str, list[int]]:
    """Twelve artists with two albums of eight songs each: six that are played often and lately, three that were played in one year long ago, and three that were never played (one of them just added)."""
    found: dict[str, list[int]] = {"familiar": [], "rediscover": [], "new": [], "fresh": []}
    for number in range(12):
        artist = f"Artist {number:02d}"
        genre, year = GENRES[number % 4], 1975 + number * 3
        for second in (False, True):
            name = f"{artist} Album {'B' if second else 'A'}"
            songs = album(conn, artist, name, 8, genre=genre, year=year + (2 if second else 0), added_days_ago=(8 if number == 11 and second else 500))
            if number < 6:
                for place, song in enumerate(songs):
                    play(conn, song, 4 + (number * 7 + place * 3) % 50, times=2 + (place * 5 + number) % 9)
                found["familiar"] += songs
            elif number < 9:
                for place, song in enumerate(songs):
                    play(conn, song, 400 + number * 40 + place * 11, times=3 + place % 5)
                found["rediscover"] += songs
            else:
                found["fresh" if number == 11 and second else "new"] += songs
    return found


def sets_ask(**options) -> dj.Ask:
    return dj.Ask(now=NOW, sets=True, **options)


def sitting(conn: sqlite3.Connection, wanted: int, mix: float = 0.5, seed: int = 1, top_up: int = 10, now=NOW) -> list[dj.Pick]:
    """What a queue holds after `wanted` songs or more (a set is finished), asking for `top_up` at a time and carrying the queue, the kinds and the sets from one ask to the next."""
    picks: list[dj.Pick] = []
    step = 0
    while len(picks) < wanted:
        answer = dj.next_songs(conn, dj.Ask(
            now=now, count=top_up, mix=mix, recent=tuple(p.track_id for p in picks[:-3]), queued=tuple(p.track_id for p in picks[-3:]), kinds=tuple(p.kind for p in picks[-20:]), seed=seed * 100 + step,
            sets=True, tail=tuple((p.set["type"], p.set["key"]) if p.set else (djsets.SINGLE, "") for p in picks[-40:]),
        ))
        assert answer.picks, "the DJ ran out of songs"
        picks += answer.picks
        step += 1
    return picks


def runs(picks: list[dj.Pick]) -> list[list[dj.Pick]]:
    """The sets of an answer, one list of songs each (a song in none is a list of its own)."""
    out: list[list[dj.Pick]] = []
    for pick in picks:
        if pick.set and out and out[-1][-1].set and (out[-1][-1].set["type"], out[-1][-1].set["key"]) == (pick.set["type"], pick.set["key"]):
            out[-1].append(pick)
        else:
            out.append([pick])
    return out


def titles(conn: sqlite3.Connection, picks: list[dj.Pick]) -> list[str]:
    return [conn.execute("SELECT title FROM tracks WHERE id = ?", (p.track_id,)).fetchone()["title"] for p in picks]


# ------------------------------------------------------------------------------------------- what a set is


def test_the_songs_are_in_sets_of_three_to_five_and_each_says_which_of_how_many_it_is(conn) -> None:
    library(conn)

    picks = sitting(conn, 60)

    for run in runs(picks):
        if run[0].set is None:
            continue
        assert djsets.SET_MIN <= len(run) <= djsets.SET_MAX, [p.set for p in run]
        assert [p.set["n"] for p in run] == list(range(1, len(run) + 1)) and {p.set["of"] for p in run} == {len(run)}
        assert len({(p.set["type"], p.set["key"], p.set["title"], p.set["why"]) for p in run}) == 1


def test_sets_are_of_three_four_and_five_songs_and_not_always_the_same_number(conn) -> None:
    for number in range(40):  # (a genre or a decade has to have five artists in it for a set of five: a library of twelve artists has three)
        for side in "AB":
            album(conn, f"Artist {number:02d}", f"Artist {number:02d} Album {side}", 8, genre=GENRES[number % 4], year=1970 + number)

    sizes = Counter(len(run) for run in runs(sitting(conn, 300)) if run[0].set)

    assert set(sizes) == {3, 4, 5}, sizes
    assert min(sizes.values()) > sum(sizes.values()) * 0.1, "(no size is rare: they are drawn evenly)"


def test_an_ask_gives_at_least_the_songs_it_asked_for_and_finishes_the_set_it_is_in(conn) -> None:
    library(conn)

    for wanted in range(1, 14):
        answer = dj.next_songs(conn, sets_ask(count=wanted, seed=wanted))
        assert wanted <= len(answer.picks) < wanted + djsets.SET_MAX
        last = runs(answer.picks)[-1]
        assert last[0].set is None or last[-1].set["n"] == last[-1].set["of"], "the last set is finished"


def test_the_same_ask_gives_the_same_sets_and_another_seed_gives_others(conn) -> None:
    library(conn)

    first = dj.next_songs(conn, sets_ask(count=12, seed=7))
    again = dj.next_songs(conn, sets_ask(count=12, seed=7))
    other = dj.next_songs(conn, sets_ask(count=12, seed=8))

    assert [(p.track_id, p.why, p.set) for p in first.picks] == [(p.track_id, p.why, p.set) for p in again.picks]
    assert [p.track_id for p in first.picks] != [p.track_id for p in other.picks]


def test_an_ask_that_does_not_want_sets_gets_the_songs_one_at_a_time_as_before(conn) -> None:
    library(conn)

    answer = dj.next_songs(conn, ask(count=12, seed=7))

    assert len(answer.picks) == 12 and all(p.set is None for p in answer.picks)


# ------------------------------------------------------------------------------------------- albums


def only(kinds: set[str], picks: list[dj.Pick]) -> list[list[dj.Pick]]:
    return [run for run in runs(picks) if run[0].set and run[0].set["type"] in kinds]


def test_an_album_is_played_in_its_own_order_and_not_in_the_order_it_was_added_in(conn) -> None:
    for number in range(8):
        album(conn, f"Artist {number}", f"Album {number}", 8, genre=GENRES[number % 4], year=1990 + number, shuffled=True)

    picks = sitting(conn, 80)

    found = only({djsets.ALBUM}, picks)
    assert found, "an album that was never played is a run of itself"
    for run in found:
        numbers = [int(t.rsplit(" ", 1)[1]) for t in titles(conn, run)]
        assert numbers == sorted(numbers) and len(set(numbers)) == len(numbers), numbers
        assert len({conn.execute("SELECT album FROM tracks WHERE id = ?", (p.track_id,)).fetchone()["album"] for p in run}) == 1


def test_an_album_is_played_in_the_order_of_its_tracklist_when_it_has_one(conn) -> None:
    songs = album(conn, "Various Artists", "Odd Order", 6, numbers=False, genre=None, year=None, each=True)  # (no numbers: the order they were added in is the only order the tags have; no genre or year, and no artist with three songs: nothing but a run of the album to make of them)
    for place, song in zip((5, 3, 1, 6, 2, 4), songs):
        conn.execute("INSERT INTO track_order (track_id, disc, position) VALUES (?, 1, ?)", (song, place))
    conn.commit()

    answer = dj.next_songs(conn, sets_ask(count=3, seed=1))

    run = only({djsets.ALBUM}, answer.picks)[0]
    wanted = sorted(songs, key=lambda song: conn.execute("SELECT position FROM track_order WHERE track_id = ?", (song,)).fetchone()["position"])
    assert [p.track_id for p in run] == wanted[wanted.index(run[0].track_id):][:len(run)]


def test_an_album_that_is_new_to_you_begins_at_its_first_song_that_has_not_been_played_in_this_queue(conn) -> None:
    for number in range(12):
        album(conn, f"Artist {number}", f"Album {number}", 8, genre=GENRES[number % 4], year=1980 + number)

    picks = sitting(conn, 48)  # (a library of ninety-six songs keeps forty-eight apart: nothing comes twice)

    found = 0
    for index, pick in enumerate(picks):
        if not (pick.set and pick.set["type"] == djsets.ALBUM and pick.set["n"] == 1):
            continue
        name = pick.set["title"].split("“")[1].rstrip("”")
        before = {p.track_id for p in picks[:index]}
        left = [int(row["title"].rsplit(" ", 1)[1]) for row in conn.execute("SELECT id, title FROM tracks WHERE album = ?", (name,)) if row["id"] not in before]
        assert int(titles(conn, [pick])[0].rsplit(" ", 1)[1]) == min(left), (name, titles(conn, [pick]), sorted(left))
        found += 1
    assert found >= 2, "there are albums that were never played, and they are runs of themselves"


def test_an_album_you_know_begins_at_the_song_you_play_most(conn) -> None:
    songs = album(conn, "Band", "Known Album", 8, genre="Rock", year=2001)
    for place, song in enumerate(songs):
        play(conn, song, 20, times=30 if place == 4 else 2)  # (the fifth song is the one that is played)
    for number in range(4):  # (and other albums that are not played, so that there is a choice)
        album(conn, f"Other {number}", f"Other Album {number}", 8, genre=GENRES[number], year=1990 + number)

    answer = dj.next_songs(conn, sets_ask(count=20, seed=2))

    run = next(run for run in only({djsets.ALBUM}, answer.picks) if titles(conn, run)[0].startswith("Known Album"))
    assert titles(conn, run)[0] == "Known Album song 5" or int(titles(conn, run)[-1].rsplit(" ", 1)[1]) == 8


def test_an_album_says_how_much_of_it_you_have_played_in_the_counts_of_the_history(conn) -> None:
    songs = album(conn, "Band", "Half Known", 8)
    for song in songs[:3]:
        play(conn, song, 30, times=4)
    whole = album(conn, "Band Two", "All Known", 8, genre="Pop", year=1995)
    for song in whole:
        play(conn, song, 40, times=3)
    album(conn, "Various Artists", "Other Album 0", 8, genre=None, year=None, each=True)  # (a compilation, with no genre and no year: nothing but a run of the album to make of it)

    whys: dict[str, str] = {}
    for seed in range(1, 40):
        for run in only({djsets.ALBUM}, dj.next_songs(conn, sets_ask(count=10, seed=seed)).picks):
            whys[run[0].set["title"]] = run[0].set["why"]

    assert whys["From the album “Half Known”"] == "You have played 3 of its 8 songs"
    assert whys["From the album “All Known”"] == "You have played all 8 of its songs"
    assert whys["From the album “Other Album 0”"] == "You have not played any of its 8 songs"


def test_an_album_with_fewer_than_four_songs_is_not_a_run_of_itself(conn) -> None:
    for number in range(6):
        album(conn, f"Artist {number}", f"Short {number}", 3, genre=GENRES[number % 4], year=1980 + number)

    picks = sitting(conn, 40)

    assert not only({djsets.ALBUM}, picks)


def test_an_album_of_exactly_four_songs_is_a_run_of_itself(conn) -> None:
    for number in range(6):
        album(conn, f"Artist {number}", f"Four {number}", 4, genre=GENRES[number % 4], year=1980 + number)

    picks = sitting(conn, 60)

    found = only({djsets.ALBUM}, picks)
    assert found, "four songs are enough for a run of the album"
    for run in found:
        assert 3 <= len(run) <= 4, "(the whole album, or all but one of its songs)"


def test_a_song_without_an_album_is_never_in_an_album_run(conn) -> None:
    for number in range(40):
        add(conn, f"loose {number}", f"Artist {number % 10}", genre=GENRES[number % 4], year=1980 + number % 20)
    conn.execute("UPDATE tracks SET album = NULL")
    conn.commit()

    picks = sitting(conn, 40)

    assert not only({djsets.ALBUM}, picks)


def test_songs_whose_album_is_empty_are_not_an_album_and_are_never_in_an_album_run(conn) -> None:
    for number in range(40):
        add(conn, f"loose {number}", f"Artist {number % 5}", genre=GENRES[number % 4], year=1980 + number % 20)
    conn.execute("UPDATE tracks SET album = ''")
    conn.commit()

    picks = sitting(conn, 40)

    assert not only({djsets.ALBUM}, picks), "(an empty name is no album: the library files such songs under no album at all)"


@pytest.mark.parametrize("empty", [None, ""])
def test_an_album_whose_songs_have_no_album_artist_is_the_album_of_the_artist_of_its_songs(conn, empty) -> None:
    for number in range(6):
        album(conn, f"Artist {number}", f"Album {number}", 8, genre=GENRES[number % 4], year=1980 + number)
    conn.execute("UPDATE tracks SET album_artist = ?", (empty,))
    conn.commit()

    found = only({djsets.ALBUM}, sitting(conn, 80))

    assert found, "an album that has no album artist is still an album"
    for run in found:
        artist = artist_of(conn, run[0].track_id)
        assert run[0].set["key"] == f"{artist} | {album_of(conn, run[0].track_id)}", "(by the artist of its songs, as the library files it)"
        assert len({p.track_id for p in run}) == len(run) and {album_of(conn, p.track_id) for p in run} == {album_of(conn, run[0].track_id)}


# ------------------------------------------------------------------------------------------- the other sets


def artist_of(conn: sqlite3.Connection, track_id: int) -> str:
    return conn.execute("SELECT artist FROM tracks WHERE id = ?", (track_id,)).fetchone()["artist"]


def album_of(conn: sqlite3.Connection, track_id: int) -> str:
    return conn.execute("SELECT album FROM tracks WHERE id = ?", (track_id,)).fetchone()["album"]


def test_a_run_of_one_artist_is_songs_of_that_artist_from_more_than_one_album_and_says_how_often_they_were_played(conn) -> None:
    library(conn)

    picks = sitting(conn, 150)

    found = only({djsets.ARTIST}, picks)
    assert found, "there is an artist to play more of"
    for run in found:
        name = artist_of(conn, run[0].track_id)
        assert {artist_of(conn, p.track_id) for p in run} == {name}
        assert len({album_of(conn, p.track_id) for p in run}) >= 2, "a run of one artist is not a run of one album"
        assert run[0].set["title"] == f"More of {name}"
        plays = conn.execute("SELECT SUM(h.plays) AS n FROM tracks t JOIN track_plays h ON h.track_id = t.id WHERE t.artist = ?", (name,)).fetchone()["n"]
        assert run[0].set["why"].startswith(f"You have played {name} {dj._times(plays)}" if plays else f"You have not played {name} yet")


def anything(song: dj.Song) -> bool:
    return True


def burst(conn: sqlite3.Connection, track_id: int, days_ago: float, times: int) -> None:
    """`times` plays of a song within a few minutes (so that the hour of day is the same for all of them, and for every song: the time of day gives no song more than another)."""
    for number in range(times):
        play_at(conn, track_id, ago(days_ago) - number)


def test_a_run_of_one_artist_takes_the_songs_that_score_best_and_two_of_an_album_at_most_while_the_artist_has_others(conn, monkeypatch: pytest.MonkeyPatch) -> None:
    first = album(conn, "Star", "Star A", 6)
    second = album(conn, "Star", "Star B", 6)
    for place, song in enumerate(first):
        burst(conn, song, 20, 60 + place * 10)  # (the first album is played a lot: every song of it scores well above the second's)
    for place, song in enumerate(second):
        burst(conn, song, 20, 1 + place)
    monkeypatch.setattr(djsets, "_size", lambda run, key: 4)
    run = rested_run(conn)
    score = {song: run.pool[song].score for song in first + second}
    assert min(score[i] for i in first) > max(score[i] for i in second), "(the way this library is made)"

    plans = djsets._artists(run, anything)

    assert [plan.key for plan in plans] == ["star"]
    chosen = [song.id for song in plans[0].songs]
    best = lambda ids: set(sorted(ids, key=lambda i: (-score[i], i))[:2])  # noqa: E731
    assert len(chosen) == 4 and {i for i in chosen if i in first} == best(first) and {i for i in chosen if i in second} == best(second), "the best two of each album: not a third song of the first"
    assert [score[i] for i in chosen] == sorted((score[i] for i in chosen), reverse=True), "and in the order of how well they score"


def test_a_run_of_one_artist_is_not_made_when_it_would_take_the_artist_over_a_third_of_the_last_thirty_songs(conn, monkeypatch: pytest.MonkeyPatch) -> None:
    album(conn, "Star", "Star A", 8)
    album(conn, "Star", "Star B", 8)
    run = rested_run(conn)
    monkeypatch.setattr(djsets, "_size", lambda run, key: 3)
    run.spread.extend(["star"] * (run.cap - 3))

    assert [plan.key for plan in djsets._artists(run, anything)] == ["star"], "three more songs come to the third of thirty, and no more"
    run.spread.append("star")
    assert djsets._artists(run, anything) == [], "and four more would be over it"


def test_a_run_of_one_artist_is_named_by_the_artist_of_its_songs_and_not_by_the_artist_of_the_album_they_are_on(conn) -> None:
    album(conn, "Band", "Compilation", 6)
    conn.execute("UPDATE tracks SET album_artist = 'Various Artists'")
    conn.commit()

    plan = djsets._artists(rested_run(conn), anything)[0]

    assert plan.title == "More of Band" and plan.why == "You have not played Band yet"


@pytest.mark.parametrize("new, said", [
    (0, "You have played Star 10 times"),
    (1, "You have played Star 8 times, and 1 of these songs has never been played"),
    (2, "You have played Star 6 times, and 2 of these songs have never been played"),
    (5, "You have not played Star yet"),
])
def test_a_run_of_one_artist_says_how_often_the_artist_was_played_and_how_many_of_its_songs_were_never_played(conn, monkeypatch: pytest.MonkeyPatch, new: int, said: str) -> None:
    songs = album(conn, "Star", "Star A", 5)
    for song in songs[new:]:
        play(conn, song, 20, times=2)
    monkeypatch.setattr(djsets, "_size", lambda run, key: 5)

    plan = djsets._artists(rested_run(conn), anything)[0]

    assert len(plan.songs) == 5 and plan.why == said


def test_a_run_of_a_genre_is_songs_of_that_genre_by_different_artists(conn) -> None:
    library(conn)

    picks = sitting(conn, 150)

    found = only({djsets.GENRE}, picks)
    assert found
    for run in found:
        genres = {conn.execute("SELECT genre FROM tracks WHERE id = ?", (p.track_id,)).fetchone()["genre"] for p in run}
        assert len(genres) == 1 and run[0].set["title"] == f"More {genres.pop()}"
        assert len({artist_of(conn, p.track_id) for p in run}) == len(run), "a different artist for each song"
        assert run[0].set["why"] == f"{len(run)} artists in {run[0].set['title'][5:]}"


def test_a_run_of_a_decade_is_songs_of_that_decade_by_different_artists(conn) -> None:
    library(conn)

    picks = sitting(conn, 150)

    found = only({djsets.ERA}, picks)
    assert found
    for run in found:
        decades = {conn.execute("SELECT year FROM tracks WHERE id = ?", (p.track_id,)).fetchone()["year"] // 10 * 10 for p in run}
        assert len(decades) == 1
        decade = decades.pop()
        assert run[0].set["title"] == f"From the {decade}s" and run[0].set["why"] == f"{len(run)} artists, all from the {decade}s"
        assert len({artist_of(conn, p.track_id) for p in run}) == len(run)


def test_what_was_played_together_with_the_song_that_is_playing_is_a_run_of_its_own_and_says_which_song(conn) -> None:
    library(conn)
    seed = conn.execute("SELECT id FROM tracks WHERE title = 'Artist 10 Album A song 1'").fetchone()["id"]  # (a song that was never played, so that nothing else was played with it but these)
    others = [conn.execute("SELECT id FROM tracks WHERE title = ?", (f"Artist {number:02d} Album A song 4",)).fetchone()["id"] for number in (1, 2, 3, 4)]
    for sitting_day, other in zip(range(1, 9), others * 2):  # (each of these was played two minutes after the song, on eight days, at an hour when nothing else of the library was played)
        play_at(conn, seed, ago(sitting_day * 2 + 0.5))
        play_at(conn, other, ago(sitting_day * 2 + 0.5) + 120)

    found = []
    for number in range(1, 30):
        found += only({djsets.TOGETHER}, dj.next_songs(conn, sets_ask(count=10, recent=(seed,), seed=number)).picks)

    assert found, "what was played with the song that is playing"
    for run in found:
        assert {p.track_id for p in run} <= set(others) and len(run) >= djsets.SET_MIN
        assert run[0].set["why"] == "You played each of these within 20 minutes of “Artist 10 Album A song 1”"
        assert run[0].set["title"] == "Played together" and run[0].set["key"] == "Artist 10 Album A song 1"
        assert len({artist_of(conn, p.track_id) for p in run}) == len(run)


def test_songs_that_were_played_most_in_one_year_and_not_for_months_are_a_run_of_that_year(conn) -> None:
    for number in range(4):
        for song in album(conn, f"Old {number}", f"Old Album {number}", 6, genre=GENRES[number], year=1990 + number):
            play(conn, song, 2200 + number, times=6)  # (played in the year 2019, and not since)
    for number in range(4):
        album(conn, f"Never {number}", f"Never Album {number}", 6, genre=GENRES[number], year=2000 + number)

    found = []
    for number in range(1, 30):
        found += only({djsets.REDISCOVER}, dj.next_songs(conn, sets_ask(count=10, seed=number)).picks)

    assert found, "songs that were played in one year and not for months"
    for run in found:
        assert run[0].set["title"] == "Back to 2019" and run[0].set["key"] == "2019"
        assert run[0].set["why"] == f"{len(run)} songs you played most in 2019, and not for 180 days or more"
        assert {p.kind for p in run} == {"rediscover"} and len({artist_of(conn, p.track_id) for p in run}) == len(run)


def test_songs_added_lately_that_were_never_played_are_a_run_of_their_own(conn) -> None:
    for number in range(5):
        album(conn, f"New {number}", f"New Album {number}", 3, genre=GENRES[number % 4], year=2020, added_days_ago=3 + number * 4)
    for number in range(4):
        for song in album(conn, f"Old {number}", f"Old Album {number}", 3, genre=GENRES[number % 4], year=2000, added_days_ago=500):
            play(conn, song, 10, times=5)

    found = []
    for number in range(1, 30):
        found += only({djsets.FRESH}, dj.next_songs(conn, sets_ask(count=10, seed=number)).picks)

    assert found
    for run in found:
        assert run[0].set["title"] == "Just added" and run[0].set["why"] == f"{len(run)} songs added in the last 30 days that you have not played"
        for pick in run:
            added = conn.execute("SELECT date_added FROM tracks WHERE id = ?", (pick.track_id,)).fetchone()["date_added"]
            assert pick.kind == "new" and (NOW - dj._parse_added(added)).days <= djsets.FRESH_DAYS


def test_what_a_song_says_of_itself_comes_before_what_the_set_says(conn) -> None:
    library(conn)

    picks = sitting(conn, 150)

    played = [p for p in picks if p.set and p.set["type"] == djsets.ARTIST and "You have played it" in " ".join(p.reasons)]
    assert played
    for pick in played:
        assert pick.reasons[0] == pick.set["why"] and pick.reasons[1].startswith("You have played it ")
        assert pick.why == f"{pick.set['title']} ({pick.set['n']} of {pick.set['of']}): {pick.reasons[1]}"


# ------------------------------------------------------------------------------------------- what keeps it from being the same set again


def sets_in_order(picks: list[dj.Pick]) -> list[tuple[str, str]]:
    return [(run[0].set["type"], run[0].set["key"]) for run in runs(picks) if run[0].set]


def test_a_set_is_never_of_the_type_of_the_set_before_it_even_with_a_single_song_between(conn) -> None:
    library(conn)
    picks = sitting(conn, 200)

    order = sets_in_order(picks)

    assert len(order) > 30
    for before, after in zip(order, order[1:]):
        assert before[0] != after[0], (before, after)


def test_a_theme_is_not_used_again_inside_eight_sets(conn) -> None:
    library(conn)
    picks = sitting(conn, 200)

    order = sets_in_order(picks)

    for start in range(len(order) - 8 + 1):
        window = order[start:start + 8]
        assert len(set(window)) == len(window), window


def test_the_sets_at_the_end_of_the_queue_are_remembered_from_one_ask_to_the_next(conn) -> None:
    library(conn)
    tail = tuple([(djsets.ALBUM, "Artist 03 | Artist 03 Album A")] * 4 + [(djsets.ARTIST, "artist 02")] * 3)  # (the songs of two sets, the last of them a run of one artist)

    for number in range(1, 25):
        answer = dj.next_songs(conn, sets_ask(count=10, seed=number, tail=tail))
        order = sets_in_order(answer.picks)
        assert order[0][0] != djsets.ARTIST, "not the type of the set before"
        assert (djsets.ALBUM, "Artist 03 | Artist 03 Album A") not in order and (djsets.ARTIST, "artist 02") not in order, "nor the themes of the last eight sets"


def test_the_theme_of_the_eighth_set_back_is_not_used_again(conn) -> None:
    library(conn)
    oldest = (djsets.ALBUM, "Artist 03 | Artist 03 Album A")
    after = [(djsets.GENRE, "g1"), (djsets.ERA, "e1"), (djsets.ARTIST, "artist 00"), (djsets.TOGETHER, "t1"), (djsets.REDISCOVER, "r1"), (djsets.FRESH, "f1"), (djsets.GENRE, "g2")]
    tail = tuple(kind for kind in [oldest, *after] for _ in range(3))  # (eight sets of three songs: the album, and then seven other sets, none of them of the type of an album)

    for number in range(1, 40):
        order = sets_in_order(dj.next_songs(conn, sets_ask(count=10, seed=number, tail=tail)).picks)
        assert oldest not in order, number


def test_the_songs_played_one_at_a_time_do_not_hide_the_set_before_them(conn) -> None:
    library(conn)
    tail = ((djsets.ARTIST, "artist 02"), (djsets.ARTIST, "artist 02"), (djsets.ARTIST, "artist 02"), (djsets.SINGLE, ""), (djsets.SINGLE, ""))

    kinds = {sets_in_order(dj.next_songs(conn, sets_ask(count=10, seed=number, tail=tail)).picks)[0] for number in range(1, 25)}

    assert djsets.ARTIST not in {kind for kind, _ in kinds}, "two songs after a set of one artist are not a reason for another set of one"
    assert (djsets.ARTIST, "artist 02") not in kinds
    assert djsets._history(tail) == [(djsets.ARTIST, "artist 02"), (djsets.SINGLE, ""), (djsets.SINGLE, "")], "(each of those songs is a set of its own, in the order it came)"


def test_a_queue_has_many_kinds_of_set(conn) -> None:
    library(conn)
    picks = sitting(conn, 100)

    assert len({kind for kind, _ in sets_in_order(picks)}) >= 4


def test_the_type_of_a_set_counts_for_less_the_more_it_was_used_lately(conn) -> None:
    library(conn)
    types_used: Counter[str] = Counter()
    for number in range(1, 40):
        answer = dj.next_songs(conn, sets_ask(count=10, seed=number, tail=tuple([(djsets.ALBUM, "x1")] * 3 + [(djsets.GENRE, "y1")] * 3 + [(djsets.ALBUM, "x2")] * 3 + [(djsets.ERA, "z1")] * 3)))
        types_used.update(kind for kind, _ in sets_in_order(answer.picks)[:1])

    assert types_used[djsets.ALBUM] < types_used[djsets.ARTIST], types_used


def fake_run(history=(), spread=(), genres=frozenset(), seed: int = 1, mix: float = 0.5) -> SimpleNamespace:
    """What `_value` and `_best` read of a run, with nothing else in it: the sets so far, the artists of the last songs, the genres that were last played, the seed and the slider."""
    return SimpleNamespace(ask=SimpleNamespace(mix=mix, seed=seed), history=list(history), spread=deque(spread), genres=frozenset(genres), done=Counter(), wanted=(0.5, 0.25, 0.25))


def a_plan(kind: str = djsets.ALBUM, key: str = "x", strength: float = 1.0, artists: frozenset[str] = frozenset()) -> djsets.Plan:
    return djsets.Plan(kind, key, "title", "why", [], strength, artists)


def test_each_of_the_last_three_sets_of_a_type_costs_the_same_again() -> None:
    plan = a_plan()

    def worth(history: list[tuple[str, str]]) -> float:
        return djsets._value(fake_run(history), plan)

    none = worth([(djsets.GENRE, "a"), (djsets.ERA, "b"), (djsets.ARTIST, "c")])
    once = worth([(djsets.ALBUM, "a"), (djsets.ERA, "b"), (djsets.ARTIST, "c")])
    twice = worth([(djsets.ALBUM, "a"), (djsets.ALBUM, "b"), (djsets.ARTIST, "c")])
    thrice = worth([(djsets.ALBUM, "a"), (djsets.ALBUM, "b"), (djsets.ALBUM, "c")])
    far = worth([(djsets.ALBUM, "a"), (djsets.GENRE, "b"), (djsets.ERA, "c"), (djsets.ARTIST, "d")])
    never = worth([(djsets.FRESH, "a"), (djsets.GENRE, "b"), (djsets.ERA, "c"), (djsets.ARTIST, "d")])

    assert none - once == pytest.approx(djsets.PEN_TYPE)
    assert once - twice == pytest.approx(djsets.PEN_TYPE)
    assert twice - thrice == pytest.approx(djsets.PEN_TYPE)
    assert far == pytest.approx(never), "a set of that type before the last three is forgotten"


def test_songs_played_alone_are_no_sets_and_cost_no_type_and_hide_none() -> None:
    plan = a_plan(djsets.ALBUM, "x")
    alone = [(djsets.SINGLE, "1"), (djsets.SINGLE, "2"), (djsets.SINGLE, "3")]

    assert djsets._value(fake_run([(djsets.GENRE, "a"), *alone]), plan) - djsets._value(fake_run([(djsets.ALBUM, "a"), *alone]), plan) == pytest.approx(djsets.PEN_TYPE), "(an album before three songs played alone is still the last set)"
    song = a_plan(djsets.SINGLE, "5")
    assert djsets._value(fake_run([(djsets.ALBUM, "a"), (djsets.GENRE, "b"), (djsets.ERA, "c"), (djsets.SINGLE, "5")]), song) == pytest.approx(
        djsets._value(fake_run([(djsets.FRESH, "a"), (djsets.TOGETHER, "b"), (djsets.REDISCOVER, "c"), (djsets.SINGLE, "5")]), song)), "(a song played alone has no type to cost)"
    assert djsets._sets(fake_run([*alone, (djsets.GENRE, "g"), *alone])) == [(djsets.GENRE, "g")]


def test_an_artist_that_was_not_heard_in_the_last_twelve_songs_counts_for_a_little_more() -> None:
    spread = [f"other {number}" for number in range(30)]
    spread[-13] = "old"  # (the thirteenth song back)
    spread[-12] = "lately"  # (the twelfth)

    def worth(artist: str) -> float:
        return djsets._value(fake_run(spread=spread), a_plan(artists=frozenset({artist})))

    assert worth("old") - worth("lately") == pytest.approx(djsets.NOVELTY)
    assert worth("never") == pytest.approx(worth("old"))
    assert djsets._value(fake_run(spread=spread), a_plan(artists=frozenset({"lately", "old"}))) == pytest.approx(worth("lately")), "(a set of two artists is a novelty only when neither was heard lately)"
    assert djsets._value(fake_run(), a_plan(artists=frozenset())) == pytest.approx(worth("lately")), "(and a set that names no artist is not one)"


def test_a_draw_moves_a_set_by_less_than_its_weight_and_differently_for_each_set_and_each_ask() -> None:
    def draw(seed: int = 3, key: str = "same", history=()) -> float:
        """What the draw added to a set: its worth, less its strength and its type (nothing else is in this run)."""
        return djsets._value(fake_run(history, seed=seed), a_plan(key=key)) - (1.0 + djsets._type_weight(djsets.ALBUM, 0.5))

    by_ask = [draw(seed=number) for number in range(1, 61)]
    by_set = [draw(key=f"set {number}") for number in range(60)]

    for found in (by_ask, by_set):
        assert all(0.0 <= one < djsets.SET_JITTER for one in found), (min(found), max(found))
        assert max(found) - min(found) > djsets.SET_JITTER * 0.5 and len(set(found)) > 40
    assert draw(seed=4) == draw(seed=4), "the same ask draws the same"
    assert draw(seed=4, history=[(djsets.GENRE, "a")]) != draw(seed=4, history=[(djsets.GENRE, "a")] * 2), "(and as far into the queue as the ask is, another)"


@pytest.mark.parametrize("kind", [djsets.ALBUM, djsets.ARTIST, djsets.TOGETHER, djsets.GENRE, djsets.ERA, djsets.REDISCOVER, djsets.FRESH, djsets.SINGLE])
def test_what_a_kind_of_set_is_worth_runs_in_straight_lines_between_the_three_places_of_the_slider(kind: str) -> None:
    low, mid, high = djsets.TYPE_STOPS[kind]

    assert djsets._type_weight(kind, 0.0) == pytest.approx(low)
    assert djsets._type_weight(kind, 0.5) == pytest.approx(mid)
    assert djsets._type_weight(kind, 1.0) == pytest.approx(high)
    assert djsets._type_weight(kind, 0.25) == pytest.approx((low + mid) / 2)
    assert djsets._type_weight(kind, 0.75) == pytest.approx((mid + high) / 2)
    assert djsets._type_weight(kind, -4.0) == pytest.approx(low), "(a slider below its end is at the end)"
    assert djsets._type_weight(kind, 9.0) == pytest.approx(high)


def test_the_stops_of_the_slider_say_what_the_sets_are_for() -> None:
    weight = djsets._type_weight

    assert weight(djsets.ARTIST, 0.0) > weight(djsets.ARTIST, 1.0), "more of one artist is for the days of what you know"
    assert weight(djsets.FRESH, 1.0) > weight(djsets.FRESH, 0.0), "what was just added is for the days of what is new"
    assert weight(djsets.TOGETHER, 0.0) > weight(djsets.TOGETHER, 1.0)
    assert weight(djsets.GENRE, 1.0) > weight(djsets.GENRE, 0.0) and weight(djsets.ERA, 1.0) > weight(djsets.ERA, 0.0)
    assert weight(djsets.SINGLE, 0.5) < min(weight(kind, 0.5) for kind in djsets.TYPES if kind != djsets.SINGLE), "a set is worth more than a song of its own"


def test_the_best_set_is_the_worth_most_and_a_tie_is_settled_the_same_way_in_whatever_order_they_come(monkeypatch: pytest.MonkeyPatch) -> None:
    plans = [a_plan(djsets.GENRE, "rock"), a_plan(djsets.ERA, "1990"), a_plan(djsets.ARTIST, "band"), a_plan(djsets.FRESH, "new")]
    monkeypatch.setattr(djsets, "_value", lambda run, plan: 1.0)

    found = {djsets._best(fake_run(), order).key for order in (plans, plans[::-1], plans[1:] + plans[:1], [plans[2], plans[0], plans[3], plans[1]])}

    assert found == {"rock"}, "(the same one whatever the order: the last of the types, then of the themes)"
    monkeypatch.undo()
    worth = {plan.key: djsets._value(fake_run(), plan) for plan in plans}
    assert djsets._best(fake_run(), plans).key == max(worth, key=worth.get)


def test_when_no_set_is_allowed_there_is_none_and_not_the_best_of_the_ones_that_are_not() -> None:
    assert djsets._best(fake_run([(djsets.ALBUM, "a")]), [a_plan(djsets.ALBUM, "b", strength=50.0)]) is None, "(the type before)"
    assert djsets._best(fake_run([(djsets.GENRE, "g"), (djsets.ALBUM, "a")]), [a_plan(djsets.ALBUM, "b"), a_plan(djsets.ALBUM, "c")]) is None
    assert djsets._best(fake_run([(djsets.ALBUM, "a"), (djsets.GENRE, "g")]), [a_plan(djsets.ALBUM, "a", strength=50.0)]) is None, "(the theme of the sets before)"
    assert djsets._best(fake_run(), []) is None


def committed(monkeypatch: pytest.MonkeyPatch, plan: djsets.Plan, reasons: list[tuple[float, str]] | None = None) -> tuple[list[tuple], list[dict], SimpleNamespace]:
    """What `_commit` hands to `run.add` for each song of a set, and what it asks `_words` to weigh (the songs say `reasons`, the same for each, or nothing)."""
    added: list[tuple] = []
    weighed: list[dict] = []

    def words(song, now, hour, seeds, zone, weigh=None) -> None:
        weighed.append(weigh)
        song.reasons = list(reasons or [])

    monkeypatch.setattr(dj, "_words", words)
    run = SimpleNamespace(now=NOW, local_hour=12, seeds=[], zone=timezone.utc, history=[], genres=frozenset(), add=lambda *args: added.append(args))
    djsets._commit(run, plan)
    return added, weighed, run


def three_songs() -> list[dj.Song]:
    return [dj.Song(number, "familiar", f"t{number}", "A", "Rock", 2000, False, 0, None, 1, None, "a") for number in range(1, 4)]


REASONS = {
    "together": "You played it within 20 minutes of “Playing” 3 times",
    "genre": "Same genre as “Playing” (Rock)",
    "era": "From the same year as “Playing” (2001)",
    "artist": "By Band, whom you have played 40 times",
    "song": "You have played it 30 times",
    "favorite": "You starred it",
    "time": "100% of your plays of it are around 12 pm",
}


def a_song_with_every_reason() -> tuple[dj.Song, list[dict]]:
    song = dj.Song(1, "familiar", "t", "Band", "Rock", 2001, True, 5, None, 30, ago(5), "band")
    song.artist_plays, song.together_n, song.together_seed = 40, 3, "Playing"
    song.hours = [0] * 24
    song.hours[12] = 10
    song.parts = {name: 1.0 for name in REASONS}
    return song, [{"genre": "Rock", "year": 2001, "title": "Playing"}]


@pytest.mark.parametrize("part", list(REASONS))
def test_what_a_song_says_of_itself_can_be_moved_up_or_down_the_order_of_its_reasons_by_part(part: str) -> None:
    song, seeds = a_song_with_every_reason()

    def reasons(weigh: dict[str, float] | None) -> list[str]:
        dj._words(song, NOW, 12, seeds, timezone.utc, weigh)
        return [text for _, text in song.reasons]

    plain = reasons(None)
    assert sorted(plain) == sorted(REASONS.values()), "every part has its reason"
    assert reasons({}) == plain
    assert reasons({part: 9.0})[0] == REASONS[part], "moved up, it is the first"
    assert reasons({part: -9.0})[-1] == REASONS[part], "moved down, it is the last"
    assert sorted(reasons({part: -9.0})) == sorted(plain), "(and none is lost)"


def test_a_song_that_has_nothing_to_say_of_itself_says_only_which_set_it_is_in(monkeypatch: pytest.MonkeyPatch) -> None:
    plan = djsets.Plan(djsets.GENRE, "rock", "More Rock", "3 artists in Rock", three_songs(), 1.0)

    added, _, _ = committed(monkeypatch, plan)

    assert [call[1] for call in added] == ["More Rock (1 of 3)", "More Rock (2 of 3)", "More Rock (3 of 3)"]
    assert [call[2] for call in added] == [["3 artists in Rock"]] * 3, "the reasons are the set's"
    assert [call[4] for call in added] == ["", "", ""], "and the song has none of its own"
    assert [call[3] for call in added] == [{"type": "genre", "key": "rock", "title": "More Rock", "n": number, "of": 3, "why": "3 artists in Rock"} for number in (1, 2, 3)]


def test_a_song_says_the_set_it_is_in_then_what_was_counted_for_the_song_and_keeps_the_best_two_of_its_own_reasons(monkeypatch: pytest.MonkeyPatch) -> None:
    plan = djsets.Plan(djsets.ALBUM, "A | B", "From the album “B”", "You have played 3 of its 8 songs", three_songs(), 1.0)

    added, _, run = committed(monkeypatch, plan, [(3.0, "You have played it 41 times"), (2.0, "You starred it"), (1.0, "Same genre as “X” (Rock)")])

    assert added[1][1] == "From the album “B” (2 of 3): You have played it 41 times"
    assert added[1][2] == ["You have played 3 of its 8 songs", "You have played it 41 times", "You starred it"], "(the set's, and the song's own best two)"
    assert added[1][4] == "You have played it 41 times"
    assert run.history == [(djsets.ALBUM, "A | B")], "(and the set is remembered by its type and its theme)"
    assert run.genres == frozenset({"rock"}), "(and its genres are what the next set is a change from)"


@pytest.mark.parametrize("kind, says", [(djsets.ARTIST, "artist"), (djsets.GENRE, "genre"), (djsets.ERA, "era"), (djsets.ALBUM, None), (djsets.TOGETHER, None), (djsets.REDISCOVER, None), (djsets.FRESH, None)])
def test_what_a_song_says_of_itself_is_put_before_what_the_set_says_already(monkeypatch: pytest.MonkeyPatch, kind: str, says: str | None) -> None:
    plan = djsets.Plan(kind, "k", "title", "why", three_songs(), 1.0)

    _, weighed, _ = committed(monkeypatch, plan)

    expected = {"song": djsets.OWN_FIRST, "favorite": djsets.OWN_FIRST, **({says: -djsets.OWN_FIRST} if says else {})}
    assert weighed == [expected] * 3, "(the song's plays and its star come first; what the set already says, the artist, the genre or the years, comes last)"


def test_a_song_played_alone_is_added_with_the_reasons_it_has_and_no_set(monkeypatch: pytest.MonkeyPatch) -> None:
    song = three_songs()[0]
    plan = djsets.Plan(djsets.SINGLE, str(song.id), "", "", [song], 1.0)

    added, weighed, run = committed(monkeypatch, plan)

    assert added == [(song,)] and weighed == [], "(the song is asked of nothing, and nothing is said of a set)"
    assert run.history == [(djsets.SINGLE, str(song.id))]


# ------------------------------------------------------------------------------------------- the sets there could be, one kind of set at a time


def fake_song(number: int, key: str, score: float = 1.0, kind: str = "familiar", **fields) -> dj.Song:
    song = dj.Song(number, kind, f"title {number}", key.title(), "Rock", 2000, False, 0, None, 1, None, key)
    song.score = score
    for name, value in fields.items():
        setattr(song, name, value)
    return song


def fake_pool(*songs: dj.Song) -> SimpleNamespace:
    """What the builders read of a run: the songs there are to choose from, the time, and (for the size of a set) the ask."""
    return SimpleNamespace(pool={song.id: song for song in songs}, now=NOW, history=[], ask=SimpleNamespace(seed=1), answer=SimpleNamespace(picks=[]))


def sized(monkeypatch: pytest.MonkeyPatch, size: int) -> None:
    monkeypatch.setattr(djsets, "_size", lambda run, key: size)


def test_the_best_songs_of_a_set_are_one_for_each_artist_and_the_best_of_each() -> None:
    songs = [fake_song(1, "a", 1.0), fake_song(2, "a", 9.0), fake_song(3, "b", 5.0), fake_song(4, "c", 3.0), fake_song(5, "d", 2.0)]

    assert [song.id for song in djsets._distinct(songs, 3)] == [2, 3, 4]
    assert [song.id for song in djsets._distinct(songs, 9)] == [2, 3, 4, 5], "(fewer when there are not enough artists)"


def test_songs_of_one_genre_are_of_one_genre_whatever_the_case_it_is_written_in(conn) -> None:
    for number, genre in enumerate(["Rock", "rock", "ROCK"]):
        album(conn, f"Artist {number}", f"Album {number}", 4, genre=genre)

    plans = djsets._genres(rested_run(conn), anything)

    assert [(plan.key, len(plan.songs)) for plan in plans] == [("rock", 3)]
    assert plans[0].title == "More Rock" and plans[0].why == "3 artists in Rock", "(in the spelling most of the songs have)"


def test_what_was_played_together_comes_by_how_much_with_one_song_for_each_artist(monkeypatch: pytest.MonkeyPatch) -> None:
    songs = [
        fake_song(1, "x", 1.0, together=9.0, together_seed="Playing"), fake_song(2, "x", 8.0, together=8.0),
        fake_song(3, "y", 9.0, together=6.0), fake_song(4, "z", 2.0, together=5.0), fake_song(5, "w", 7.0, together=0.5), fake_song(6, "v", 9.9, together=0.0),
    ]
    sized(monkeypatch, 3)

    plans = djsets._togethers(fake_pool(*songs), anything)

    assert len(plans) == 1
    assert [song.id for song in plans[0].songs] == [1, 3, 4], "by how much (9, 6 and 5), and not two of the artist x, and not by how well they score, and not what was never played with it"
    assert (plans[0].key, plans[0].title, plans[0].why) == ("Playing", "Played together", "You played each of these within 20 minutes of “Playing”")
    assert djsets._togethers(fake_pool(fake_song(1, "x", together=2.0), fake_song(2, "y", together=1.0), fake_song(3, "z", together=0.0), fake_song(4, "w")), anything) == [], "two artists that were played with it are no run"


def test_songs_to_rediscover_are_the_ones_not_played_for_months_by_the_year_they_were_played_most(monkeypatch: pytest.MonkeyPatch) -> None:
    old = [fake_song(number, f"a{number}", 1.0 + number, "rediscover", best_year=2019) for number in range(1, 5)]
    lately = [fake_song(10 + number, f"b{number}", 9.0, "familiar", best_year=2019) for number in range(1, 4)]
    sized(monkeypatch, 3)

    plans = djsets._rediscovers(fake_pool(*old, *lately), anything)

    assert [plan.key for plan in plans] == ["2019"] and {song.id for song in plans[0].songs} == {2, 3, 4}, "the three best of the four, and none of the ones played lately"
    assert plans[0].title == "Back to 2019" and plans[0].why == f"3 songs you played most in 2019, and not for {dj.FORGOTTEN_DAYS} days or more"
    assert djsets._rediscovers(fake_pool(*old[:2], *lately), anything) == [], "two artists to rediscover are no run"


def test_songs_just_added_are_songs_never_played_that_were_added_in_the_last_thirty_days_and_have_a_date(monkeypatch: pytest.MonkeyPatch) -> None:
    def added(days: int) -> datetime:
        return NOW - timedelta(days=days)

    fresh = [fake_song(1, "a1", 1.0, "new", added=added(1)), fake_song(2, "a2", 2.0, "new", added=added(2)), fake_song(3, "a3", 3.0, "new", added=added(30))]
    played = [fake_song(10 + number, f"b{number}", 9.0, "familiar", added=added(2)) for number in range(1, 4)]
    long_ago = [fake_song(20 + number, f"c{number}", 9.0, "new", added=added(31)) for number in range(1, 4)]
    undated = [fake_song(30 + number, f"d{number}", 9.0, "new", added=None) for number in range(1, 4)]
    sized(monkeypatch, 3)

    plans = djsets._fresh(fake_pool(*fresh, *played, *long_ago, *undated), anything)

    assert len(plans) == 1 and {song.id for song in plans[0].songs} == {1, 2, 3}, "(thirty days is in and thirty-one is out; a song that was played is not new; a song with no date is not just added)"
    assert plans[0].title == "Just added" and plans[0].why == f"3 songs added in the last {djsets.FRESH_DAYS} days that you have not played"
    assert djsets._fresh(fake_pool(*fresh[:2], *played, *long_ago, *undated), anything) == [], "two artists are no run"


def test_a_single_is_the_best_song_of_a_kind_that_may_be_played_for_each_kind_that_has_one() -> None:
    familiar = [fake_song(1, "a", 5.0), fake_song(2, "b", 4.0)]
    rediscover = [fake_song(3, "c", 3.0, "rediscover")]
    new = [fake_song(4, "d", 2.0, "new"), fake_song(5, "e", 1.0, "new")]
    run = SimpleNamespace(by_kind={"familiar": familiar, "rediscover": rediscover, "new": new})

    assert [(plan.type, plan.songs[0].id, plan.strength) for plan in djsets._singles(run, anything)] == [(djsets.SINGLE, 1, 5.0), (djsets.SINGLE, 3, 3.0), (djsets.SINGLE, 4, 2.0)]
    assert [plan.songs[0].id for plan in djsets._singles(run, lambda song: song.id not in (1, 4))] == [2, 3, 5], "(the best that may be played)"
    run.by_kind["rediscover"] = []
    assert [plan.songs[0].id for plan in djsets._singles(run, anything)] == [1, 4], "(and no single of a kind that has no song)"


def test_the_plans_are_of_every_kind_of_set_there_is_a_run_for_and_a_single_for_each_kind_of_song(conn) -> None:
    library(conn)
    for number in range(3):
        album(conn, f"Newcomer {number}", f"Newcomer Album {number}", 8, added_days_ago=3)  # (three artists whose songs were added three days ago and not played)

    plans = djsets._plans(rested_run(conn))

    assert {plan.type for plan in plans} == {djsets.ALBUM, djsets.ARTIST, djsets.GENRE, djsets.ERA, djsets.REDISCOVER, djsets.FRESH, djsets.SINGLE}, "(nothing was played together with a song that is playing: there is none)"
    assert len([plan for plan in plans if plan.type == djsets.SINGLE]) == 3, "a single of familiar, one of rediscover and one of new songs"


def test_a_song_that_is_waiting_is_in_no_plan_even_when_the_library_is_too_small_to_keep_the_last_ones_apart(conn) -> None:
    bare(conn, 12, 6)
    run = rested_run(conn)
    waiting = {song.id for song in run.by_kind["new"][:3]}  # (the songs that would be chosen first)
    run.taken.update(waiting)

    plans = djsets._plans(run)

    assert plans and waiting.isdisjoint({song.id for plan in plans for song in plan.songs})


def album_keys(conn: sqlite3.Connection, seed: int = 0, ok=anything) -> list[str]:
    """The albums that could be played as a run, the one that looks best first (what the plans are, in order)."""
    return [plan.key for plan in djsets._albums(rested_run(conn, seed), ok)]


@pytest.fixture
def no_draw(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(dj, "_unit", lambda *args: 0.0)


def test_an_album_by_an_artist_you_play_a_lot_comes_before_one_by_an_artist_you_do_not(conn, no_draw) -> None:
    album(conn, "Fan", "Fan Album", 8)
    album(conn, "Cold", "Cold Album", 8)
    for song in album(conn, "Fan", "Fan Singles", 2):
        play(conn, song, 5, times=30)

    assert album_keys(conn) == ["Fan | Fan Album", "Cold | Cold Album"]


def test_an_album_that_was_played_lately_comes_after_one_that_was_not_played_for_a_long_time(conn, no_draw) -> None:
    lately = album(conn, "Band A", "A Lately", 8)
    long_ago = album(conn, "Band B", "B Long Ago", 8)
    for song in lately[:4]:
        play(conn, song, 1)
    for song in long_ago[:4]:
        play(conn, song, 100)

    assert album_keys(conn) == ["Band B | B Long Ago", "Band A | A Lately"]


def test_an_album_that_was_never_played_counts_as_rested_as_it_can_be(conn, no_draw) -> None:
    album(conn, "Band A", "A Never", 8)
    for song in album(conn, "Band A", "A Singles", 2):
        play(conn, song, 20, times=2)  # (Band A has been played as often as Band B: four times)
    for song in album(conn, "Band B", "B Played", 8)[:4]:
        play(conn, song, 20)

    assert album_keys(conn) == ["Band A | A Never", "Band B | B Played"]


def test_an_album_that_was_just_added_and_has_not_been_played_comes_before_an_old_one(conn, no_draw) -> None:
    album(conn, "Band A", "A Old", 8, added_days_ago=400)
    album(conn, "Band B", "B New", 8, added_days_ago=3)

    assert album_keys(conn) == ["Band B | B New", "Band A | A Old"]


def test_an_album_that_you_know_more_of_comes_before_one_that_you_know_less_of(conn, no_draw) -> None:
    less = album(conn, "Band A", "A Less", 8)
    more = album(conn, "Band B", "B More", 8)
    for song in less[:2]:
        play(conn, song, 20, times=3)  # (six plays of two songs, and six of six: the artists are played as often as each other)
    for song in more[:6]:
        play(conn, song, 20)

    assert album_keys(conn) == ["Band B | B More", "Band A | A Less"]


def test_an_album_that_was_used_in_the_last_eight_sets_is_not_looked_at_again(conn) -> None:
    for number in range(3):
        album(conn, f"Artist {number}", f"Album {number}", 8)
    run = rested_run(conn)
    run.history = [(djsets.ALBUM, "Artist 1 | Album 1"), (djsets.GENRE, "x")]

    assert sorted(plan.key for plan in djsets._albums(run, anything)) == ["Artist 0 | Album 0", "Artist 2 | Album 2"]


def test_albums_that_are_alike_come_in_another_order_for_another_ask_and_the_same_for_the_same(conn) -> None:
    for number in range(8):
        album(conn, f"Artist {number}", f"Album {number}", 8)

    firsts = {album_keys(conn, seed)[0] for seed in range(1, 21)}

    assert len(firsts) >= 3, firsts
    assert album_keys(conn, 5) == album_keys(conn, 5)


def test_an_album_needs_three_songs_that_may_be_played_to_be_a_run(conn) -> None:
    songs = album(conn, "Band", "Album", 4)

    assert album_keys(conn, ok=lambda song: song.id in songs[:2]) == []
    assert album_keys(conn, ok=lambda song: song.id in songs[:3]) == ["Band | Album"]


def test_an_album_run_begins_at_the_first_song_until_a_third_of_the_album_has_been_played_and_at_the_best_song_from_then_on(conn, monkeypatch: pytest.MonkeyPatch) -> None:
    songs = album(conn, "Band", "Album", 9)
    burst(conn, songs[5], 20, 30)  # (the sixth song is the one that is played)
    sized(monkeypatch, 3)

    def starts() -> int:
        return djsets._albums(rested_run(conn), anything)[0].songs[0].id

    burst(conn, songs[1], 20, 1)
    assert starts() == songs[0], "two songs of nine have been played: less than a third"
    burst(conn, songs[2], 20, 1)
    assert starts() == songs[5], "three songs of nine are a third"


def test_an_album_run_is_not_made_when_it_would_take_the_artist_over_a_third_of_the_last_thirty_songs(conn, monkeypatch: pytest.MonkeyPatch) -> None:
    album(conn, "Band", "Album", 8)
    run = rested_run(conn)
    sized(monkeypatch, 3)
    run.spread.extend(["band"] * (run.cap - 3))

    assert [plan.key for plan in djsets._albums(run, anything)] == ["Band | Album"], "three more songs come to the third of thirty, and no more"
    run.spread.append("band")
    assert djsets._albums(run, anything) == [], "four more would be over it"


def test_only_the_best_looking_albums_are_looked_into_for_a_run(conn, monkeypatch: pytest.MonkeyPatch, no_draw) -> None:
    for number in range(5):
        album(conn, f"Artist {number}", f"Album {number}", 8)
    monkeypatch.setattr(djsets, "ALBUM_CANDIDATES", 2)

    assert len(album_keys(conn)) == 2


def test_the_albums_that_can_be_played_in_order_are_the_albums_of_the_library_with_the_songs_that_can_be_played_and_are_read_once_until_something_changes(conn) -> None:
    album(conn, "Band", "Whole", 6)
    gone = album(conn, "Band", "Gone", 5)
    conn.execute("UPDATE tracks SET is_missing = 1 WHERE id IN (?, ?)", (gone[0], gone[1]))
    tags = album(conn, "Band", "Tags", 5)
    conn.execute("UPDATE tracks SET no_audio = 1 WHERE id = ?", (tags[0],))
    conn.commit()

    index = djsets._album_index(conn)

    assert sorted((row.album, row.songs) for row in index) == [("Tags", 4), ("Whole", 6)], "(a file that is gone, or that is only tags, is not a song of the album: three songs make no album)"
    assert djsets._album_index(conn) is index, "read once"
    play(conn, tags[1], 3)
    assert djsets._album_index(conn) is not index, "and again when the history has changed"
    assert {row.album: row.played for row in djsets._album_index(conn)} == {"Tags": 1, "Whole": 0}


def test_the_songs_of_an_album_are_read_once_in_its_order_and_those_that_the_pool_does_not_hold_are_scored_and_rested_like_the_others(conn, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(dj, "SHORTLIST", 2)  # (the pool holds two songs of each kind: most of an album is not in it)
    songs = album(conn, "Band", "Album", 8)
    for song in songs[:2]:
        for number in range(20):
            play_at(conn, song, ago(60) - number * 7200)  # (two songs played often, across the day)
    for number in range(6):
        play_at(conn, songs[2], ago(1) - number)  # (and a third, played six times within seconds of each other, yesterday)
    old = album(conn, "Other", "Other Album", 8)
    for number in range(3):
        play_at(conn, old[0], int(datetime(2019, 6, 1, 12, tzinfo=timezone.utc).timestamp()) + number)  # (and, on another album, a song played in 2019 and not since)
    for song in old[1:3]:
        for number in range(30):
            play_at(conn, song, ago(500) - number * 3600)  # (others of it that are played more, in 2024, so that the pool holds them)
    run = rested_run(conn)
    row = next(row for row in djsets._album_index(conn) if row.album == "Album")

    got = djsets._album_songs(run, row)

    assert [song.id for song in got] == songs, "all eight, in the album's order"
    assert djsets._album_songs(run, row) is got, "(read once)"
    outside = [song for song in got if song.id not in run.pool]
    assert len(outside) >= 4 and all(song.score > 0 for song in outside), "the ones that are not in the pool were scored"
    third = next(song for song in got if song.id == songs[2])
    assert third.id not in run.pool and "time" in third.parts, "(a song played six times in one hour has an hour of the day that it is played in: the hours of the songs the pool does not hold were read)"
    target = outside[-1].id
    fresh_row = conn.execute(f"SELECT {dj.SONG_COLUMNS} FROM tracks t LEFT JOIN track_plays h ON h.track_id = t.id WHERE t.id = ?", (target,)).fetchone()
    twin = dj._song(fresh_row, int(run.now.timestamp()))
    dj._score(twin, run.now, run.ask.seed, run.profile, run.seeds, run.most_together, run.skips, run.sitting, run.local_hour)
    run.profile.artist_last["band"] = int(run.now.timestamp()) - 3600  # (the artist was heard an hour ago: its songs rest)
    run.albums.clear()
    rested = {song.id: song for song in djsets._album_songs(run, row)}
    assert djsets._rest(run, twin) > 1.0
    assert rested[target].score == pytest.approx(twin.score - djsets._rest(run, twin)), "and rested like the others"


def test_the_years_of_the_songs_of_an_album_that_the_pool_does_not_hold_are_read_for_the_ones_to_rediscover(conn, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(dj, "SHORTLIST", 2)
    songs = album(conn, "Band", "Album", 8)
    for number in range(3):
        play_at(conn, songs[0], int(datetime(2019, 6, 1, 12, tzinfo=timezone.utc).timestamp()) + number)  # (played three times in 2019 and not since)
    for song in songs[1:3]:
        for number in range(30):
            play_at(conn, song, ago(500) - number * 3600)  # (two others, played more often, which the pool of two holds)
    run = rested_run(conn)
    row = next(row for row in djsets._album_index(conn) if row.album == "Album")

    first = next(song for song in djsets._album_songs(run, row) if song.id == songs[0])

    assert songs[0] not in run.pool and first.kind == "rediscover"
    assert (first.best_year, first.best_year_n) == (2019, 3)


def test_a_set_of_other_genres_than_what_was_played_last_is_worth_a_little_more(monkeypatch: pytest.MonkeyPatch) -> None:
    def plan(genre: str | None, key: str = "x") -> djsets.Plan:
        return djsets.Plan(djsets.GENRE, key, "t", "w", [fake_song(1, "a", genre=genre or "")], 1.0)

    def worth(genres: set[str], which: djsets.Plan) -> float:
        return djsets._value(fake_run(genres=genres), which)

    gain = worth({"rock"}, plan("Pop")) - worth({"rock"}, plan("Rock"))
    assert gain == pytest.approx(djsets.CONTRAST) and 0.2 < gain < 1.0, "another genre counts for a little more than the same genre, in whatever case it is written"
    assert worth({"rock"}, plan("Pop")) - worth(set(), plan("Pop")) == pytest.approx(djsets.CONTRAST), "(and when there was no genre before, there is nothing to change from)"
    assert worth({"rock"}, plan(None)) == pytest.approx(worth(set(), plan(None))), "a set whose songs have no genre is no change"


def test_a_theme_comes_back_after_eight_sets_and_not_before() -> None:
    plans = [a_plan(djsets.ALBUM, "old", strength=100.0), a_plan(djsets.GENRE, "other", strength=0.0)]
    between = [(djsets.GENRE, "g1"), (djsets.ERA, "e1"), (djsets.ARTIST, "a1"), (djsets.TOGETHER, "t1"), (djsets.REDISCOVER, "r1"), (djsets.FRESH, "f1"), (djsets.ERA, "e2"), (djsets.ARTIST, "a2")]

    assert djsets._best(fake_run([(djsets.ALBUM, "old"), *between]), plans).key == "old", "nine sets back"
    assert djsets._best(fake_run([(djsets.ALBUM, "old"), *between[:-1]]), plans).key == "other", "eight sets back"
    assert djsets._best(fake_run([*between[:3], (djsets.ALBUM, "old")]), plans).key == "other", "the one before"
    assert djsets._best(fake_run([(djsets.ALBUM, "old"), (djsets.ERA, "g")]), plans).key == "other", "two sets back"
    assert djsets._best(fake_run([(djsets.ALBUM, "old")] * 3 + [(djsets.SINGLE, "5")] * 12), plans).key == "other", "(songs played alone do not push it out of the last eight)"


def test_a_set_of_other_genres_than_the_song_that_is_playing_or_the_set_before_counts_for_a_little_more(conn) -> None:
    album(conn, "Band", "Album", 8, genre="Rock")
    run = rested_run(conn)

    def plan(genre: str | None) -> djsets.Plan:
        songs = [dj.Song(number, "familiar", "t", "A", genre or "", 2000, False, 0, None, 3, None, f"artist{number}") for number in range(3)]
        return djsets.Plan(djsets.ERA, "2000", "From the 2000s", "", songs, 1.0, frozenset())

    run.genres = frozenset({"rock"})
    assert djsets._value(run, plan("Pop")) - djsets._value(run, plan("Rock")) == pytest.approx(djsets.CONTRAST)
    assert djsets._value(run, plan("ROCK")) == djsets._value(run, plan("Rock")), "a genre is the same whatever its case"
    assert djsets._value(run, plan(None)) == djsets._value(run, plan("Rock")), "songs that have no genre are no change"
    run.genres = frozenset()
    assert djsets._value(run, plan("Pop")) == djsets._value(run, plan("Rock")), "when nothing is known of what is playing there is nothing to change from"


def test_the_first_set_is_a_change_from_the_genre_of_the_song_that_is_playing_and_the_next_from_the_set_before(conn, monkeypatch: pytest.MonkeyPatch) -> None:
    for number in range(4):
        album(conn, f"Rock {number}", f"Rock Album {number}", 6, genre="Rock", year=1990 + number)
        album(conn, f"Pop {number}", f"Pop Album {number}", 6, genre="Pop", year=2000 + number)
    rock = conn.execute("SELECT id FROM tracks WHERE genre = 'Rock' LIMIT 1").fetchone()["id"]
    pop = conn.execute("SELECT id FROM tracks WHERE genre = 'Pop' LIMIT 1").fetchone()["id"]
    unknown = add(conn, "no genre", "Somebody", genre=None)
    seen: list[frozenset[str]] = []
    real = djsets._plans
    monkeypatch.setattr(djsets, "_plans", lambda run: (seen.append(run.genres), real(run))[1])

    answer = dj.next_songs(conn, sets_ask(count=6, recent=(pop, rock), seed=2))

    first = runs(answer.picks)[0]
    found = {conn.execute("SELECT genre FROM tracks WHERE id = ?", (p.track_id,)).fetchone()["genre"].casefold() for p in first}
    assert len(seen) >= 2 and seen[0] == frozenset({"rock"}), "what the first set is a change from: the song that is playing (the last of the queue)"
    assert seen[1] == frozenset(found), "and what the next is a change from: the set that was just chosen"
    seen.clear()
    dj.next_songs(conn, sets_ask(count=3, recent=(rock, unknown), seed=2))
    assert seen[0] == frozenset(), "a song that has no genre is nothing to change from"


# ------------------------------------------------------------------------------------------- what stays as it was


def test_no_song_comes_twice_inside_sixty_with_sets(conn) -> None:
    library(conn)  # (a hundred and ninety-two songs)
    picks = sitting(conn, 180)

    ids = [p.track_id for p in picks]

    for start in range(len(ids) - 59):
        window = ids[start:start + 60]
        assert len(set(window)) == 60, start


def test_no_artist_has_more_than_a_third_of_any_thirty_songs_with_sets(conn) -> None:
    library(conn)
    picks = sitting(conn, 180)

    artists = [artist_of(conn, p.track_id) for p in picks]

    for start in range(len(artists) - 29):
        assert max(Counter(artists[start:start + 30]).values()) <= 10, start


def test_the_same_artist_is_never_the_last_of_one_set_and_the_first_of_the_next(conn) -> None:
    library(conn)
    picks = sitting(conn, 200)

    for before, after in zip(runs(picks), runs(picks)[1:]):
        assert artist_of(conn, before[-1].track_id) != artist_of(conn, after[0].track_id)


def test_songs_that_are_missing_or_only_tags_are_never_in_a_set(conn) -> None:
    found = library(conn)
    gone = found["familiar"][:30] + found["new"][:20]
    conn.executemany("UPDATE tracks SET is_missing = 1 WHERE id = ?", [(i,) for i in gone[:25]])
    conn.executemany("UPDATE tracks SET no_audio = 1 WHERE id = ?", [(i,) for i in gone[25:]])
    conn.commit()

    picks = sitting(conn, 150)

    assert not {p.track_id for p in picks} & set(gone)


def test_a_song_that_was_skipped_lately_is_in_no_set(conn) -> None:
    found = library(conn)
    skipped = found["familiar"][:40]
    for song in skipped:
        skip_at(conn, song, 1, ms=2000)

    picks = sitting(conn, 150)

    assert not {p.track_id for p in picks} & set(skipped)


def test_a_song_waiting_in_the_queue_is_not_in_a_set(conn) -> None:
    found = library(conn)
    waiting = tuple(found["familiar"][:30])

    answer = dj.next_songs(conn, sets_ask(count=20, queued=waiting, seed=4))

    assert not {p.track_id for p in answer.picks} & set(waiting)


def test_an_empty_library_has_no_sets_and_no_error(conn) -> None:
    assert dj.next_songs(conn, sets_ask(count=5)).picks == []


def test_a_library_with_nothing_to_make_a_set_of_gives_songs_one_at_a_time(conn) -> None:
    for number in range(12):
        add(conn, f"s{number}", f"Artist {number}", genre=None, year=None)

    answer = dj.next_songs(conn, sets_ask(count=5))

    assert len(answer.picks) == 5 and all(p.set is None for p in answer.picks) and {p.kind for p in answer.picks} == {"new"}


def bare(conn: sqlite3.Connection, songs: int, artists: int) -> None:
    """Songs by `artists` artists with no album, no genre and no year: nothing to make a set of, only songs."""
    for number in range(songs):
        add(conn, f"s{number}", f"Artist {number % artists}", genre=None, year=None)
    conn.execute("UPDATE tracks SET album = NULL")
    conn.commit()


def test_songs_with_nothing_to_make_a_set_of_are_played_one_at_a_time_and_keep_as_far_apart_as_the_library_allows(conn) -> None:
    bare(conn, 12, 6)  # (six artists of two songs: no artist has three for a run, and there is no album, no genre and no year)

    picks, answers = sitting_with_answers(conn, 30, top_up=7)

    assert len(picks) == 30 and all(p.set is None for p in picks)
    ids = [p.track_id for p in picks]
    assert all(len(set(ids[start:start + 6])) == 6 for start in range(len(ids) - 5)), "twelve songs are kept six apart: half of the library, as before sets"
    artists = [artist_of(conn, p.track_id) for p in picks]
    assert all(a != b for a, b in zip(artists, artists[1:]))
    assert not {rule for answer in answers for rule in answer.relaxed}


def test_the_song_that_ranks_best_is_the_one_played_first_when_there_is_nothing_to_make_a_set_of_and_a_song_that_was_played_just_now_gives_way(conn) -> None:
    bare(conn, 8, 8)
    songs = [row["id"] for row in conn.execute("SELECT id FROM tracks ORDER BY id")]
    for place, song in enumerate(songs):
        play(conn, song, 60, times=3 + place * 4)  # (the later the song, the more it was played, and all of it two months ago)

    first = dj.next_songs(conn, sets_ask(count=1, seed=1)).picks[0]
    play(conn, songs[-1], 0.04, times=1)  # (and then the song that was played most is played again, an hour ago)
    after = dj.next_songs(conn, sets_ask(count=1, seed=1)).picks[0]

    assert first.track_id == songs[-1], "the most played"
    assert after.track_id != songs[-1] and after.track_id == songs[-2], "the next, while the one that was just played rests"


def test_one_artist_alone_can_only_repeat_and_it_still_plays_in_sets(conn) -> None:
    bare(conn, 5, 1)

    picks, answers = sitting_with_answers(conn, 10, top_up=5)

    assert len(picks) == 10 and "repeat" in {rule for answer in answers for rule in answer.relaxed}


def sitting_with_answers(conn: sqlite3.Connection, wanted: int, top_up: int) -> tuple[list[dj.Pick], list[dj.Answer]]:
    picks: list[dj.Pick] = []
    answers: list[dj.Answer] = []
    while len(picks) < wanted:
        answers.append(dj.next_songs(conn, dj.Ask(
            now=NOW, count=min(top_up, wanted - len(picks)), mix=0.5, recent=tuple(p.track_id for p in picks[:-3]), queued=tuple(p.track_id for p in picks[-3:]), kinds=tuple(p.kind for p in picks),
            seed=len(answers), sets=True, tail=tuple((p.set["type"], p.set["key"]) if p.set else (djsets.SINGLE, "") for p in picks[-40:]),
        )))
        assert answers[-1].picks, "the DJ ran out of songs"
        picks += answers[-1].picks
    return picks, answers


# ------------------------------------------------------------------------------------------- the shares


@pytest.mark.parametrize("mix", [0.0, 0.5, 1.0])
def test_sixty_songs_keep_to_the_slider_within_twelve_points_in_sets_too(conn, mix) -> None:
    library(conn)

    picks = sitting(conn, 60, mix)

    counts = Counter(p.kind for p in picks)
    for kind, share in zip(dj.KINDS, dj.shares(mix)):
        assert abs(counts[kind] / len(picks) - share) <= 0.12, (kind, counts, share)
    assert all(p.kind == kinds_in(conn, p.track_id) for p in picks), "a song's kind is what its plays say it is"


def kinds_in(conn: sqlite3.Connection, track_id: int) -> str:
    row = conn.execute("SELECT COALESCE(h.plays, 0) AS plays, h.last_played FROM tracks t LEFT JOIN track_plays h ON h.track_id = t.id WHERE t.id = ?", (track_id,)).fetchone()
    if not row["plays"]:
        return "new"
    return "rediscover" if row["last_played"] < int(NOW.timestamp()) - dj.FORGOTTEN_DAYS * DAY else "familiar"


def test_a_kind_with_no_songs_gives_its_share_to_the_others_in_sets_too(conn) -> None:
    for number in range(6):
        album(conn, f"Artist {number}", f"Album {number}", 6, genre=GENRES[number % 4], year=1980 + number)  # (nothing here was ever played: nothing to be familiar with, nothing to rediscover)

    picks = sitting(conn, 40, 0.0)

    assert {p.kind for p in picks} == {"new"}
    assert any(p.set for p in picks), "and it still plays in sets"


def test_moving_the_slider_is_heard_within_a_few_songs_in_sets_too(conn) -> None:
    library(conn)
    picks = sitting(conn, 30, 0.0)
    answer = dj.next_songs(conn, dj.Ask(
        now=NOW, count=10, mix=1.0, recent=tuple(p.track_id for p in picks[:-3]), queued=tuple(p.track_id for p in picks[-3:]), kinds=tuple(p.kind for p in picks[-20:]), seed=99, sets=True,
        tail=tuple((p.set["type"], p.set["key"]) if p.set else (djsets.SINGLE, "") for p in picks[-40:]),
    ))

    assert Counter(p.kind for p in answer.picks)["new"] >= 4, "at once more of the new than the old"


# ------------------------------------------------------------------------------------------- rest


def test_what_was_played_yesterday_gives_way_to_what_was_played_a_month_ago(conn) -> None:
    for artist, days in (("Played Lately", 1), ("Rested", 30)):
        for song in album(conn, artist, f"{artist} Album", 8, genre="Rock", year=2000):
            play(conn, song, days, times=3)

    first = [artist_of(conn, dj.next_songs(conn, sets_ask(count=3, seed=number)).picks[0].track_id) for number in range(1, 13)]

    assert set(first) == {"Rested"}


def test_a_song_says_which_album_and_whose_it_is_as_the_library_names_them(conn) -> None:
    both = add(conn, "both", "Artist")
    no_album_artist = add(conn, "no album artist", "Solo")
    nothing = add(conn, "nothing", "Solo")
    conn.execute("UPDATE tracks SET album = 'Named', album_artist = 'Band' WHERE id = ?", (both,))
    conn.execute("UPDATE tracks SET album = 'Named', album_artist = NULL WHERE id = ?", (no_album_artist,))
    conn.execute("UPDATE tracks SET album = NULL, album_artist = NULL, artist = NULL WHERE id = ?", (nothing,))
    conn.commit()

    def found(song_id: int) -> tuple[str, str]:
        row = conn.execute(f"SELECT {dj.SONG_COLUMNS} FROM tracks t LEFT JOIN track_plays h ON h.track_id = t.id WHERE t.id = ?", (song_id,)).fetchone()
        song = dj._song(row, int(NOW.timestamp()))
        return song.album_artist, song.album

    assert found(both) == ("Band", "Named")
    assert found(no_album_artist) == ("Solo", "Named"), "(the album of an artist's own: the album artist is the artist)"
    assert found(nothing) == (dj.UNKNOWN_ARTIST, dj.UNKNOWN_ALBUM)


def test_a_song_added_one_at_a_time_says_what_it_says_of_itself_in_the_first_reason_it_has(conn) -> None:
    library(conn)

    answer = dj.next_songs(conn, ask(count=6, seed=1))

    assert len(answer.picks) == 6
    for pick in answer.picks:
        assert pick.set is None and pick.own and pick.own == pick.why == pick.reasons[0]


def test_a_single_of_a_library_with_nothing_to_make_a_set_of_says_what_it_says_of_itself_in_the_first_reason_it_has(conn) -> None:
    bare(conn, 12, 6)

    answer = dj.next_songs(conn, sets_ask(count=5, seed=1))

    assert len(answer.picks) == 5
    for pick in answer.picks:
        assert pick.set is None and pick.own and pick.own == pick.why == pick.reasons[0]


def test_the_profile_says_when_each_artist_was_last_played_by_any_of_its_songs(conn) -> None:
    first = album(conn, "Band", "Album", 4)
    play(conn, first[0], 10)
    play(conn, first[1], 3)
    play(conn, first[2], 20)
    album(conn, "Other", "Other Album", 4)  # (never played)

    profile = dj._profile(conn, 0)

    assert profile.artist_last == {"band": ago(3)}, "the latest of the artist's songs, and none for an artist that was never played"


def test_a_song_and_its_artist_that_were_played_lately_lose_half_as_much_for_each_three_days_that_have_gone_by(conn) -> None:
    album(conn, "Band", "Album", 4)
    run = rested_run(conn)
    now = int(run.now.timestamp())

    def song(days: float | None, key: str = "nobody") -> dj.Song:
        return dj.Song(1, "familiar", "t", "A", "Rock", 2000, False, 0, None, 3, None if days is None else now - int(days * dj.DAY), key)

    assert djsets._rest(run, song(0)) == pytest.approx(djsets.REST_SONG)
    assert djsets._rest(run, song(3)) == pytest.approx(djsets.REST_SONG / 2)
    assert djsets._rest(run, song(6)) == pytest.approx(djsets.REST_SONG / 4)
    assert djsets._rest(run, song(None)) == 0, "a song that was never played is not rested"
    run.profile.artist_last["band"] = now - 3 * dj.DAY
    assert djsets._rest(run, song(None, "band")) == pytest.approx(djsets.REST_ARTIST / 2)
    assert djsets._rest(run, song(0, "band")) == pytest.approx(djsets.REST_SONG + djsets.REST_ARTIST / 2)
    assert djsets._rest(run, song(-2)) == pytest.approx(djsets.REST_SONG), "a song that was played in the future (another device's clock was ahead) loses what one played just now loses, and no more"
    run.profile.artist_last["band"] = now + 2 * dj.DAY
    assert djsets._rest(run, song(None, "band")) == pytest.approx(djsets.REST_ARTIST)


def rested_run(conn: sqlite3.Connection, seed: int = 0) -> djsets.Run:
    """The run of an ask that has not chosen anything yet (what `fill` is given)."""
    captured: list[djsets.Run] = []
    real = djsets.fill
    djsets.fill = captured.append  # type: ignore[assignment]
    try:
        dj.next_songs(conn, sets_ask(count=3, seed=seed))
    finally:
        djsets.fill = real
    return captured[0]

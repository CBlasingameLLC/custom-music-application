"""The Auto-DJ: what it picks, in what shares, and the reason it gives for each song. Every rule it keeps is asked of it here, on a library built to show the rule."""

from __future__ import annotations

from collections import Counter
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from musictoolkit.db.connection import connect
from musictoolkit.recommend import dj

NOW = datetime(2025, 6, 15, 20, 0, tzinfo=timezone.utc)  # a Sunday evening, UTC
DAY = 86400


def ago(days: float) -> int:
    return int((NOW - timedelta(days=days)).timestamp())


@pytest.fixture
def conn(tmp_path: Path):
    connection = connect(tmp_path / "dj.db")
    yield connection
    connection.close()


def add(conn, title: str, artist: str = "Artist", genre: str | None = "Rock", year: int | None = 2005, favorite: int = 0, rating: int | None = None,
        added_days_ago: float = 400, missing: int = 0, no_audio: int = 0) -> int:
    added = (NOW - timedelta(days=added_days_ago)).strftime("%Y-%m-%d %H:%M:%S")
    cursor = conn.execute(
        "INSERT INTO tracks (file_path, title, artist, album, genre, year, favorite, rating, date_added, is_missing, no_audio) VALUES (?, ?, ?, 'Album', ?, ?, ?, ?, ?, ?, ?)",
        (f"/music/{artist}/{title}.mp3", title, artist, genre, year, favorite, rating, added, missing, no_audio),
    )
    conn.commit()
    return cursor.lastrowid


def play_at(conn, track_id: int, epoch: int) -> None:
    conn.execute(
        "INSERT INTO play_history (track_id, source, played_at_epoch, ms_played, raw_artist_name, raw_track_name) VALUES (?, 'future_scrobble', ?, 180000, 'a', 't')", (track_id, epoch)
    )
    conn.commit()


def play(conn, track_id: int, days_ago: float, times: int = 1) -> None:
    for n in range(times):
        play_at(conn, track_id, ago(days_ago) - n * 600)


def skip_at(conn, track_id: int, days_ago: float, ms: int = 2000) -> None:
    conn.execute("INSERT INTO track_skips (track_id, skipped_at_epoch, ms_heard) VALUES (?, ?, ?)", (track_id, ago(days_ago), ms))
    conn.commit()


def ask(**options) -> dj.Ask:
    return dj.Ask(now=NOW, **options)


def ids(answer: dj.Answer) -> list[int]:
    return [p.track_id for p in answer.picks]


def artist_of(conn, track_id: int) -> str:
    return conn.execute("SELECT artist FROM tracks WHERE id = ?", (track_id,)).fetchone()["artist"]


def kinds_of(conn, track_id: int, now: datetime = NOW) -> str:
    row = conn.execute("SELECT COALESCE(h.plays, 0) AS plays, h.last_played FROM tracks t LEFT JOIN track_plays h ON h.track_id = t.id WHERE t.id = ?", (track_id,)).fetchone()
    if not row["plays"]:
        return "new"
    return "rediscover" if row["last_played"] < int(now.timestamp()) - dj.FORGOTTEN_DAYS * DAY else "familiar"


def library(conn, artists: int = 20, each: int = 60) -> dict[str, list[int]]:
    """Sixty songs of each kind over twenty artists: the familiar ones played in the last hundred days, the ones to rediscover last played 200 to 900 days ago, the new ones never."""
    found: dict[str, list[int]] = {"familiar": [], "rediscover": [], "new": []}
    for i in range(each):
        found["familiar"].append(add(conn, f"familiar {i}", f"Artist {i % artists:02d}", genre="Rock" if i % 2 else "Pop", year=2000 + i % 20))
        play(conn, found["familiar"][-1], 5 + (i % 30) * 3, times=2 + i % 6)
        found["rediscover"].append(add(conn, f"old {i}", f"Artist {(i + 7) % artists:02d}", genre="Pop" if i % 2 else "Jazz", year=1990 + i % 20))
        play(conn, found["rediscover"][-1], 200 + (i % 30) * 23, times=3 + i % 8)
        found["new"].append(add(conn, f"new {i}", f"Artist {(i + 13) % artists:02d}", genre="Jazz" if i % 2 else "Rock", year=2010 + i % 14, added_days_ago=5 + (i % 30) * 9))
    return found


def small(conn, n: int = 6) -> list[int]:
    """Six familiar songs by six artists: few enough that every one of them is in the answer, so that a score can be read for any."""
    songs = [add(conn, f"song {i}", f"Artist {i}", genre="Rock", year=2000) for i in range(n)]
    for song in songs:
        play(conn, song, 10, times=4)
    return songs


def score_of(conn, song: int, **options) -> float:
    return next(p for p in dj.next_songs(conn, ask(count=30, mix=0.0, **options)).picks if p.track_id == song).score


def sitting(conn, wanted: int, mix: float, seed: int = 1, top_up: int = 10, now: datetime = NOW) -> tuple[list[dj.Pick], list[dj.Answer]]:
    """What a queue that keeps topping itself up holds after `wanted` songs, asking for `top_up` at a time and carrying the queue, the kinds and the songs played so far from one ask to the next."""
    picks: list[dj.Pick] = []
    answers: list[dj.Answer] = []
    step = 0
    while len(picks) < wanted:
        answer = dj.next_songs(conn, dj.Ask(now=now, count=min(top_up, wanted - len(picks)), mix=mix, recent=tuple(p.track_id for p in picks[:-3]), queued=tuple(p.track_id for p in picks[-3:]),
                                            kinds=tuple(p.kind for p in picks), seed=seed + step))
        answers.append(answer)
        assert answer.picks, "the DJ ran out of songs"
        picks += answer.picks
        step += 1
    return picks, answers


# ------------------------------------------------------------------------------------------- the shares


def test_the_slider_gives_shares_that_add_up_to_one_and_move_from_familiar_towards_new() -> None:
    for mix in (0, 0.1, 0.25, 0.5, 0.75, 0.9, 1):
        assert sum(dj.shares(mix)) == pytest.approx(1)
    assert dj.shares(0) == pytest.approx((0.75, 0.20, 0.05))
    assert dj.shares(0.5) == pytest.approx((0.50, 0.25, 0.25))
    assert dj.shares(1) == pytest.approx((0.15, 0.25, 0.60))
    familiar = [dj.shares(x / 10)[0] for x in range(11)]
    new = [dj.shares(x / 10)[2] for x in range(11)]
    assert familiar == sorted(familiar, reverse=True) and new == sorted(new)
    assert dj.shares(-3) == dj.shares(0) and dj.shares(9) == dj.shares(1), "a slider can be dragged past its ends"


@pytest.mark.parametrize("mix", [0.0, 0.5, 1.0])
def test_fifty_songs_keep_to_the_slider_within_ten_points(conn, mix) -> None:
    library(conn)
    picks, _ = sitting(conn, 50, mix)
    counts = Counter(p.kind for p in picks)
    for kind, share in zip(dj.KINDS, dj.shares(mix)):
        assert abs(counts[kind] / 50 - share) <= 0.10, (kind, counts, share)
    assert all(p.kind == kinds_of(conn, p.track_id) for p in picks), "a song's kind is what its plays say it is"


def test_the_shares_carry_on_from_one_top_up_to_the_next_and_do_not_start_again_each_time(conn) -> None:
    library(conn)
    # Three songs at a time at 5% new would give none that are new, ever, if each ask started its shares from nothing (it would ask for familiar, familiar, rediscover, every time):
    # the kinds sent back carry what was already added.
    picks, _ = sitting(conn, 60, 0.0, top_up=3)
    counts = Counter(p.kind for p in picks)
    assert counts["new"] >= 2, counts
    for kind, share in zip(dj.KINDS, dj.shares(0.0)):
        assert abs(counts[kind] / 60 - share) <= 0.10, (kind, counts)
    for start in range(len(picks) - 19):  # and any twenty in a row hold to it too
        window = Counter(p.kind for p in picks[start:start + 20])
        assert window["new"] <= 3 and 2 <= window["rediscover"] <= 6, (start, window)


def test_moving_the_slider_is_heard_within_a_few_songs(conn) -> None:
    library(conn)
    picks, _ = sitting(conn, 30, 0.0)  # familiar...
    carried = tuple(p.kind for p in picks)
    answer = dj.next_songs(conn, dj.Ask(now=NOW, count=10, mix=1.0, recent=tuple(p.track_id for p in picks[:-3]), queued=tuple(p.track_id for p in picks[-3:]), kinds=carried, seed=99))
    assert Counter(p.kind for p in answer.picks)["new"] >= 5, "...and then New to you: at once more of the new than the old"


@pytest.mark.parametrize("mix, kinds", [(0.0, "ffrfffrfffnffrfffrff"), (0.5, "frnffrnffrnffrnffrnf"), (1.0, "nrnfnnrnnfrnnrnnfnrn")])
def test_the_first_twenty_songs_at_each_stop_of_the_slider_are_in_the_shares_in_this_order(conn, mix, kinds) -> None:
    library(conn)
    for top_up in (20, 3):  # (the same, however many are asked for at a time)
        picks, _ = sitting(conn, 20, mix, top_up=top_up)
        assert "".join(p.kind[0] for p in picks) == kinds
    assert {k: kinds.count(k[0]) for k in dj.KINDS} == {k: round(20 * share) for k, share in zip(dj.KINDS, dj.shares(mix))}


def test_only_the_last_twenty_songs_count_towards_the_shares(conn) -> None:
    library(conn)
    old, last = ("new",) * 20, ("familiar",) * 20  # (forty songs: twenty new ones, then twenty familiar ones)
    answer = dj.next_songs(conn, dj.Ask(now=NOW, count=10, mix=0.5, kinds=old + last, seed=3))
    counts = Counter(p.kind for p in answer.picks)
    assert counts["familiar"] == 0 and counts["rediscover"] == 5 and counts["new"] == 5, "the new ones of long ago are forgotten, the run of familiar ones is not: what follows is the rest"


def test_a_kind_with_no_songs_gives_its_share_to_the_others(conn) -> None:
    for i in range(20):  # nothing here was ever played: nothing to be familiar with, nothing to rediscover
        add(conn, f"new {i}", f"Artist {i % 10}")
    picks, _ = sitting(conn, 15, 0.0)
    assert {p.kind for p in picks} == {"new"} and len(picks) == 15


# ------------------------------------------------------------------------------------------- the same ask


def test_the_same_ask_gives_the_same_songs_and_another_seed_gives_others(conn) -> None:
    library(conn)
    first = dj.next_songs(conn, ask(count=12, mix=0.5, seed=7))
    again = dj.next_songs(conn, ask(count=12, mix=0.5, seed=7))
    other = dj.next_songs(conn, ask(count=12, mix=0.5, seed=8))
    assert [(p.track_id, p.why) for p in first.picks] == [(p.track_id, p.why) for p in again.picks]
    assert ids(first) != ids(other)


def test_the_count_is_kept_between_one_and_thirty(conn) -> None:
    library(conn)
    assert len(dj.next_songs(conn, ask(count=0)).picks) == 1
    assert len(dj.next_songs(conn, ask(count=500)).picks) == 30


def test_nothing_is_offered_for_an_empty_library_and_a_library_without_history_still_gets_songs(conn) -> None:
    assert dj.next_songs(conn, ask(count=5)).picks == []
    for i in range(12):
        add(conn, f"s{i}", f"Artist {i % 4}")
    answer = dj.next_songs(conn, ask(count=5))
    assert len(answer.picks) == 5 and {p.kind for p in answer.picks} == {"new"}


# ------------------------------------------------------------------------------------------- the rules of the queue


def test_never_the_same_artist_twice_in_a_row_not_even_across_a_top_up(conn) -> None:
    library(conn)
    picks, _ = sitting(conn, 50, 0.5)
    artists = [artist_of(conn, p.track_id) for p in picks]
    assert all(a != b for a, b in zip(artists, artists[1:]))
    last = add(conn, "the last played", "Artist 03")
    play(conn, last, 1)
    for seed in range(12):  # whatever the draw, the first song is not by the artist of the one before
        first = dj.next_songs(conn, ask(count=1, recent=(last,), seed=seed)).picks[0]
        assert artist_of(conn, first.track_id) != "Artist 03"


def test_no_artist_has_more_than_a_third_of_any_thirty_songs(conn) -> None:
    library(conn, artists=6)  # six artists, so each would have a sixth: the cap is what keeps one that is played a lot from taking more
    heavy = [add(conn, f"heavy {i}", "Artist 00") for i in range(40)]
    for i in heavy:
        play(conn, i, 3, times=20)
    picks, _ = sitting(conn, 90, 0.0)
    artists = [artist_of(conn, p.track_id) for p in picks]
    for start in range(len(artists) - 29):
        assert max(Counter(artists[start:start + 30]).values()) <= 10, (start, Counter(artists[start:start + 30]))
    assert max(max(Counter(artists[start:start + 15]).values()) for start in range(len(artists) - 14)) > 5, "(a third of thirty, not of fifteen: in a short run one artist may have more)"
    assert max(max(Counter(artists[start:start + 30]).values()) for start in range(len(artists) - 29)) == 10, "and it does have all of its third"


def test_no_song_comes_twice_inside_sixty(conn) -> None:
    library(conn)
    picks, _ = sitting(conn, 120, 0.5)
    songs = [p.track_id for p in picks]
    for i, song in enumerate(songs):
        assert song not in songs[max(0, i - 59):i], (i, song)


def test_a_song_waiting_in_the_queue_is_not_offered_again(conn) -> None:
    found = library(conn)
    waiting = found["familiar"][:10]
    answer = dj.next_songs(conn, ask(count=30, queued=tuple(waiting)))
    assert not set(ids(answer)) & set(waiting)


def test_a_library_too_small_for_the_rules_loosens_them_and_says_which(conn) -> None:
    for i in range(14):  # two artists, fourteen songs: the third-of-thirty and the sixty cannot be kept
        add(conn, f"s{i}", f"Artist {i % 2}")
    picks, answers = sitting(conn, 28, 0.5, top_up=7)
    assert len(picks) == 28
    relaxed = {rule for answer in answers for rule in answer.relaxed}
    assert relaxed == {"artist_share"}, "fourteen songs can still be kept seven apart: only the third-of-thirty cannot be kept"
    artists = [artist_of(conn, p.track_id) for p in picks]
    assert all(a != b for a, b in zip(artists, artists[1:])), "two artists can still take turns"


def test_one_artist_alone_can_only_repeat_and_it_still_plays(conn) -> None:
    for i in range(5):
        add(conn, f"s{i}", "Only Artist")
    picks, answers = sitting(conn, 10, 0.5, top_up=5)
    assert len(picks) == 10 and "repeat" in {r for a in answers for r in a.relaxed}


def test_songs_that_are_missing_or_only_tags_are_never_offered(conn) -> None:
    found = library(conn)
    gone = add(conn, "gone", "Artist 01", missing=1)
    tags = add(conn, "tags only", "Artist 02", no_audio=1)
    play(conn, gone, 3, times=30)
    play(conn, tags, 3, times=30)
    picks, _ = sitting(conn, 60, 0.5)
    assert gone not in ids(dj.Answer(picks)) and tags not in ids(dj.Answer(picks))
    assert set(ids(dj.Answer(picks))) <= set(sum(found.values(), []))


# ------------------------------------------------------------------------------------------- what goes with what is playing


def test_what_was_played_in_the_same_sittings_as_the_last_song_comes_first_and_the_reason_counts_it(conn) -> None:
    seed = add(conn, "the seed", "Artist A", genre="Blues", year=1970)
    mate = add(conn, "the mate", "Artist B", genre="Folk", year=2015)
    stranger = [add(conn, f"stranger {i}", f"Artist {chr(67 + i)}", genre="Folk", year=2015) for i in range(8)]
    for day in (5, 20, 40, 60):  # four sittings: the seed, and ten minutes later the mate (twice: it is still one sitting)
        play(conn, seed, day)
        play_at(conn, mate, ago(day) + 600)
        play_at(conn, mate, ago(day) + 900)
    play_at(conn, mate, ago(90) + 21 * 60)  # (and once, twenty-one minutes after a play of the seed: not in its sitting)
    play(conn, seed, 90)
    for s in stranger:
        play(conn, s, 300, times=2)  # (played, but never in a sitting with the seed)
    first = dj.next_songs(conn, ask(count=1, recent=(seed,), mix=0.0)).picks[0]
    assert first.track_id == mate
    assert first.why == "You played it within 20 minutes of “the seed” 4 times"


def test_a_song_of_the_same_genre_and_the_same_years_is_preferred_and_says_so(conn) -> None:
    seed = add(conn, "the seed", "Artist A", genre="Jazz", year=1960)
    same = add(conn, "same", "Artist B", genre="Jazz", year=1962)
    others = [add(conn, f"other {i}", f"Artist {chr(67 + i)}", genre="Metal", year=2015) for i in range(6)]
    play(conn, same, 20)  # (once: nothing to say of it but its genre and its years)
    for song in others:
        play(conn, song, 20, times=30)
    play(conn, seed, 2)
    first = dj.next_songs(conn, ask(count=1, recent=(seed,), mix=0.0)).picks[0]
    assert first.track_id == same
    assert first.reasons[:2] == ["Same genre as “the seed” (Jazz)", "From the same years as “the seed” (1960 and 1962)"]


def test_the_same_year_is_said_as_one_year(conn) -> None:
    seed = add(conn, "the seed", "Artist A", genre="Jazz", year=1960)
    same = add(conn, "same", "Artist B", genre="Jazz", year=1960)
    for song in (add(conn, f"other {i}", f"Artist {chr(67 + i)}", genre="Metal", year=2015) for i in range(6)):
        play(conn, song, 20, times=30)
    play(conn, same, 20)
    play(conn, seed, 2)
    first = dj.next_songs(conn, ask(count=1, recent=(seed,), mix=0.0)).picks[0]
    assert first.track_id == same and "From the same year as “the seed” (1960)" in first.reasons


def test_the_last_song_steers_more_than_the_one_before_it(conn) -> None:
    jazz = add(conn, "jazz seed", "Artist A", genre="Jazz", year=1960)
    metal = add(conn, "metal seed", "Artist B", genre="Metal", year=2015)
    j = [add(conn, f"j{i}", f"Artist J{i}", genre="Jazz", year=1960) for i in range(5)]
    m = [add(conn, f"m{i}", f"Artist M{i}", genre="Metal", year=2015) for i in range(5)]
    for song in j + m:
        play(conn, song, 30, times=2)
    after_metal = dj.next_songs(conn, ask(count=3, recent=(jazz, metal), mix=0.0))
    after_jazz = dj.next_songs(conn, ask(count=3, recent=(metal, jazz), mix=0.0))
    assert set(ids(after_metal)) <= set(m) and set(ids(after_jazz)) <= set(j)


# ------------------------------------------------------------------------------------------- the reasons


def test_a_song_is_to_rediscover_from_the_180th_day_on(conn) -> None:
    just_in = add(conn, "just in", "Artist A")
    just_out = add(conn, "just out", "Artist B")
    play(conn, just_in, 179, times=3)
    play(conn, just_out, 181, times=3)
    kinds = {p.track_id: p.kind for p in dj.next_songs(conn, ask(count=2, mix=0.5)).picks}
    assert kinds == {just_in: "familiar", just_out: "rediscover"}


def test_the_month_is_said_without_its_year_when_it_is_this_year(conn) -> None:
    song = add(conn, "an old song", "Artist A")
    for n in range(4):
        play_at(conn, song, int(datetime(2025, 3, 3 + n, tzinfo=timezone.utc).timestamp()))
    add(conn, "filler", "Artist B")
    later = datetime(2025, 10, 1, 12, tzinfo=timezone.utc)  # 212 days after the last play, in the same year
    first = dj.next_songs(conn, dj.Ask(now=later, count=1, mix=0.5, kinds=("familiar", "new") * 5)).picks[0]
    assert first.track_id == song and first.why == "You played it 4 times, and not since March"


def test_a_song_to_rediscover_says_how_often_it_was_played_and_since_when(conn) -> None:
    song = add(conn, "an old love", "Artist A")
    for n in range(41):  # forty-one plays in 2023, one more in March 2024, and none since
        play_at(conn, song, int(datetime(2023, 1, 1, tzinfo=timezone.utc).timestamp()) + n * 3 * DAY)
    play_at(conn, song, int(datetime(2024, 3, 3, tzinfo=timezone.utc).timestamp()))
    add(conn, "filler", "Artist B")
    first = dj.next_songs(conn, ask(count=1, mix=0.5, recent=(), kinds=("familiar", "new") * 5)).picks[0]
    assert first.track_id == song and first.kind == "rediscover"
    assert first.why == "You played it 41 times in 2023 and not since March 2024"


def test_a_song_to_rediscover_with_plays_across_the_years_just_says_how_often_and_since_when(conn) -> None:
    song = add(conn, "an old song", "Artist A")
    for year in (2021, 2022, 2023, 2024):
        play_at(conn, song, int(datetime(year, 2, 1, tzinfo=timezone.utc).timestamp()))
    add(conn, "filler", "Artist B")
    first = dj.next_songs(conn, ask(count=1, mix=0.5, kinds=("familiar", "new") * 5)).picks[0]
    assert first.track_id == song
    assert first.why == "You played it 4 times, and not since February 2024"


def test_a_new_song_says_when_it_was_added(conn) -> None:
    fresh = add(conn, "fresh", "Artist A", added_days_ago=3)
    older = add(conn, "older", "Artist B", added_days_ago=200)
    today = add(conn, "today", "Artist C", added_days_ago=0)
    answer = dj.next_songs(conn, ask(count=3, mix=1.0))
    why = {p.track_id: p.why for p in answer.picks}
    assert why[fresh] == "Added 3 days ago and not played yet"
    assert why[today] == "Added today and not played yet"
    assert why[older] == "In your library since November 2024, not played yet"


def test_a_new_song_just_added_comes_before_an_older_one_all_else_equal(conn) -> None:
    older = add(conn, "older", "Artist A", added_days_ago=90)
    fresh = add(conn, "fresh", "Artist B", added_days_ago=1)
    oldest = add(conn, "oldest", "Artist C", added_days_ago=300)
    scores = {p.track_id: p.score for p in dj.next_songs(conn, ask(count=3, mix=1.0)).picks}
    assert scores[fresh] > scores[older] > scores[oldest] - 0.4 - 1e-9 and scores[fresh] - scores[older] > 0.5 * 89 / 120 - 0.4


def test_the_last_three_songs_steer_and_the_fourth_back_does_not(conn) -> None:
    seeds = [add(conn, f"seed {i}", f"Artist S{i}", genre=f"G{i}", year=1950 + 20 * i) for i in range(4)]
    mates = [add(conn, f"mate {i}", f"Artist M{i}", genre=f"H{i}", year=2025 - i) for i in range(4)]
    neutral = [add(conn, f"neutral {i}", f"Artist N{i}", genre=f"J{i}", year=1900 + i) for i in range(6)]
    for day, (seed, mate) in enumerate(zip(seeds, mates)):
        for n in range(3):
            play(conn, seed, 20 + day * 7 + n * 40)
            play_at(conn, mate, ago(20 + day * 7 + n * 40) + 300)
    for i, song in enumerate(neutral):
        play(conn, song, 100 + i * 9, times=3)  # (played as often as the mates and as lately, and never in a sitting with a seed)
    answer = dj.next_songs(conn, ask(count=12, mix=0.0, recent=tuple(seeds)))
    got = ids(answer)
    assert set(got[:3]) == {mates[3], mates[2], mates[1]} and got[0] == mates[3], "the last three songs steer, the last one most"
    scores = {p.track_id: p.score for p in answer.picks}
    others = [scores[n] for n in neutral if n in scores]
    assert mates[0] in scores and len(others) >= 3
    assert scores[mates[0]] <= max(others) + 0.4, "the fourth back has no say: its mate is no better than a song that was never played with any of them"


def test_a_familiar_song_says_how_often_it_was_played_and_a_favorite_says_so(conn) -> None:
    plain = add(conn, "plain", "Artist A")
    play(conn, plain, 10, times=6)
    star = add(conn, "star", "Artist B", favorite=1)
    play(conn, star, 12, times=2)
    answer = dj.next_songs(conn, ask(count=2, mix=0.0))
    why = {p.track_id: p.reasons for p in answer.picks}
    assert why[plain][:2] == ["You have played it 6 times", "By Artist A, whom you have played 6 times"], "the song's own, then its artist's"
    assert "You starred it" in why[star]
    rated = add(conn, "rated", "Artist C", rating=5)
    play(conn, rated, 12, times=2)
    assert "You rated it 5 stars" in {p.track_id: p.reasons for p in dj.next_songs(conn, ask(count=3, mix=0.0)).picks}[rated]


def test_every_reason_is_a_number_the_history_gave(conn) -> None:
    library(conn)
    picks, _ = sitting(conn, 40, 0.5)
    assert all(p.why for p in picks) and all(p.reasons and p.reasons[0] == p.why for p in picks)
    rows = {r["id"]: r for r in conn.execute("SELECT t.id, COALESCE(h.plays, 0) AS plays FROM tracks t LEFT JOIN track_plays h ON h.track_id = t.id")}
    for p in picks:
        for reason in p.reasons:
            if reason.startswith("You have played it "):
                assert reason == f"You have played it {dj._times(rows[p.track_id]['plays'])}" or reason.startswith("You have played it ") and reason.endswith(" times") and str(rows[p.track_id]["plays"]) in reason


# ------------------------------------------------------------------------------------------- skips


def test_a_song_left_inside_ten_seconds_is_not_offered_for_three_days(conn) -> None:
    song = small(conn)[2]
    assert song in ids(dj.next_songs(conn, ask(count=30, mix=0.0))), "without a skip it is offered"
    skip_at(conn, song, 2.9)
    assert song not in ids(dj.next_songs(conn, ask(count=30, mix=0.0))), "left inside ten seconds not quite three days ago: passed over"
    conn.execute("UPDATE track_skips SET skipped_at_epoch = ?", (ago(3.1),))
    conn.commit()
    assert song in ids(dj.next_songs(conn, ask(count=30, mix=0.0))), "three days on it may be offered again (and weighs less)"


def test_a_song_left_after_ten_seconds_but_before_thirty_is_still_offered(conn) -> None:
    song = small(conn)[2]
    skip_at(conn, song, 0.5, ms=20_000)
    assert song in ids(dj.next_songs(conn, ask(count=30, mix=0.0)))


def test_a_skip_weighs_less_as_it_ages(conn) -> None:
    song = small(conn)[3]
    base = score_of(conn, song)
    skip_at(conn, song, 4)  # past the three days: no longer hidden, still counted
    week = score_of(conn, song)
    conn.execute("DELETE FROM track_skips")
    skip_at(conn, song, 40)
    old = score_of(conn, song)
    assert week < old < base
    assert base - week == pytest.approx(2.0 * 0.5 ** (4 / 14), abs=1e-3), "a skip weighs two points, and half of that after fourteen days"
    assert base - old == pytest.approx(2.0 * 0.5 ** (40 / 14), abs=1e-3)
    conn.execute("DELETE FROM track_skips")
    skip_at(conn, song, 14)
    assert base - score_of(conn, song) == pytest.approx(1.0, abs=1e-3)


def test_a_skip_older_than_two_months_is_not_counted(conn) -> None:
    song = small(conn)[3]
    base = score_of(conn, song)
    skip_at(conn, song, 59)
    assert base - score_of(conn, song) == pytest.approx(2.0 * 0.5 ** (59 / 14), abs=1e-3), "(a skip of 59 days ago weighs almost nothing, but it weighs)"
    conn.execute("DELETE FROM track_skips")
    skip_at(conn, song, 61)
    assert score_of(conn, song) == pytest.approx(base)


@pytest.mark.parametrize("ms, weighs, hides", [(0, 1.0, True), (9_999, 1.0, True), (10_000, 0.5, False), (29_999, 0.5, False), (30_000, 0.0, False)])
def test_a_skip_weighs_by_how_long_the_song_was_heard(conn, ms, weighs, hides) -> None:
    song = small(conn)[3]
    base = score_of(conn, song)
    skip_at(conn, song, 1.0, ms=ms)
    offered = song in ids(dj.next_songs(conn, ask(count=30, mix=0.0)))
    assert offered is not hides
    if offered:
        assert base - score_of(conn, song) == pytest.approx(2.0 * weighs * 0.5 ** (1.0 / 14), abs=1e-3)


def test_a_half_skip_between_ten_and_thirty_seconds_weighs_half_and_hides_nothing(conn) -> None:
    song = small(conn)[3]
    base = score_of(conn, song)
    skip_at(conn, song, 0.5, ms=20_000)
    assert base - score_of(conn, song) == pytest.approx(dj.PENALTY_SKIP * 0.5 * 0.5 ** (0.5 / dj.SKIP_HALF_LIFE_DAYS), abs=1e-3)


def test_a_listen_of_half_a_minute_or_more_is_not_a_skip_at_all(conn) -> None:
    song = small(conn)[3]
    base = score_of(conn, song)
    skip_at(conn, song, 0.5, ms=dj.SOFT_SKIP_MS)
    assert score_of(conn, song) == pytest.approx(base)


def test_a_skip_this_sitting_weighs_a_little_on_the_artist_and_only_for_a_few_hours(conn) -> None:
    songs = small(conn)
    mate = add(conn, "same artist", "Artist 0", genre="Rock", year=2000)
    play(conn, mate, 10, times=4)
    start = score_of(conn, mate)
    skip_at(conn, songs[0], 0.05)  # about an hour ago, a song of the same artist
    assert start - score_of(conn, mate) == pytest.approx(dj.PENALTY_SITTING, abs=1e-3)
    skip_at(conn, songs[0], 0.04)
    skip_at(conn, songs[0], 0.03)
    skip_at(conn, songs[0], 0.02)
    skip_at(conn, songs[0], 0.01)
    assert start - score_of(conn, mate) == pytest.approx(dj.PENALTY_SITTING_MAX, abs=1e-3), "the artist's share of it is capped"
    conn.execute("UPDATE track_skips SET skipped_at_epoch = ?", (ago(0.5),))  # twelve hours ago: another sitting
    conn.commit()
    assert score_of(conn, mate) == pytest.approx(start, abs=1e-6), "twelve hours on, the artist carries nothing from it (the song that was skipped carries its own)"


def test_record_skip_writes_short_listens_once_and_nothing_else(conn) -> None:
    song = add(conn, "s", "A")
    assert dj.record_skip(conn, song, 2500, NOW) is True
    assert dj.record_skip(conn, song, 2500, NOW + timedelta(seconds=2)) is False, "the same skip, reported twice"
    assert dj.record_skip(conn, song, 3000, NOW + timedelta(seconds=30)) is True
    assert dj.record_skip(conn, song, dj.SOFT_SKIP_MS, NOW + timedelta(seconds=90)) is False, "half a minute is a song that was heard"
    assert dj.record_skip(conn, 99999, 1000, NOW) is False, "no such song"
    assert dj.record_skip(conn, song, -1, NOW + timedelta(minutes=3)) is False
    assert conn.execute("SELECT COUNT(*) FROM track_skips").fetchone()[0] == 2


def test_skips_older_than_a_year_are_forgotten_when_one_is_written_and_forget_clears_the_rest(conn) -> None:
    song = add(conn, "s", "A")
    skip_at(conn, song, 405)
    skip_at(conn, song, 395)
    assert dj.record_skip(conn, song, 1000, NOW)
    ages = [round((NOW.timestamp() - r["skipped_at_epoch"]) / 86400) for r in conn.execute("SELECT skipped_at_epoch FROM track_skips ORDER BY skipped_at_epoch")]
    assert ages == [395, 0], "the one of 405 days ago is forgotten, the one of 395 is not"
    assert dj.forget_skips(conn) == 2 and conn.execute("SELECT COUNT(*) FROM track_skips").fetchone()[0] == 0


def test_a_song_that_is_forgotten_from_the_library_takes_its_skips_with_it(conn) -> None:
    from musictoolkit.ingest.cleanup import forget_tracks

    song = add(conn, "s", "A")
    dj.record_skip(conn, song, 1000, NOW)
    forget_tracks(conn, [song])
    assert conn.execute("SELECT COUNT(*) FROM track_skips").fetchone()[0] == 0


# ------------------------------------------------------------------------------------------- the time of day


def test_a_song_mostly_played_at_this_hour_is_preferred_and_says_so(conn) -> None:
    evening = add(conn, "evening song", "Artist A")
    morning = add(conn, "morning song", "Artist B")
    for n in range(10):  # ten plays at 20:00 UTC, ten at 07:00 UTC, on different days
        play_at(conn, evening, int((NOW - timedelta(days=5 + n * 3)).timestamp()))
        play_at(conn, morning, int((NOW - timedelta(days=5 + n * 3, hours=13)).timestamp()))
    for n in range(10):  # (and the rest of the history, spread over the day, so that "at this hour" has something to be more than)
        filler = add(conn, f"filler {n}", f"Artist F{n}")
        for hour in range(0, 24, 3):
            play_at(conn, filler, int((NOW - timedelta(days=10 + n, hours=hour)).timestamp()))
    answer = dj.next_songs(conn, ask(count=40, mix=0.0))
    scores = {p.track_id: p for p in answer.picks}
    assert scores[evening].score > scores[morning].score
    assert "100% of your plays of it are around 8 pm" in scores[evening].reasons


def test_the_hours_that_count_are_the_one_before_this_one_and_the_one_after(conn) -> None:
    song = add(conn, "evening song", "Artist A")
    for hour, minute in ((17, 30), (19, 15), (20, 0), (20, 45), (21, 10), (22, 10), (23, 30), (20, 20), (20, 30)):  # nine plays, six of them from 19:00 to 21:59 (an hour either side of 20:00)
        play_at(conn, song, int((NOW - timedelta(days=7 + hour)).replace(hour=hour, minute=minute).timestamp()))
    for n in range(10):
        filler = add(conn, f"filler {n}", f"Artist F{n}")
        for hour in range(0, 24, 3):
            play_at(conn, filler, int((NOW - timedelta(days=10 + n, hours=hour)).timestamp()))
    pick = {p.track_id: p for p in dj.next_songs(conn, ask(count=40, mix=0.0)).picks}[song]
    assert "67% of your plays of it are around 8 pm" in pick.reasons, pick.reasons


def history_of_the_day(conn) -> None:
    for n in range(10):  # ten songs, each played at 0:00, 3:00 ... 21:00: what everybody plays at each hour of the day is the same
        filler = add(conn, f"filler {n}", f"Artist F{n}")
        for hour in range(0, 24, 3):
            play_at(conn, filler, int((NOW - timedelta(days=10 + n, hours=hour)).timestamp()))


def test_a_song_with_fewer_than_five_plays_says_nothing_of_the_hour_it_is_played_at(conn) -> None:
    few = add(conn, "four plays", "Artist A")
    for n in range(4):
        play_at(conn, few, int((NOW - timedelta(days=5 + n * 3)).timestamp()))
    history_of_the_day(conn)
    pick = {p.track_id: p for p in dj.next_songs(conn, ask(count=40, mix=0.0)).picks}[few]
    assert not any("of your plays of it are around" in r for r in pick.reasons)


def test_a_song_played_at_this_hour_a_little_more_than_the_rest_says_nothing_of_it(conn) -> None:
    song = add(conn, "fifteen plays", "Artist A")
    for n in range(3):  # three of fifteen at 20:00: a fifth, where everybody's plays at 19:00 to 21:59 are about a seventh (1.46 times as much: not 1.6)
        play_at(conn, song, int((NOW - timedelta(days=5 + n * 3)).timestamp()))
    for n, hour in enumerate((1, 2, 4, 5, 7, 8, 10, 11, 13, 14, 16, 17)):
        play_at(conn, song, int((NOW - timedelta(days=30 + n)).replace(hour=hour, minute=0).timestamp()))
    history_of_the_day(conn)
    pick = {p.track_id: p for p in dj.next_songs(conn, ask(count=40, mix=0.0)).picks}[song]
    assert not any("of your plays of it are around" in r for r in pick.reasons)


def test_profiles_of_two_databases_are_not_mixed_up_even_when_their_counts_agree(tmp_path) -> None:
    a, b = connect(tmp_path / "a.db"), connect(tmp_path / "b.db")
    for conn_, artist in ((a, "Artist A"), (b, "Artist B")):
        song = add(conn_, "same count", artist)
        play(conn_, song, 3, times=2)
    assert dj._profile(a, 0).artist_plays == {"artist a": 2} and dj._profile(b, 0).artist_plays == {"artist b": 2}
    a.close()
    b.close()


def test_the_hour_is_the_listeners_own_so_the_same_history_reads_differently_in_another_zone(conn) -> None:
    evening = add(conn, "evening song", "Artist A")
    for n in range(10):
        play_at(conn, evening, int((NOW - timedelta(days=5 + n * 3)).timestamp()))
    for n in range(10):
        filler = add(conn, f"filler {n}", f"Artist F{n}")
        for hour in range(0, 24, 3):
            play_at(conn, filler, int((NOW - timedelta(days=10 + n, hours=hour)).timestamp()))
    here = {p.track_id: p for p in dj.next_songs(conn, ask(count=40, mix=0.0, offset_minutes=0)).picks}[evening]
    far = {p.track_id: p for p in dj.next_songs(conn, ask(count=40, mix=0.0, offset_minutes=-360)).picks}[evening]  # 14:00 where the listener is
    assert "100% of your plays of it are around 8 pm" in here.reasons
    assert "100% of your plays of it are around 2 pm" in far.reasons, "the same plays, on a clock six hours behind, are at 2 pm"


# ------------------------------------------------------------------------------------------- what is kept


def test_what_is_read_of_the_history_is_kept_until_the_history_changes(conn, tmp_path) -> None:
    library(conn)
    profile = dj._profile(conn, 0)
    assert dj._profile(conn, 0) is profile, "asked again with nothing changed: the same answer"
    play(conn, 1, 1)
    assert dj._profile(conn, 0) is not profile, "a new play: read again"
    other = dj._profile(conn, 60)
    assert other is not dj._profile(conn, 0), "another clock, another hours profile"


def test_status_counts_the_kinds_and_the_skips(conn) -> None:
    found = library(conn)
    add(conn, "gone", "A", missing=1)
    dj.record_skip(conn, found["new"][0], 1000, NOW)
    skip_at(conn, found["new"][1], 100)
    state = dj.status(conn, NOW)
    assert state == {"songs": 180, "kinds": {"familiar": 60, "rediscover": 60, "new": 60}, "skips": 2, "skips_30d": 1, "albums": 20}  # (twenty albums of nine songs: the albums it can play a run of)

"""The daylist: what you play at this part of the day (on your clock), the plays on the same day of the week counting more."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from musictoolkit.web import mixes
from tests.test_discovery import add, conn  # noqa: F401 - `conn` is the fixture

FRIDAY_EVENING = datetime(2025, 6, 13, 18, 30, tzinfo=timezone.utc)  # (a Friday)


def played_at(conn, track_id: int, when: datetime, times: int = 1) -> None:
    for n in range(times):
        conn.execute(
            "INSERT INTO play_history (track_id, source, played_at_epoch, ms_played, raw_artist_name, raw_track_name) VALUES (?, 'future_scrobble', ?, 180000, 'a', 't')",
            (track_id, int(when.timestamp()) - n * 60),
        )
    conn.commit()


def songs(conn, name: str, count: int) -> list[int]:
    return [add(conn, f"{name} {n}", artist=f"{name} Band", album=name) for n in range(count)]


def daylist(conn, now: datetime = FRIDAY_EVENING, offset: int = 0) -> dict | None:
    return mixes.build(conn, "daylist", now=now, offset_minutes=offset)


@pytest.mark.parametrize(
    ("hour", "part"),
    [(0, "night"), (4, "night"), (5, "morning"), (11, "morning"), (12, "afternoon"), (16, "afternoon"), (17, "evening"), (20, "evening"), (21, "night"), (23, "night")],
)
def test_each_hour_is_in_one_part_of_the_day(hour: int, part: str) -> None:
    assert mixes.part_of_day(hour) == part


def test_the_hours_of_each_part_and_night_runs_past_midnight() -> None:
    assert mixes._hours_of("morning") == [(5, 11)]
    assert mixes._hours_of("afternoon") == [(12, 16)]
    assert mixes._hours_of("evening") == [(17, 20)]
    assert mixes._hours_of("night") == [(0, 4), (21, 23)]


def test_the_moment_is_the_viewers_own_day_and_part_of_the_day() -> None:
    assert mixes.daylist_moment(FRIDAY_EVENING, 0) == (5, "evening")
    assert mixes.daylist_moment(datetime(2025, 6, 13, 23, 30, tzinfo=timezone.utc), 120) == (6, "night")  # (half past one on Saturday, two hours east)
    assert mixes.daylist_moment(datetime(2025, 6, 15, 3, 0, tzinfo=timezone.utc), -300) == (6, "night")  # (ten in the evening of Saturday, five hours west)


def test_it_holds_what_you_play_at_this_part_of_the_day_and_is_named_after_it(conn) -> None:
    evening = songs(conn, "Dusk", 10)
    morning = songs(conn, "Dawn", 10)
    for n, song in enumerate(evening):
        played_at(conn, song, FRIDAY_EVENING - timedelta(days=n + 1, hours=-1))  # (19:30 on earlier days)
    for n, song in enumerate(morning):
        played_at(conn, song, FRIDAY_EVENING - timedelta(days=n + 1, hours=10))  # (08:30)

    found = daylist(conn)

    assert found["title"] == "Daylist: Friday evening" and found["subtitle"] == "What you play in the evening, on Fridays most"
    assert {track["id"] for track in found["tracks"]} == set(evening)
    morning_list = daylist(conn, FRIDAY_EVENING - timedelta(hours=10))
    assert morning_list["title"] == "Daylist: Friday morning" and {track["id"] for track in morning_list["tracks"]} == set(morning)


def test_the_most_played_come_first_and_a_play_on_the_same_day_of_the_week_counts_three_times(conn) -> None:
    friday, other_days, once = songs(conn, "Friday", 1)[0], songs(conn, "Weekday", 1)[0], songs(conn, "Once", 8)
    for week in (1, 2):
        played_at(conn, friday, FRIDAY_EVENING - timedelta(weeks=week))  # (two Friday evenings: 2 + 2 * 2 = 6)
    for day in (1, 2, 3, 4, 5):
        played_at(conn, other_days, FRIDAY_EVENING - timedelta(days=day))  # (five evenings of other days: 5)
    for song in once:
        played_at(conn, song, FRIDAY_EVENING - timedelta(days=3))

    found = [track["id"] for track in daylist(conn)["tracks"]]

    assert found[:2] == [friday, other_days]
    assert set(found[2:]) == set(once)


def test_what_was_played_too_long_ago_is_not_in_it(conn) -> None:
    recent = songs(conn, "Recent", 8)
    old = songs(conn, "Old", 1)[0]
    for song in recent:
        played_at(conn, song, FRIDAY_EVENING - timedelta(days=7))
    played_at(conn, old, FRIDAY_EVENING - timedelta(days=mixes.DAYLIST_DAYS + 7), times=20)

    assert old not in {track["id"] for track in daylist(conn)["tracks"]}
    assert mixes.DAYLIST_DAYS == 120


def test_the_part_of_the_day_of_a_play_is_read_on_the_viewers_clock(conn) -> None:
    afternoon_here = songs(conn, "Four", 8)
    for n, song in enumerate(afternoon_here):
        played_at(conn, song, datetime(2025, 6, 1 + n, 16, 0, tzinfo=timezone.utc))  # (16:00 in UTC: 18:00 two hours east)

    assert daylist(conn, FRIDAY_EVENING, 120) is not None and {track["id"] for track in daylist(conn, FRIDAY_EVENING, 120)["tracks"]} == set(afternoon_here)
    assert daylist(conn, FRIDAY_EVENING, 0) is None  # (on a clock of UTC they were played in the afternoon, and it is evening)


def test_it_is_on_the_shelf_first_with_songs_enough_and_not_with_fewer(conn) -> None:
    few = songs(conn, "Few", mixes.MIN_TRACKS - 1)
    for song in few:
        played_at(conn, song, FRIDAY_EVENING - timedelta(days=1))
    assert "daylist" not in [card["id"] for card in mixes.available(conn, FRIDAY_EVENING)]

    one_more = songs(conn, "More", 1)[0]
    played_at(conn, one_more, FRIDAY_EVENING - timedelta(days=2))

    shelf = mixes.available(conn, FRIDAY_EVENING)
    assert shelf[0]["id"] == "daylist" and shelf[0]["title"] == "Daylist: Friday evening" and shelf[0]["count"] == mixes.MIN_TRACKS


def test_it_says_how_it_is_made(conn) -> None:
    for song in songs(conn, "Dusk", 8):
        played_at(conn, song, FRIDAY_EVENING - timedelta(days=1))

    why = daylist(conn)["why"]

    assert why.startswith("The songs you have played in the evening (on your clock) in the last 120 days, the most played first; a play on a Friday counts 3 times.")
    assert "morning from 5, afternoon from 12, evening from 17 and night from 21" in why


@pytest.mark.parametrize(("when", "name"), [(datetime(2025, 6, 15, 19, tzinfo=timezone.utc), "Sunday evening"), (datetime(2025, 6, 16, 9, tzinfo=timezone.utc), "Monday morning")])
def test_every_day_has_its_own_name(conn, when: datetime, name: str) -> None:
    for song in songs(conn, "Any", 8):
        played_at(conn, song, when - timedelta(days=7))

    assert daylist(conn, when)["title"] == f"Daylist: {name}"

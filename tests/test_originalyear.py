"""The year a song first came out, from the releases that MusicBrainz knows it on (ingest/originalyear.py): which recordings are the song, which dates count, and what is kept."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from musictoolkit.db.connection import connect
from musictoolkit.ingest import originalyear as OY
from musictoolkit.recommend.planner import artist_key, title_key

LAST = 2027


class Fake:
    def __init__(self, recordings: list[dict]) -> None:
        self.recordings = recordings
        self.asked: list[tuple[str, str]] = []

    def search_recordings(self, artist: str, title: str) -> list[dict]:
        self.asked.append((artist, title))
        return self.recordings


def release(date: str, status: str = "Official") -> dict:
    return {"id": f"r-{date}", "date": date, "status": status}


def recording(title: str = "Come Together", credit: str = "The Beatles", releases: list[dict] | None = None, score: int = 100, length: int = 259_000, id: str = "rec") -> dict:
    return {"id": id, "title": title, "ext:score": str(score), "artist-credit-phrase": credit, "length": str(length), "release-list": releases if releases is not None else [release("1969-10-06")]}


@pytest.fixture
def conn(tmp_path: Path):
    db = connect(tmp_path / "library.db")
    yield db
    db.close()


def test_a_recording_that_is_the_song_gives_the_dates_of_all_its_official_releases() -> None:
    found = OY.recordings_from([recording(releases=[release("1990-05-01"), release("1969-10-06"), release("1969-10-06"), release("1998"), release("2009-09-09", "Bootleg"), release("", "Official"), release("x"), release("1999", "Promotion")])], "The Beatles", "Come Together")

    assert found == [{"id": "rec", "ms": 259_000, "dates": ["1969-10-06", "1990-05-01", "1998"]}]  # (a bootleg, a promotion and a release with no date do not count; each date once)


@pytest.mark.parametrize("status", ["Bootleg", "Promotion", "Pseudo-Release", "Withdrawn", "Cancelled", "bootleg"])
def test_a_release_that_is_not_the_song_coming_out_does_not_count(status: str) -> None:
    found = OY.recordings_from([recording(releases=[release("1990-05-01"), release("1969-10-06", status)])], "The Beatles", "Come Together")

    assert found[0]["dates"] == ["1990-05-01"]


def test_1970_is_a_year_that_a_release_can_have_unless_its_date_is_the_clocks_time_zero() -> None:
    assert OY.choose([{"ms": 0, "dates": ["1970-05-08"]}], 0.0, 2027) == 1970
    assert OY.choose([{"ms": 0, "dates": ["1970"]}], 0.0, 2027) == 1970
    assert OY.choose([{"ms": 0, "dates": ["1970-01-01"]}], 0.0, 2027) is None
    assert OY.choose([{"ms": 0, "dates": ["1970-01-01", "1984-06-01"]}], 0.0, 2027) == 1984


def test_a_recording_that_is_not_the_song_is_left_out() -> None:
    other_title = recording("Something")
    other_artist = recording(credit="The Rutles")
    unsure = recording(score=89)
    live = recording("Come Together - Live")
    no_dates = recording(releases=[release("")])
    guest = recording(credit="Gary Clark Jr. feat. The Beatles")

    assert OY.recordings_from([other_title, other_artist, unsure, live, no_dates, guest], "The Beatles", "Come Together") == []


def test_the_version_of_a_title_is_not_another_song_and_a_pair_is_each_ones() -> None:
    assert OY.recordings_from([recording("Come Together (Remastered 2009)")], "The Beatles", "Come Together")[0]["dates"] == ["1969-10-06"]
    assert OY.recordings_from([recording("Gold Digger", "Jay-Z & Kanye West", [release("2005")])], "Kanye West", "Gold Digger")[0]["dates"] == ["2005"]


def test_the_question_is_the_one_for_the_song_without_the_words_that_only_say_which_version_it_is() -> None:
    fake = Fake([recording()])

    found = OY.look_up(fake, "The Beatles", "Come Together - Remastered 2009")

    assert fake.asked == [("The Beatles", "Come Together")] and [one["dates"] for one in found] == [["1969-10-06"]]


def test_the_year_is_the_earliest_date_of_a_recording_that_is_the_song_and_that_can_be_right() -> None:
    songs = [{"ms": 259_000, "dates": ["1990", "1969-10-06", "2009"]}, {"ms": 300_000, "dates": ["1960"]}, {"ms": 258_000, "dates": ["1965-01", "1850", "2099"]}]

    assert OY.choose(songs, 259.0, LAST) == 1965  # (the recording of 300 seconds is another one; 1850 and 2099 cannot be right)
    assert OY.choose(songs, 0.0, LAST) == 1960  # (a file with no length: every recording that fits the name)
    assert OY.choose([{"ms": 0, "dates": ["1980"]}], 250.0, LAST) == 1980  # (a recording with no length is not ruled out)
    assert OY.choose([], 250.0, LAST) is None and OY.choose([{"ms": 1, "dates": ["", "x"]}], 0, LAST) is None
    assert OY.choose([{"ms": 259_000, "dates": ["1969"]}], 259.0 + OY.LENGTH_SLACK, LAST) == 1969 and OY.choose([{"ms": 259_000, "dates": ["1969"]}], 259.0 + OY.LENGTH_SLACK + 0.5, LAST) is None


def test_what_was_asked_is_kept_with_the_dates_and_read_back_by_the_keys_of_the_song(conn) -> None:
    OY.save(conn, "The Beatles", "Come Together", [{"id": "rec", "ms": 259_000, "dates": ["1969-10-06"]}])
    OY.save(conn, "Nobody", "Nothing", [])
    conn.commit()

    held = OY.read_all(conn)

    assert held == {(artist_key("The Beatles"), title_key("Come Together")): [{"id": "rec", "ms": 259_000, "dates": ["1969-10-06"]}], (artist_key("Nobody"), title_key("Nothing")): []}
    assert OY.summary(conn) == {"asked": 2, "found": 1, "none": 1}


def test_a_song_that_musicbrainz_had_nothing_for_is_asked_again_after_a_month_and_what_cannot_be_read_at_once(conn) -> None:
    now = datetime.now(timezone.utc)
    OY.save(conn, "A", "Old Nothing", [], when=(now - timedelta(days=OY.ASK_AGAIN_DAYS + 1)).isoformat())
    OY.save(conn, "A", "New Nothing", [], when=(now - timedelta(days=1)).isoformat())
    OY.save(conn, "A", "Broken", [{"id": "x", "ms": 1, "dates": ["1980"]}])
    conn.execute("UPDATE song_years SET recordings = 'not json' WHERE title = 'Broken'")
    OY.save(conn, "A", "Old Found", [{"id": "y", "ms": 1, "dates": ["1980"]}], when=(now - timedelta(days=500)).isoformat())

    assert set(OY.read_all(conn)) == {(artist_key("A"), title_key("New Nothing")), (artist_key("A"), title_key("Old Found"))}


def test_a_month_is_thirty_days_and_exactly_thirty_days_is_a_month_for_songs_too(conn) -> None:
    at = datetime(2026, 12, 5, 12, tzinfo=timezone.utc)
    for days in (29, 30, 31):
        OY.save(conn, "A", f"Nothing {days}", [], when=(at - timedelta(days=days)).isoformat())

    assert set(OY.read_all(conn, at)) == {(artist_key("A"), title_key("Nothing 29"))} and OY.ASK_AGAIN_DAYS == 30


def test_a_song_asked_again_replaces_the_answer_and_can_be_forgotten(conn) -> None:
    OY.save(conn, "A", "Song", [])
    OY.save(conn, "A", "Song", [{"id": "x", "ms": 1, "dates": ["1980"]}])
    assert OY.summary(conn) == {"asked": 1, "found": 1, "none": 0}

    OY.forget(conn, "A", "Song")
    assert OY.summary(conn)["asked"] == 0


def test_the_songs_still_to_ask_are_those_that_were_not_asked_each_once_with_the_artist_before_its_guests() -> None:
    held = {(artist_key("The Beatles"), title_key("Come Together")): []}

    assert OY.unknown([("The Beatles", "Come Together (Remastered)"), ("Kanye West feat. X", "Gold Digger"), ("KANYE WEST", "gold digger"), ("", "No Artist"), ("No Title", ""), ("A", "B")], held) == [("Kanye West", "Gold Digger"), ("A", "B")]

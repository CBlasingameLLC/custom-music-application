"""The kind of music of an artist from the tags at MusicBrainz (ingest/artistgenres.py): which artist is the one, what is kept, and what is asked again."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from musictoolkit.db.connection import connect
from musictoolkit.ingest import artistgenres as AG
from musictoolkit.recommend.planner import artist_key


class Fake:
    def __init__(self, artists: list[dict]) -> None:
        self.artists = artists
        self.asked: list[str] = []

    def search_artists(self, name: str) -> list[dict]:
        self.asked.append(name)
        return self.artists


def hit(name: str, score: int = 100, tags: list[tuple[str, int]] | None = None) -> dict:
    return {"name": name, "ext:score": str(score), "tag-list": [{"name": tag, "count": str(count)} for tag, count in tags or []]}


@pytest.fixture
def conn(tmp_path: Path):
    db = connect(tmp_path / "library.db")
    yield db
    db.close()


def test_the_artist_that_has_the_name_is_the_one_and_its_tags_are_what_people_gave_it() -> None:
    fake = Fake([hit("Kanye Westside", 99), hit("Kanye West", 100, [("hip hop", 12), ("seen live", 4)])])

    assert AG.look_up(fake, "Kanye West") == [("hip hop", 12), ("seen live", 4)]
    assert fake.asked == ["Kanye West"]


def test_an_artist_that_is_only_like_the_name_or_that_musicbrainz_is_not_sure_of_is_not_the_one() -> None:
    assert AG.look_up(Fake([hit("Metallica Tribute", 100, [("rock", 3)])]), "Metallica") is None
    assert AG.look_up(Fake([hit("Metallica", 89, [("metal", 9)])]), "Metallica") is None
    assert AG.look_up(Fake([]), "Metallica") is None and AG.look_up(Fake([hit("")]), "") is None


def test_the_artist_is_asked_for_by_the_name_before_its_guests_and_found_however_it_is_spelled() -> None:
    fake = Fake([hit("BEYONCÉ", 100, [("r&b", 5)])])

    assert AG.look_up(fake, "Beyoncé feat. Jay-Z") == [("r&b", 5)]
    assert fake.asked == ["Beyoncé"]


def test_an_artist_that_has_no_tags_is_found_with_none_of_them() -> None:
    assert AG.look_up(Fake([hit("Nobody Special")]), "Nobody Special") == []
    assert AG.look_up(Fake([{"name": "Nobody Special", "ext:score": "100", "tag-list": [{"count": "3"}]}]), "Nobody Special") == []  # (a tag with no name says nothing)


def test_what_was_asked_is_kept_as_the_tags_and_the_family_is_worked_out_when_it_is_wanted(conn) -> None:
    AG.save(conn, "Kanye West feat. Jamie Foxx", [("hip hop", 12), ("seen live", 4)])
    AG.save(conn, "Nirvana", [("seen live", 5)])  # (tags that name no family)
    AG.save(conn, "Nobody", None)  # (no artist of that name)
    conn.commit()

    assert AG.read_all(conn) == {artist_key("Kanye West"): "hip-hop"}
    assert AG.answered(conn) == {artist_key("Kanye West"): ("hip-hop", "found"), artist_key("Nirvana"): ("", "found"), artist_key("Nobody"): ("", "none")}
    assert AG.summary(conn) == {"asked": 3, "found": 1, "none": 2}
    assert conn.execute("SELECT artist, status FROM artist_genres WHERE artist_key = ?", (artist_key("Kanye West"),)).fetchone()[:] == ("Kanye West", "found")


def test_an_answer_is_replaced_by_a_newer_one_and_can_be_forgotten(conn) -> None:
    AG.save(conn, "Kanye West", [("rock", 9)])
    AG.save(conn, "Kanye West", [("hip hop", 9)])
    assert AG.read_all(conn) == {artist_key("Kanye West"): "hip-hop"} and conn.execute("SELECT COUNT(*) FROM artist_genres").fetchone()[0] == 1

    AG.forget(conn, "Kanye West")
    assert AG.read_all(conn) == {} and AG.summary(conn)["asked"] == 0


def test_an_artist_that_musicbrainz_had_nothing_for_is_asked_again_after_a_month(conn) -> None:
    AG.save(conn, "Nobody", None, when=(datetime.now(timezone.utc) - timedelta(days=AG.ASK_AGAIN_DAYS + 1)).isoformat())
    AG.save(conn, "Somebody", None, when=(datetime.now(timezone.utc) - timedelta(days=AG.ASK_AGAIN_DAYS - 1)).isoformat())
    AG.save(conn, "Old Friend", [("jazz", 9)], when=(datetime.now(timezone.utc) - timedelta(days=400)).isoformat())

    assert set(AG.answered(conn)) == {artist_key("Somebody"), artist_key("Old Friend")}  # (what was found is kept; nothing found is asked again)


def test_a_month_is_thirty_days_and_exactly_thirty_days_is_a_month(conn) -> None:
    at = datetime(2026, 12, 5, 12, tzinfo=timezone.utc)
    AG.save(conn, "Twenty Nine", None, when=(at - timedelta(days=29)).isoformat())
    AG.save(conn, "Thirty", None, when=(at - timedelta(days=30)).isoformat())
    AG.save(conn, "Thirty One", None, when=(at - timedelta(days=31)).isoformat())

    assert set(AG.answered(conn, at)) == {artist_key("Twenty Nine")} and AG.ASK_AGAIN_DAYS == 30


def test_an_artist_that_musicbrainz_has_with_no_tags_is_found_and_one_it_has_not_is_none(conn) -> None:
    AG.save(conn, "Quiet One", [])
    AG.save(conn, "Not There", None)

    rows = {row["artist"]: row["status"] for row in conn.execute("SELECT artist, status FROM artist_genres")}

    assert rows == {"Quiet One": "found", "Not There": "none"}


def test_what_cannot_be_read_is_asked_again(conn) -> None:
    AG.save(conn, "Kanye West", [("hip hop", 9)])
    conn.execute("UPDATE artist_genres SET tags = 'not json'")
    assert AG.answered(conn) == {}


def test_the_artists_still_to_ask_are_those_that_were_not_asked_each_once() -> None:
    held = {artist_key("Kanye West"): ("hip-hop", "found")}

    assert AG.unknown(["Kanye West", "Beyoncé feat. Jay-Z", "BEYONCE", "Radiohead", "", "  "], held) == ["Beyoncé", "Radiohead"]

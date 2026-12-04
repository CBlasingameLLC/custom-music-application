"""The years MusicBrainz gave for albums, kept and asked for (ingest/yearcache.py): the table, when an answer is old, and which release group is the album."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from musictoolkit.db.connection import connect
from musictoolkit.ingest import yearcache
from musictoolkit.ingest.years import Asked

LAST = 2027


@pytest.fixture
def conn(tmp_path: Path):
    connection = connect(tmp_path / "library.db")
    yield connection
    connection.close()


def group(title: str, artist: str, date: str | None = "1992-09-29", *, id: str = "g1", kind: str = "Album", score: int = 100, releases: int = 10) -> dict:
    found = {
        "id": id, "title": title, "ext:score": str(score), "primary-type": kind, "type": kind, "artist-credit": [{"name": artist, "artist": {"id": f"ar-{artist}", "name": artist}}],
        "artist-credit-phrase": artist, "release-count": releases,
    }
    if date is not None:
        found["first-release-date"] = date
    return found


class Asking:
    """MusicBrainz as far as the question goes: the release groups it answers with, and what it was asked."""

    def __init__(self, *groups: dict) -> None:
        self.groups = list(groups)
        self.queries: list[str] = []

    def search_groups(self, query: str) -> list[dict]:
        self.queries.append(query)
        return self.groups


# ============================================================================================================================== the table


def test_an_answer_is_kept_by_the_names_of_the_album_folded(conn) -> None:
    yearcache.save(conn, "Alice In Chains", "Dirt (2022 Remaster)", 1992, "g-dirt")
    conn.commit()

    held = yearcache.read_all(conn)

    assert held == {("aliceinchains", "dirt"): Asked(1992)}
    assert yearcache.known(held, "alice in chains", "DIRT") == Asked(1992)
    assert yearcache.known(held, "Alice In Chains", "Facelift") is None
    row = conn.execute("SELECT * FROM album_years").fetchone()
    assert (row["artist"], row["album"], row["status"], row["year"], row["group_mbid"]) == ("Alice In Chains", "Dirt (2022 Remaster)", "found", 1992, "g-dirt")


def test_nothing_found_is_kept_as_none(conn) -> None:
    yearcache.save(conn, "Nobody", "Nothing", None, "ignored")
    conn.commit()

    row = conn.execute("SELECT * FROM album_years").fetchone()

    assert (row["status"], row["year"], row["group_mbid"]) == ("none", None, "")
    assert yearcache.read_all(conn) == {("nobody", "nothing"): Asked(None)}


def test_a_new_answer_takes_the_place_of_the_old_one(conn) -> None:
    yearcache.save(conn, "Alice In Chains", "Dirt", None, when="2020-01-01T00:00:00+00:00")
    yearcache.save(conn, "Alice In Chains", "Dirt (Remastered)", 1992, "g-dirt")
    conn.commit()

    assert conn.execute("SELECT COUNT(*) FROM album_years").fetchone()[0] == 1
    row = conn.execute("SELECT * FROM album_years").fetchone()
    assert (row["album"], row["status"], row["year"], row["group_mbid"]) == ("Dirt (Remastered)", "found", 1992, "g-dirt")


def test_an_album_that_had_nothing_a_month_ago_is_asked_about_again_and_one_with_a_year_never_is(conn) -> None:
    now = datetime(2026, 12, 3, tzinfo=timezone.utc)
    yearcache.save(conn, "A", "Fresh", None, when=(now - timedelta(days=29)).isoformat())
    yearcache.save(conn, "A", "Stale", None, when=(now - timedelta(days=30)).isoformat())
    yearcache.save(conn, "A", "Old", 1990, when=(now - timedelta(days=900)).isoformat())
    yearcache.save(conn, "A", "Odd", None, when="not a date")
    yearcache.save(conn, "A", "Naive", None, when="2026-12-02T00:00:00")
    conn.commit()

    held = yearcache.read_all(conn, at=now)

    assert sorted(album for _, album in held) == ["fresh", "naive", "old"]
    assert held[("a", "old")] == Asked(1990)


def test_an_answer_can_be_forgotten_and_the_answers_are_counted(conn) -> None:
    yearcache.save(conn, "A", "One", 1990)
    yearcache.save(conn, "A", "Two", 1991)
    yearcache.save(conn, "A", "Three", None)
    conn.commit()
    assert yearcache.summary(conn) == {"asked": 3, "found": 2, "none": 1}

    yearcache.forget(conn, "A", "two (deluxe edition)")
    conn.commit()

    assert yearcache.summary(conn) == {"asked": 2, "found": 1, "none": 1}


# ============================================================================================================================== which release group is the album


def test_the_year_is_the_year_of_the_first_release_of_the_album_of_that_name_by_that_artist() -> None:
    brain = Asking(group("Dirt", "Alice In Chains", "1992-09-29", id="g-dirt"))

    assert yearcache.look_up(brain, "Alice In Chains", "Dirt", LAST) == (1992, "g-dirt")
    assert len(brain.queries) == 1 and '"Dirt"' in brain.queries[0] and '"Alice In Chains"' in brain.queries[0]


def test_the_edition_in_the_name_is_not_asked_for() -> None:
    brain = Asking(group("Dirt", "Alice In Chains", "1992", id="g-dirt"))

    assert yearcache.look_up(brain, "Alice In Chains", "Dirt (2022 Remaster)", LAST) == (1992, "g-dirt")
    assert '"Dirt"' in brain.queries[0] and "Remaster" not in brain.queries[0]


@pytest.mark.parametrize("date", ["1992", "1992-09", "1992-09-29"])
def test_a_date_that_gives_a_year_is_a_year(date: str) -> None:
    assert yearcache.look_up(Asking(group("Dirt", "Alice In Chains", date)), "Alice In Chains", "Dirt", LAST)[0] == 1992


def test_a_name_that_is_only_like_the_album_is_not_the_album() -> None:
    assert yearcache.look_up(Asking(group("Dirt Remixes", "Alice In Chains")), "Alice In Chains", "Dirt", LAST) == (None, "")
    assert yearcache.look_up(Asking(group("Dirt: The Demos", "Alice In Chains")), "Alice In Chains", "Dirt", LAST) == (None, "")


def test_a_name_that_is_very_like_the_album_but_is_not_its_name_is_not_the_album() -> None:
    like = Asking(group("Superunknown 2", "Soundgarden", "1999-01-01", id="g-like"))

    assert yearcache.look_up(like, "Soundgarden", "Superunknown", LAST) == (None, "")  # (it is alike enough to be a candidate: the year is the year of the album of that very name)
    both = Asking(group("Superunknown 2", "Soundgarden", "1999", id="g-like"), group("Superunknown", "Soundgarden", "1994-03-08", id="g-album"))
    assert yearcache.look_up(both, "Soundgarden", "Superunknown", LAST) == (1994, "g-album")


def test_another_artists_album_of_that_name_is_not_the_album() -> None:
    assert yearcache.look_up(Asking(group("Dirt", "Somebody Else")), "Alice In Chains", "Dirt", LAST) == (None, "")


def test_of_albums_of_that_name_the_one_that_ranks_first_is_the_one_and_the_ones_with_no_date_are_passed_over() -> None:
    brain = Asking(
        group("Dirt", "Alice In Chains", None, id="g-undated"),
        group("Dirt", "Alice In Chains", "1992-09-29", id="g-album", kind="Album"),
        group("Dirt", "Alice In Chains", "2009", id="g-single", kind="Single", score=100),
    )

    assert yearcache.look_up(brain, "Alice In Chains", "Dirt", LAST) == (1992, "g-album")  # (an album before a single; and the one with no date is not an answer)


def test_a_date_that_cannot_be_right_is_not_an_answer_and_the_next_one_is_looked_at() -> None:
    brain = Asking(group("Dirt", "Alice In Chains", "1970-01-01", id="g-epoch"), group("Dirt", "Alice In Chains", "1992", id="g-real", kind="EP"))

    assert yearcache.look_up(brain, "Alice In Chains", "Dirt", LAST) == (1992, "g-real")
    assert yearcache.look_up(Asking(group("Dirt", "Alice In Chains", "2099")), "Alice In Chains", "Dirt", LAST) == (None, "")
    assert yearcache.look_up(Asking(group("Dirt", "Alice In Chains", "1899")), "Alice In Chains", "Dirt", LAST) == (None, "")


def test_nothing_in_the_answer_is_nothing_found() -> None:
    assert yearcache.look_up(Asking(), "Alice In Chains", "Dirt", LAST) == (None, "")


def test_an_album_by_many_artists_is_asked_for_by_its_name() -> None:
    brain = Asking({**group("Now 54", "Various Artists", "2003-11-17", id="g-now"), "artist-credit": [{"name": "Various Artists", "artist": {"id": "89ad4ac3-39f7-470e-963a-56509c546377", "name": "Various Artists"}}]})

    assert yearcache.look_up(brain, "Various Artists", "Now 54", LAST) == (2003, "g-now")
    assert "arid:" in brain.queries[0]

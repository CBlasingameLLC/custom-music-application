"""The statistics API: periods, time zones, and refusing nonsense."""

from __future__ import annotations

from datetime import datetime, timezone

import pytest


def epoch(year: int, month: int, day: int, hour: int = 12) -> int:
    return int(datetime(year, month, day, hour, tzinfo=timezone.utc).timestamp())


@pytest.fixture
def listened(web):
    """A history: three plays of Glacier and one of Gravel Dust in 2025, one play of Drift in 2024."""
    with web.ctx.db() as conn:
        for at, artist, title in [
            (epoch(2025, 3, 1), "Aurora Vale", "Glacier"), (epoch(2025, 3, 2), "Aurora Vale", "Glacier"),
            (epoch(2025, 4, 1), "Aurora Vale", "Glacier"), (epoch(2025, 4, 2), "The Fernwoods", "Gravel Dust"),
            (epoch(2024, 12, 31, 23), "Aurora Vale", "Drift"),
        ]:
            conn.execute(
                "INSERT INTO play_history (source, played_at_epoch, ms_played, raw_artist_name, raw_track_name) VALUES ('future_scrobble', ?, 200000, ?, ?)",
                (at, artist, title),
            )
        conn.commit()
    return web


def test_the_overview_describes_a_year(listened) -> None:
    result = listened.client.get("/api/stats/overview", params={"range": "year:2025"}).json()

    assert result["title"] == "2025" and result["empty"] is False
    assert result["totals"]["plays"] == 4 and result["totals"]["artists"] == 2
    assert [(t["title"], t["plays"]) for t in result["top_tracks"]] == [("Glacier", 3), ("Gravel Dust", 1)]
    assert [m["month"] for m in result["by_month"]] == ["2025-03", "2025-04"]


def test_the_viewers_time_zone_decides_which_year_a_play_belongs_to(listened) -> None:
    utc = listened.client.get("/api/stats/overview", params={"range": "year:2025", "tz": 0}).json()
    east = listened.client.get("/api/stats/overview", params={"range": "year:2025", "tz": 120}).json()

    assert (utc["totals"]["plays"], east["totals"]["plays"]) == (4, 5), "Drift on the 31st at 23:00 UTC is already 2025 two hours east"
    assert listened.client.get("/api/stats/years", params={"tz": 120}).json()["items"] == [{"year": 2025, "plays": 5}]
    assert listened.client.get("/api/stats/years").json()["items"] == [{"year": 2025, "plays": 4}, {"year": 2024, "plays": 1}]


def test_the_default_period_is_everything_and_the_size_of_the_tops_can_be_chosen(listened) -> None:
    result = listened.client.get("/api/stats/overview", params={"limit": 1}).json()

    assert result["title"] == "All time" and result["totals"]["plays"] == 5 and len(result["top_artists"]) == 1


@pytest.mark.parametrize("period", ["year", "year:20255", "month:2025-13", "days:abc", "all; DROP TABLE tracks", ""])
def test_nonsense_periods_are_refused_not_run(listened, period) -> None:
    response = listened.client.get("/api/stats/overview", params={"range": period})

    assert response.status_code == 422 and "period" in response.json()["detail"]


def test_an_empty_history_gives_an_empty_overview_not_an_error(web) -> None:
    result = web.client.get("/api/stats/overview").json()

    assert result["empty"] is True and result["totals"]["plays"] == 0
    assert web.client.get("/api/stats/years").json() == {"items": []}


# ------------------------------------------------------------------------------------------- reusing what was worked out


@pytest.fixture
def counted(monkeypatch):
    """Count how often the figures are really worked out."""
    from musictoolkit.history import stats

    real = stats.overview
    calls = []

    def counting(conn, spec="all", offset_minutes=0, limit=10, now=None):
        calls.append((spec, offset_minutes, limit))
        return real(conn, spec, offset_minutes, limit, now)

    monkeypatch.setattr(stats, "overview", counting)
    return calls


def test_a_period_is_worked_out_once_while_the_history_is_unchanged(listened, counted) -> None:
    first = listened.client.get("/api/stats/overview", params={"range": "year:2025"}).json()
    second = listened.client.get("/api/stats/overview", params={"range": "year:2025"}).json()

    assert first == second and len(counted) == 1


def test_another_period_time_zone_or_size_is_a_different_question(listened, counted) -> None:
    listened.client.get("/api/stats/overview", params={"range": "year:2025"})
    listened.client.get("/api/stats/overview", params={"range": "year:2024"})
    listened.client.get("/api/stats/overview", params={"range": "year:2025", "tz": 120})
    listened.client.get("/api/stats/overview", params={"range": "year:2025", "limit": 3})
    listened.client.get("/api/stats/overview", params={"range": "year:2025"})

    assert len(counted) == 4


def test_a_new_play_makes_the_figures_be_worked_out_again(listened, counted) -> None:
    before = listened.client.get("/api/stats/overview", params={"range": "year:2025"}).json()
    with listened.ctx.db() as conn:
        conn.execute("INSERT INTO play_history (source, played_at_epoch, ms_played, raw_artist_name, raw_track_name) VALUES ('future_scrobble', ?, 1000, 'New', 'Song')", (epoch(2025, 5, 5),))
        conn.commit()

    after = listened.client.get("/api/stats/overview", params={"range": "year:2025"}).json()

    assert len(counted) == 2 and after["totals"]["plays"] == before["totals"]["plays"] + 1


def test_removing_a_play_makes_the_figures_be_worked_out_again(listened, counted) -> None:
    listened.client.get("/api/stats/overview", params={"range": "year:2025"})
    with listened.ctx.db() as conn:
        conn.execute("DELETE FROM play_history WHERE id = (SELECT MIN(id) FROM play_history)")
        conn.commit()

    listened.client.get("/api/stats/overview", params={"range": "year:2025"})

    assert len(counted) == 2


def test_what_was_worked_out_is_not_kept_for_ever(listened, counted, monkeypatch) -> None:
    from musictoolkit.web.routers import stats as router

    clock = [1000.0]
    monkeypatch.setattr(router.time, "monotonic", lambda: clock[0])
    listened.client.get("/api/stats/overview", params={"range": "year:2025"})

    clock[0] += router.CACHE_SECONDS - 1
    listened.client.get("/api/stats/overview", params={"range": "year:2025"})
    clock[0] += 2
    listened.client.get("/api/stats/overview", params={"range": "year:2025"})

    assert len(counted) == 2


def test_the_memory_kept_for_figures_is_bounded(listened, counted, monkeypatch) -> None:
    from musictoolkit.web.routers import stats as router

    monkeypatch.setattr(router, "CACHE_ENTRIES", 3)
    for year in range(2015, 2023):
        listened.client.get("/api/stats/overview", params={"range": f"year:{year}"})

    assert len(listened.ctx.stats_cache) == 3


# ------------------------------------------------------------------------------------------- year in review


def test_a_year_in_review(listened) -> None:
    result = listened.client.get("/api/stats/review", params={"year": 2025}).json()

    assert result["year"] == 2025 and result["totals"]["plays"] == 4
    assert result["top_artist"]["name"] == "Aurora Vale" and result["top_artist"]["share"] == 75
    assert result["first_song"]["title"] == "Glacier"
    assert result["playlist"] == {"name": "Your Top Songs 2025", "track_ids": []}, "none of these plays is a song in the library"


def test_a_year_in_review_is_cut_in_the_viewers_time_zone(listened) -> None:
    result = listened.client.get("/api/stats/review", params={"year": 2025, "tz": 120}).json()

    assert result["totals"]["plays"] == 5 and result["first_song"]["title"] == "Drift"


def test_a_year_without_plays_has_no_review(listened) -> None:
    response = listened.client.get("/api/stats/review", params={"year": 2019})

    assert response.status_code == 404 and "2019" in response.json()["detail"]


@pytest.mark.parametrize("year", ["", "abc", "1969", "9999", "20255"])
def test_a_review_of_a_year_that_cannot_be_is_refused(listened, year) -> None:
    assert listened.client.get("/api/stats/review", params={"year": year}).status_code == 422


def test_years_the_calendar_cannot_hold_are_refused_by_the_overview_too(listened) -> None:
    assert listened.client.get("/api/stats/overview", params={"range": "year:9999"}).status_code == 422


@pytest.fixture
def reviewed(monkeypatch):
    """Count how often a review is really worked out."""
    from musictoolkit.history import review

    real = review.review
    calls = []

    def counting(conn, year, offset_minutes=0, now=None):
        calls.append((year, offset_minutes))
        return real(conn, year, offset_minutes, now)

    monkeypatch.setattr(review, "review", counting)
    return calls


def test_a_review_is_worked_out_once_while_the_history_is_unchanged(listened, reviewed) -> None:
    first = listened.client.get("/api/stats/review", params={"year": 2025}).json()
    second = listened.client.get("/api/stats/review", params={"year": 2025}).json()
    listened.client.get("/api/stats/review", params={"year": 2025, "tz": 120})
    listened.client.get("/api/stats/review", params={"year": 2019})
    listened.client.get("/api/stats/review", params={"year": 2019})

    assert first == second and reviewed == [(2025, 0), (2025, 120), (2019, 0)], "a year with no plays is remembered too"


def test_a_review_is_worked_out_again_after_a_new_play(listened, reviewed) -> None:
    listened.client.get("/api/stats/review", params={"year": 2025})
    with listened.ctx.db() as conn:
        conn.execute("INSERT INTO play_history (source, played_at_epoch, ms_played, raw_artist_name, raw_track_name) VALUES ('future_scrobble', ?, 1000, 'New', 'Song')", (epoch(2025, 5, 5),))
        conn.commit()

    assert listened.client.get("/api/stats/review", params={"year": 2025}).json()["totals"]["plays"] == 5
    assert len(reviewed) == 2


def test_a_review_is_not_kept_for_ever_and_the_memory_is_bounded(listened, reviewed, monkeypatch) -> None:
    from musictoolkit.web.routers import stats as router

    clock = [1000.0]
    monkeypatch.setattr(router.time, "monotonic", lambda: clock[0])
    listened.client.get("/api/stats/review", params={"year": 2025})
    clock[0] += router.CACHE_SECONDS - 1
    listened.client.get("/api/stats/review", params={"year": 2025})
    clock[0] += 2
    listened.client.get("/api/stats/review", params={"year": 2025})
    assert len(reviewed) == 2

    monkeypatch.setattr(router, "CACHE_ENTRIES", 3)
    for year in range(2010, 2016):
        listened.client.get("/api/stats/review", params={"year": year})
    assert len(listened.ctx.stats_cache) == 3


def test_the_playlist_songs_are_asked_again_even_from_a_kept_review(listened) -> None:
    with listened.ctx.db() as conn:
        song = conn.execute("INSERT INTO tracks (file_path, title, artist, album, is_missing) VALUES ('/m/g.mp3', 'Glacier', 'Aurora Vale', 'A', 0)").lastrowid
        conn.execute("UPDATE play_history SET track_id = ? WHERE raw_track_name = 'Glacier'", (song,))
        conn.commit()
    assert listened.client.get("/api/stats/review", params={"year": 2025}).json()["playlist"]["track_ids"] == [song]

    with listened.ctx.db() as conn:
        conn.execute("UPDATE tracks SET is_missing = 1 WHERE id = ?", (song,))
        conn.commit()

    assert listened.client.get("/api/stats/review", params={"year": 2025}).json()["playlist"]["track_ids"] == []

"""Better mixes by itself: when the app asks MusicBrainz on its own about the artists and songs that the mixes cannot place, when it does not, the waits after a run, and what is kept
of the last run for the page."""

from __future__ import annotations

import json
import threading
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from musictoolkit.config import load_config
from musictoolkit.ingest import mixfacts
from musictoolkit.integrations import musicbrainz_client
from musictoolkit.web import bettermixes_job
from musictoolkit.web.bettermixes_job import (
    BetterMixesSchedule,
    asked_before,
    enabled,
    last_run,
    remember,
    status,
    wait_until,
)
from musictoolkit.web.routers import bettermixes as router
from tests.conftest import build_web
from tests.test_web_bettermixes import Brain, add

NOON = datetime(2026, 12, 10, 12, 0, tzinfo=timezone.utc)


class Clock:
    """The time the schedule sees: it moves only when a test moves it."""

    def __init__(self, now: datetime = NOON) -> None:
        self.now = now

    def __call__(self) -> datetime:
        return self.now


@pytest.fixture
def brain(monkeypatch: pytest.MonkeyPatch) -> Brain:
    fake = Brain()
    monkeypatch.setattr(musicbrainz_client, "Lookup", lambda: fake)
    monkeypatch.setattr(musicbrainz_client, "configure", lambda *args: None)
    return fake


@pytest.fixture
def web(tmp_path: Path) -> SimpleNamespace:
    mixfacts.forget()
    app = build_web(tmp_path, tmp_path / "music")
    app.config.musicbrainz.contact = "someone@example.com"
    return app


def beats(web: SimpleNamespace, count: int = 3) -> None:
    """Songs of an artist that no genre places (MusicBrainz knows it: hip hop)."""
    for number in range(count):
        add(web, f"Beat {number}", "Beat Maker", year=1999)


def wait_for_jobs(web: SimpleNamespace) -> list:
    for job in web.ctx.jobs.list():
        web.ctx.jobs.wait(job.id, timeout=60)
    return web.ctx.jobs.list()


def kept(web: SimpleNamespace) -> dict | None:
    with web.ctx.db() as conn:
        return last_run(conn)


def keep(web: SimpleNamespace, **values) -> None:
    with web.ctx.db() as conn:
        remember(conn, **values)


def stamp(moment: datetime) -> str:
    return moment.isoformat(timespec="seconds")


# ============================================================================================================================== what is kept of a run


def test_nothing_is_kept_before_a_first_run(web: SimpleNamespace) -> None:
    assert kept(web) is None


def test_what_a_run_did_is_kept_and_read_back(web: SimpleNamespace) -> None:
    keep(web, started="2026-12-10T12:00:00+00:00", how="auto", finished="2026-12-10T12:03:00+00:00", outcome="done", result={"artists": 2, "placed": 1})

    assert kept(web) == {
        "started": "2026-12-10T12:00:00+00:00", "finished": "2026-12-10T12:03:00+00:00", "how": "auto", "outcome": "done", "result": {"artists": 2, "placed": 1},
    }


def test_rows_without_a_start_are_no_run(web: SimpleNamespace) -> None:
    keep(web, finished="2026-12-10T12:03:00+00:00", outcome="done")

    assert kept(web) is None


def test_a_run_that_has_not_ended_has_no_end_outcome_or_result(web: SimpleNamespace) -> None:
    keep(web, started="2026-12-10T12:00:00+00:00", how="manual", finished=None, outcome=None, result=None)

    assert kept(web) == {"started": "2026-12-10T12:00:00+00:00", "finished": None, "how": "manual", "outcome": None, "result": None}


def test_a_result_that_cannot_be_read_or_is_not_counts_is_left_out(web: SimpleNamespace) -> None:
    keep(web, started="2026-12-10T12:00:00+00:00")
    with web.ctx.db() as conn:
        conn.execute("INSERT OR REPLACE INTO kv (key, value) VALUES ('bettermixes.result', '{not json')")
        conn.commit()
    assert kept(web)["result"] is None
    keep(web, result=[1, 2])
    assert kept(web)["result"] is None
    assert kept(web)["how"] == "manual", "a run that does not say how it started was the person's"


def test_the_rows_are_kept_under_their_own_names(web: SimpleNamespace) -> None:
    keep(web, started="s", result={"songs": 1})

    with web.ctx.db() as conn:
        rows = dict(conn.execute("SELECT key, value FROM kv WHERE key LIKE 'bettermixes.%'").fetchall())
    assert rows == {"bettermixes.started": "s", "bettermixes.result": json.dumps({"songs": 1})}


# ============================================================================================================================== the waits after a run


@pytest.mark.parametrize(
    ("outcome", "wait"),
    [("done", timedelta(minutes=30)), (None, timedelta(minutes=30)), ("no answer", timedelta(hours=6)), ("failed", timedelta(hours=6)), ("stopped", timedelta(hours=24))],
)
def test_after_a_run_the_next_one_waits_by_how_it_ended(outcome: str | None, wait: timedelta) -> None:
    assert wait_until({"started": stamp(NOON - timedelta(hours=1)), "finished": stamp(NOON), "outcome": outcome}) == NOON + wait


def test_the_wait_counts_from_the_start_of_a_run_that_never_said_it_ended() -> None:
    assert wait_until({"started": stamp(NOON), "finished": None, "outcome": None}) == NOON + timedelta(minutes=30)


def test_there_is_no_wait_without_a_run_or_a_time_that_can_be_read() -> None:
    assert wait_until(None) is None
    assert wait_until({"started": None, "finished": None}) is None
    assert wait_until({"started": "yesterday", "finished": "today"}) is None


def test_a_time_without_a_zone_is_taken_as_utc() -> None:
    assert wait_until({"started": "2026-12-10T12:00:00", "finished": None}) == NOON + timedelta(minutes=30)


# ============================================================================================================================== may it ask


def test_it_has_been_asked_before_once_an_answer_or_a_run_is_kept(web: SimpleNamespace) -> None:
    with web.ctx.db() as conn:
        assert asked_before(conn) is False
        conn.execute("INSERT INTO artist_genres (artist_key, artist, status, tags, fetched_at) VALUES ('a', 'A', 'none', '[]', 'now')")
        assert asked_before(conn) is True
        conn.execute("DELETE FROM artist_genres")
        conn.execute("INSERT INTO song_years (artist_key, title_key, artist, title, status, recordings, fetched_at) VALUES ('a', 't', 'A', 'T', 'none', '[]', 'now')")
        assert asked_before(conn) is True
        conn.execute("DELETE FROM song_years")
        assert asked_before(conn) is False
        remember(conn, started="2026-12-10T12:00:00+00:00")
        assert asked_before(conn) is True


@pytest.mark.parametrize(("setting", "asked", "allowed"), [
    ("on", False, True), ("on", True, True), ("off", False, False), ("off", True, False), ("after_asking", False, False), ("after_asking", True, True),
])
def test_it_may_ask_when_it_is_on_or_once_the_person_asked_as_it_came(web: SimpleNamespace, setting: str, asked: bool, allowed: bool) -> None:
    web.config.app.better_mixes_auto = setting
    if asked:
        keep(web, started=stamp(NOON))

    with web.ctx.db() as conn:
        assert enabled(conn, web.config) is allowed


def test_as_it_comes_it_waits_for_the_person_to_ask_first() -> None:
    from musictoolkit.config import Config

    assert Config().app.better_mixes_auto == "after_asking"


# ============================================================================================================================== what the page is told


def test_the_status_says_the_setting_whether_it_may_ask_the_last_run_and_a_wait_only_while_it_lasts(web: SimpleNamespace) -> None:
    with web.ctx.db() as conn:
        assert status(conn, web.config, NOON) == {"setting": "after_asking", "asked": False, "on": False, "contact_set": True, "last": None, "next_after": None}
        remember(conn, started=stamp(NOON - timedelta(hours=2)), how="auto", finished=stamp(NOON - timedelta(hours=1)), outcome="stopped", result=None)
        now = status(conn, web.config, NOON)
        assert now["asked"] is True and now["on"] is True and now["last"]["outcome"] == "stopped"
        assert now["next_after"] == stamp(NOON + timedelta(hours=23))
        assert status(conn, web.config, NOON + timedelta(hours=23))["next_after"] is None, "a wait that is over is not said"
        web.config.musicbrainz.contact = "  "
        assert status(conn, web.config, NOON)["contact_set"] is False


def test_the_page_is_told_of_a_wait_only_while_it_lasts(web: SimpleNamespace) -> None:
    two_days_ago = datetime.now(timezone.utc) - timedelta(days=2)
    keep(web, started=stamp(two_days_ago), how="auto", finished=stamp(two_days_ago), outcome="stopped")
    assert web.client.get("/api/tools/mixes/info").json()["auto"]["next_after"] is None

    an_hour_ago = datetime.now(timezone.utc) - timedelta(hours=1)
    keep(web, finished=stamp(an_hour_ago))

    assert web.client.get("/api/tools/mixes/info").json()["auto"]["next_after"] == stamp(an_hour_ago + timedelta(hours=24))


def test_the_info_of_the_page_carries_the_status(web: SimpleNamespace) -> None:
    web.config.app.better_mixes_auto = "on"

    auto = web.client.get("/api/tools/mixes/info").json()["auto"]

    assert auto == {"setting": "on", "asked": False, "on": True, "contact_set": True, "last": None, "next_after": None}


@pytest.mark.parametrize("value", ["on", "off", "after_asking"])
def test_the_setting_takes_its_three_words(web: SimpleNamespace, value: str) -> None:
    response = web.client.put("/api/settings", json={"app": {"better_mixes_auto": value}})

    assert response.status_code == 200, response.text
    assert response.json()["app"]["better_mixes_auto"] == value == web.config.app.better_mixes_auto
    assert load_config(web.ctx.config_path).app.better_mixes_auto == value, "kept in the settings file"


@pytest.mark.parametrize("value", ["sometimes", "", True])
def test_the_setting_takes_nothing_else(web: SimpleNamespace, value: object) -> None:
    response = web.client.put("/api/settings", json={"app": {"better_mixes_auto": value}})

    assert response.status_code == 422, response.text
    assert web.config.app.better_mixes_auto == "after_asking"


# ============================================================================================================================== the schedule


def test_as_it_comes_it_does_not_ask_before_the_person_has(web: SimpleNamespace, brain: Brain) -> None:
    beats(web)

    assert BetterMixesSchedule(web.ctx, Clock()).tick() is False
    assert web.ctx.jobs.list() == [] and brain.asked == []


def test_once_the_person_has_asked_it_asks_by_itself_about_new_music(web: SimpleNamespace, brain: Brain) -> None:
    add(web, "Hush", "Quiet One", year=1999)
    response = web.client.post("/api/tools/mixes/ask")
    assert response.status_code == 200
    wait_for_jobs(web)
    assert kept(web)["how"] == "manual"
    beats(web)
    clock = Clock(datetime.now(timezone.utc) + timedelta(minutes=31))

    assert BetterMixesSchedule(web.ctx, clock).tick() is True

    jobs = wait_for_jobs(web)
    assert jobs[-1].title == "Asking MusicBrainz by itself about 1 artist and 0 songs"
    assert jobs[-1].kind == "mix-facts" and jobs[-1].status == "done"
    assert brain.asked == [("artist", "Quiet One"), ("artist", "Beat Maker")]
    last = kept(web)
    assert last["how"] == "auto" and last["outcome"] == "done"
    assert last["result"] == {"artists": 1, "placed": 1, "songs": 0, "dated": 0, "failed": 0, "stopped": ""}
    assert last["started"].endswith("+00:00") and last["finished"].endswith("+00:00"), "the times are kept in UTC"


def test_switched_on_it_asks_without_the_person_having_asked(web: SimpleNamespace, brain: Brain) -> None:
    web.config.app.better_mixes_auto = "on"
    beats(web)

    assert BetterMixesSchedule(web.ctx, Clock()).tick() is True

    wait_for_jobs(web)
    assert brain.asked == [("artist", "Beat Maker")]


def test_switched_off_it_never_asks_by_itself(web: SimpleNamespace, brain: Brain) -> None:
    web.config.app.better_mixes_auto = "off"
    keep(web, started=stamp(NOON - timedelta(days=2)), finished=stamp(NOON - timedelta(days=2)), outcome="done")
    beats(web)

    assert BetterMixesSchedule(web.ctx, Clock()).tick() is False
    assert web.ctx.jobs.list() == []


def test_without_a_contact_it_does_not_ask(web: SimpleNamespace, brain: Brain) -> None:
    web.config.app.better_mixes_auto = "on"
    web.config.musicbrainz.contact = " "
    beats(web)

    assert BetterMixesSchedule(web.ctx, Clock()).tick() is False
    assert web.ctx.jobs.list() == []


def test_with_nothing_to_ask_it_starts_nothing(web: SimpleNamespace, brain: Brain) -> None:
    web.config.app.better_mixes_auto = "on"
    add(web, "Rock Song", "Band", "Rock", 1995)

    assert BetterMixesSchedule(web.ctx, Clock()).tick() is False
    assert web.ctx.jobs.list() == []


@pytest.mark.parametrize(("kind", "lane"), [("enrich", "network"), ("mix-facts", "network"), ("fixall", "main"), ("scan", "main"), ("tags", "main")])
def test_it_does_not_start_while_musicbrainz_is_being_asked_or_the_library_is_being_written(web: SimpleNamespace, brain: Brain, kind: str, lane: str) -> None:
    web.config.app.better_mixes_auto = "on"
    beats(web)
    gate = threading.Event()
    busy = web.ctx.jobs.submit(kind, "busy", lambda handle: gate.wait(10) and None, lane=lane)
    schedule = BetterMixesSchedule(web.ctx, Clock())
    try:
        assert schedule.tick() is False
    finally:
        gate.set()
        web.ctx.jobs.wait(busy.id)

    assert schedule.tick() is True
    wait_for_jobs(web)


def test_a_job_of_another_lane_that_asks_nothing_does_not_hold_it_back(web: SimpleNamespace, brain: Brain) -> None:
    web.config.app.better_mixes_auto = "on"
    beats(web)
    gate = threading.Event()
    busy = web.ctx.jobs.submit("sync", "copying to a phone", lambda handle: gate.wait(10) and None, lane="device")
    try:
        assert BetterMixesSchedule(web.ctx, Clock()).tick() is True
    finally:
        gate.set()
        web.ctx.jobs.wait(busy.id)
    wait_for_jobs(web)


@pytest.mark.parametrize(("outcome", "too_soon", "late_enough"), [
    ("done", timedelta(minutes=29), timedelta(minutes=31)),
    ("no answer", timedelta(hours=5, minutes=59), timedelta(hours=6, minutes=1)),
    ("failed", timedelta(hours=5, minutes=59), timedelta(hours=6, minutes=1)),
    ("stopped", timedelta(hours=23, minutes=59), timedelta(hours=24, minutes=1)),
])
def test_after_a_run_it_waits_before_asking_again(web: SimpleNamespace, brain: Brain, outcome: str, too_soon: timedelta, late_enough: timedelta) -> None:
    web.config.app.better_mixes_auto = "on"
    keep(web, started=stamp(NOON - timedelta(minutes=5)), how="auto", finished=stamp(NOON), outcome=outcome)
    beats(web)
    clock = Clock(NOON + too_soon)
    schedule = BetterMixesSchedule(web.ctx, clock)

    assert schedule.tick() is False
    clock.now = NOON + late_enough
    assert schedule.tick() is True
    wait_for_jobs(web)


def test_while_a_run_goes_on_what_is_kept_says_it_has_not_ended_and_it_holds_up_no_tag_edit(web: SimpleNamespace, brain: Brain) -> None:
    web.config.app.better_mixes_auto = "on"
    keep(web, started=stamp(NOON - timedelta(minutes=5)), how="manual", finished=stamp(NOON), outcome="done", result={"artists": 5})
    beats(web)
    gate = threading.Event()
    brain.gate = gate
    try:
        assert BetterMixesSchedule(web.ctx, Clock(NOON + timedelta(hours=1))).tick() is True
        deadline = time.monotonic() + 10
        while not brain.asked and time.monotonic() < deadline:
            time.sleep(0.01)
        assert kept(web)["how"] == "auto"
        assert {key: kept(web)[key] for key in ("finished", "outcome", "result")} == {"finished": None, "outcome": None, "result": None}
        edit = web.ctx.jobs.submit("tags", "a tag edit", lambda handle: None)
        assert web.ctx.jobs.wait(edit.id, timeout=5).status == "done", "MusicBrainz is asked in a lane of its own"
    finally:
        gate.set()
    wait_for_jobs(web)


def test_a_run_that_musicbrainz_did_not_answer_is_kept_as_such(web: SimpleNamespace, brain: Brain) -> None:
    web.config.app.better_mixes_auto = "on"
    for name in ("One", "Two", "Three"):
        add(web, f"Song of {name}", f"Artist {name}", year=1999)
    brain.fail = ConnectionError("down")

    assert BetterMixesSchedule(web.ctx, Clock()).tick() is True

    wait_for_jobs(web)
    last = kept(web)
    assert last["outcome"] == "no answer" and last["how"] == "auto"
    assert last["result"]["failed"] == 3 and last["result"]["stopped"].startswith("MusicBrainz did not answer")


def test_a_run_that_breaks_is_kept_as_failed(web: SimpleNamespace, brain: Brain, monkeypatch: pytest.MonkeyPatch) -> None:
    web.config.app.better_mixes_auto = "on"
    beats(web)

    def broken(ctx, handle, todo, say=None):
        raise RuntimeError("the database went away")

    monkeypatch.setattr(router, "ask_for_mixes", broken)

    assert BetterMixesSchedule(web.ctx, Clock()).tick() is True

    jobs = wait_for_jobs(web)
    assert jobs[-1].status == "error"
    last = kept(web)
    assert last["outcome"] == "failed" and last["finished"] is not None and last["result"] is None


def test_a_run_the_person_stops_is_kept_as_stopped_with_what_was_answered(web: SimpleNamespace, brain: Brain) -> None:
    web.config.app.better_mixes_auto = "on"
    for name in ("One", "Two", "Three"):
        add(web, f"Song of {name}", f"Artist {name}", year=1999)
    gate = threading.Event()
    brain.gate = gate

    assert BetterMixesSchedule(web.ctx, Clock()).tick() is True
    job = web.ctx.jobs.list()[-1]
    deadline = time.monotonic() + 10
    while not brain.asked and time.monotonic() < deadline:
        time.sleep(0.01)
    web.ctx.jobs.cancel(job.id)
    gate.set()

    assert web.ctx.jobs.wait(job.id).status == "cancelled"
    last = kept(web)
    assert last["outcome"] == "stopped" and last["finished"] is not None
    assert len(brain.asked) == 1, "the answer that was on its way is kept, and no more is asked"


def test_a_run_queued_behind_another_asks_only_what_is_left_and_keeps_the_first_run(web: SimpleNamespace, brain: Brain) -> None:
    web.config.app.better_mixes_auto = "on"
    beats(web)
    gate = threading.Event()
    brain.gate = gate
    with web.ctx.db() as conn:
        todo = mixfacts.plan(conn)
    first = router.submit_ask(web.ctx, todo, how="manual")
    second = router.submit_ask(web.ctx, todo, how="auto")

    gate.set()

    assert web.ctx.jobs.wait(first.id).status == "done" and web.ctx.jobs.wait(second.id).status == "done"
    assert brain.asked == [("artist", "Beat Maker")], "asked once"
    assert second.result == {"artists": 0, "placed": 0, "songs": 0, "dated": 0, "failed": 0, "stopped": ""}
    last = kept(web)
    assert last["how"] == "manual" and last["result"]["artists"] == 1


def test_a_run_of_the_person_and_one_by_itself_say_which_they_are(web: SimpleNamespace, brain: Brain) -> None:
    beats(web)
    with web.ctx.db() as conn:
        todo = mixfacts.plan(conn)

    assert router.submit_ask(web.ctx, todo, how="manual").title == "Asking MusicBrainz about 1 artist and 0 songs"
    assert router.submit_ask(web.ctx, todo, how="auto").title == "Asking MusicBrainz by itself about 1 artist and 0 songs"
    wait_for_jobs(web)


def test_the_route_still_refuses_to_ask_twice_at_once(web: SimpleNamespace, brain: Brain) -> None:
    beats(web)
    gate = threading.Event()
    brain.gate = gate
    try:
        assert web.client.post("/api/tools/mixes/ask").status_code == 200
        second = web.client.post("/api/tools/mixes/ask")
        assert second.status_code == 409 and "already being asked" in second.text
    finally:
        gate.set()
        wait_for_jobs(web)


# ============================================================================================================================== the thread


def test_the_thread_looks_after_a_while_and_then_again_and_again(web: SimpleNamespace, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(bettermixes_job, "FIRST_LOOK_AFTER", 0.01)
    monkeypatch.setattr(bettermixes_job, "CHECK_EVERY", 0.01)
    looks: list[int] = []
    schedule = BetterMixesSchedule(web.ctx, Clock())
    monkeypatch.setattr(schedule, "tick", lambda: looks.append(1) or False)

    schedule.start()
    thread = schedule._thread
    try:
        deadline = time.monotonic() + 10
        while len(looks) < 3 and time.monotonic() < deadline:
            time.sleep(0.01)
        assert len(looks) >= 3
        schedule.start()
        assert schedule._thread is thread, "starting it again keeps the one thread"
    finally:
        schedule.stop()
    assert schedule._thread is None and thread is not None and not thread.is_alive()


def test_the_first_look_waits_for_its_time(web: SimpleNamespace, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(bettermixes_job, "FIRST_LOOK_AFTER", 30.0)
    monkeypatch.setattr(bettermixes_job, "CHECK_EVERY", 0.01)
    looks: list[int] = []
    schedule = BetterMixesSchedule(web.ctx, Clock())
    monkeypatch.setattr(schedule, "tick", lambda: looks.append(1) or False)

    schedule.start()
    try:
        time.sleep(0.3)
        assert looks == []
    finally:
        schedule.stop()


def test_after_the_first_look_the_next_waits_the_time_between_looks(web: SimpleNamespace, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(bettermixes_job, "FIRST_LOOK_AFTER", 0.01)
    monkeypatch.setattr(bettermixes_job, "CHECK_EVERY", 30.0)
    looks: list[int] = []
    schedule = BetterMixesSchedule(web.ctx, Clock())
    monkeypatch.setattr(schedule, "tick", lambda: looks.append(1) or False)

    schedule.start()
    try:
        deadline = time.monotonic() + 10
        while not looks and time.monotonic() < deadline:
            time.sleep(0.01)
        time.sleep(0.3)
        assert looks == [1]
    finally:
        schedule.stop()


def test_a_look_that_breaks_is_logged_and_the_thread_goes_on(web: SimpleNamespace, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture) -> None:
    monkeypatch.setattr(bettermixes_job, "FIRST_LOOK_AFTER", 0.01)
    monkeypatch.setattr(bettermixes_job, "CHECK_EVERY", 0.01)
    looks: list[int] = []

    def boom() -> bool:
        looks.append(1)
        raise RuntimeError("no")

    schedule = BetterMixesSchedule(web.ctx, Clock())
    monkeypatch.setattr(schedule, "tick", boom)
    with caplog.at_level("ERROR", logger="musictoolkit"):
        schedule.start()
        try:
            deadline = time.monotonic() + 10
            while len(looks) < 2 and time.monotonic() < deadline:
                time.sleep(0.01)
            assert len(looks) >= 2 and schedule._thread is not None and schedule._thread.is_alive()
        finally:
            schedule.stop()
    assert "Asking MusicBrainz by itself stumbled" in caplog.text


def test_the_first_look_waits_for_a_scan_at_launch_and_looks_are_minutes_apart() -> None:
    assert bettermixes_job.FIRST_LOOK_AFTER == 120.0 and bettermixes_job.CHECK_EVERY == 600.0


def test_the_app_starts_the_schedule_with_itself_and_stops_it_with_itself(tmp_path: Path) -> None:
    web = build_web(tmp_path, None)
    assert web.ctx.bettermixes._thread is None

    with TestClient(web.app):
        assert web.ctx.bettermixes._thread is not None and web.ctx.bettermixes._thread.is_alive()

    assert web.ctx.bettermixes._thread is None

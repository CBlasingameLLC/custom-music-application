"""Fix everything over HTTP: the look, what is refused, the steps run in order as one job, what each wrote and can be undone, a failure that does not stop the others, and a stop that does.

The order, the failures and the stops are tried with steps that do nothing but say they were run; each real step is tried on a library made for it."""

from __future__ import annotations

import threading
from pathlib import Path

import mutagen
import pytest

from musictoolkit.ingest import fixall, tagger
from musictoolkit.integrations import musicbrainz_client
from musictoolkit.web.routers import fixall as route
from musictoolkit.web.routers import fixalbums
from tests.conftest import build_web, make_track, scan
from tests.test_web_fillnames import build_library as names_library
from tests.test_web_fixalbums import finished, overlap  # noqa: F401  (a fixture: two fixes that write to one song)
from tests.test_web_fixalbums_titles import mixed, numbered  # noqa: F401  (fixtures: albums whose titles start with the number of the song)
from tests.test_web_years import Brain

URL = "/api/tools/fixall"
CONTACT = "me@example.com"


def look(web) -> dict:
    """Looks at the library; the answer is the job's result and the job id the look is held under."""
    response = web.client.post(f"{URL}/plan")
    result = finished(web, response)
    return {**result, "job_id": response.json()["job"]["id"]}


def run(web, steps: list[str], job_id: str | None = None):
    """Asks for the steps to be run on a fresh look; the response (the job, when it was started)."""
    return web.client.post(f"{URL}/start", json={"job_id": job_id or look(web)["job_id"], "steps": steps})


def done(web, steps: list[str]) -> dict:
    """Runs the steps on a fresh look and waits for the job: its result, the run."""
    return finished(web, run(web, steps))


def rows(found: dict) -> dict[str, dict]:
    return {row["key"]: row for row in found["steps"]}


def tags_of(path: Path) -> dict[str, str]:
    audio = mutagen.File(path, easy=True)
    if audio is None or audio.tags is None:
        return {}
    return {key: audio.tags[key][0] for key in audio.tags.keys()}


def contact(web, address: str = CONTACT) -> None:
    web.config.musicbrainz.contact = address


@pytest.fixture
def library(tmp_path: Path):
    """Nineteen songs: twelve that are tagged and filed Artist/Album, and seven that have no tags, which their names and folders say much of."""
    files = names_library(tmp_path / "music")
    web = build_web(tmp_path, tmp_path / "music")
    scan(web)
    return web, files


class Recorder:
    """Steps that do nothing but say that they were run, in what order, and what the job said of where it was."""

    def __init__(self, web, monkeypatch: pytest.MonkeyPatch) -> None:
        self.web = web
        self.calls: list[str] = []
        self.said: dict[str, tuple[int, int, str]] = {}
        for key in fixall.STEPS:
            monkeypatch.setitem(route.RUNNERS, key, self.step(key))

    def step(self, key: str):
        def runner(ctx, handle, where):
            self.calls.append(key)
            job = ctx.jobs.get(handle.id)
            self.said[key] = (job.done, job.total, job.message)
            return "done", {"key": key}, ""

        return runner

    def replace(self, monkeypatch: pytest.MonkeyPatch, key: str, runner) -> None:
        monkeypatch.setitem(route.RUNNERS, key, runner)


@pytest.fixture
def recorder(library, monkeypatch: pytest.MonkeyPatch) -> Recorder:
    return Recorder(library[0], monkeypatch)


def log(web, track: int, batch: str) -> None:
    with web.ctx.db() as conn:
        conn.execute("INSERT INTO tag_edits (batch_id, track_id, before_json, after_json, edited_at) VALUES (?, ?, '{}', '{}', '2026-12-01T00:00:00')", (batch, track))
        conn.commit()


# ============================================================================================================================== looking


def test_before_a_look_the_page_is_told_the_steps_and_that_there_is_no_look_and_no_last_run(library) -> None:
    web, _ = library

    info = web.client.get(f"{URL}/info").json()

    assert info == {
        "has_folders": True, "contact_set": False, "plan": None, "last": None,
        "steps": [
            {"key": "names", "title": "Names from file names", "network": False},
            {"key": "tags", "title": "Missing tags from MusicBrainz", "network": True},
            {"key": "songalbums", "title": "Albums of songs that have none, from MusicBrainz", "network": True},
            {"key": "albums", "title": "Albums and artists", "network": False},
            {"key": "years", "title": "Years from MusicBrainz", "network": True},
            {"key": "tracklists", "title": "What each album holds", "network": True},
        ],
    }


def test_the_page_is_told_whether_musicbrainz_can_be_asked(library) -> None:
    web, _ = library
    assert web.client.get(f"{URL}/info").json()["contact_set"] is False

    contact(web)

    assert web.client.get(f"{URL}/info").json()["contact_set"] is True


def test_a_look_says_what_each_step_would_do_to_the_library_as_it_is(library) -> None:
    web, _ = library

    found = look(web)

    assert found["songs"] == 19 and [row["key"] for row in found["steps"]] == list(fixall.STEPS)
    by = rows(found)
    assert (by["names"]["count"], by["names"]["songs"], by["names"]["guesses"], by["names"]["work"]) == (3, 7, 3, True)
    assert (by["tags"]["count"], by["tags"]["waiting"], by["tags"]["work"]) == (7, 0, True)
    assert (by["albums"]["count"], by["albums"]["work"]) == (0, False)
    assert (by["years"]["count"], by["years"]["work"]) == (0, False)
    assert (by["tracklists"]["count"], by["tracklists"]["work"]) == (3, True)


def test_without_the_contact_address_the_look_says_which_steps_cannot_be_run(library) -> None:
    web, _ = library

    by = rows(look(web))

    assert {key: row["available"] for key, row in by.items()} == {"names": True, "tags": False, "songalbums": False, "albums": True, "years": False, "tracklists": False}
    assert "contact email" in by["tags"]["why"]


def test_with_the_contact_address_every_step_can_be_run(library) -> None:
    web, _ = library
    contact(web)

    assert [row["available"] for row in look(web)["steps"]] == [True] * 6


def test_a_look_is_held_so_that_leaving_the_page_and_coming_back_does_not_lose_it(library) -> None:
    web, _ = library

    found = look(web)
    info = web.client.get(f"{URL}/info").json()

    assert info["plan"] == {"job_id": found["job_id"], "songs": 19, "steps": found["steps"], "pieces": found["pieces"]}


def test_the_songs_that_a_look_says_it_looked_at_are_all_the_songs_of_the_library_even_a_file_that_is_only_tags(tmp_path: Path) -> None:
    from tests.conftest import make_stub

    music = tmp_path / "music"
    names_library(music)
    make_stub(music / "Stubs", "01 - Hidden.mp3")
    web = build_web(tmp_path, music)
    scan(web)

    found = look(web)

    assert found["songs"] == 20 and rows(found)["names"]["songs"] == 7  # (a file with no audio in it is looked at, and is not written to by the names)


def test_a_look_is_a_job_of_its_own_kind_that_does_not_hold_up_what_writes(library) -> None:
    web, _ = library

    response = web.client.post(f"{URL}/plan")
    job = web.ctx.jobs.wait(response.json()["job"]["id"], timeout=60)

    assert job.kind == "fixall-plan" and job.status == "done" and job.title == "Looking at the library"
    assert [step["key"] for step in job.result["steps"]] == list(fixall.STEPS)


def test_a_look_needs_a_music_folder(tmp_path: Path) -> None:
    web = build_web(tmp_path, None)

    response = web.client.post(f"{URL}/plan")

    assert response.status_code == 409 and "music folder" in response.json()["detail"]
    assert web.client.get(f"{URL}/info").json()["has_folders"] is False


def test_a_look_changes_nothing(library) -> None:
    web, files = library
    before = {name: tags_of(path) for name, path in files.items()}

    look(web)

    assert {name: tags_of(path) for name, path in files.items()} == before
    with web.ctx.db() as conn:
        assert conn.execute("SELECT COUNT(*) FROM tag_edits").fetchone()[0] == 0


# ============================================================================================================================== what is refused


def test_nothing_is_run_without_a_look_that_it_is_run_from(library, recorder) -> None:
    web, _ = library

    response = web.client.post(f"{URL}/start", json={"job_id": "nope", "steps": ["names"]})

    assert response.status_code == 409 and "Look again" in response.json()["detail"] and recorder.calls == []


def test_a_look_that_another_look_has_taken_the_place_of_is_out_of_date(library, recorder) -> None:
    web, _ = library
    first = look(web)["job_id"]
    look(web)

    response = run(web, ["names"], job_id=first)

    assert response.status_code == 409 and recorder.calls == []


def test_a_look_can_be_run_from_once(library, recorder) -> None:
    web, _ = library
    job_id = look(web)["job_id"]
    finished(web, run(web, ["names"], job_id=job_id))

    again = run(web, ["names"], job_id=job_id)

    assert again.status_code == 409 and recorder.calls == ["names"]


def test_a_step_that_is_not_one_is_refused(library, recorder) -> None:
    web, _ = library

    response = run(web, ["names", "everything"])

    assert response.status_code == 422 and "names, tags, songalbums, albums, years, tracklists" in response.json()["detail"] and recorder.calls == []


def test_no_step_chosen_is_refused(library, recorder) -> None:
    web, _ = library

    response = run(web, [])

    assert response.status_code == 422 and "Choose the steps" in response.json()["detail"] and recorder.calls == []


@pytest.mark.parametrize("step", ["tags", "years", "tracklists"])
def test_a_step_that_asks_musicbrainz_needs_the_contact_address(library, recorder, step: str) -> None:
    web, _ = library

    response = run(web, ["names", step])

    assert response.status_code == 409 and "contact email" in response.json()["detail"] and recorder.calls == []


def test_the_steps_that_do_not_ask_musicbrainz_do_not_need_the_contact_address(library, recorder) -> None:
    web, _ = library

    done(web, ["names", "albums"])

    assert recorder.calls == ["names", "albums"]


@pytest.mark.parametrize("kind", ["tags", "organize", "organize-undo", "dedupe", "dedupe-restore", "dedupe-purge", "fixall", "enrich", "years", "tracklists", "song-albums", "mix-facts"])
def test_it_is_not_run_while_songs_are_being_written_or_looked_up(library, recorder, kind: str) -> None:
    web, _ = library
    contact(web)
    gate = threading.Event()
    job = web.ctx.jobs.submit(kind, "in the way", lambda handle: gate.wait(20) and None)
    try:
        response = run(web, ["names"])
    finally:
        gate.set()
        web.ctx.jobs.wait(job.id, timeout=30)

    assert response.status_code == 409 and "already being written" in response.json()["detail"] and recorder.calls == []


def test_a_job_that_only_reads_does_not_stop_it(library, recorder) -> None:
    web, _ = library
    gate = threading.Event()
    job = web.ctx.jobs.submit("albums-scan", "reading", lambda handle: gate.wait(20) and None, lane="analyze")
    try:
        result = done(web, ["names"])
    finally:
        gate.set()
        web.ctx.jobs.wait(job.id, timeout=30)

    assert [step["key"] for step in result["steps"]] == ["names"]


def test_the_other_tools_that_write_or_ask_are_refused_while_it_runs(library, monkeypatch: pytest.MonkeyPatch) -> None:
    web, _ = library
    contact(web)
    names_job = finished(web, web.client.post("/api/tools/names/scan"))
    assert names_job["fixes"] > 0
    names_id = web.ctx.previews["names"]["job_id"]
    gate, inside = threading.Event(), threading.Event()

    def waits(ctx, handle, where):
        inside.set()
        gate.wait(20)
        return "done", {}, ""

    monkeypatch.setitem(route.RUNNERS, "names", waits)
    started = run(web, ["names"])
    assert started.status_code == 200 and inside.wait(20)
    try:
        refused = {
            "names": web.client.post("/api/tools/names/apply", json={"job_id": names_id, "everything": True}),
            "enrich": web.client.post("/api/tools/enrich/start", json={}),
            "tracklists": web.client.post("/api/tools/tracklists/start", json={}),
            "fixall": run(web, ["names"]),
        }
    finally:
        gate.set()
        web.ctx.jobs.wait(started.json()["job"]["id"], timeout=30)

    assert {name: response.status_code for name, response in refused.items()} == {"names": 409, "enrich": 409, "tracklists": 409, "fixall": 409}


def test_the_lookup_of_the_years_of_fix_albums_is_refused_while_it_runs(years_library, monkeypatch: pytest.MonkeyPatch) -> None:
    web, _, _ = years_library
    found = finished(web, web.client.post("/api/tools/albums/scan"))
    assert found["years_to_ask"] == 1
    albums_id = web.ctx.previews["albums"]["job_id"]
    gate, inside = threading.Event(), threading.Event()

    def waits(ctx, handle, where):
        inside.set()
        gate.wait(20)
        return "done", {}, ""

    monkeypatch.setitem(route.RUNNERS, "names", waits)
    started = run(web, ["names"])
    assert started.status_code == 200 and inside.wait(20)
    try:
        refused = web.client.post("/api/tools/albums/years/ask", json={"job_id": albums_id})
    finally:
        gate.set()
        web.ctx.jobs.wait(started.json()["job"]["id"], timeout=30)

    assert refused.status_code == 409 and refused.json()["detail"] == "MusicBrainz is already being asked"


def test_fix_everything_is_a_job_that_writes_so_the_tools_that_write_wait_for_it() -> None:
    assert "fixall" in fixalbums.WRITING


# ============================================================================================================================== running, in order


def test_the_chosen_steps_run_in_the_order_in_which_each_helps_the_next_whatever_order_they_were_asked_in(library, recorder) -> None:
    web, _ = library
    contact(web)

    result = done(web, ["tracklists", "albums", "years", "names", "tags"])

    assert recorder.calls == ["names", "tags", "albums", "years", "tracklists"]
    assert [step["key"] for step in result["steps"]] == recorder.calls


def test_a_step_that_was_not_chosen_is_not_run(library, recorder) -> None:
    web, _ = library
    contact(web)

    result = done(web, ["albums", "tracklists"])

    assert recorder.calls == ["albums", "tracklists"] and [step["key"] for step in result["steps"]] == ["albums", "tracklists"]


def test_a_step_that_is_asked_for_twice_is_run_once(library, recorder) -> None:
    web, _ = library

    done(web, ["names", "names", "albums"])

    assert recorder.calls == ["names", "albums"]


def test_the_job_is_a_job_of_the_lane_that_writes_and_is_titled_by_the_steps(library, recorder) -> None:
    web, _ = library
    one = run(web, ["names"])
    web.ctx.jobs.wait(one.json()["job"]["id"], timeout=30)
    two = run(web, ["names", "albums"])
    job = web.ctx.jobs.wait(two.json()["job"]["id"], timeout=30)

    assert one.json()["job"]["title"] == "Fixing the library (1 step)" and two.json()["job"]["title"] == "Fixing the library (2 steps)"
    assert job.kind == "fixall" and job.status == "done"


def test_the_run_waits_in_the_lane_of_the_jobs_that_write_and_the_look_does_not(library, recorder) -> None:
    web, _ = library
    gate = threading.Event()
    other = web.ctx.jobs.submit("probe", "something else that writes", lambda handle: gate.wait(20) and None)  # (the lane that anything that writes the library is in)
    try:
        response = web.client.post(f"{URL}/plan")
        found = web.ctx.jobs.wait(response.json()["job"]["id"], timeout=15)  # (it is not held up: it only reads)
        started = run(web, ["names"], job_id=found.id)
        run_job = web.ctx.jobs.get(started.json()["job"]["id"])
        assert found.status == "done" and run_job.status == "queued" and recorder.calls == []
    finally:
        gate.set()
        web.ctx.jobs.wait(other.id, timeout=30)
    assert web.ctx.jobs.wait(run_job.id, timeout=30).status == "done" and recorder.calls == ["names"]


def test_the_job_says_which_step_it_is_in_and_counts_a_hundred_for_each(library, recorder) -> None:
    web, _ = library
    contact(web)

    done(web, ["names", "albums", "years"])

    assert recorder.said["names"] == (0, 300, "Step 1 of 3: Names from file names")
    assert recorder.said["albums"] == (100, 300, "Step 2 of 3: Albums and artists")
    assert recorder.said["years"] == (200, 300, "Step 3 of 3: Years from MusicBrainz")


def test_how_far_a_step_is_moves_the_bar_inside_its_hundred_and_says_what_it_is_doing(library, monkeypatch: pytest.MonkeyPatch) -> None:
    web, _ = library
    seen: list[tuple[int, int, str]] = []

    def asks(ctx, handle, where):
        job = ctx.jobs.get(handle.id)
        where.say(0, 4, "first (1 of 4)")
        seen.append((job.done, job.total, job.message))
        where.say(2, 4, "third (3 of 4)")
        seen.append((job.done, job.total, job.message))
        where.say(4, 4)  # (no message: what was said stays)
        seen.append((job.done, job.total, job.message))
        where.say(0, 0, "nothing to ask")  # (nothing to do is not a division by nothing)
        seen.append((job.done, job.total, job.message))
        return "done", {}, ""

    monkeypatch.setitem(route.RUNNERS, "names", lambda ctx, handle, where: ("done", {}, ""))
    monkeypatch.setitem(route.RUNNERS, "albums", asks)
    done(web, ["names", "albums"])

    assert seen == [
        (100, 200, "Step 2 of 2: Albums and artists · first (1 of 4)"),
        (150, 200, "Step 2 of 2: Albums and artists · third (3 of 4)"),
        (199, 200, "Step 2 of 2: Albums and artists · third (3 of 4)"),
        (100, 200, "Step 2 of 2: Albums and artists · nothing to ask"),
    ]


def test_a_song_count_says_how_many_of_how_many(library, monkeypatch: pytest.MonkeyPatch) -> None:
    web, _ = library
    seen: list[str] = []

    def writes(ctx, handle, where):
        where.songs(1, 1200)
        seen.append(ctx.jobs.get(handle.id).message)
        where.looked_up(3, 7)
        seen.append(ctx.jobs.get(handle.id).message)
        return "done", {}, ""

    monkeypatch.setitem(route.RUNNERS, "names", writes)
    done(web, ["names"])

    assert seen == ["Step 1 of 1: Names from file names · 1 of 1,200 songs", "Step 1 of 1: Names from file names · 3 of 7 songs looked up"]


def test_each_step_is_told_with_what_it_says_of_itself(library, monkeypatch: pytest.MonkeyPatch) -> None:
    web, _ = library
    monkeypatch.setitem(route.RUNNERS, "names", lambda ctx, handle, where: ("partial", {"edited": 3, "errors": 1}, "1 song could not be written to."))
    monkeypatch.setitem(route.RUNNERS, "albums", lambda ctx, handle, where: ("done", {"edited": 0}, ""))

    result = done(web, ["names", "albums"])

    names, albums = result["steps"]
    assert (names["key"], names["title"], names["status"], names["detail"], names["note"]) == ("names", "Names from file names", "partial", {"edited": 3, "errors": 1}, "1 song could not be written to.")
    assert (albums["key"], albums["status"], albums["detail"], albums["note"]) == ("albums", "done", {"edited": 0}, "")


def test_each_step_tells_the_songs_it_wrote_to_and_the_batches_that_undo_it_from_the_log(library, monkeypatch: pytest.MonkeyPatch) -> None:
    web, _ = library
    log(web, 1, "before")

    def writes(batch: str, tracks: list[int]):
        def runner(ctx, handle, where):
            for track in tracks:
                log(web, track, batch)
            return "done", {}, ""

        return runner

    monkeypatch.setitem(route.RUNNERS, "names", writes("n", [2, 3, 4]))
    monkeypatch.setitem(route.RUNNERS, "albums", writes("a", [3, 5]))
    monkeypatch.setitem(route.RUNNERS, "years", lambda ctx, handle, where: ("done", {}, ""))
    contact(web)

    result = done(web, ["names", "albums", "years"])

    assert [(step["key"], step["songs"], step["batches"]) for step in result["steps"]] == [("names", 3, ["n"]), ("albums", 2, ["a"]), ("years", 0, [])]


def test_the_run_says_when_it_began_and_ended_and_that_it_was_not_stopped(library, recorder) -> None:
    web, _ = library

    result = done(web, ["names"])

    assert result["started_at"] <= result["finished_at"] and result["cancelled"] is False and result["chosen"] == ["names"]


def test_the_look_is_used_up_by_the_run(library, recorder) -> None:
    web, _ = library
    job_id = look(web)["job_id"]
    assert web.client.get(f"{URL}/info").json()["plan"]["job_id"] == job_id

    finished(web, run(web, ["names"], job_id=job_id))

    assert web.client.get(f"{URL}/info").json()["plan"] is None


# ============================================================================================================================== failing and stopping


def test_a_step_that_fails_is_told_and_the_next_one_is_done(library, recorder, monkeypatch: pytest.MonkeyPatch) -> None:
    web, _ = library

    def breaks(ctx, handle, where):
        raise ValueError("the disk said no")

    recorder.replace(monkeypatch, "names", breaks)

    result = done(web, ["names", "albums"])

    names, albums = result["steps"]
    assert (names["status"], names["note"], names["songs"], names["batches"], names["detail"]) == ("failed", "ValueError: the disk said no", 0, [], {})
    assert albums["status"] == "done" and recorder.calls == ["albums"]
    assert result["cancelled"] is False


def test_a_step_that_fails_after_it_wrote_still_says_what_it_wrote(library, recorder, monkeypatch: pytest.MonkeyPatch) -> None:
    web, _ = library

    def breaks_late(ctx, handle, where):
        log(web, 4, "half")
        log(web, 5, "half")
        raise RuntimeError("the drive went away")

    recorder.replace(monkeypatch, "albums", breaks_late)
    contact(web)

    result = done(web, ["albums", "years"])

    albums = result["steps"][0]
    assert (albums["status"], albums["songs"], albums["batches"], albums["note"]) == ("failed", 2, ["half"], "RuntimeError: the drive went away")


def test_what_a_failed_step_wrote_is_not_told_of_the_step_after_it(library, recorder, monkeypatch: pytest.MonkeyPatch) -> None:
    web, _ = library

    def breaks_late(ctx, handle, where):
        log(web, 4, "half")
        raise RuntimeError("no")

    recorder.replace(monkeypatch, "names", breaks_late)

    result = done(web, ["names", "albums"])

    assert [(step["key"], step["songs"], step["batches"]) for step in result["steps"]] == [("names", 1, ["half"]), ("albums", 0, [])]


def test_the_error_of_a_step_is_in_the_log_of_the_job_for_whoever_looks(library, recorder, monkeypatch: pytest.MonkeyPatch) -> None:
    web, _ = library

    def breaks(ctx, handle, where):
        raise KeyError("the_secret_detail")

    recorder.replace(monkeypatch, "names", breaks)
    response = run(web, ["names"])
    job = web.ctx.jobs.wait(response.json()["job"]["id"], timeout=30)

    assert job.status == "done" and any("KeyError" in line and "the_secret_detail" in line for line in job.log)


def test_a_stop_in_a_step_ends_the_run_where_it_is_and_says_so(library, recorder, monkeypatch: pytest.MonkeyPatch) -> None:
    web, _ = library

    def stopped_inside(ctx, handle, where):
        log(web, 4, "partway")
        ctx.jobs.cancel(handle.id)
        handle.check()  # (what a step does between two songs)
        raise AssertionError("not reached")

    recorder.replace(monkeypatch, "albums", stopped_inside)
    contact(web)

    result = done(web, ["names", "albums", "years"])

    assert [(step["key"], step["status"]) for step in result["steps"]] == [("names", "done"), ("albums", "stopped")]
    stopped = result["steps"][1]
    assert (stopped["songs"], stopped["batches"], stopped["note"]) == (1, ["partway"], "Stopped here.")
    assert result["cancelled"] is True and recorder.calls == ["names"]


def test_a_stop_between_two_steps_is_noticed_before_the_next_one_begins(library, recorder, monkeypatch: pytest.MonkeyPatch) -> None:
    web, _ = library

    def asks_to_stop(ctx, handle, where):
        ctx.jobs.cancel(handle.id)
        return "done", {}, ""

    recorder.replace(monkeypatch, "names", asks_to_stop)
    contact(web)

    result = done(web, ["names", "albums", "years"])

    assert [(step["key"], step["status"], step["note"]) for step in result["steps"]] == [("names", "done", ""), ("albums", "stopped", "Stopped here.")]
    assert result["cancelled"] is True and recorder.calls == []


def test_a_stopped_run_is_a_job_that_is_done_so_that_what_it_wrote_is_not_lost(library, recorder, monkeypatch: pytest.MonkeyPatch) -> None:
    web, _ = library

    def stopped(ctx, handle, where):
        ctx.jobs.cancel(handle.id)
        handle.check()

    recorder.replace(monkeypatch, "names", stopped)
    response = run(web, ["names"])
    job = web.ctx.jobs.wait(response.json()["job"]["id"], timeout=30)

    assert job.status == "done" and job.result["cancelled"] is True


def test_a_run_that_was_stopped_is_the_last_run_and_says_so(library, recorder, monkeypatch: pytest.MonkeyPatch) -> None:
    web, _ = library

    def stopped(ctx, handle, where):
        ctx.jobs.cancel(handle.id)
        handle.check()

    recorder.replace(monkeypatch, "names", stopped)
    done(web, ["names", "albums"])

    last = web.client.get(f"{URL}/info").json()["last"]

    assert last["cancelled"] is True and last["finished_at"] and [step["status"] for step in last["steps"]] == ["stopped"]


# ============================================================================================================================== what is kept


def test_the_run_is_kept_after_every_step_so_that_a_restart_in_the_middle_loses_nothing(library, recorder, monkeypatch: pytest.MonkeyPatch) -> None:
    web, _ = library
    seen: list[dict] = []

    def looks_back(ctx, handle, where):
        with ctx.db() as conn:
            seen.append(fixall.recall(conn))
        return "done", {}, ""

    recorder.replace(monkeypatch, "albums", looks_back)

    done(web, ["names", "albums"])

    assert [step["key"] for step in seen[0]["steps"]] == ["names"] and seen[0]["finished_at"] is None and seen[0]["chosen"] == ["names", "albums"]
    assert [step["key"] for step in web.client.get(f"{URL}/info").json()["last"]["steps"]] == ["names", "albums"]


def test_the_last_run_tells_what_can_still_be_undone_and_the_next_run_takes_its_place(library, recorder, monkeypatch: pytest.MonkeyPatch) -> None:
    web, _ = library
    log(web, 3, "b1")
    log(web, 4, "b1")

    def writes(ctx, handle, where):
        log(web, 5, "b2")
        return "done", {}, ""

    recorder.replace(monkeypatch, "names", writes)
    done(web, ["names"])
    first = web.client.get(f"{URL}/info").json()["last"]

    assert first["steps"][0]["batches"] == [{"batch_id": "b2", "tracks": 1}]

    done(web, ["albums"])
    second = web.client.get(f"{URL}/info").json()["last"]

    assert [step["key"] for step in second["steps"]] == ["albums"]


# ============================================================================================================================== the names step


def test_the_names_step_fills_in_what_the_names_say_for_sure_and_leaves_the_guesses_to_the_tool_that_lists_them(library) -> None:
    web, files = library
    before = {name: tags_of(path) for name, path in files.items()}

    result = done(web, ["names"])

    (step,) = result["steps"]
    assert (step["status"], step["songs"], len(step["batches"]), step["note"]) == ("done", 7, 1, "")
    assert step["detail"] == {"edited": 7, "unchanged": 0, "errors": 0, "folders": 3, "guesses": 3}
    changed = {name: tags_of(path) for name, path in files.items() if tags_of(path) != before[name]}
    assert changed == {  # (the artist of the three songs of The Wall is a guess, from a folder: it is not written)
        "In the Flesh": {"album": "The Wall", "title": "In the Flesh", "tracknumber": "1"},
        "The Thin Ice": {"album": "The Wall", "title": "The Thin Ice", "tracknumber": "2"},
        "Another Brick in the Wall": {"album": "The Wall", "title": "Another Brick in the Wall", "tracknumber": "3"},
        "Queen - Bohemian Rhapsody": {"album": "Mix", "title": "Bohemian Rhapsody"},
        "Aurora Vale - Tune 9": {"album": "Mix", "title": "Tune 9", "artist": "Aurora Vale"},
        "Some Unknown - Thing": {"album": "Mix", "title": "Thing"},
        "Track 01": {"album": "Tape 1"},
    }


def test_the_songs_that_have_their_tags_are_not_touched_by_the_names_step(library) -> None:
    web, files = library
    tagged = {name: tags_of(path) for name, path in files.items() if tags_of(path)}
    assert len(tagged) == 12

    done(web, ["names"])

    assert all(tags_of(files[name]) == before for name, before in tagged.items())


def test_what_the_names_step_wrote_is_one_batch_that_the_undo_of_tags_takes_back(library) -> None:
    web, files = library
    (step,) = done(web, ["names"])["steps"]
    batch = step["batches"][0]

    undone = finished(web, web.client.post("/api/tags/undo", json={"batch_id": batch}))

    assert undone["edited"] == 7 and tags_of(files["In the Flesh"]) == {} and tags_of(files["Track 01"]) == {}
    assert web.client.get(f"{URL}/info").json()["last"]["steps"][0]["batches"] == []  # (what was undone is not a batch that can be undone)


def test_the_last_run_tells_the_batch_and_how_many_songs_it_holds(library) -> None:
    web, _ = library
    (step,) = done(web, ["names"])["steps"]

    last = web.client.get(f"{URL}/info").json()["last"]

    assert last["steps"][0]["batches"] == [{"batch_id": step["batches"][0], "tracks": 7}]
    assert [item["batch_id"] for item in web.client.get("/api/tags/batches").json()["items"]] == [step["batches"][0]]


def test_when_the_names_have_been_written_a_second_run_has_nothing_to_write(library) -> None:
    web, _ = library
    done(web, ["names"])

    (step,) = done(web, ["names"])["steps"]

    assert (step["status"], step["songs"], step["batches"], step["detail"]["edited"], step["detail"]["folders"]) == ("done", 0, [], 0, 0)


def test_a_song_that_could_not_be_written_to_is_told_with_the_first_of_them_and_the_step_is_partial(library, monkeypatch: pytest.MonkeyPatch) -> None:
    web, _ = library
    from musictoolkit.ingest import tagwrite

    real = tagwrite.apply_changes

    def refuses(path, changes):
        if path.name in ("02 - The Thin Ice.mp3", "03 - Another Brick in the Wall.mp3"):
            raise tagwrite.TagWriteError("the file is read only")
        return real(path, changes)

    monkeypatch.setattr(tagwrite, "apply_changes", refuses)

    (step,) = done(web, ["names"])["steps"]

    assert (step["status"], step["songs"], step["detail"]["edited"], step["detail"]["errors"]) == ("partial", 5, 5, 2)
    assert step["note"] == "2 songs could not be written to. For example 02 - The Thin Ice.mp3: the file is read only"  # (the first of them, in the order they were written)


def test_a_song_that_was_not_in_the_library_any_more_is_told_as_a_song_when_it_has_no_title() -> None:
    from musictoolkit.ingest import tagedit

    result = tagedit.EditResult(batch_id="x", errors=[{"track_id": 7, "title": "", "error": "Not in the library any more"}, {"track_id": 8, "title": "Late", "error": "other"}])

    assert route._complaint(result) == "2 songs could not be written to. For example a song: Not in the library any more"
    assert route._complaint(tagedit.EditResult(batch_id="y")) == ""


def test_a_song_that_two_folders_of_names_write_to_is_written_once_by_the_names_step(library, monkeypatch: pytest.MonkeyPatch) -> None:
    web, files = library
    from musictoolkit.ingest import namefill

    real = namefill.analyze

    def with_a_second_fix_for_a_song(songs, roots):
        report = real(songs, roots)
        song_id, _ = next(fix for fix in report.fixes if fix.kind == "titles").edits[0]
        report.fixes.append(namefill.Fix(key="more", folder="More", path="/more", kind="details", songs=1, counts={}, rows=[], edits=[(song_id, {"album": "Other Album"})]))
        return report

    monkeypatch.setattr(namefill, "analyze", with_a_second_fix_for_a_song)

    (step,) = done(web, ["names"])["steps"]

    assert (step["songs"], step["detail"]["edited"], step["detail"]["unchanged"]) == (7, 7, 0)  # (seven songs, one of them written to by two fixes: still seven writes and one batch)
    with web.ctx.db() as conn:
        assert conn.execute("SELECT COUNT(*) FROM tag_edits WHERE batch_id = ?", (step["batches"][0],)).fetchone()[0] == 7


# ============================================================================================================================== the tags step


@pytest.fixture
def sparse(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """Five songs: two that MusicBrainz knows for sure, one that it is not sure of, one it does not know, and one that has all its tags. It is told who is asking."""
    from tests.test_web_enrich import RECORDINGS

    root = tmp_path / "music"
    files = {
        "Glacier": make_track(root, "01 - Glacier.mp3"),
        "Some Song": make_track(root, "Artist Name - Some Song.mp3"),
        "mystery": make_track(root, "mystery.mp3"),
        "Has Title": make_track(root, "has_title.mp3", title="Has Title", artist="Known Artist"),
        "Whole": make_track(root, "complete.mp3", title="Whole", artist="A", album="B"),
    }
    web = build_web(tmp_path, root)
    contact(web)
    scan(web)
    monkeypatch.setattr(tagger.musicbrainz_client, "best_match", lambda artist, title: RECORDINGS.get(title))
    monkeypatch.setattr(musicbrainz_client, "configure", lambda *args: None)
    return web, files


def test_the_tags_step_looks_up_the_songs_and_writes_the_matches_that_are_ninety_percent_sure(sparse) -> None:
    web, files = sparse

    (step,) = done(web, ["tags"])["steps"]

    assert (step["status"], step["songs"], len(step["batches"]), step["note"]) == ("done", 2, 1, "")
    assert step["detail"] == {"edited": 2, "unchanged": 0, "errors": 0, "matches": 3, "no_match": 1, "lookup_errors": 0, "left": 1}
    assert tags_of(files["Glacier"]) == {"album": "Northern Lights", "title": "Glacier", "artist": "Aurora Vale"}
    assert tags_of(files["Has Title"]) == {"album": "Found Album", "title": "Has Title", "artist": "Known Artist"}


def test_the_matches_that_are_less_sure_and_the_songs_it_does_not_know_are_left_alone_for_a_person(sparse) -> None:
    web, files = sparse

    done(web, ["tags"])

    assert tags_of(files["Some Song"]) == {} and tags_of(files["mystery"]) == {}
    assert tags_of(files["Whole"]) == {"album": "B", "title": "Whole", "artist": "A"}
    summary = web.client.get("/api/tools/enrich/summary").json()
    assert (summary["pending"], summary["applied"], summary["no_match"]) == (1, 2, 1)  # (the one that is less sure waits in Fix missing tags)


def test_the_look_counts_the_songs_to_look_up_and_the_good_matches_that_already_wait(sparse) -> None:
    web, _ = sparse
    assert rows(look(web))["tags"]["count"] == 4 and rows(look(web))["tags"]["waiting"] == 0
    finished(web, web.client.post("/api/tools/enrich/start", json={}))  # (looked up in Fix missing tags, and not written)

    row = rows(look(web))["tags"]

    assert (row["count"], row["waiting"], row["work"], row["questions"]) == (0, 2, True, 0)


def test_the_tags_step_writes_the_good_matches_that_were_waiting_without_asking_musicbrainz_again(sparse, monkeypatch: pytest.MonkeyPatch) -> None:
    web, files = sparse
    finished(web, web.client.post("/api/tools/enrich/start", json={}))
    asked: list[str] = []
    monkeypatch.setattr(tagger.musicbrainz_client, "best_match", lambda artist, title: asked.append(title))

    (step,) = done(web, ["tags"])["steps"]

    assert asked == [] and (step["songs"], step["detail"]["edited"], step["detail"]["matches"]) == (2, 2, 0)
    assert tags_of(files["Glacier"])["album"] == "Northern Lights"


def test_a_song_that_musicbrainz_did_not_answer_for_is_told_and_the_step_is_partial(sparse, monkeypatch: pytest.MonkeyPatch) -> None:
    web, files = sparse

    def answers_for_some(artist: str, title: str):
        if title == "Some Song":
            raise TimeoutError("slow")
        from tests.test_web_enrich import RECORDINGS

        return RECORDINGS.get(title)

    monkeypatch.setattr(tagger.musicbrainz_client, "best_match", answers_for_some)

    (step,) = done(web, ["tags"])["steps"]

    assert (step["status"], step["detail"]["lookup_errors"], step["detail"]["edited"]) == ("partial", 1, 2)
    assert step["note"] == "1 song could not be looked up (MusicBrainz did not answer)."


def test_the_tags_step_tells_musicbrainz_who_is_asking(sparse, monkeypatch: pytest.MonkeyPatch) -> None:
    web, _ = sparse
    told: list[tuple] = []
    monkeypatch.setattr(musicbrainz_client, "configure", lambda *args: told.append(args))
    contact(web, "  someone@example.com  ")

    done(web, ["tags"])

    assert told == [(web.config.musicbrainz.app_name, web.config.musicbrainz.app_version, "someone@example.com")]


# ============================================================================================================================== the albums step


@pytest.fixture
def albums_library(tmp_path: Path):
    """Twelve albums of 24 songs: Kanye West's whose guests split it, The Wall in two discs, a compilation, and a single that the listening history can name."""
    from tests.test_albumfix_library import build_library
    from tests.test_web_fixalbums import HISTORY

    files = build_library(tmp_path / "music")
    web = build_web(tmp_path, tmp_path / "music")
    scan(web)
    with web.ctx.db() as conn:
        conn.execute(HISTORY)
        conn.commit()
    return web, files


def test_the_albums_step_makes_the_albums_whole_as_fix_albums_would_and_leaves_what_the_history_suggests(albums_library) -> None:
    web, files = albums_library
    seen = finished(web, web.client.post("/api/tools/albums/scan"))
    assert (seen["kinds"]["names"], seen["named_songs"], seen["edited_songs"]) == (1, 1, 11)  # (what Fix albums would write: eleven songs, one of them named from the history)
    before = {name: tags_of(path) for name, path in files.items()}

    (step,) = done(web, ["albums"])["steps"]

    assert (step["status"], step["songs"], len(step["batches"])) == ("done", 10, 1)
    assert step["detail"] == {"edited": 10, "unchanged": 0, "errors": 0, "kinds": {"artists": 0, "join": 2, "compilation": 1, "years": 0}, "left": 0}
    assert tags_of(files["Life Sentence"]) == before["Life Sentence"]
    assert tags_of(files["Gold Digger"])["albumartist"] == "Kanye West" and tags_of(files["Song A"])["albumartist"] == "Various Artists"
    assert tags_of(files["Hey You"])["album"] == "The Wall" and tags_of(files["Hey You"])["discnumber"] == "2"


def test_the_look_counts_what_the_albums_step_would_write_and_not_the_albums_the_history_suggests(albums_library) -> None:
    web, _ = albums_library

    row = rows(look(web))["albums"]

    assert (row["count"], row["songs"], row["left"], row["kinds"]) == (3, 10, 0, {"artists": 0, "join": 2, "compilation": 1, "years": 0})


def test_what_the_albums_step_wrote_is_one_batch_that_takes_all_of_it_back(albums_library) -> None:
    web, files = albums_library
    before = {name: tags_of(path) for name, path in files.items()}
    (step,) = done(web, ["albums"])["steps"]

    finished(web, web.client.post("/api/tags/undo", json={"batch_id": step["batches"][0]}))

    assert {name: tags_of(path) for name, path in files.items()} == before


def test_a_song_that_two_album_fixes_write_to_is_written_once_by_the_albums_step(overlap) -> None:
    web, files = overlap

    (step,) = done(web, ["albums"])["steps"]

    assert (step["status"], step["songs"], step["detail"]["edited"], step["detail"]["unchanged"]) == ("done", 1, 1, 0)
    assert step["detail"]["kinds"] == {"artists": 1, "join": 1, "compilation": 0, "years": 0}
    assert {key: tags_of(files["Would?"])[key] for key in ("artist", "album")} == {"artist": "Alice In Chains", "album": "Dirt"}
    with web.ctx.db() as conn:
        assert conn.execute("SELECT COUNT(*) FROM tag_edits WHERE batch_id = ?", (step["batches"][0],)).fetchone()[0] == 1  # (one record to undo, with both changes)


def test_an_album_that_only_the_listening_history_suggests_is_not_written_by_the_albums_step(albums_library, monkeypatch: pytest.MonkeyPatch) -> None:
    web, files = albums_library
    from musictoolkit.ingest import albumfix

    with web.ctx.db() as conn:
        song = conn.execute("SELECT id FROM tracks WHERE title = 'Life Sentence'").fetchone()["id"]
    real = albumfix.analyze

    def with_a_name_from_the_history(*args, **kwargs):
        report = real(*args, **kwargs)
        report.fixes.append(
            albumfix.Fix(
                key="named", album="Give Me Convenience or Give Me Death", artist="", kind="names", songs=1, changed=1, artist_set=0, album_set=1, disc_set=0, named=1, sources=[], folders=[], rows=[],
                edits=[(song, {"album": "Give Me Convenience or Give Me Death"})],
            )
        )
        return report

    monkeypatch.setattr(albumfix, "analyze", with_a_name_from_the_history)
    before = tags_of(files["Life Sentence"])

    (step,) = done(web, ["albums"])["steps"]

    assert tags_of(files["Life Sentence"]) == before and step["songs"] == 10 and step["detail"]["kinds"] == {"artists": 0, "join": 2, "compilation": 1, "years": 0}


def test_when_the_albums_are_whole_a_second_run_has_nothing_to_write(albums_library) -> None:
    web, _ = albums_library
    done(web, ["albums"])

    (step,) = done(web, ["albums"])["steps"]

    assert (step["songs"], step["batches"], step["detail"]["edited"], step["detail"]["kinds"]) == (0, [], 0, {"artists": 0, "join": 0, "compilation": 0, "years": 0})


def test_the_look_counts_the_songs_whose_title_starts_with_their_number_and_does_not_count_them_among_the_albums_the_step_writes(numbered) -> None:
    web, _ = numbered

    row = rows(look(web))["albums"]

    assert (row["count"], row["songs"], row["left"], row["titles"]) == (0, 0, 0, 6)  # (six songs for Fix albums to show: the step has nothing to write)
    assert row["kinds"] == {"artists": 0, "join": 0, "compilation": 0, "years": 0}


def test_the_albums_step_leaves_a_title_that_starts_with_the_number_of_the_song_as_it_is(numbered) -> None:
    web, files = numbered
    before = {title: tags_of(path) for title, path in files.items()}

    (step,) = done(web, ["albums"])["steps"]

    assert (step["status"], step["songs"], step["batches"], step["detail"]["edited"]) == ("done", 0, [], 0)
    assert step["detail"]["kinds"] == {"artists": 0, "join": 0, "compilation": 0, "years": 0}
    assert {title: tags_of(path) for title, path in files.items()} == before
    assert rows(look(web))["albums"]["titles"] == 6  # (still there, for Fix albums)
    assert finished(web, web.client.post("/api/tools/albums/scan"))["kinds"]["titles"] == 3


def test_the_albums_step_joins_an_album_that_has_numbered_titles_and_writes_no_title_to_its_songs(mixed) -> None:
    web, files = mixed
    row = rows(look(web))["albums"]
    assert (row["count"], row["songs"], row["titles"], row["kinds"]["join"]) == (1, 2, 2, 1)  # (the songs of the guests are written to: the two songs of the titles are counted apart, and one is in both)

    (step,) = done(web, ["albums"])["steps"]

    assert (step["status"], step["songs"], step["detail"]["edited"], step["detail"]["kinds"]["join"]) == ("done", 2, 2, 1)
    heard = tags_of(files["02 - Heard 'Em Say"])
    assert (heard["albumartist"], heard["title"]) == ("Kanye West", "02 - Heard 'Em Say")
    assert tags_of(files["01 - Wake Up Mr. West"])["title"] == "01 - Wake Up Mr. West"
    with web.ctx.db() as conn:
        assert conn.execute("SELECT COUNT(*) FROM tag_edits WHERE batch_id = ?", (step["batches"][0],)).fetchone()[0] == 2
    after = rows(look(web))["albums"]
    assert (after["count"], after["songs"], after["titles"]) == (0, 0, 2)


# ============================================================================================================================== the years step


@pytest.fixture
def years_library(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """Dirt, three songs with the year of the epoch (nothing in them says what year it is), and Facelift, two songs with 1990 and a third with 1970 (the other two say it). MusicBrainz knows both."""
    music = tmp_path / "music"
    files = {}
    for album, folder, dates in (("Dirt", "d", ["1970", "1970-01-01", "1970"]), ("Facelift", "f", ["1990", "1990", "1970"])):
        for number, date in enumerate(dates, start=1):
            files[f"{album} {number}"] = make_track(music / folder, f"{number:02d}.mp3", title=f"{album} {number}", artist="Alice In Chains", albumartist="Alice In Chains", album=album, tracknumber=number, date=date)
    web = build_web(tmp_path, music)
    contact(web)
    scan(web)
    fake = Brain()
    monkeypatch.setattr(musicbrainz_client, "Lookup", lambda: fake)
    monkeypatch.setattr(musicbrainz_client, "configure", lambda *args: fake.configured.append(args))
    return web, files, fake


def date_of(path: Path) -> str:
    return tags_of(path).get("date", "")


def test_the_years_step_asks_musicbrainz_only_about_the_album_that_nothing_else_can_give_a_year_and_writes_what_it_says(years_library) -> None:
    web, files, brain = years_library

    result = done(web, ["albums", "years"])

    albums, years = result["steps"]
    assert (albums["status"], albums["songs"], albums["detail"]["kinds"]["years"], albums["detail"]["left"]) == ("done", 1, 1, 1)  # (Facelift has it from its own songs; Dirt is left for MusicBrainz)
    assert (years["status"], years["songs"], len(years["batches"]), years["note"]) == ("done", 3, 1, "")
    assert (years["detail"]["asked"], years["detail"]["found"], years["detail"]["none"], years["detail"]["failed"], years["detail"]["albums"], years["detail"]["edited"]) == (1, 1, 0, 0, 1, 3)
    assert len(brain.asked) == 1 and '"Dirt"' in brain.asked[0]
    assert [date_of(files[f"Dirt {n}"]) for n in (1, 2, 3)] == ["1992", "1992", "1992"]
    assert date_of(files["Facelift 3"]) == "1990"


def test_the_look_counts_the_albums_that_musicbrainz_would_be_asked_about(years_library) -> None:
    web, _, _ = years_library

    row = rows(look(web))["years"]

    assert (row["count"], row["questions"], row["minutes"], row["work"]) == (1, 1, 1, True)
    assert rows(look(web))["albums"]["kinds"]["years"] == 1


def test_what_musicbrainz_said_is_kept_so_the_next_run_does_not_ask_again(years_library) -> None:
    web, _, brain = years_library
    done(web, ["albums", "years"])
    asked = len(brain.asked)

    (years,) = done(web, ["years"])["steps"]

    assert len(brain.asked) == asked and (years["detail"]["asked"], years["songs"], years["batches"]) == (0, 0, [])
    assert rows(look(web))["years"]["count"] == 0


def test_the_look_does_not_ask_again_about_an_album_that_musicbrainz_gave_a_year_and_counts_the_year_as_one_to_write(years_library) -> None:
    web, files, _ = years_library
    _, years = done(web, ["albums", "years"])["steps"]
    finished(web, web.client.post("/api/tags/undo", json={"batch_id": years["batches"][0]}))  # (the songs of Dirt say 1970 again, and MusicBrainz said 1992 before)

    by = rows(look(web))

    assert (by["years"]["count"], by["years"]["work"]) == (0, False)
    assert (by["albums"]["kinds"]["years"], by["albums"]["songs"], by["albums"]["work"]) == (1, 3, True)


def test_the_years_step_writes_in_a_batch_of_its_own_that_takes_only_its_years_back(years_library) -> None:
    web, files, _ = years_library
    albums, years = done(web, ["albums", "years"])["steps"]
    assert albums["batches"] != years["batches"] and len(years["batches"]) == 1

    finished(web, web.client.post("/api/tags/undo", json={"batch_id": years["batches"][0]}))

    assert [date_of(files[f"Dirt {n}"]) for n in (1, 2, 3)] == ["1970", "1970-01-01", "1970"] and date_of(files["Facelift 3"]) == "1990"


def test_an_album_that_musicbrainz_did_not_answer_for_is_told_and_the_step_is_partial(years_library) -> None:
    web, files, brain = years_library
    brain.fail = TimeoutError("slow")

    (years,) = done(web, ["years"])["steps"]

    assert (years["status"], years["note"]) == ("partial", "MusicBrainz did not answer for 1 album.")
    assert (years["detail"]["asked"], years["detail"]["failed"], years["detail"]["stopped"]) == (0, 1, "")
    assert date_of(files["Dirt 1"]) == "1970" and (years["songs"], date_of(files["Facelift 3"])) == (1, "1990")  # (what the songs of Facelift say is written, as it is by the albums step)


def test_when_musicbrainz_stops_answering_the_years_step_stops_asking_and_says_so(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    music = tmp_path / "music"
    for album in ("One", "Two", "Three", "Four"):
        for number in (1, 2):
            make_track(music / album, f"{number:02d}.mp3", title=f"{album} {number}", artist="A", albumartist="A", album=album, tracknumber=number, date="1970")
    web = build_web(tmp_path, music)
    contact(web)
    scan(web)
    fake = Brain()
    fake.fail = TimeoutError("slow")
    monkeypatch.setattr(musicbrainz_client, "Lookup", lambda: fake)
    monkeypatch.setattr(musicbrainz_client, "configure", lambda *args: None)

    (years,) = done(web, ["years"])["steps"]

    assert years["status"] == "partial" and years["note"] == "MusicBrainz did not answer (TimeoutError); stopped after 0 albums of 4."
    assert (len(fake.asked), years["detail"]["failed"], years["songs"]) == (3, 3, 0)


def test_the_years_step_has_nothing_to_ask_when_no_album_needs_it(library, monkeypatch: pytest.MonkeyPatch) -> None:
    web, _ = library
    contact(web)
    asked: list[str] = []
    told: list[tuple] = []
    fake = Brain()
    fake.search_groups = lambda query: asked.append(query) or []  # type: ignore[method-assign]
    monkeypatch.setattr(musicbrainz_client, "Lookup", lambda: fake)
    monkeypatch.setattr(musicbrainz_client, "configure", lambda *args: told.append(args))

    (years,) = done(web, ["years"])["steps"]

    assert asked == [] and years["status"] == "done" and years["detail"]["asked"] == 0 and years["songs"] == 0
    assert told == []  # (MusicBrainz is not told who is asking when nothing is asked)


def test_the_years_step_writes_only_years_and_leaves_the_other_fixes_of_the_library_for_their_step(years_library) -> None:
    web, files, _ = years_library
    music = Path(files["Dirt 1"]).parent.parent
    guest = make_track(music / "j", "02.mp3", title="Guest Song", artist="Alice In Chains, Mike Inez", album="Jar of Flies", tracknumber=2, date="1994")
    make_track(music / "j", "01.mp3", title="Whole Song", artist="Alice In Chains", albumartist="Alice In Chains", album="Jar of Flies", tracknumber=1, date="1994")
    scan(web)
    assert "albumartist" not in tags_of(guest)
    assert rows(look(web))["albums"]["kinds"]["join"] == 1  # (the album is one that the albums step would join)

    (years,) = done(web, ["years"])["steps"]

    assert "albumartist" not in tags_of(guest) and years["detail"]["albums"] == 2 and years["songs"] == 4


# ============================================================================================================================== the tracklists step


@pytest.fixture
def shelves(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """Three songs of The Wall, two of Animals, and two of an album that MusicBrainz does not know; and MusicBrainz as the tool for the tracklists is tried with."""
    from tests.test_web_tracklists import Brain as Shelf
    from tests.test_web_tracklists import add, stock

    web = build_web(tmp_path, tmp_path / "music")
    contact(web)
    stock(web)
    fake = Shelf()
    monkeypatch.setattr(musicbrainz_client, "Lookup", lambda: fake)
    monkeypatch.setattr(musicbrainz_client, "configure", lambda *args: fake.configured.append(args))
    return web, fake


def test_the_tracklists_step_asks_about_the_albums_and_keeps_what_it_finds_and_writes_nothing_to_the_songs(shelves) -> None:
    web, brain = shelves

    (step,) = done(web, ["tracklists"])["steps"]

    assert (step["status"], step["songs"], step["batches"], step["note"]) == ("done", 0, [], "")
    assert step["detail"] == {"asked": 3, "found": 2, "none": 1, "failed": 0, "stopped": ""}
    with web.ctx.db() as conn:
        assert sorted(row["album"] for row in conn.execute("SELECT album FROM tracklists WHERE status = 'found'")) == ["Animals", "The Wall"]
        assert conn.execute("SELECT COUNT(*) FROM tag_edits").fetchone()[0] == 0
    assert brain.configured and brain.configured[0][2] == CONTACT


def test_the_look_counts_the_albums_that_were_not_asked_about(shelves) -> None:
    web, _ = shelves

    row = rows(look(web))["tracklists"]

    assert (row["count"], row["questions"], row["minutes"], row["work"]) == (3, 3, 1, True)


def test_the_tracklists_step_does_not_ask_again_about_the_albums_it_was_asked_about(shelves) -> None:
    web, brain = shelves
    done(web, ["tracklists"])
    asked, told = len(brain.asked), len(brain.configured)

    (step,) = done(web, ["tracklists"])["steps"]

    assert len(brain.asked) == asked and step["detail"]["asked"] == 0
    assert len(brain.configured) == told  # (MusicBrainz is not told who is asking when nothing is asked)
    assert rows(look(web))["tracklists"]["count"] == 0


def test_when_musicbrainz_stops_answering_the_tracklists_step_says_so_and_the_step_is_partial(shelves) -> None:
    web, brain = shelves
    brain.fail = TimeoutError("slow")

    (step,) = done(web, ["tracklists"])["steps"]

    assert step["status"] == "partial" and step["note"] == "MusicBrainz did not answer (TimeoutError); stopped after 0 albums of 3." and step["detail"]["failed"] == 3


def test_an_album_that_musicbrainz_did_not_answer_for_is_told_by_the_tracklists_step_as_well(shelves) -> None:
    web, brain = shelves
    calls = []
    real = brain.search_groups

    def fails_once(query: str):
        calls.append(query)
        if len(calls) == 1:
            raise TimeoutError("slow")
        return real(query)

    brain.search_groups = fails_once  # type: ignore[method-assign]

    (step,) = done(web, ["tracklists"])["steps"]

    assert (step["status"], step["note"], step["detail"]["failed"], step["detail"]["asked"]) == ("partial", "MusicBrainz did not answer for 1 album.", 1, 2)


# ============================================================================================================================== all of it


def test_every_step_can_be_run_one_after_the_other_on_a_library_that_needs_all_of_them(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from tests.test_realalbum import recording, release
    from tests.test_web_enrich import RECORDINGS

    music = tmp_path / "music"
    names_library(music)
    make_track(music / "Sparse", "01 - Glacier.mp3")
    single = make_track(music / "Singles", "Gold Digger.mp3", title="Gold Digger", artist="Kanye West", album="Gold Digger")  # (a song that has lost its album: it is its own title)
    for album, folder, dates in (("Dirt", "d", ["1970", "1970-01-01", "1970"]), ("Facelift", "f", ["1990", "1990", "1970"])):
        for number, date in enumerate(dates, start=1):
            make_track(music / folder, f"{number:02d}.mp3", title=f"{album} {number}", artist="Alice In Chains", albumartist="Alice In Chains", album=album, tracknumber=number, date=date)
    web = build_web(tmp_path, music)
    contact(web)
    scan(web)

    class Both(Brain):
        def releases_of(self, group_id: str) -> list[dict]:
            return []

        def search_recordings(self, artist: str, title: str) -> list[dict]:
            self.asked.append(f"{artist} - {title}")
            return [recording("Gold Digger", "Kanye West feat. Jamie Foxx", release("Late Registration", "2005-08-30", number="5"), length=None)] if title == "Gold Digger" else []

    fake = Both()
    monkeypatch.setattr(musicbrainz_client, "Lookup", lambda: fake)
    monkeypatch.setattr(musicbrainz_client, "configure", lambda *args: None)
    monkeypatch.setattr(tagger.musicbrainz_client, "best_match", lambda artist, title: RECORDINGS.get(title))

    result = done(web, list(fixall.STEPS))

    assert [(step["key"], step["status"]) for step in result["steps"]] == [(key, "done") for key in fixall.STEPS]
    by = {step["key"]: step for step in result["steps"]}
    assert by["names"]["songs"] == 8 and by["tags"]["detail"]["edited"] >= 1 and by["years"]["songs"] == 3 and by["tracklists"]["detail"]["asked"] >= 1
    assert (by["songalbums"]["songs"], by["songalbums"]["detail"]["asked"], by["songalbums"]["detail"]["found"], by["songalbums"]["detail"]["named"]) == (1, 1, 1, 1)
    assert "Kanye West - Gold Digger" in fake.asked  # (the artist before the guests, the title as the song has it)
    assert tags_of(single)["album"] == "Late Registration" and tags_of(single)["tracknumber"] == "5" and tags_of(single)["date"] == "2005"
    assert result["cancelled"] is False and result["finished_at"]
    last = web.client.get(f"{URL}/info").json()["last"]
    assert [step["key"] for step in last["steps"]] == list(fixall.STEPS)
    assert [bool(step["batches"]) for step in last["steps"]] == [True, True, True, True, True, False]


# ============================================================================================================================== stopping in a step


def test_a_stop_between_two_songs_of_the_names_step_keeps_the_songs_written_before_it_and_they_can_be_undone(library, monkeypatch: pytest.MonkeyPatch) -> None:
    web, files = library
    from musictoolkit.ingest import tagwrite

    real = tagwrite.apply_changes
    written: list[str] = []

    def writes_and_stops_after_two(path, changes):
        out = real(path, changes)
        written.append(path.name)
        if len(written) == 2:
            web.ctx.jobs.cancel(next(job.id for job in web.ctx.jobs.active() if job.kind == "fixall"))
        return out

    monkeypatch.setattr(tagwrite, "apply_changes", writes_and_stops_after_two)
    before = {name: tags_of(path) for name, path in files.items()}

    result = done(web, ["names"])

    (step,) = result["steps"]
    assert (step["status"], step["songs"], len(step["batches"]), step["note"]) == ("stopped", 2, 1, "Stopped here.") and len(written) == 2
    assert result["cancelled"] is True
    assert {files[name].name for name in files if tags_of(files[name]) != before[name]} == set(written)  # (the two that were written, and none after the stop)
    finished(web, web.client.post("/api/tags/undo", json={"batch_id": step["batches"][0]}))
    assert {name: tags_of(path) for name, path in files.items()} == before


def test_a_stop_between_two_songs_that_are_looked_up_keeps_what_was_found_and_writes_nothing(sparse, monkeypatch: pytest.MonkeyPatch) -> None:
    web, files = sparse
    from tests.test_web_enrich import RECORDINGS

    asked: list[str] = []

    def answers_and_stops(artist: str, title: str):
        asked.append(title)
        if len(asked) == 2:
            web.ctx.jobs.cancel(next(job.id for job in web.ctx.jobs.active() if job.kind == "fixall"))
        return RECORDINGS.get(title)

    monkeypatch.setattr(tagger.musicbrainz_client, "best_match", answers_and_stops)

    result = done(web, ["tags"])

    (step,) = result["steps"]
    assert (step["status"], step["songs"], step["batches"]) == ("stopped", 0, []) and len(asked) == 2
    assert all(tags_of(files[name]) == {} for name in ("Glacier", "Some Song", "mystery"))
    summary = web.client.get("/api/tools/enrich/summary").json()
    assert summary["pending"] >= 1 and summary["to_look_up"] == 2  # (what was found is kept in Fix missing tags, and the rest is still to look up)


# ============================================================================================================================== the years and the cache


def test_the_albums_step_gives_the_year_that_musicbrainz_gave_before_without_asking_again(years_library) -> None:
    web, files, brain = years_library
    _, years = done(web, ["albums", "years"])["steps"]
    finished(web, web.client.post("/api/tags/undo", json={"batch_id": years["batches"][0]}))
    assert date_of(files["Dirt 1"]) == "1970"
    asked = len(brain.asked)

    (albums,) = done(web, ["albums"])["steps"]

    assert len(brain.asked) == asked and albums["detail"]["kinds"]["years"] == 1 and albums["songs"] == 3
    assert [date_of(files[f"Dirt {n}"]) for n in (1, 2, 3)] == ["1992", "1992", "1992"]


def test_an_album_that_two_spellings_name_is_asked_about_once_by_the_years_step(years_library, monkeypatch: pytest.MonkeyPatch) -> None:
    web, _, brain = years_library
    from musictoolkit.ingest import albumfix

    real = albumfix.analyze

    def with_the_album_twice(*args, **kwargs):
        report = real(*args, **kwargs)
        report.ask_years.append(("alice in chains", "DIRT (2022 Remaster)"))
        return report

    monkeypatch.setattr(albumfix, "analyze", with_the_album_twice)

    (years,) = done(web, ["years"])["steps"]

    assert years["detail"]["asked"] == 1 and len(brain.asked) == 1


# ============================================================================================================================== the albums cut into pieces: a suggestion


def test_a_look_suggests_the_albums_cut_into_pieces_and_no_step_writes_them(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    music = tmp_path / "music"
    for opus, count in ((10, 12), (25, 5)):
        for n in range(1, count + 1):
            title = f"Etudes, Op. {opus}: No. {n} in C Major"
            make_track(music / "Composer A", f"{opus}-{n:02d}.mp3", title=title, artist="Composer A", albumartist="Composer A", album=title)
    web = build_web(tmp_path, music)
    scan(web)

    found = look(web)

    assert found["pieces"] == {"artists": 1, "saved": 15, "top": [{"artist": "Composer A", "albums_now": 17, "albums_after": 2}]}
    assert "pieces" not in fixall.STEPS
    assert web.client.post(f"{URL}/start", json={"job_id": found["job_id"], "steps": ["pieces"]}).status_code == 422


def test_a_library_with_nothing_cut_into_pieces_suggests_nothing(library) -> None:
    web, _ = library

    assert look(web)["pieces"] == {"artists": 0, "saved": 0, "top": []}

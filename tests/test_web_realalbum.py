"""The real album of a song that has lost its own, over HTTP: Fix albums asks MusicBrainz in the background and offers what it said, and Fix everything has the step that asks and writes it.

MusicBrainz is a stand-in that answers the way musicbrainzngs does (tests/test_realalbum.py builds its answers); the library is real files."""

from __future__ import annotations

import threading
from pathlib import Path

import pytest

from musictoolkit.integrations import musicbrainz_client
from tests.conftest import build_web, make_track, scan
from tests.test_albumfix_library import file_name
from tests.test_realalbum import recording, release
from tests.test_web_fixall import done as run_steps
from tests.test_web_fixall import look as plan
from tests.test_web_fixall import rows as plan_rows
from tests.test_web_fixalbums import URL, album_tags, finished, look

CONTACT = "me@example.com"
HISTORY = (
    "INSERT INTO play_history (track_id, source, played_at_epoch, ms_played, raw_artist_name, raw_track_name, raw_album_name) VALUES (NULL, 'spotify_import', 1700000000, 200000, "
    "'Kanye West', 'Gold Digger', 'Late Registration')"
)


class Brain:
    """MusicBrainz, as far as the question of a song's album goes: the songs it knows, and what was asked."""

    def __init__(self) -> None:
        self.asked: list[tuple[str, str]] = []
        self.configured: list[tuple] = []
        self.fail: Exception | None = None
        self.gate: threading.Event | None = None
        self.on_ask = None
        self.knows = {
            "Gold Digger": [
                recording(
                    "Gold Digger", "Kanye West feat. Jamie Foxx", release("Late Registration", "2005-08-30", number="5"), release("Gold Digger", "2005-06-21", kind="Single"),
                    release("Now That's What I Call Music", "2006", other=("Compilation",)), length=None,
                )
            ],
            "Jesus Walks": [recording("Jesus Walks", "Kanye West", release("The College Dropout", "2004-02-10", number="4"), length=None)],
        }

    def search_recordings(self, artist: str, title: str) -> list[dict]:
        self.asked.append((artist, title))
        if self.on_ask is not None:
            self.on_ask(len(self.asked))
        if self.gate is not None:
            self.gate.wait(timeout=30)
        if self.fail is not None:
            raise self.fail
        return self.knows.get(title, [])


@pytest.fixture
def brain(monkeypatch: pytest.MonkeyPatch) -> Brain:
    fake = Brain()
    monkeypatch.setattr(musicbrainz_client, "Lookup", lambda: fake)
    monkeypatch.setattr(musicbrainz_client, "configure", lambda *args: fake.configured.append(args))
    return fake


def build_library(root: Path) -> dict[str, Path]:
    """Late Registration as a store filed it (the songs under different credits, so that the library holds it in pieces), and three songs that have lost their album: a single that is its own
    title, a song with no album at all, and a song that MusicBrainz knows nothing of."""
    found: dict[str, Path] = {}
    album = root / "Kanye West" / "Late Registration"
    for number, (title, artist) in enumerate([("Wake Up Mr. West", "Kanye West"), ("Heard 'Em Say", "Kanye West, Adam Levine"), ("Touch the Sky", "Kanye West, Lupe Fiasco")], start=1):
        found[title] = make_track(album, file_name(number, title), title=title, artist=artist, album="Late Registration", tracknumber=number, date="2005")
    singles = root / "Singles"
    found["Gold Digger"] = make_track(singles, "Gold Digger.mp3", title="Gold Digger", artist="Kanye West", album="Gold Digger", tracknumber=1)
    found["Jesus Walks"] = make_track(singles, "Jesus Walks.mp3", title="Jesus Walks", artist="Kanye West")
    found["Obscure Song"] = make_track(singles, "Obscure Song.mp3", title="Obscure Song", artist="Nobody Special", album="Obscure Song", tracknumber=1)
    return found


@pytest.fixture
def library(tmp_path: Path):
    files = build_library(tmp_path / "music")
    web = build_web(tmp_path, tmp_path / "music")
    scan(web)
    web.config.musicbrainz.contact = CONTACT
    return web, files


def kept(web) -> dict[tuple[str, str], tuple[str, int]]:
    """What is kept of the answers: (artist key, title key) -> (status, recordings kept)."""
    import json

    with web.ctx.db() as conn:
        return {(row["artist_key"], row["title_key"]): (row["status"], len(json.loads(row["candidates"]))) for row in conn.execute("SELECT * FROM song_albums")}


def asking(web, job_id: str):
    return web.client.post(f"{URL}/found/ask", json={"job_id": job_id})


# ============================================================================================================================== the look


def test_the_look_says_how_many_songs_that_have_lost_their_album_musicbrainz_could_be_asked_about(library, brain) -> None:
    web, _ = library

    found = look(web)

    assert found["found_to_ask"] == 3 and brain.asked == []  # (a look asks nothing)
    assert web.client.get(f"{URL}/info").json()["found"] == {"asked": 0, "found": 0, "none": 0}


def test_a_song_that_the_history_names_is_not_asked_about(library, brain) -> None:
    web, _ = library
    with web.ctx.db() as conn:
        conn.execute(HISTORY)
        conn.commit()

    assert look(web)["found_to_ask"] == 2


def test_a_song_that_cannot_be_written_to_is_not_asked_about(tmp_path: Path, brain) -> None:
    music = tmp_path / "music"
    single = make_track(music / "Singles", "Gold Digger.mp3", title="Gold Digger", artist="Kanye West", album="Gold Digger")
    single.rename(single.with_suffix(".wav"))  # (a format whose tags cannot be written: nothing would come of an answer)
    web = build_web(tmp_path, music)
    scan(web)

    assert look(web)["found_to_ask"] == 0


# ============================================================================================================================== asking


def test_asking_needs_the_contact_address_that_musicbrainz_asks_every_app_to_send(library, brain) -> None:
    web, _ = library
    web.config.musicbrainz.contact = ""

    response = asking(web, look(web)["job_id"])

    assert response.status_code == 409 and "contact email" in response.json()["detail"] and brain.asked == []


def test_there_is_nothing_to_ask_when_no_song_has_lost_its_album(tmp_path: Path, brain) -> None:
    make_track(tmp_path / "music", "a.mp3", title="One", artist="A", albumartist="A", album="B", date="1992")
    web = build_web(tmp_path, tmp_path / "music")
    scan(web)
    web.config.musicbrainz.contact = CONTACT

    response = asking(web, look(web)["job_id"])

    assert response.status_code == 409 and response.json()["detail"] == "There is no song to ask about"


def test_a_list_that_is_not_the_last_look_cannot_be_asked_about(library, brain) -> None:
    web, _ = library
    first = look(web)["job_id"]
    look(web)

    response = asking(web, first)

    assert response.status_code == 409 and brain.asked == []


def test_the_songs_are_asked_about_in_the_background_by_their_artist_and_title_and_every_answer_is_kept(library, brain) -> None:
    web, _ = library
    response = asking(web, look(web)["job_id"])

    result = finished(web, response)

    assert response.json()["job"]["title"] == "Asking MusicBrainz for the album of 3 songs" and response.json()["job"]["kind"] == "song-albums"
    assert result == {"asked": 3, "found": 2, "none": 1, "failed": 0, "stopped": ""}
    assert sorted(brain.asked) == [("Kanye West", "Gold Digger"), ("Kanye West", "Jesus Walks"), ("Nobody Special", "Obscure Song")]
    assert brain.configured == [(web.config.musicbrainz.app_name, web.config.musicbrainz.app_version, CONTACT)]
    assert kept(web) == {("kanyewest", "golddigger"): ("found", 1), ("kanyewest", "jesuswalks"): ("found", 1), ("nobodyspecial", "obscuresong"): ("none", 0)}
    assert web.client.get(f"{URL}/info").json()["found"] == {"asked": 3, "found": 2, "none": 1}


def test_a_song_that_was_answered_since_the_look_is_not_asked_again_from_the_same_look(library, brain) -> None:
    web, _ = library
    found = look(web)
    finished(web, asking(web, found["job_id"]))
    brain.asked.clear()

    again = asking(web, found["job_id"])

    assert again.status_code == 409 and again.json()["detail"] == "There is no song to ask about" and brain.asked == []


def test_only_the_songs_that_were_not_answered_since_the_look_are_asked(library, brain) -> None:
    web, _ = library
    found = look(web)
    with web.ctx.db() as conn:
        from musictoolkit.ingest import realalbum

        realalbum.save(conn, "Kanye West", "Gold Digger", [])  # (another job answered it: nothing, as far as MusicBrainz knows)
        conn.commit()

    result = finished(web, asking(web, found["job_id"]))

    assert result["asked"] == 2 and sorted(brain.asked) == [("Kanye West", "Jesus Walks"), ("Nobody Special", "Obscure Song")]


def test_the_job_says_which_song_it_is_at_and_how_far_it_has_come(library, brain) -> None:
    web, _ = library
    brain.gate = threading.Event()
    response = asking(web, look(web)["job_id"])
    job = web.ctx.jobs.get(response.json()["job"]["id"])
    try:
        for _ in range(500):  # (it is at the first song, which MusicBrainz is slow to answer)
            if job.message:
                break
            threading.Event().wait(0.01)
        at = (job.done, job.total, job.message)
    finally:
        brain.gate.set()
    web.ctx.jobs.wait(job.id, timeout=30)

    assert at[:2] == (0, 3) and at[2].endswith("(1 of 3)") and " by " in at[2] and (job.done, job.total) == (3, 3)


def test_a_song_is_asked_once_however_its_songs_spell_it(library, brain) -> None:
    web, files = library
    twin = make_track(files["Gold Digger"].parent, "Gold Digger copy.mp3", title="Gold Digger (feat. Jamie Foxx)", artist="Kanye West", album="Gold Digger (feat. Jamie Foxx)", tracknumber=1)
    scan(web)

    found = look(web)
    result = finished(web, asking(web, found["job_id"]))

    assert twin.exists() and found["found_to_ask"] == 3 and result["asked"] == 3 and sorted(brain.asked).count(("Kanye West", "Gold Digger")) == 1  # (the two are one song)


def test_what_musicbrainz_does_not_know_is_kept_as_not_known_and_is_not_asked_again_at_once(library, brain) -> None:
    web, _ = library
    finished(web, asking(web, look(web)["job_id"]))

    again = look(web)

    assert again["found_to_ask"] == 0  # (not the song it has nothing for either: that is asked again after a month)
    assert [row for row in kept(web).values() if row[0] == "none"] == [("none", 0)]


def test_it_stops_after_three_answers_in_a_row_that_fail_and_keeps_what_was_done(tmp_path: Path, brain) -> None:
    music = tmp_path / "music"
    for number in range(5):
        make_track(music / str(number), "01.mp3", title=f"Song {number}", artist="A", album=f"Song {number}")
    web = build_web(tmp_path, music)
    scan(web)
    web.config.musicbrainz.contact = CONTACT
    brain.fail = ConnectionError("no network")
    found = look(web)
    assert found["found_to_ask"] == 5

    result = finished(web, asking(web, found["job_id"]))

    assert (result["asked"], result["failed"]) == (0, 3) and result["stopped"].startswith("MusicBrainz did not answer (ConnectionError); stopped after 0 songs of 5")
    assert len(brain.asked) == 3 and kept(web) == {}  # (a failure is not an answer: it is asked again)


def test_failures_are_counted_in_a_row_and_one_answer_in_between_starts_the_count_again(tmp_path: Path, brain) -> None:
    music = tmp_path / "music"
    for number in range(6):
        make_track(music / str(number), "01.mp3", title=f"Song {number}", artist="A", album=f"Song {number}")
    web = build_web(tmp_path, music)
    scan(web)
    web.config.musicbrainz.contact = CONTACT
    calls: list[str] = []

    def every_other(artist: str, title: str) -> list[dict]:
        calls.append(title)
        if len(calls) % 2:
            raise TimeoutError("slow")
        return []

    brain.search_recordings = every_other  # type: ignore[method-assign]

    result = finished(web, asking(web, look(web)["job_id"]))

    assert (result["asked"], result["failed"], result["stopped"]) == (3, 3, "") and len(calls) == 6  # (three failures, but never three in a row)


def test_one_failure_in_the_middle_is_passed_over_and_the_rest_are_asked(library, brain) -> None:
    web, _ = library
    real = brain.search_recordings

    def sometimes(artist: str, title: str) -> list[dict]:
        if title == "Jesus Walks":
            brain.asked.append((artist, title))
            raise TimeoutError("slow")
        return real(artist, title)

    brain.search_recordings = sometimes  # type: ignore[method-assign]

    result = finished(web, asking(web, look(web)["job_id"]))

    assert (result["asked"], result["found"], result["failed"], result["stopped"]) == (2, 1, 1, "")
    assert ("kanyewest", "jesuswalks") not in kept(web)  # (what failed is not an answer, not even of nothing)


def test_a_stop_keeps_the_answers_that_were_given_and_asks_no_more(library, brain) -> None:
    web, _ = library
    found = look(web)
    brain.on_ask = lambda number: web.ctx.jobs.cancel(next(job.id for job in web.ctx.jobs.active() if job.kind == "song-albums")) if number == 2 else None

    job = web.ctx.jobs.wait(asking(web, found["job_id"]).json()["job"]["id"], timeout=30)

    assert job.status == "cancelled" and len(brain.asked) == 2 and len(kept(web)) == 2  # (the stop is noticed between two songs: the second one was answered, and kept)


def test_only_one_asking_runs_at_a_time(library, brain) -> None:
    web, _ = library
    found = look(web)
    brain.gate = threading.Event()
    first = asking(web, found["job_id"])
    assert first.status_code == 200

    try:
        second = asking(web, found["job_id"])
        assert second.status_code == 409 and second.json()["detail"] == "MusicBrainz is already being asked"
    finally:
        brain.gate.set()
    finished(web, first)


def test_the_songs_cannot_be_asked_about_while_fix_everything_runs(library, brain) -> None:
    web, _ = library
    found = look(web)
    release = threading.Event()
    running = web.ctx.jobs.submit("fixall", "Fixing the library", lambda handle: release.wait(timeout=30) and {"ok": True})
    try:
        refused = asking(web, found["job_id"])
        assert refused.status_code == 409 and refused.json()["detail"] == "MusicBrainz is already being asked" and brain.asked == []
    finally:
        release.set()
    web.ctx.jobs.wait(running.id, timeout=30)


def test_asking_does_not_hold_up_what_writes_to_the_songs(library, brain) -> None:
    web, _ = library
    brain.gate = threading.Event()
    first = asking(web, look(web)["job_id"])
    assert first.status_code == 200

    try:
        probe = web.ctx.jobs.wait(web.ctx.jobs.submit("probe", "a tag edit, say", lambda handle: {"ok": True}).id, timeout=10)  # (a job of the main lane, which is where tag edits wait)
        assert probe.status == "done" and web.ctx.jobs.is_busy("song-albums")
    finally:
        brain.gate.set()
    finished(web, first)


def test_nothing_is_written_to_a_file_by_a_look_or_by_asking(library, brain) -> None:
    web, files = library
    before = {title: path.read_bytes() for title, path in files.items()}

    finished(web, asking(web, look(web)["job_id"]))

    assert {title: path.read_bytes() for title, path in files.items()} == before


# ============================================================================================================================== what it said, offered


def test_after_the_answer_the_next_look_offers_each_song_the_album_with_its_number_and_year_and_says_it_is_a_suggestion(library, brain) -> None:
    web, _ = library
    finished(web, asking(web, look(web)["job_id"]))

    found = look(web)
    items = web.client.get(f"{URL}/fixes/{found['job_id']}", params={"limit": 100}).json()["items"]
    index = web.client.get(f"{URL}/index/{found['job_id']}").json()["items"]

    by = {item["album"]: item for item in items}
    assert sorted(by) == ["Late Registration", "The College Dropout"]
    assert (by["The College Dropout"]["kind"], by["The College Dropout"]["source"], by["The College Dropout"]["suggested"], by["The College Dropout"]["track_set"], by["The College Dropout"]["year"]) == (
        "names", "musicbrainz", True, 1, 2004
    )
    assert (by["Late Registration"]["kind"], by["Late Registration"]["source"], by["Late Registration"]["suggested"], by["Late Registration"]["named"]) == ("join", "musicbrainz", True, 1)
    (row,) = by["The College Dropout"]["rows"]
    assert (row["title"], row["album_from"], row["album_to"], row["track_to"], row["year_from"], row["year_to"], row["named_by"], row["plays"]) == (
        "Jesus Walks", "", "The College Dropout", 4, 0, 2004, "musicbrainz", 0
    )
    assert {one["id"]: one["suggested"] for one in index} == {item["id"]: True for item in items}
    assert found["found_to_ask"] == 0 and found["kinds"]["names"] == 1 and found["named_songs"] == 2


def named_of(web, found: dict) -> dict[str, int]:
    """For each card of the look, how many of its songs MusicBrainz named."""
    return {item["album"]: item["named"] for item in web.client.get(f"{URL}/fixes/{found['job_id']}", params={"limit": 100}).json()["items"]}


def test_a_recording_that_is_not_about_the_length_of_the_file_does_not_name_the_album(library, brain) -> None:
    web, _ = library
    brain.knows["Gold Digger"] = [recording("Gold Digger", "Kanye West feat. Jamie Foxx", release("Late Registration", "2005-08-30", number="5"), length=207000)]  # (3 minutes and a half: the file is a fraction of a second)
    finished(web, asking(web, look(web)["job_id"]))

    named = named_of(web, look(web))

    assert named == {"Late Registration": 0, "The College Dropout": 1}  # (the song of the right length is named, and the one that is not is not)


def test_a_recording_that_is_about_the_length_of_the_file_names_the_album(library, brain) -> None:
    web, _ = library
    with web.ctx.db() as conn:
        seconds = conn.execute("SELECT duration_seconds FROM tracks WHERE title = 'Gold Digger'").fetchone()[0]
    assert 0 < seconds < 5
    brain.knows["Gold Digger"] = [recording("Gold Digger", "Kanye West feat. Jamie Foxx", release("Late Registration", "2005-08-30", number="5"), length=int(seconds * 1000) + 2000)]
    finished(web, asking(web, look(web)["job_id"]))

    named = named_of(web, look(web))

    assert named == {"Late Registration": 1, "The College Dropout": 1}


def test_the_history_is_what_a_person_played_the_song_on_and_comes_before_what_a_database_says(library, brain) -> None:
    web, _ = library
    with web.ctx.db() as conn:
        conn.execute(HISTORY)
        conn.commit()
    finished(web, asking(web, look(web)["job_id"]))

    found = look(web)
    by = {item["album"]: item for item in web.client.get(f"{URL}/fixes/{found['job_id']}", params={"limit": 100}).json()["items"]}

    assert brain.asked.count(("Kanye West", "Gold Digger")) == 0  # (the history named it, so MusicBrainz was not asked)
    assert by["Late Registration"]["source"] == "history" and by["Late Registration"]["suggested"] is False


def test_what_is_written_is_the_album_the_number_the_disc_and_the_year_as_one_batch_that_can_be_undone(library, brain) -> None:
    web, files = library
    finished(web, asking(web, look(web)["job_id"]))
    found = look(web)
    before = {title: path.read_bytes() for title, path in files.items()}

    done = finished(web, web.client.post(f"{URL}/apply", json={"job_id": found["job_id"], "everything": True}))

    gold = album_tags(files["Gold Digger"])
    assert (gold["album"], gold["tracknumber"], gold["date"]) == ("Late Registration", "5", "2005")
    walks = album_tags(files["Jesus Walks"])
    assert (walks["album"], walks["tracknumber"], walks["date"]) == ("The College Dropout", "4", "2004")
    assert album_tags(files["Heard 'Em Say"])["albumartist"] == "Kanye West" and "album" in album_tags(files["Obscure Song"])
    assert album_tags(files["Obscure Song"])["album"] == "Obscure Song"  # (what MusicBrainz knows nothing of stays as it was)
    assert look(web)["fixes"] == 0 and done["edited"] == 4
    finished(web, web.client.post("/api/tags/undo", json={"batch_id": done["batch_id"]}))
    assert {title: path.read_bytes() for title, path in files.items()} == before


def test_the_library_has_the_album_as_one_after_it_is_written(library, brain) -> None:
    web, _ = library
    finished(web, asking(web, look(web)["job_id"]))
    found = look(web)

    finished(web, web.client.post(f"{URL}/apply", json={"job_id": found["job_id"], "everything": True}))
    scan(web)

    info = web.client.get(f"{URL}/info").json()
    with web.ctx.db() as conn:
        albums = {(row["album"], row["n"]) for row in conn.execute("SELECT album, COUNT(*) AS n FROM tracks GROUP BY album")}
    assert albums == {("Late Registration", 4), ("The College Dropout", 1), ("Obscure Song", 1)} and info["albums"] == 3


# ============================================================================================================================== Fix everything


def test_the_look_of_fix_everything_counts_the_songs_to_ask_about_and_says_the_step_is_a_suggestion(library, brain) -> None:
    web, _ = library

    by = plan_rows(plan(web))

    assert (by["songalbums"]["count"], by["songalbums"]["questions"], by["songalbums"]["waiting"], by["songalbums"]["work"]) == (3, 3, 0, True)
    assert (by["songalbums"]["suggested"], by["songalbums"]["network"], by["songalbums"]["available"], by["tags"]["suggested"]) == (True, True, True, False)
    assert by["songalbums"]["minutes"] == 1


def test_the_look_of_fix_everything_counts_the_albums_that_are_known_and_not_written(library, brain) -> None:
    web, _ = library
    finished(web, asking(web, look(web)["job_id"]))

    by = plan_rows(plan(web))

    assert (by["songalbums"]["count"], by["songalbums"]["waiting"], by["songalbums"]["work"]) == (0, 2, True)
    assert (by["albums"]["count"], by["albums"]["songs"]) == (1, 2)  # (the albums step joins the two songs of Late Registration that have a guest: it does not count the song that MusicBrainz named)


def test_the_step_asks_the_songs_and_gives_each_the_album_that_musicbrainz_says_and_only_that(library, brain) -> None:
    web, files = library
    others = {title: files[title].read_bytes() for title in ("Wake Up Mr. West", "Heard 'Em Say", "Touch the Sky", "Obscure Song")}

    result = run_steps(web, ["songalbums"])

    (step,) = result["steps"]
    assert (step["key"], step["status"], step["songs"], len(step["batches"]), step["note"]) == ("songalbums", "done", 2, 1, "")
    assert (step["detail"]["asked"], step["detail"]["found"], step["detail"]["none"], step["detail"]["named"], step["detail"]["edited"]) == (3, 2, 1, 2, 2)
    assert album_tags(files["Gold Digger"])["album"] == "Late Registration" and album_tags(files["Jesus Walks"])["album"] == "The College Dropout"
    assert {title: files[title].read_bytes() for title in others} == others  # (the joining of the other songs of the album is the business of the albums step)
    finished(web, web.client.post("/api/tags/undo", json={"batch_id": step["batches"][0]}))
    assert album_tags(files["Gold Digger"])["album"] == "Gold Digger" and "album" not in album_tags(files["Jesus Walks"])


def test_the_step_writes_nothing_but_the_album_to_the_song_it_names_not_the_spelling_of_its_artist(tmp_path: Path, brain) -> None:
    music = tmp_path / "music"
    shouted = make_track(music / "Singles", "Jesus Walks.mp3", title="Jesus Walks", artist="KANYE WEST")
    for number, title in enumerate(["Wake Up Mr. West", "Late", "Gone"], start=1):
        make_track(music / "Kanye West" / "Late Registration", f"{number:02d}.mp3", title=title, artist="Kanye West", albumartist="Kanye West", album="Late Registration", tracknumber=number)
    web = build_web(tmp_path, music)
    scan(web)
    web.config.musicbrainz.contact = CONTACT

    result = run_steps(web, ["songalbums"])

    (step,) = result["steps"]
    assert step["songs"] == 1 and album_tags(shouted)["album"] == "The College Dropout"
    assert album_tags(shouted)["artist"] == "KANYE WEST"  # (one artist, one spelling is the albums step's: it is written then)
    result = run_steps(web, ["albums"])
    assert album_tags(shouted)["artist"] == "Kanye West" and [step["status"] for step in result["steps"]] == ["done"]


def test_the_albums_step_then_joins_the_rest_of_the_album(library, brain) -> None:
    web, files = library

    result = run_steps(web, ["songalbums", "albums"])

    assert [(step["key"], step["status"]) for step in result["steps"]] == [("songalbums", "done"), ("albums", "done")]
    assert album_tags(files["Heard 'Em Say"])["albumartist"] == "Kanye West" and album_tags(files["Touch the Sky"])["albumartist"] == "Kanye West"


def test_the_albums_step_alone_never_writes_what_musicbrainz_said(library, brain) -> None:
    web, files = library
    finished(web, asking(web, look(web)["job_id"]))

    run_steps(web, ["albums"])

    assert album_tags(files["Gold Digger"])["album"] == "Gold Digger" and "album" not in album_tags(files["Jesus Walks"])  # (it is a suggestion: its own step, or Fix albums, writes it)


def test_what_was_asked_is_not_asked_again_and_what_is_known_is_written_without_asking(library, brain) -> None:
    web, files = library
    finished(web, asking(web, look(web)["job_id"]))
    brain.asked.clear()

    result = run_steps(web, ["songalbums"])

    (step,) = result["steps"]
    assert brain.asked == [] and (step["detail"]["asked"], step["detail"]["edited"]) == (0, 2) and album_tags(files["Jesus Walks"])["album"] == "The College Dropout"


def test_when_musicbrainz_stops_answering_the_step_says_so_keeps_what_it_has_and_the_run_goes_on(library, brain) -> None:
    web, files = library
    brain.fail = ConnectionError("no network")

    result = run_steps(web, ["songalbums", "albums"])

    first, second = result["steps"]
    assert (first["key"], first["status"]) == ("songalbums", "partial") and first["note"].startswith("MusicBrainz did not answer (ConnectionError); stopped after 0 songs of 3")
    assert (second["key"], second["status"]) == ("albums", "done") and album_tags(files["Gold Digger"])["album"] == "Gold Digger"  # (the step after it is still done)


def test_a_song_that_musicbrainz_did_not_answer_for_is_told_as_a_song_and_the_others_are_given_their_albums(library, brain) -> None:
    web, files = library
    real = brain.search_recordings

    def sometimes(artist: str, title: str) -> list[dict]:
        if title == "Obscure Song":
            brain.asked.append((artist, title))
            raise TimeoutError("slow")
        return real(artist, title)

    brain.search_recordings = sometimes  # type: ignore[method-assign]

    result = run_steps(web, ["songalbums"])

    (step,) = result["steps"]
    assert (step["status"], step["note"], step["songs"]) == ("partial", "MusicBrainz did not answer for 1 song.", 2)
    assert (step["detail"]["asked"], step["detail"]["failed"], step["detail"]["found"]) == (2, 1, 2) and album_tags(files["Jesus Walks"])["album"] == "The College Dropout"


def test_a_stop_in_the_step_keeps_the_answers_and_writes_nothing(library, brain) -> None:
    web, files = library
    brain.on_ask = lambda number: web.ctx.jobs.cancel(next(job.id for job in web.ctx.jobs.active() if job.kind == "fixall")) if number == 2 else None

    result = run_steps(web, ["songalbums"])

    (step,) = result["steps"]
    assert step["status"] == "stopped" and result["cancelled"] is True and step["songs"] == 0 and step["note"] == "Stopped here."
    assert len(brain.asked) == 2 and len(kept(web)) == 2 and album_tags(files["Gold Digger"])["album"] == "Gold Digger"


def test_the_step_cannot_start_while_the_songs_are_being_asked_about(library, brain) -> None:
    web, _ = library
    brain.gate = threading.Event()
    first = asking(web, look(web)["job_id"])
    assert first.status_code == 200

    try:
        refused = web.client.post("/api/tools/fixall/start", json={"job_id": plan(web)["job_id"], "steps": ["songalbums"]})
        assert refused.status_code == 409
    finally:
        brain.gate.set()
    finished(web, first)


def test_the_step_needs_the_contact_address(library, brain) -> None:
    web, _ = library
    web.config.musicbrainz.contact = ""
    found = plan(web)

    refused = web.client.post("/api/tools/fixall/start", json={"job_id": found["job_id"], "steps": ["songalbums"]})

    assert refused.status_code == 409 and "contact email" in refused.json()["detail"] and brain.asked == []
    assert plan_rows(found)["songalbums"]["available"] is False

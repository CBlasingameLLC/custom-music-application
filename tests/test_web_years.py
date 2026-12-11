"""Fix albums and the years that cannot be right, over HTTP: the look says which albums MusicBrainz could be asked about, asking is a job whose answers are kept, and what it knows is written."""

from __future__ import annotations

import threading
from pathlib import Path

import mutagen
import pytest

from musictoolkit.integrations import musicbrainz_client
from tests.conftest import build_web, make_track, scan
from tests.test_web_fixalbums import URL, album_tags, finished, look
from tests.test_yearcache import group

CONTACT = "me@example.com"


class Brain:
    """MusicBrainz, as far as the question of a year goes: the albums it knows, and what was asked."""

    def __init__(self) -> None:
        self.asked: list[str] = []
        self.configured: list[tuple] = []
        self.fail: Exception | None = None
        self.gate: threading.Event | None = None
        self.knows = {"Dirt": ("Alice In Chains", "g-dirt", "1992-09-29"), "Facelift": ("Alice In Chains", "g-facelift", "1990")}

    def search_groups(self, query: str) -> list[dict]:
        self.asked.append(query)
        if self.gate is not None:
            self.gate.wait(timeout=30)
        if self.fail is not None:
            raise self.fail
        return [group(title, artist, date, id=gid) for title, (artist, gid, date) in self.knows.items() if f'"{title}"' in query]


@pytest.fixture
def brain(monkeypatch: pytest.MonkeyPatch) -> Brain:
    fake = Brain()
    monkeypatch.setattr(musicbrainz_client, "Lookup", lambda: fake)
    monkeypatch.setattr(musicbrainz_client, "configure", lambda *args: fake.configured.append(args))
    return fake


@pytest.fixture
def library(tmp_path: Path):
    """Dirt, three songs with the year of the epoch, and Facelift, two songs with 1990 and a third with 1970."""
    music = tmp_path / "music"
    files = {
        "Rooster": make_track(music / "d", "01.mp3", title="Rooster", artist="Alice In Chains", albumartist="Alice In Chains", album="Dirt", tracknumber=1, date="1970"),
        "Them Bones": make_track(music / "d", "02.mp3", title="Them Bones", artist="Alice In Chains", albumartist="Alice In Chains", album="Dirt", tracknumber=2, date="1970-01-01"),
        "Would?": make_track(music / "d", "03.mp3", title="Would?", artist="Alice In Chains", albumartist="Alice In Chains", album="Dirt", tracknumber=3, date="1970"),
        "Man in the Box": make_track(music / "f", "01.mp3", title="Man in the Box", artist="Alice In Chains", albumartist="Alice In Chains", album="Facelift", tracknumber=1, date="1990"),
        "Bleed the Freak": make_track(music / "f", "02.mp3", title="Bleed the Freak", artist="Alice In Chains", albumartist="Alice In Chains", album="Facelift", tracknumber=2, date="1990"),
        "I Can't Remember": make_track(music / "f", "03.mp3", title="I Can't Remember", artist="Alice In Chains", albumartist="Alice In Chains", album="Facelift", tracknumber=3, date="1970"),
    }
    web = build_web(tmp_path, music)
    scan(web)
    return web, files


def contact(web, address: str = CONTACT) -> None:
    web.config.musicbrainz.contact = address


def year_of(path: Path) -> str:
    return album_tags(path).get("date", "")


def years_in_library(web) -> dict[str, int | None]:
    with web.ctx.db() as conn:
        return {row["title"]: row["year"] for row in conn.execute("SELECT title, year FROM tracks")}


# ============================================================================================================================== the look


def test_the_songs_decide_where_they_can_and_the_look_says_which_album_musicbrainz_may_be_asked_about(library) -> None:
    web, _ = library

    found = look(web)

    assert found["kinds"] == {"artists": 0, "join": 0, "compilation": 0, "years": 1, "numbered": 0, "names": 0} and found["years_to_ask"] == 1 and found["edited_songs"] == 1
    cards = web.client.get(f"{URL}/fixes/{found['job_id']}", params={"kind": "years"}).json()["items"]
    assert [(one["album"], one["artist"], one["year"], one["year_set"], one["source"], one["songs"]) for one in cards] == [("Facelift", "Alice In Chains", 1990, 1, "songs", 3)]
    left = web.client.get(f"{URL}/left/{found['job_id']}").json()
    assert [(item["album"], item["songs"]) for item in left["items"]] == [("Dirt", 3)]
    assert left["items"][0]["why"] == "nothing in its songs says what year it is, and MusicBrainz has not been asked (the album is by Alice In Chains)"


def test_the_page_is_told_whether_musicbrainz_can_be_asked(library) -> None:
    web, _ = library
    assert web.client.get(f"{URL}/info").json()["contact_set"] is False

    contact(web)

    assert web.client.get(f"{URL}/info").json()["contact_set"] is True


# ============================================================================================================================== asking


def test_asking_needs_the_contact_address_that_musicbrainz_asks_every_app_to_send(library, brain) -> None:
    web, _ = library
    job_id = look(web)["job_id"]

    response = web.client.post(f"{URL}/years/ask", json={"job_id": job_id})

    assert response.status_code == 409 and "contact email" in response.json()["detail"] and brain.asked == []


def test_there_is_nothing_to_ask_when_the_look_found_no_album_to_ask_about(tmp_path: Path, brain) -> None:
    make_track(tmp_path / "music", "a.mp3", title="One", artist="A", albumartist="A", album="B", date="1992")
    web = build_web(tmp_path, tmp_path / "music")
    scan(web)
    contact(web)
    job_id = look(web)["job_id"]

    response = web.client.post(f"{URL}/years/ask", json={"job_id": job_id})

    assert response.status_code == 409 and response.json()["detail"] == "There is no album to ask about"


def test_a_list_that_is_not_the_last_look_cannot_be_asked_about(library, brain) -> None:
    web, _ = library
    contact(web)
    first = look(web)["job_id"]
    look(web)

    assert web.client.post(f"{URL}/years/ask", json={"job_id": first}).status_code == 409 and brain.asked == []


def test_the_albums_are_asked_about_in_the_background_and_every_answer_is_kept(library, brain) -> None:
    web, _ = library
    contact(web)
    response = web.client.post(f"{URL}/years/ask", json={"job_id": look(web)["job_id"]})

    result = finished(web, response)

    assert response.json()["job"]["title"] == "Asking MusicBrainz for the year of 1 album" and response.json()["job"]["kind"] == "years"
    assert result == {"asked": 1, "found": 1, "none": 0, "failed": 0, "stopped": ""}
    assert brain.configured == [(web.config.musicbrainz.app_name, web.config.musicbrainz.app_version, CONTACT)] and len(brain.asked) == 1
    assert '"Dirt"' in brain.asked[0] and '"Alice In Chains"' in brain.asked[0]
    with web.ctx.db() as conn:
        row = conn.execute("SELECT * FROM album_years").fetchone()
    assert (row["artist_key"], row["album_key"], row["status"], row["year"], row["group_mbid"]) == ("aliceinchains", "dirt", "found", 1992, "g-dirt")


def test_the_job_says_which_album_it_is_at_and_how_far_it_has_come(library, brain) -> None:
    web, _ = library
    contact(web)
    brain.gate = threading.Event()
    response = web.client.post(f"{URL}/years/ask", json={"job_id": look(web)["job_id"]})
    job = web.ctx.jobs.get(response.json()["job"]["id"])
    try:
        for _ in range(500):  # (it is at the first album, which MusicBrainz is slow to answer)
            if job.message:
                break
            threading.Event().wait(0.01)
        at = (job.done, job.total, job.message)
    finally:
        brain.gate.set()
    web.ctx.jobs.wait(job.id, timeout=30)

    assert at == (0, 1, "Dirt by Alice In Chains (1 of 1)") and (job.done, job.total) == (1, 1)


def test_what_musicbrainz_does_not_know_is_kept_as_not_known_and_told_by_the_next_look(library, brain) -> None:
    web, _ = library
    contact(web)
    brain.knows = {}

    result = finished(web, web.client.post(f"{URL}/years/ask", json={"job_id": look(web)["job_id"]}))
    again = look(web)

    assert result == {"asked": 1, "found": 0, "none": 1, "failed": 0, "stopped": ""}
    assert again["years_to_ask"] == 0 and again["kinds"]["years"] == 1  # (it is not asked again at once; the other album's fix is still there)
    left = web.client.get(f"{URL}/left/{again['job_id']}").json()["items"]
    assert left[0]["why"].startswith("nothing in its songs says what year it is, and MusicBrainz does not know the album")


def test_after_the_answer_a_second_look_has_a_card_for_the_year_and_it_is_written_and_undone(library, brain) -> None:
    web, files = library
    contact(web)
    finished(web, web.client.post(f"{URL}/years/ask", json={"job_id": look(web)["job_id"]}))

    found = look(web)
    cards = {one["album"]: one for one in web.client.get(f"{URL}/fixes/{found['job_id']}", params={"kind": "years"}).json()["items"]}

    assert found["kinds"]["years"] == 2 and found["years_to_ask"] == 0 and found["edited_songs"] == 4
    assert (cards["Dirt"]["year"], cards["Dirt"]["source"], cards["Dirt"]["year_set"], cards["Dirt"]["sources"]) == (1992, "musicbrainz", 3, [{"credit": "1970", "songs": 3}])
    done = finished(web, web.client.post(f"{URL}/apply", json={"job_id": found["job_id"], "everything": True}))
    assert (done["edited"], done["albums"]) == (4, 2)
    assert [year_of(files[title]) for title in ("Rooster", "Them Bones", "Would?")] == ["1992"] * 3 and year_of(files["I Can't Remember"]) == "1990"
    assert years_in_library(web) == {"Rooster": 1992, "Them Bones": 1992, "Would?": 1992, "Man in the Box": 1990, "Bleed the Freak": 1990, "I Can't Remember": 1990}
    assert look(web)["fixes"] == 0
    undone = finished(web, web.client.post("/api/tags/undo", json={"batch_id": done["batch_id"]}))
    assert undone["edited"] == 4 and years_in_library(web)["Rooster"] == 1970 and years_in_library(web)["I Can't Remember"] == 1970
    assert year_of(files["Them Bones"]) == "1970-01-01"  # (the file has what it had, to the day)


def test_an_album_asked_about_in_two_spellings_is_asked_once(library, brain) -> None:
    web, _ = library
    contact(web)
    found = look(web)
    report = web.ctx.previews["albums"]["report"]
    report.ask_years.append(("alice in chains", "DIRT (2022 Remaster)"))

    result = finished(web, web.client.post(f"{URL}/years/ask", json={"job_id": found["job_id"]}))

    assert result["asked"] == 1 and len(brain.asked) == 1


def test_it_stops_after_three_answers_in_a_row_that_fail_and_keeps_what_was_done(tmp_path: Path, brain) -> None:
    music = tmp_path / "music"
    for number in range(5):
        make_track(music / str(number), "01.mp3", title=f"Song {number}", artist="A", albumartist="A", album=f"Album {number}", date="1970")
    web = build_web(tmp_path, music)
    scan(web)
    contact(web)
    brain.fail = ConnectionError("no network")
    found = look(web)
    assert found["years_to_ask"] == 5

    result = finished(web, web.client.post(f"{URL}/years/ask", json={"job_id": found["job_id"]}))

    assert (result["asked"], result["failed"]) == (0, 3) and result["stopped"].startswith("MusicBrainz did not answer (ConnectionError); stopped after 0 albums of 5")
    assert len(brain.asked) == 3
    with web.ctx.db() as conn:
        assert conn.execute("SELECT COUNT(*) FROM album_years").fetchone()[0] == 0  # (a failure is not an answer: it is asked again)


def test_one_failure_in_the_middle_is_passed_over_and_the_rest_are_asked(tmp_path: Path, brain) -> None:
    music = tmp_path / "music"
    for number, album in enumerate(["Dirt", "Nothing Here", "Facelift"]):
        make_track(music / str(number), "01.mp3", title=f"Song {number}", artist="Alice In Chains", albumartist="Alice In Chains", album=album, date="1970")
    web = build_web(tmp_path, music)
    scan(web)
    contact(web)
    real = brain.search_groups
    calls = []

    def sometimes(query: str) -> list[dict]:
        calls.append(query)
        if "Nothing Here" in query:
            raise TimeoutError("slow")
        return real(query)

    brain.search_groups = sometimes  # type: ignore[method-assign]

    result = finished(web, web.client.post(f"{URL}/years/ask", json={"job_id": look(web)["job_id"]}))

    assert (result["asked"], result["found"], result["failed"], result["stopped"]) == (2, 2, 1, "") and len(calls) == 3
    with web.ctx.db() as conn:
        assert sorted(row["album"] for row in conn.execute("SELECT album FROM album_years")) == ["Dirt", "Facelift"]  # (what failed is not an answer, even of nothing)


def test_failures_are_counted_in_a_row_and_one_answer_in_between_starts_the_count_again(tmp_path: Path, brain) -> None:
    music = tmp_path / "music"
    for number in range(6):
        make_track(music / str(number), "01.mp3", title=f"Song {number}", artist="A", albumartist="A", album=f"Album {number}", date="1970")
    web = build_web(tmp_path, music)
    scan(web)
    contact(web)
    calls = []

    def every_other(query: str) -> list[dict]:
        calls.append(query)
        if len(calls) % 2:
            raise TimeoutError("slow")
        return []

    brain.search_groups = every_other  # type: ignore[method-assign]

    result = finished(web, web.client.post(f"{URL}/years/ask", json={"job_id": look(web)["job_id"]}))

    assert (result["asked"], result["failed"], result["stopped"]) == (3, 3, "") and len(calls) == 6  # (three failures, but never three in a row)


def test_asking_does_not_hold_up_what_writes_to_the_songs(library, brain) -> None:
    web, _ = library
    contact(web)
    found = look(web)
    brain.gate = threading.Event()
    first = web.client.post(f"{URL}/years/ask", json={"job_id": found["job_id"]})
    assert first.status_code == 200

    try:
        probe = web.ctx.jobs.wait(web.ctx.jobs.submit("probe", "a tag edit, say", lambda handle: {"ok": True}).id, timeout=10)  # (a job of the main lane, which is where tag edits wait)
        assert probe.status == "done" and web.ctx.jobs.is_busy("years")
    finally:
        brain.gate.set()
    finished(web, first)


def test_only_one_asking_runs_at_a_time(library, brain) -> None:
    web, _ = library
    contact(web)
    found = look(web)
    brain.gate = threading.Event()
    first = web.client.post(f"{URL}/years/ask", json={"job_id": found["job_id"]})
    assert first.status_code == 200

    try:
        second = web.client.post(f"{URL}/years/ask", json={"job_id": found["job_id"]})
        assert second.status_code == 409 and second.json()["detail"] == "MusicBrainz is already being asked"
    finally:
        brain.gate.set()
    finished(web, first)


def test_the_year_is_not_written_by_a_look_or_by_asking(library, brain) -> None:
    web, files = library
    contact(web)
    before = {title: path.read_bytes() for title, path in files.items()}

    finished(web, web.client.post(f"{URL}/years/ask", json={"job_id": look(web)["job_id"]}))

    assert {title: path.read_bytes() for title, path in files.items()} == before
    assert mutagen.File(files["Rooster"], easy=True)["date"] == ["1970"]

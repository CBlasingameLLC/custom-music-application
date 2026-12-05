"""Better mixes over HTTP: what the mixes know of the library, and the job that asks MusicBrainz for the rest."""

from __future__ import annotations

import threading
from pathlib import Path
from types import SimpleNamespace

import pytest

from musictoolkit.ingest import mixfacts
from musictoolkit.integrations import musicbrainz_client
from tests.conftest import build_web


class Brain:
    """MusicBrainz, as far as the job asks of it: two artists and one song it knows, and the questions that were put to it."""

    def __init__(self) -> None:
        self.asked: list[tuple[str, ...]] = []
        self.configured: list[tuple] = []
        self.fail: Exception | None = None
        self.gate: threading.Event | None = None
        self.artists = {"Beat Maker": [("hip hop", "30"), ("seen live", "4")], "Quiet One": []}
        self.songs = {("Old Band", "Old Song"): ["1971-05-01", "2011-06-01"]}

    def _wait(self) -> None:
        if self.gate is not None:
            self.gate.wait(timeout=30)
        if self.fail is not None:
            raise self.fail

    def search_artists(self, name: str) -> list[dict]:
        self.asked.append(("artist", name))
        self._wait()
        if name not in self.artists:
            return []
        return [{"id": f"a-{name}", "name": name, "ext:score": "100", "tag-list": [{"name": tag, "count": count} for tag, count in self.artists[name]]}]

    def search_recordings(self, artist: str, title: str) -> list[dict]:
        self.asked.append(("song", artist, title))
        self._wait()
        dates = self.songs.get((artist, title))
        if dates is None:
            return []
        return [{"id": f"rec-{title}", "title": title, "ext:score": "100", "length": "200000", "artist-credit-phrase": artist, "release-list": [{"status": "Official", "date": date} for date in dates]}]


@pytest.fixture
def brain(monkeypatch: pytest.MonkeyPatch) -> Brain:
    fake = Brain()
    monkeypatch.setattr(musicbrainz_client, "Lookup", lambda: fake)
    monkeypatch.setattr(musicbrainz_client, "configure", lambda *args: fake.configured.append(args))
    return fake


@pytest.fixture
def web(tmp_path: Path) -> SimpleNamespace:
    mixfacts.forget()
    app = build_web(tmp_path, tmp_path / "music")
    app.config.musicbrainz.contact = "someone@example.com"
    return app


def add(web: SimpleNamespace, title: str, artist: str, genre: str | None = None, year: int | None = None, album: str = "Album") -> int:
    with web.ctx.db() as conn:
        cursor = conn.execute(
            "INSERT INTO tracks (file_path, title, artist, album_artist, album, genre, year, is_missing) VALUES (?, ?, ?, ?, ?, ?, ?, 0)",
            (f"/music/{artist}/{album}/{title}.mp3", title, artist, artist, album, genre, year),
        )
        conn.commit()
        return int(cursor.lastrowid)  # type: ignore[arg-type]


def stock(web: SimpleNamespace) -> None:
    """Twelve songs of an artist that has no genre but that MusicBrainz knows, one of an artist that it knows no kind of music of, one of an artist it does not know, and a song with no year."""
    for number in range(12):
        add(web, f"Beat {number}", "Beat Maker", year=1999)
    add(web, "Hush", "Quiet One", year=1999)
    add(web, "Who", "Nobody Knows", year=1999)
    add(web, "Rock Song", "Band", "Rock", 1995)
    add(web, "Old Song", "Old Band", "Rock", None)


def ask(web: SimpleNamespace) -> dict:
    response = web.client.post("/api/tools/mixes/ask")
    assert response.status_code == 200, response.text
    job = web.ctx.jobs.wait(response.json()["job"]["id"], timeout=60)
    assert job.status == "done", job.error
    return job.result


# ============================================================================================================================== what the mixes know


def test_the_info_says_what_the_mixes_know_what_was_asked_and_what_is_left(web: SimpleNamespace) -> None:
    stock(web)

    info = web.client.get("/api/tools/mixes/info").json()

    assert info["contact_set"] is True
    assert info["coverage"]["songs"] == 16 and info["coverage"]["family"] == 2 and info["coverage"]["decade"] == 15
    assert info["artists"] == {"asked": 0, "found": 0, "none": 0, "to_ask": 3}, "the artists with a song of no kind of music"
    assert info["songs"] == {"asked": 0, "found": 0, "none": 0, "to_ask": 1}, "the song with no year"


def test_the_contact_address_is_reported_as_set_only_when_it_has_something_in_it(web: SimpleNamespace) -> None:
    web.config.musicbrainz.contact = "   "

    assert web.client.get("/api/tools/mixes/info").json()["contact_set"] is False


# ============================================================================================================================== asking


def test_the_artists_are_asked_about_and_then_the_songs_and_each_answer_is_kept(web: SimpleNamespace, brain: Brain) -> None:
    stock(web)

    result = ask(web)

    assert brain.asked == [("artist", "Beat Maker"), ("artist", "Quiet One"), ("artist", "Nobody Knows"), ("song", "Old Band", "Old Song")]
    assert result == {"artists": 3, "placed": 1, "songs": 1, "dated": 1, "failed": 0, "stopped": ""}
    info = web.client.get("/api/tools/mixes/info").json()
    assert info["artists"] == {"asked": 3, "found": 1, "none": 2, "to_ask": 0} and info["songs"] == {"asked": 1, "found": 1, "none": 0, "to_ask": 0}
    assert info["coverage"]["family"] == 14 and info["coverage"]["family_musicbrainz"] == 12, "the twelve songs of the artist that MusicBrainz knows"
    assert info["coverage"]["decade_original"] == 1 and info["coverage"]["decade"] == 16


def test_what_was_answered_is_not_asked_again(web: SimpleNamespace, brain: Brain) -> None:
    stock(web)
    ask(web)
    brain.asked.clear()

    response = web.client.post("/api/tools/mixes/ask")

    assert response.status_code == 409 and "nothing to ask" in response.json()["detail"] and brain.asked == []


def test_the_mixes_have_the_songs_that_musicbrainz_placed(web: SimpleNamespace, brain: Brain) -> None:
    stock(web)
    before = {m["id"] for items in web.client.get("/api/mixes").json().values() for m in items}
    assert "family-hip-hop" not in before

    ask(web)
    after = web.client.get("/api/mixes").json()

    assert "family-hip-hop" in {m["id"] for items in after.values() for m in items}, "the shelf is made again when what the mixes know has changed"
    opened = web.client.get("/api/mixes/family-hip-hop", params={"size": 100}).json()
    assert len(opened["tracks"]) == 12 and "MusicBrainz" in opened["why"]


def test_the_job_has_a_title_and_says_what_it_is_asking(web: SimpleNamespace, brain: Brain) -> None:
    stock(web)
    gate = threading.Event()
    brain.gate = gate
    response = web.client.post("/api/tools/mixes/ask")
    job_id = response.json()["job"]["id"]

    assert response.json()["job"]["title"] == "Asking MusicBrainz about 3 artists and 1 song" and response.json()["job"]["kind"] == "mix-facts"
    for _ in range(100):
        if "Beat Maker (1 of 4)" in web.ctx.jobs.get(job_id).message:
            break
        threading.Event().wait(0.05)
    assert "Beat Maker (1 of 4)" in web.ctx.jobs.get(job_id).message
    gate.set()
    web.ctx.jobs.wait(job_id, timeout=60)


def test_it_needs_the_contact_address_that_musicbrainz_asks_for(web: SimpleNamespace, brain: Brain) -> None:
    stock(web)
    web.config.musicbrainz.contact = "  "

    response = web.client.post("/api/tools/mixes/ask")

    assert response.status_code == 409 and "contact email" in response.json()["detail"] and brain.asked == []


def test_the_client_says_who_it_is_with_the_contact_address_without_its_spaces(web: SimpleNamespace, brain: Brain) -> None:
    stock(web)
    web.config.musicbrainz.contact = "  someone@example.com "

    ask(web)

    assert brain.configured == [(web.config.musicbrainz.app_name, web.config.musicbrainz.app_version, "someone@example.com")]


def test_it_is_not_started_while_it_is_already_asking(web: SimpleNamespace, brain: Brain) -> None:
    stock(web)
    gate = threading.Event()
    brain.gate = gate
    first = web.client.post("/api/tools/mixes/ask")

    second = web.client.post("/api/tools/mixes/ask")

    assert second.status_code == 409 and "already being asked" in second.json()["detail"]
    gate.set()
    web.ctx.jobs.wait(first.json()["job"]["id"], timeout=60)


@pytest.mark.parametrize("kind", ["enrich", "years", "tracklists", "song-albums", "fixall"])
def test_it_is_not_started_while_another_job_is_asking_musicbrainz(web: SimpleNamespace, brain: Brain, kind: str) -> None:
    stock(web)
    held = threading.Event()
    blocker = web.ctx.jobs.submit(kind, "Asking", lambda handle: held.wait(timeout=30), lane="network")
    try:
        for _ in range(200):
            if blocker.status == "running":
                break
            threading.Event().wait(0.01)

        response = web.client.post("/api/tools/mixes/ask")

        assert response.status_code == 409 and "already being asked" in response.json()["detail"] and brain.asked == []
    finally:
        held.set()
        web.ctx.jobs.wait(blocker.id, timeout=30)


def test_nothing_is_asked_when_there_is_nothing_to_ask(web: SimpleNamespace, brain: Brain) -> None:
    add(web, "Fine", "Band", "Rock", 1994)

    response = web.client.post("/api/tools/mixes/ask")

    assert response.status_code == 409 and "nothing to ask" in response.json()["detail"] and brain.asked == []


# ============================================================================================================================== when it goes wrong


def test_three_failures_in_a_row_stop_it_and_what_was_answered_before_is_kept(web: SimpleNamespace, brain: Brain) -> None:
    stock(web)
    for number in range(3):
        add(web, f"Song {number}", f"Extra Artist {number}")
    calls = []
    answer = brain.search_artists

    def breaking(name: str) -> list[dict]:
        calls.append(name)
        if len(calls) > 1:
            raise OSError("no network")
        return answer(name)

    brain.search_artists = breaking  # type: ignore[method-assign]

    result = ask(web)

    assert len(calls) == 4, "one answer, then three failures in a row, and no more"
    assert result["artists"] == 1 and result["failed"] == 3 and result["stopped"].startswith("MusicBrainz did not answer (OSError); stopped after 1 question of ")
    with web.ctx.db() as conn:
        assert conn.execute("SELECT COUNT(*) FROM artist_genres").fetchone()[0] == 1


def test_a_failure_in_between_does_not_stop_it_and_is_told_in_the_log(web: SimpleNamespace, brain: Brain) -> None:
    stock(web)
    answer = brain.search_artists
    seen = []

    def sometimes(name: str) -> list[dict]:
        seen.append(name)
        if len(seen) in (2, 4):
            raise TimeoutError("slow")
        return answer(name)

    brain.search_artists = sometimes  # type: ignore[method-assign]
    response = web.client.post("/api/tools/mixes/ask")
    job_id = response.json()["job"]["id"]
    job = web.ctx.jobs.wait(job_id, timeout=60)

    assert job.status == "done" and job.result["failed"] == 1 and job.result["stopped"] == "" and job.result["artists"] == 2 and job.result["songs"] == 1
    assert web.client.get(f"/api/jobs/{job_id}").json()["log"] == ["Quiet One: TimeoutError"]


def test_failures_that_are_not_in_a_row_do_not_stop_it(web: SimpleNamespace, brain: Brain) -> None:
    stock(web)
    for number in range(5):
        add(web, f"Song {number}", f"Extra Artist {number}")
    answer = brain.search_artists
    seen = []

    def every_other(name: str) -> list[dict]:
        seen.append(name)
        if len(seen) % 2 == 0:
            raise TimeoutError("slow")
        return answer(name)

    brain.search_artists = every_other  # type: ignore[method-assign]

    result = ask(web)

    assert result["failed"] == 4 and result["stopped"] == "" and result["artists"] == 4 and result["songs"] == 6, "(the songs have no year, so they are asked about too)"


def test_a_song_that_musicbrainz_knows_nothing_of_is_asked_about_and_is_not_dated(web: SimpleNamespace, brain: Brain) -> None:
    add(web, "Obscure", "Band", "Rock", None)
    add(web, "Old Song", "Old Band", "Rock", None)

    result = ask(web)

    assert result == {"artists": 0, "placed": 0, "songs": 2, "dated": 1, "failed": 0, "stopped": ""}
    assert web.client.get("/api/tools/mixes/info").json()["songs"] == {"asked": 2, "found": 1, "none": 1, "to_ask": 0}


def test_a_stop_keeps_what_was_done(web: SimpleNamespace, brain: Brain) -> None:
    stock(web)
    gate = threading.Event()
    brain.gate = gate
    response = web.client.post("/api/tools/mixes/ask")
    job_id = response.json()["job"]["id"]
    for _ in range(100):
        if brain.asked:
            break
        threading.Event().wait(0.05)
    web.ctx.jobs.cancel(job_id)
    gate.set()
    job = web.ctx.jobs.wait(job_id, timeout=60)

    assert job.status == "cancelled"
    with web.ctx.db() as conn:
        assert conn.execute("SELECT COUNT(*) FROM artist_genres").fetchone()[0] == 1, "the answer that was being waited for when the stop came"

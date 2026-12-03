"""Album tracklists over HTTP: the look-up job (which albums it asks about, what it keeps, what it does when the network fails or the person stops it) and the albums the library has only in part."""

from __future__ import annotations

import threading
from pathlib import Path
from types import SimpleNamespace

import pytest

from musictoolkit.ingest import tracklistcache
from musictoolkit.ingest.tracklists import Found, Match, Track, Tracklist, outline
from musictoolkit.integrations import musicbrainz_client
from musictoolkit.web import queries
from musictoolkit.web.routers import tracklists as router
from tests.conftest import build_music_dir, build_web, make_track

WALL = ["In the Flesh?", "The Thin Ice", "Another Brick in the Wall, Part 1", "The Happiest Days of Our Lives", "Mother", "Goodbye Blue Sky"]
ANIMALS = ["Dogs", "Pigs (Three Different Ones)", "Sheep", "Pigs on the Wing"]


def group(title: str, artist: str, *, id: str) -> dict:
    return {
        "id": id, "title": title, "ext:score": "100", "primary-type": "Album", "type": "Album", "artist-credit": [{"name": artist, "artist": {"id": f"ar-{artist}", "name": artist}}],
        "artist-credit-phrase": artist, "release-count": 10,
    }


def full(id: str, titles: list[str], title: str, artist: str) -> dict:
    return {
        "id": id, "title": title, "date": "1979", "artist-credit-phrase": artist,
        "medium-list": [{"position": "1", "track-count": len(titles), "track-list": [{"position": str(n), "length": "180000", "recording": {"id": f"rec-{id}-{n}", "title": name}} for n, name in enumerate(titles, start=1)]}],
    }


class Brain:
    """MusicBrainz, as far as the look-up asks of it: two albums it knows, and the questions that were put to it."""

    def __init__(self) -> None:
        self.asked: list[tuple[str, str]] = []
        self.configured: list[tuple] = []  # (what the client was told of who it is: the name of the app, its version, the contact address)
        self.fail: Exception | None = None
        self.gate: threading.Event | None = None
        self.knows = {
            "The Wall": ("Pink Floyd", "g-wall", "r-wall", WALL + ["Hey You", "Comfortably Numb"]),
            "Animals": ("Pink Floyd", "g-animals", "r-animals", ANIMALS),
        }

    def search_groups(self, query: str) -> list[dict]:
        self.asked.append(("search", query))
        if self.gate is not None:
            self.gate.wait(timeout=30)
        if self.fail is not None:
            raise self.fail
        return [group(title, artist, id=gid) for title, (artist, gid, _rid, _tracks) in self.knows.items() if f'"{title}"' in query]

    def releases_of(self, group_id: str) -> list[dict]:
        self.asked.append(("editions", group_id))
        return [{"id": rid, "status": "Official", "date": "1979", "medium-list": [{"position": "1", "track-count": len(tracks), "track-list": []}]} for _t, (_a, gid, rid, tracks) in self.knows.items() if gid == group_id]

    def release(self, release_id: str) -> dict | None:
        self.asked.append(("release", release_id))
        for title, (artist, _gid, rid, tracks) in self.knows.items():
            if rid == release_id:
                return full(rid, tracks, title, artist)
        return None


@pytest.fixture
def brain(monkeypatch: pytest.MonkeyPatch) -> Brain:
    fake = Brain()
    monkeypatch.setattr(musicbrainz_client, "Lookup", lambda: fake)
    monkeypatch.setattr(musicbrainz_client, "configure", lambda *args: fake.configured.append(args))
    return fake


@pytest.fixture
def web(tmp_path: Path) -> SimpleNamespace:
    app = build_web(tmp_path, tmp_path / "music")
    app.config.musicbrainz.contact = "someone@example.com"
    return app


def add(web: SimpleNamespace, title: str, album: str, artist: str = "Pink Floyd", *, track: int | None = None, disc: int | None = None) -> int:
    with web.ctx.db() as conn:
        cursor = conn.execute(
            "INSERT INTO tracks (file_path, title, artist, album_artist, album, track_number, disc_number, is_missing) VALUES (?, ?, ?, ?, ?, ?, ?, 0)",
            (f"/music/{artist}/{album}/{title}.mp3", title, artist, artist, album, track, disc),
        )
        conn.commit()
        return int(cursor.lastrowid)  # type: ignore[arg-type]


def stock(web: SimpleNamespace) -> dict[str, list[int]]:
    """The library holds three songs of The Wall (named in the order of the alphabet, with no numbers) and two of Animals; and an album that MusicBrainz does not know."""
    return {
        "wall": [add(web, title, "The Wall") for title in sorted(WALL[:3])],
        "animals": [add(web, "Sheep", "Animals"), add(web, "Dogs", "Animals")],
        "unknown": [add(web, "One", "Home Recording", "Me"), add(web, "Two", "Home Recording", "Me")],
    }


def in_part(web: SimpleNamespace, count: int) -> None:
    """`count` albums of two songs each, every one found on MusicBrainz with three tracks (so each misses one song), by artists named in the order of the numbers."""
    with web.ctx.db() as conn:
        for number in range(count):
            artist, album = f"Artist {number:03d}", f"Album {number:03d}"
            for title in ("One", "Two"):
                conn.execute(
                    "INSERT INTO tracks (file_path, title, artist, album_artist, album, is_missing) VALUES (?, ?, ?, ?, ?, 0)", (f"/music/{artist}/{album}/{title}.mp3", title, artist, artist, album)
                )
            tracks = [Track(1, place, title, 1000, f"rec-{number}-{place}") for place, title in enumerate(("One", "Two", "Three"), start=1)]
            tracklistcache.save(conn, artist, album, Found(Tracklist(f"r{number}", f"g{number}", artist, album, 2000, tracks), Match()), 2)
        conn.commit()


def start(web: SimpleNamespace, **body) -> dict:
    response = web.client.post("/api/tools/tracklists/start", json=body)
    assert response.status_code == 200, response.text
    job = web.ctx.jobs.wait(response.json()["job"]["id"], timeout=60)
    assert job.status == "done", job.error
    return job.result


def order(web: SimpleNamespace) -> dict[int, tuple[int, int]]:
    with web.ctx.db() as conn:
        return {row["track_id"]: (row["disc"], row["position"]) for row in conn.execute("SELECT * FROM track_order").fetchall()}


# ============================================================================================================================== the look-up


def test_the_albums_of_the_library_are_asked_about_and_what_is_found_is_kept(web: SimpleNamespace, brain: Brain) -> None:
    ids = stock(web)

    result = start(web)

    assert result == {"asked": 3, "found": 2, "none": 1, "failed": 0, "stopped": ""}
    with web.ctx.db() as conn:
        rows = {row["album"]: row for row in conn.execute("SELECT * FROM tracklists").fetchall()}
    assert rows["The Wall"]["status"] == "found" and rows["The Wall"]["release_mbid"] == "r-wall" and rows["The Wall"]["songs"] == 3
    assert rows["Animals"]["status"] == "found"
    assert rows["Home Recording"]["status"] == "none"
    assert order(web)[ids["wall"][0]] == (1, 3)  # (the song that is first in the library, "Another Brick in the Wall", is the third track)
    assert len(order(web)) == 5


def test_the_biggest_album_is_asked_about_first(web: SimpleNamespace, brain: Brain) -> None:
    stock(web)
    add(web, "Extra", "The Wall")

    start(web)

    assert [query for kind, query in brain.asked if kind == "search"][0].startswith('releasegroup:"The Wall"')


def test_the_songs_are_put_in_the_order_of_the_album_not_the_alphabet(web: SimpleNamespace, brain: Brain) -> None:
    stock(web)

    start(web)

    by_title = {}
    with web.ctx.db() as conn:
        for row in conn.execute("SELECT t.title, o.disc, o.position FROM track_order o JOIN tracks t ON t.id = o.track_id").fetchall():
            by_title[row["title"]] = (row["disc"], row["position"])
    assert by_title == {
        "In the Flesh?": (1, 1), "The Thin Ice": (1, 2), "Another Brick in the Wall, Part 1": (1, 3), "Dogs": (1, 1), "Sheep": (1, 3),
    }


def test_what_was_found_is_not_asked_about_again_and_what_was_not_is_not_asked_for_a_month(web: SimpleNamespace, brain: Brain) -> None:
    stock(web)
    start(web)
    brain.asked.clear()

    response = web.client.post("/api/tools/tracklists/start", json={})

    assert response.status_code == 409 and "already" in response.json()["detail"]
    assert brain.asked == []


def test_asking_for_everything_again_asks_about_all_the_albums_even_those_found(web: SimpleNamespace, brain: Brain) -> None:
    stock(web)
    start(web)
    brain.asked.clear()

    result = start(web, force=True)

    assert result["asked"] == 3 and len([call for call in brain.asked if call[0] == "search"]) == 3


def test_one_album_can_be_asked_about_whether_it_was_before_or_not(web: SimpleNamespace, brain: Brain) -> None:
    stock(web)
    start(web)
    brain.asked.clear()
    key = queries.album_key("Pink Floyd", "The Wall")

    result = start(web, album=key)

    assert result["asked"] == 1 and [call for call in brain.asked if call[0] == "search"] == [("search", 'releasegroup:"The Wall" AND artist:"Pink Floyd"')]


def test_the_job_says_which_album_it_is_at_and_has_a_title(web: SimpleNamespace, brain: Brain) -> None:
    stock(web)
    gate = threading.Event()
    brain.gate = gate
    response = web.client.post("/api/tools/tracklists/start", json={})
    job_id = response.json()["job"]["id"]

    assert response.json()["job"]["title"] == "Looking up 3 albums on MusicBrainz" and response.json()["job"]["kind"] == "tracklists"
    for _ in range(100):
        message = web.ctx.jobs.get(job_id).message
        if "The Wall by Pink Floyd (1 of 3)" in message:
            break
        threading.Event().wait(0.05)
    assert "The Wall by Pink Floyd (1 of 3)" in web.ctx.jobs.get(job_id).message
    gate.set()
    web.ctx.jobs.wait(job_id, timeout=60)


def test_the_title_of_a_look_up_of_one_album_names_it(web: SimpleNamespace, brain: Brain) -> None:
    stock(web)

    response = web.client.post("/api/tools/tracklists/start", json={"album": queries.album_key("Pink Floyd", "Animals")})

    assert response.json()["job"]["title"] == "Looking up the tracklist of Animals"
    web.ctx.jobs.wait(response.json()["job"]["id"], timeout=60)


def test_it_needs_the_contact_address_that_musicbrainz_asks_for(web: SimpleNamespace, brain: Brain) -> None:
    stock(web)
    web.config.musicbrainz.contact = "  "

    response = web.client.post("/api/tools/tracklists/start", json={})

    assert response.status_code == 409 and "contact email" in response.json()["detail"]
    assert brain.asked == []


def test_a_look_up_that_is_running_is_not_started_twice(web: SimpleNamespace, brain: Brain) -> None:
    stock(web)
    gate = threading.Event()
    brain.gate = gate
    first = web.client.post("/api/tools/tracklists/start", json={})

    second = web.client.post("/api/tools/tracklists/start", json={"force": True})

    assert second.status_code == 409 and "already running" in second.json()["detail"]
    gate.set()
    web.ctx.jobs.wait(first.json()["job"]["id"], timeout=60)


def test_a_look_up_goes_on_beside_a_job_that_writes_the_library_and_does_not_wait_for_it(web: SimpleNamespace, brain: Brain) -> None:
    stock(web)
    held = threading.Event()

    def hold(handle) -> None:
        held.wait(timeout=30)

    blocker = web.ctx.jobs.submit("tags", "Writing tags", hold)  # (in the lane of everything that writes the library, which one job takes at a time)
    try:
        for _ in range(200):
            if blocker.status == "running":
                break
            threading.Event().wait(0.01)
        response = web.client.post("/api/tools/tracklists/start", json={})

        job = web.ctx.jobs.wait(response.json()["job"]["id"], timeout=10)

        assert job.status == "done" and job.result["asked"] == 3
        assert web.ctx.jobs.get(blocker.id).status == "running"
    finally:
        held.set()
        web.ctx.jobs.wait(blocker.id, timeout=30)


def test_the_client_says_who_it_is_with_the_contact_address_of_the_settings_without_its_spaces(web: SimpleNamespace, brain: Brain) -> None:
    stock(web)
    web.config.musicbrainz.contact = "  someone@example.com "

    start(web)

    assert brain.configured == [(web.config.musicbrainz.app_name, web.config.musicbrainz.app_version, "someone@example.com")]
    assert web.config.musicbrainz.app_name and web.config.musicbrainz.app_version


def test_a_failure_is_told_in_the_log_of_the_job_with_the_album_and_the_kind_of_failure(web: SimpleNamespace, brain: Brain) -> None:
    stock(web)
    brain.fail = OSError("no network")
    response = web.client.post("/api/tools/tracklists/start", json={})
    job_id = response.json()["job"]["id"]
    web.ctx.jobs.wait(job_id, timeout=60)

    log = web.client.get(f"/api/jobs/{job_id}").json()["log"]

    assert log == ["The Wall by Pink Floyd: OSError", "Home Recording by Me: OSError", "Animals by Pink Floyd: OSError"]  # (the biggest album first, then the two of two songs by the name of the artist)


def test_an_album_that_is_not_in_the_library_is_not_found(web: SimpleNamespace, brain: Brain) -> None:
    stock(web)

    response = web.client.post("/api/tools/tracklists/start", json={"album": queries.album_key("Nobody", "Nothing")})

    assert response.status_code == 404
    assert web.client.post("/api/tools/tracklists/start", json={"album": "not a key"}).status_code == 404


def test_nothing_is_asked_when_the_library_has_no_album_that_is_due(web: SimpleNamespace, brain: Brain) -> None:
    add(web, "Single", "Alone")

    response = web.client.post("/api/tools/tracklists/start", json={})

    assert response.status_code == 409 and brain.asked == []


def test_a_stop_keeps_what_was_done(web: SimpleNamespace, brain: Brain) -> None:
    stock(web)
    gate = threading.Event()
    brain.gate = gate
    response = web.client.post("/api/tools/tracklists/start", json={})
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
        kept = conn.execute("SELECT COUNT(*) FROM tracklists").fetchone()[0]
    assert kept == 1  # (the album that was being asked about when the stop came was answered; the others were not asked)


def test_a_failure_of_the_network_leaves_the_album_to_be_asked_about_again(web: SimpleNamespace, brain: Brain) -> None:
    stock(web)
    brain.fail = OSError("no network")

    result = start(web)

    assert result["failed"] == 3 and result["asked"] == 0 and "MusicBrainz did not answer (OSError)" in result["stopped"]
    with web.ctx.db() as conn:
        assert conn.execute("SELECT COUNT(*) FROM tracklists").fetchone()[0] == 0
    brain.fail = None
    assert start(web)["asked"] == 3


def test_it_stops_after_three_failures_in_a_row_and_not_before(web: SimpleNamespace, brain: Brain) -> None:
    for number in range(5):
        add(web, "A", f"Album {number}")
        add(web, "B", f"Album {number}")
    brain.fail = OSError("down")

    result = start(web)

    assert result["failed"] == 3 and len([call for call in brain.asked if call[0] == "search"]) == 3
    assert result["stopped"].startswith("MusicBrainz did not answer (OSError); stopped after 0 albums of 5.")


def test_one_failure_is_passed_over_and_a_success_after_it_starts_the_count_again(web: SimpleNamespace, brain: Brain) -> None:
    for number in range(5):
        add(web, "A", f"Album {number}")
        add(web, "B", f"Album {number}")
    answers = iter([OSError("blip"), None, OSError("blip"), OSError("blip"), None])

    def search(query: str) -> list[dict]:
        outcome = next(answers)
        if outcome is not None:
            raise outcome
        return []

    brain.search_groups = search  # type: ignore[method-assign]

    result = start(web)

    assert result == {"asked": 2, "found": 0, "none": 2, "failed": 3, "stopped": ""}
    with web.ctx.db() as conn:
        assert conn.execute("SELECT COUNT(*) FROM tracklists").fetchone()[0] == 2  # (the three that were not answered are asked about next time)


def test_songs_that_came_since_are_put_in_their_places_when_the_next_look_up_starts(web: SimpleNamespace, brain: Brain) -> None:
    stock(web)
    start(web)
    late = add(web, "Mother", "The Wall")
    assert late not in order(web)

    start(web, album=queries.album_key("Pink Floyd", "Animals"))

    assert order(web)[late] == (1, 5)


# ============================================================================================================================== songs that come by a scan


def scan_log(app: SimpleNamespace) -> list[str]:
    """Scan the library and say what the job wrote in its log."""
    response = app.client.post("/api/library/scan")
    assert response.status_code == 200, response.text
    job_id = response.json()["job"]["id"]
    job = app.ctx.jobs.wait(job_id, timeout=60)
    assert job.status == "done", job.error
    return app.client.get(f"/api/jobs/{job_id}").json()["log"]


def keep_northern_lights(app: SimpleNamespace, album: str = "Northern Lights", artist: str = "Aurora Vale", songs_missing: tuple[str, ...] = ("Aurora",)) -> None:
    """MusicBrainz was asked about an album of the library and had it with the songs that are in the library and the ones named here between them."""
    with app.ctx.db() as conn:
        have = tracklistcache.songs_of(conn, artist, album)
        titles = [song.title for song in have]
        tracks = [Track(1, place, title, 1000, f"rec-{place}") for place, title in enumerate([titles[0], *songs_missing, *titles[1:]], start=1)]
        listed = Tracklist("r1", "g1", artist, album, 2019, tracks)
        tracklistcache.save(conn, artist, album, Found(listed, Match()), len(have))
        tracklistcache.arrange(conn, have, outline(have, listed))
        conn.commit()


def titles_of(app: SimpleNamespace, artist: str, album: str) -> list[str]:
    return [item["title"] for item in app.client.get("/api/tracks", params={"album": queries.album_key(artist, album)}).json()["items"]]


def test_a_scan_puts_a_song_that_came_in_its_place_on_the_album_and_says_so(tmp_path: Path) -> None:
    music = build_music_dir(tmp_path / "music")
    app = build_web(tmp_path, music)
    scan_log(app)
    keep_northern_lights(app)
    assert titles_of(app, "Aurora Vale", "Northern Lights") == ["Glacier", "Polar Night", "Drift"]
    make_track(music / "Aurora Vale" / "Northern Lights", "09 - Aurora.mp3", title="Aurora", artist="Aurora Vale", albumartist="Aurora Vale", album="Northern Lights", tracknumber=9, date="2019", genre="Electronic")

    log = scan_log(app)

    assert titles_of(app, "Aurora Vale", "Northern Lights") == ["Glacier", "Aurora", "Polar Night", "Drift"]  # (not last, where the number in its tags puts it)
    assert "Put the songs of 1 album in the order of their tracklists again" in log
    assert not any("order of their tracklists" in line for line in scan_log(app))  # (a scan after that, when nothing came, says nothing of it)


def test_a_scan_says_how_many_albums_it_put_in_order_again(tmp_path: Path) -> None:
    music = build_music_dir(tmp_path / "music")
    app = build_web(tmp_path, music)
    scan_log(app)
    keep_northern_lights(app)
    keep_northern_lights(app, "Static Hearts", "Mara Quinn", songs_missing=("Static",))
    make_track(music / "Aurora Vale" / "Northern Lights", "09 - Aurora.mp3", title="Aurora", artist="Aurora Vale", albumartist="Aurora Vale", album="Northern Lights", tracknumber=9)
    make_track(music / "Mara Quinn" / "Static Hearts", "09 - Static.mp3", title="Static", artist="Mara Quinn", albumartist="Mara Quinn", album="Static Hearts", tracknumber=9)

    log = scan_log(app)

    assert "Put the songs of 2 albums in the order of their tracklists again" in log
    assert titles_of(app, "Mara Quinn", "Static Hearts") == ["Wires", "Static", "Neon Rain", "Signal Fade"]


def test_a_scan_that_cannot_put_the_songs_in_order_is_still_a_scan(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    app = build_web(tmp_path, build_music_dir(tmp_path / "music"))

    def broken(conn):
        raise RuntimeError("no order today")

    monkeypatch.setattr(tracklistcache, "rearrange", broken)

    log = scan_log(app)

    assert "Could not put the songs in the order of their tracklists (RuntimeError)" in log
    assert len(app.client.get("/api/tracks", params={"limit": 100}).json()["items"]) == 9  # (the songs were scanned all the same)


# ============================================================================================================================== what the page shows


def test_the_figures_say_how_many_albums_were_asked_about_and_how_many_are_incomplete(web: SimpleNamespace, brain: Brain) -> None:
    stock(web)
    before = web.client.get("/api/tools/tracklists/info").json()
    start(web)

    after = web.client.get("/api/tools/tracklists/info").json()

    assert before["contact_set"] is True and before["albums"] == 3 and before["found"] == 0 and before["due"] == 3 and before["incomplete"] == {"albums": 0, "songs": 0}
    assert (after["found"], after["none"], after["due"]) == (2, 1, 0)
    assert after["incomplete"] == {"albums": 2, "songs": (8 - 3) + (4 - 2)}
    assert after["last"]


def test_the_figures_say_when_the_contact_address_is_missing(web: SimpleNamespace) -> None:
    web.config.musicbrainz.contact = ""

    assert web.client.get("/api/tools/tracklists/info").json()["contact_set"] is False


def test_the_albums_that_are_incomplete_are_listed_with_what_is_missing_first(web: SimpleNamespace, brain: Brain) -> None:
    stock(web)
    start(web)

    listed = web.client.get("/api/tools/tracklists/albums").json()

    assert listed["total"] == 2
    assert [(item["artist"], item["album"], item["have"], item["total"], item["missing"], item["year"]) for item in listed["items"]] == [("Pink Floyd", "The Wall", 3, 8, 5, 1979), ("Pink Floyd", "Animals", 2, 4, 2, 1979)]
    assert queries.parse_album_key(listed["items"][0]["key"]) == ("Pink Floyd", "The Wall")


def test_a_complete_album_is_not_listed(web: SimpleNamespace, brain: Brain) -> None:
    for title in ANIMALS:
        add(web, title, "Animals")
    start(web)

    assert web.client.get("/api/tools/tracklists/albums").json() == {"total": 0, "items": []}


def test_the_list_is_cut_into_pages(web: SimpleNamespace, brain: Brain) -> None:
    stock(web)
    start(web)

    page = web.client.get("/api/tools/tracklists/albums", params={"offset": 1, "limit": 1}).json()

    assert page["total"] == 2 and [item["album"] for item in page["items"]] == ["Animals"]
    assert web.client.get("/api/tools/tracklists/albums", params={"offset": -5, "limit": 0}).json()["items"][0]["album"] == "The Wall"
    assert len(web.client.get("/api/tools/tracklists/albums", params={"limit": 10_000}).json()["items"]) == 2


def test_a_page_holds_fifty_albums_and_the_total_is_that_of_all_the_albums_in_part(web: SimpleNamespace) -> None:
    in_part(web, 53)

    first = web.client.get("/api/tools/tracklists/albums").json()
    rest = web.client.get("/api/tools/tracklists/albums", params={"offset": 50}).json()

    assert first["total"] == 53 and [item["album"] for item in first["items"]] == [f"Album {number:03d}" for number in range(50)]
    assert rest["total"] == 53 and [item["album"] for item in rest["items"]] == ["Album 050", "Album 051", "Album 052"]
    assert web.client.get("/api/tools/tracklists/info").json()["incomplete"] == {"albums": 53, "songs": 53}


def test_a_page_is_never_longer_than_the_most_that_a_page_may_hold(web: SimpleNamespace, brain: Brain, monkeypatch: pytest.MonkeyPatch) -> None:
    stock(web)
    start(web)
    monkeypatch.setattr(router, "MAX_PAGE", 1)

    page = web.client.get("/api/tools/tracklists/albums", params={"limit": 10_000}).json()

    assert page["total"] == 2 and [item["album"] for item in page["items"]] == ["The Wall"]


def test_it_needs_the_token_like_everything_else(tmp_path: Path) -> None:
    app = build_web(tmp_path, tmp_path / "music", token="secret")

    assert app.client.get("/api/tools/tracklists/info").status_code == 401
    assert app.client.post("/api/tools/tracklists/start", json={}).status_code == 401

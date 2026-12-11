"""Fix albums over HTTP: looking, the list of what would be written, writing what is chosen (as the one undoable batch of tag edits that Edit tags makes), and what is refused."""

from __future__ import annotations

from pathlib import Path

import json
import threading

import mutagen
import pytest

from musictoolkit.ingest import tagwrite
from musictoolkit.web.routers import fixalbums
from tests.conftest import build_web, make_track, scan
from tests.test_albumfix_library import build_library, library_albums

URL = "/api/tools/albums"
HISTORY = (
    "INSERT INTO play_history (track_id, source, played_at_epoch, ms_played, raw_artist_name, raw_track_name, raw_album_name) VALUES (NULL, 'spotify_import', 1700000000, 200000, "
    "'Dead Kennedys', 'Life Sentence', 'Give Me Convenience or Give Me Death')"
)


def finished(web, response) -> dict:
    assert response.status_code == 200, response.text
    job = web.ctx.jobs.wait(response.json()["job"]["id"], timeout=60)
    assert job.status == "done", job.error
    return job.result


def look(web) -> dict:
    """Looks at the library; the answer is the job's result and the job id the list is held under."""
    response = web.client.post(f"{URL}/scan")
    result = finished(web, response)
    return {**result, "job_id": response.json()["job"]["id"]}


def album_tags(path: Path) -> dict[str, str]:
    audio = mutagen.File(path, easy=True)
    return {key: audio.tags[key][0] for key in audio.tags.keys()}


@pytest.fixture
def library(tmp_path: Path):
    files = build_library(tmp_path / "music")
    web = build_web(tmp_path, tmp_path / "music")
    scan(web)
    with web.ctx.db() as conn:
        conn.execute(HISTORY)
        conn.commit()
    return web, files


def fix_ids(web, job_id: str) -> dict[str, int]:
    items = web.client.get(f"{URL}/fixes/{job_id}", params={"limit": 100}).json()["items"]
    return {item["album"]: item["id"] for item in items}


# ============================================================================================================================== looking


def test_before_a_look_the_page_is_told_the_albums_the_history_and_that_there_is_no_list(library) -> None:
    web, _ = library

    info = web.client.get(f"{URL}/info").json()

    assert info == {"has_folders": True, "contact_set": False, "albums": 12, "one_song": 9, "history": {"plays": 1, "with_album": 1}, "found": {"asked": 0, "found": 0, "none": 0}, "batches": [], "scan": None}


def test_a_look_tells_what_it_found_and_runs_as_its_own_kind_of_job(library) -> None:
    web, _ = library

    response = web.client.post(f"{URL}/scan")
    job = web.ctx.jobs.wait(response.json()["job"]["id"], timeout=60)

    assert (job.kind, job.title, job.status) == ("albums-scan", "Looking for albums in pieces", "done")
    assert job.result == {
        "songs": 15, "albums_before": 12, "albums_after": 5, "one_song_before": 9, "one_song_after": 1, "unwritable": 0, "fixes": 4, "edited_songs": 11, "named_songs": 1,
        "left": 0, "years_to_ask": 0, "found_to_ask": 0, "kinds": {"artists": 0, "join": 2, "compilation": 1, "years": 0, "numbered": 0, "names": 1}, "history": {"plays": 1, "with_album": 1},
    }


def test_the_look_is_kept_for_the_page_to_come_back_to(library) -> None:
    web, _ = library
    seen = look(web)

    info = web.client.get(f"{URL}/info").json()

    assert info["scan"] == {"job_id": seen["job_id"], **{key: value for key, value in seen.items() if key != "job_id"}}


def test_a_look_is_refused_when_there_is_no_music_folder(tmp_path: Path) -> None:
    web = build_web(tmp_path, None)

    refused = web.client.post(f"{URL}/scan")

    assert refused.status_code == 409 and refused.json()["detail"] == "Add a music folder first"
    assert web.client.get(f"{URL}/info").json()["has_folders"] is False


def test_it_needs_the_token_like_everything_else(tmp_path: Path) -> None:
    web = build_web(tmp_path, None, token="secret")

    assert web.client.get(f"{URL}/info").status_code == 401
    assert web.client.get(f"{URL}/info", headers={"x-mtk-token": "secret"}).status_code == 200
    assert web.client.post(f"{URL}/scan").status_code == 401


# ============================================================================================================================== the list


def test_the_list_has_the_albums_in_the_order_of_their_kind_with_what_will_be_written(library) -> None:
    web, _ = library
    job_id = look(web)["job_id"]

    page = web.client.get(f"{URL}/fixes/{job_id}").json()

    assert page["total"] == 4
    assert [(item["id"], item["kind"], item["album"], item["artist"], item["songs"], item["changed"]) for item in page["items"]] == [
        (0, "join", "The Wall", "Pink Floyd", 4, 4), (1, "join", "Late Registration", "Kanye West", 4, 3), (2, "compilation", "Now 54", "Various Artists", 3, 3),
        (3, "names", "Give Me Convenience or Give Me Death", "Dead Kennedys", 3, 1),
    ]
    late = page["items"][1]
    assert late["artist_set"] == 3 and late["album_set"] == 0 and late["named"] == 0 and late["folders"] == ["Late Registration"]
    assert {(source["credit"], source["songs"]) for source in late["sources"]} == {("Kanye West, Adam Levine", 1), ("Kanye West, Lupe Fiasco", 1), ("Kanye West, Jamie Foxx", 1)}
    assert [(row["title"], row["artist_from"], row["artist_to"]) for row in late["rows"]] == [
        ("Heard 'Em Say", "Kanye West, Adam Levine", "Kanye West"), ("Touch the Sky", "Kanye West, Lupe Fiasco", "Kanye West"), ("Gold Digger", "Kanye West, Jamie Foxx", "Kanye West"),
    ]
    named = page["items"][3]["rows"][0]
    assert (named["title"], named["album_from"], named["album_to"], named["plays"], named["also"]) == ("Life Sentence", "Life Sentence", "Give Me Convenience or Give Me Death", 1, [])


def test_the_list_is_cut_into_pages_and_can_be_narrowed_to_a_kind(library) -> None:
    web, _ = library
    job_id = look(web)["job_id"]

    first = web.client.get(f"{URL}/fixes/{job_id}", params={"limit": 3}).json()
    rest = web.client.get(f"{URL}/fixes/{job_id}", params={"offset": 3, "limit": 3}).json()
    joined = web.client.get(f"{URL}/fixes/{job_id}", params={"kind": "join"}).json()
    nothing = web.client.get(f"{URL}/fixes/{job_id}", params={"offset": 99}).json()

    assert (first["total"], len(first["items"]), len(rest["items"]), rest["items"][0]["id"]) == (4, 3, 1, 3)
    assert (joined["total"], [item["id"] for item in joined["items"]]) == (2, [0, 1])
    assert nothing == {"total": 4, "items": []}
    assert len(web.client.get(f"{URL}/fixes/{job_id}", params={"limit": 0}).json()["items"]) == 1  # (at least one)
    assert web.client.get(f"{URL}/fixes/{job_id}", params={"kind": "other"}).status_code == 422


def test_every_album_of_the_list_is_told_in_a_few_figures_so_that_a_choice_can_be_counted(library) -> None:
    web, _ = library
    job_id = look(web)["job_id"]

    index = web.client.get(f"{URL}/index/{job_id}").json()

    assert [(item["id"], item["kind"], item["changed"], len(item["song_ids"])) for item in index["items"]] == [(0, "join", 4, 4), (1, "join", 3, 3), (2, "compilation", 3, 3), (3, "names", 1, 1)]
    with web.ctx.db() as conn:
        known = {row["id"] for row in conn.execute("SELECT id FROM tracks")}
    assert all(set(item["song_ids"]) <= known and len(set(item["song_ids"])) == item["changed"] for item in index["items"])


def test_a_list_that_is_not_the_last_look_is_out_of_date(library) -> None:
    web, _ = library
    first = look(web)["job_id"]
    second = look(web)["job_id"]

    old = web.client.get(f"{URL}/fixes/{first}")

    assert old.status_code == 409 and old.json()["detail"] == "That list is out of date. Look again."
    assert web.client.get(f"{URL}/fixes/{second}").status_code == 200
    assert web.client.get(f"{URL}/left/{first}").status_code == 409
    assert web.client.get(f"{URL}/index/{first}").status_code == 409
    assert web.client.get(f"{URL}/fixes/nothing").status_code == 409


def test_what_was_left_alone_is_listed_with_the_reason(tmp_path: Path) -> None:
    folder = tmp_path / "music" / "Hits"
    for number, artist in enumerate(["A", "A feat. B", "A", "A, C"], start=1):
        make_track(folder, f"{number}.mp3", title=f"Song {number}", artist=artist, album="Hits", tracknumber=1 if number != 2 else 2)
    web = build_web(tmp_path, tmp_path / "music")
    scan(web)
    job_id = look(web)["job_id"]

    left = web.client.get(f"{URL}/left/{job_id}").json()

    assert left == {"total": 1, "items": [{"album": "Hits", "songs": 4, "why": "two of the songs have the same disc and track number and are not the same song, so this may be two albums with one name"}]}
    assert web.client.get(f"{URL}/fixes/{job_id}").json() == {"total": 0, "items": []}


# ============================================================================================================================== writing


def test_the_albums_that_are_chosen_are_written_and_the_others_are_not(library) -> None:
    web, files = library
    job_id = look(web)["job_id"]
    ids = fix_ids(web, job_id)

    response = web.client.post(f"{URL}/apply", json={"job_id": job_id, "ids": [ids["Late Registration"]]})
    job = web.ctx.jobs.wait(response.json()["job"]["id"], timeout=60)

    assert (job.kind, job.title, job.status) == ("tags", "Writing album tags to 3 songs", "done")
    assert (job.result["edited"], job.result["unchanged"], job.result["errors"], job.result["albums"], job.result["stale"]) == (3, 0, [], 1, 0)
    assert album_tags(files["Gold Digger"])["albumartist"] == "Kanye West"
    assert "albumartist" not in album_tags(files["Song B"])  # (the compilation was not chosen)
    assert album_tags(files["Hey You"])["album"] == "The Wall [Disc 2]"
    with web.ctx.db() as conn:
        assert library_albums(conn) == (9, 5)


def test_what_is_written_is_one_batch_that_the_tag_undo_puts_back(library) -> None:
    web, files = library
    job_id = look(web)["job_id"]
    before = {title: album_tags(path) for title, path in files.items()}

    done = finished(web, web.client.post(f"{URL}/apply", json={"job_id": job_id, "everything": True}))

    assert done["edited"] == 11 and done["albums"] == 4
    batches = web.client.get(f"{URL}/info").json()["batches"]
    assert [(batch["batch_id"], batch["tracks"], batch["fields"]) for batch in batches] == [(done["batch_id"], 11, ["album", "albumartist", "discnumber"])]
    undone = finished(web, web.client.post("/api/tags/undo", json={"batch_id": done["batch_id"]}))
    assert undone["undo"] is True and undone["edited"] == 11
    assert {title: album_tags(path) for title, path in files.items()} == before
    with web.ctx.db() as conn:
        assert library_albums(conn) == (12, 9)


def test_everything_of_one_kind_can_be_chosen(library) -> None:
    web, files = library
    job_id = look(web)["job_id"]

    done = finished(web, web.client.post(f"{URL}/apply", json={"job_id": job_id, "everything": True, "kind": "compilation"}))

    assert (done["edited"], done["albums"]) == (3, 1)
    assert album_tags(files["Song A"])["albumartist"] == "Various Artists" and "albumartist" not in album_tags(files["Heard 'Em Say"])


def test_the_list_that_was_shown_is_used_up_by_writing(library) -> None:
    web, _ = library
    job_id = look(web)["job_id"]
    finished(web, web.client.post(f"{URL}/apply", json={"job_id": job_id, "everything": True}))

    again = web.client.post(f"{URL}/apply", json={"job_id": job_id, "everything": True})

    assert again.status_code == 409 and web.client.get(f"{URL}/info").json()["scan"] is None


def test_an_album_that_is_not_what_was_shown_any_more_is_skipped_and_told_not_written_in_another_form(library) -> None:
    web, files = library
    job_id = look(web)["job_id"]
    ids = fix_ids(web, job_id)
    with web.ctx.db() as conn:  # (another song of the album is changed after the look)
        conn.execute("UPDATE tracks SET artist = 'Kanye West feat. Common' WHERE file_path LIKE '%Wake Up%'")
        conn.commit()

    done = finished(web, web.client.post(f"{URL}/apply", json={"job_id": job_id, "ids": [ids["Late Registration"], ids["Now 54"]]}))

    assert (done["albums"], done["stale"], done["edited"]) == (1, 1, 3)
    assert album_tags(files["Song B"])["albumartist"] == "Various Artists"
    assert "albumartist" not in album_tags(files["Gold Digger"])


def test_a_song_that_cannot_be_written_is_told_and_the_rest_are_written(library, monkeypatch: pytest.MonkeyPatch) -> None:
    web, files = library
    job_id = look(web)["job_id"]
    real = tagwrite.apply_changes

    def refuse_one(path, changes):
        if path == files["Gold Digger"]:
            raise tagwrite.TagWriteError("The file is read-only or in use by another program")
        return real(path, changes)

    monkeypatch.setattr(tagwrite, "apply_changes", refuse_one)

    done = finished(web, web.client.post(f"{URL}/apply", json={"job_id": job_id, "everything": True, "kind": "join"}))

    assert done["edited"] == 6 and [(error["title"], error["error"]) for error in done["errors"]] == [("Gold Digger", "The file is read-only or in use by another program")]
    assert "albumartist" not in album_tags(files["Gold Digger"]) and album_tags(files["Heard 'Em Say"])["albumartist"] == "Kanye West"


# ============================================================================================================================== what is refused


@pytest.mark.parametrize("body", [{}, {"ids": [0], "everything": True}, {"ids": []}, {"ids": [99]}, {"ids": [0, 99]}, {"everything": True, "kind": "other"}])
def test_a_choice_that_is_not_one_is_refused_and_nothing_is_written(library, body: dict) -> None:
    web, files = library
    job_id = look(web)["job_id"]
    before = {title: album_tags(path) for title, path in files.items()}

    refused = web.client.post(f"{URL}/apply", json={"job_id": job_id, **body})

    assert refused.status_code == 422, refused.text
    assert {title: album_tags(path) for title, path in files.items()} == before
    assert web.client.get(f"{URL}/info").json()["scan"] is not None


def test_a_kind_that_has_no_album_in_the_list_is_nothing_to_choose(tmp_path: Path) -> None:
    make_track(tmp_path / "music" / "A", "1.mp3", title="One", artist="A", albumartist="A", album="Fine", tracknumber=1)
    web = build_web(tmp_path, tmp_path / "music")
    scan(web)
    job_id = look(web)["job_id"]

    refused = web.client.post(f"{URL}/apply", json={"job_id": job_id, "everything": True})

    assert refused.status_code == 422 and refused.json()["detail"] == "Choose albums, or everything"


def test_a_choice_from_another_list_is_refused(library) -> None:
    web, _ = library
    look(web)

    refused = web.client.post(f"{URL}/apply", json={"job_id": "an-old-one", "everything": True})

    assert refused.status_code == 409 and refused.json()["detail"] == "That list is out of date. Look again."


def test_nothing_is_written_while_other_songs_are_being_written_or_moved(library, monkeypatch: pytest.MonkeyPatch) -> None:
    web, files = library
    job_id = look(web)["job_id"]
    before = {title: album_tags(path) for title, path in files.items()}

    for kind in ("tags", "organize", "organize-undo", "dedupe", "dedupe-restore", "dedupe-purge"):
        monkeypatch.setattr(web.ctx.jobs, "is_busy", lambda asked=None, busy=kind: asked == busy)
        refused = web.client.post(f"{URL}/apply", json={"job_id": job_id, "everything": True})

        assert refused.status_code == 409, kind
        assert refused.json()["detail"] == "Songs are already being written or moved. Try again when that is done."
    assert {title: album_tags(path) for title, path in files.items()} == before
    assert web.client.get(f"{URL}/info").json()["scan"] is not None  # (what was shown is still there)


# ============================================================================================================================== what was added after the mutation checks


@pytest.fixture
def many(tmp_path: Path):
    """Twenty-two albums that each have a guest on one song (after a comma: a "feat." is filed under the artist as the file is read): twenty-two albums to fix."""
    for album in range(22):
        for number, artist in enumerate([f"Artist {album:02d}", f"Artist {album:02d}, Guest"], start=1):
            make_track(tmp_path / "music" / f"Album {album:02d}", f"{number}.mp3", title=f"Song {album}-{number}", artist=artist, album=f"Album {album:02d}", tracknumber=number)
    web = build_web(tmp_path, tmp_path / "music")
    scan(web)
    return web


def test_a_page_of_the_list_is_twenty_albums_unless_more_or_fewer_are_asked_for(many) -> None:
    job_id = look(many)["job_id"]

    first = many.client.get(f"{URL}/fixes/{job_id}").json()
    rest = many.client.get(f"{URL}/fixes/{job_id}", params={"offset": 20}).json()

    assert (first["total"], len(first["items"]), [item["id"] for item in rest["items"]]) == (22, 20, [20, 21])
    assert fixalbums.PAGE == 20 and len(many.client.get(f"{URL}/fixes/{job_id}", params={"limit": 21}).json()["items"]) == 21


def test_the_biggest_page_is_a_hundred_albums_and_a_negative_start_is_the_start(many, monkeypatch: pytest.MonkeyPatch) -> None:
    job_id = look(many)["job_id"]
    assert fixalbums.MAX_PAGE == 100
    monkeypatch.setattr(fixalbums, "MAX_PAGE", 3)

    page = many.client.get(f"{URL}/fixes/{job_id}", params={"limit": 50, "offset": -4}).json()

    assert [item["id"] for item in page["items"]] == [0, 1, 2]


def test_the_albums_that_were_left_alone_are_listed_up_to_a_limit_and_all_are_counted(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    for album in ("One", "Two", "Three"):
        for number, artist in enumerate(["A", "A feat. B", "A", "A, C"], start=1):
            make_track(tmp_path / "music" / album, f"{number}.mp3", title=f"{album} {number}", artist=artist, album=album, tracknumber=1 if number != 2 else 2)
    web = build_web(tmp_path, tmp_path / "music")
    scan(web)
    job_id = look(web)["job_id"]
    assert fixalbums.LEFT_SHOWN == 200
    monkeypatch.setattr(fixalbums, "LEFT_SHOWN", 2)

    left = web.client.get(f"{URL}/left/{job_id}").json()

    assert left["total"] == 3 and len(left["items"]) == 2


def test_the_same_album_asked_for_twice_is_written_once(library) -> None:
    web, files = library
    job_id = look(web)["job_id"]
    ids = fix_ids(web, job_id)

    done = finished(web, web.client.post(f"{URL}/apply", json={"job_id": job_id, "ids": [ids["Now 54"], ids["Now 54"]]}))

    assert (done["edited"], done["albums"], done["unchanged"]) == (3, 1, 0)


def test_an_album_that_is_whole_by_the_time_of_writing_is_skipped(library) -> None:
    web, files = library
    job_id = look(web)["job_id"]
    ids = fix_ids(web, job_id)
    with web.ctx.db() as conn:  # (made whole by something else after the look: it is not in a new look at all)
        conn.execute("UPDATE tracks SET artist = 'Kanye West' WHERE album = 'Late Registration'")
        conn.commit()

    done = finished(web, web.client.post(f"{URL}/apply", json={"job_id": job_id, "ids": [ids["Late Registration"]]}))

    assert (done["albums"], done["stale"], done["edited"]) == (0, 1, 0)
    assert "albumartist" not in album_tags(files["Gold Digger"])


def test_only_the_five_latest_changes_are_told_to_the_page(library) -> None:
    web, _ = library
    with web.ctx.db() as conn:
        for number in range(6):
            conn.execute("INSERT INTO tag_edits (batch_id, track_id, before_json, after_json, edited_at) VALUES (?, 1, '{}', ?, ?)", (f"batch{number}", json.dumps({"album": "x"}), f"2026-12-0{number + 1}T10:00:00+00:00"))
        conn.commit()

    batches = web.client.get(f"{URL}/info").json()["batches"]

    assert [batch["batch_id"] for batch in batches] == ["batch5", "batch4", "batch3", "batch2", "batch1"]


def test_a_look_does_not_wait_behind_the_jobs_that_write(library) -> None:
    web, _ = library
    release = threading.Event()
    web.ctx.jobs.submit("blocker", "Writing something long", lambda handle: release.wait(30), lane="main")
    try:
        response = web.client.post(f"{URL}/scan")
        job = web.ctx.jobs.wait(response.json()["job"]["id"], timeout=10)  # (the other job is still running: it is not waited for)

        assert job.status == "done" and job.result["fixes"] == 4
    finally:
        release.set()


def test_writing_waits_its_turn_behind_the_jobs_that_write(library) -> None:
    web, files = library
    job_id = look(web)["job_id"]
    release = threading.Event()
    web.ctx.jobs.submit("blocker", "Writing something long", lambda handle: release.wait(30), lane="main")
    try:
        response = web.client.post(f"{URL}/apply", json={"job_id": job_id, "everything": True, "kind": "compilation"})
        job = web.ctx.jobs.get(response.json()["job"]["id"])

        assert job.status in ("queued", "running") and "albumartist" not in album_tags(files["Song B"])
    finally:
        release.set()
    assert web.ctx.jobs.wait(response.json()["job"]["id"], timeout=30).status == "done"
    assert album_tags(files["Song B"])["albumartist"] == "Various Artists"


def test_a_song_that_cannot_be_found_is_not_in_the_albums_that_are_counted(library) -> None:
    web, _ = library
    with web.ctx.db() as conn:
        conn.execute("UPDATE tracks SET is_missing = 1 WHERE title = 'Untouched'")  # (the only song of its album)
        conn.commit()

    info = web.client.get(f"{URL}/info").json()

    assert (info["albums"], info["one_song"]) == (11, 8)


# ============================================================================================================================== a song that two fixes write to


@pytest.fixture
def overlap(tmp_path: Path):
    """Dirt, three songs and a fourth that has a mark after its artist and an edition in its album: the artists' fix and the album's both write to it."""
    music = tmp_path / "music"
    files = {
        "Rooster": make_track(music / "d", "01.mp3", title="Rooster", artist="Alice In Chains", album="Dirt", tracknumber=1),
        "Them Bones": make_track(music / "d", "02.mp3", title="Them Bones", artist="Alice In Chains", album="Dirt", tracknumber=2),
        "Down in a Hole": make_track(music / "d", "03.mp3", title="Down in a Hole", artist="Alice In Chains", album="Dirt", tracknumber=3),
        "Would?": make_track(music / "d", "04.mp3", title="Would?", artist="Alice In Chains\U0001f918", album="Dirt (2022 Remaster)", tracknumber=4),
    }
    web = build_web(tmp_path, music)
    scan(web)
    return web, files


def test_a_song_that_the_artists_fix_and_an_album_fix_both_write_to_is_one_song_and_the_index_says_which(overlap) -> None:
    web, _ = overlap

    found = look(web)

    assert found["kinds"] == {"artists": 1, "join": 1, "compilation": 0, "years": 0, "numbered": 0, "names": 0} and found["edited_songs"] == 1
    items = web.client.get(f"{URL}/index/{found['job_id']}").json()["items"]
    with web.ctx.db() as conn:
        would = conn.execute("SELECT id FROM tracks WHERE title = 'Would?'").fetchone()["id"]
    assert items == [{"id": 0, "kind": "artists", "suggested": False, "changed": 1, "song_ids": [would]}, {"id": 1, "kind": "join", "suggested": False, "changed": 1, "song_ids": [would]}]


def test_that_song_is_written_once_with_both_and_one_undo_puts_both_back(overlap) -> None:
    web, files = overlap
    found = look(web)
    before = album_tags(files["Would?"])

    response = web.client.post(f"{URL}/apply", json={"job_id": found["job_id"], "everything": True})
    done = finished(web, response)

    assert response.json()["job"]["title"] == "Writing album tags to 1 song"
    assert (done["edited"], done["albums"]) == (1, 2)
    assert {key: album_tags(files["Would?"])[key] for key in ("artist", "album")} == {"artist": "Alice In Chains", "album": "Dirt"}
    assert [(batch["tracks"], batch["fields"]) for batch in web.client.get(f"{URL}/info").json()["batches"]] == [(1, ["album", "artist"])]
    with web.ctx.db() as conn:
        assert library_albums(conn) == (1, 0)
    assert look(web)["fixes"] == 0
    undone = finished(web, web.client.post("/api/tags/undo", json={"batch_id": done["batch_id"]}))
    assert undone["edited"] == 1 and album_tags(files["Would?"]) == before


def test_the_album_alone_can_be_chosen_and_then_the_artist_is_left_as_it_was(overlap) -> None:
    web, files = overlap
    found = look(web)

    done = finished(web, web.client.post(f"{URL}/apply", json={"job_id": found["job_id"], "ids": [1]}))

    assert done["edited"] == 1
    assert {key: album_tags(files["Would?"])[key] for key in ("artist", "album")} == {"artist": "Alice In Chains\U0001f918", "album": "Dirt"}
    assert look(web)["kinds"] == {"artists": 1, "join": 0, "compilation": 0, "years": 0, "numbered": 0, "names": 0}


@pytest.fixture
def conflict(tmp_path: Path):
    """A compilation (Now 54) one of whose songs has its Album artist written with a mark after it: the artists' fix writes that Album artist, the compilation's writes "Various Artists" to the same song."""
    music = tmp_path / "music"
    files = {
        "Adele song": make_track(music / "f", "01.mp3", title="Adele song", artist="Adele\U0001f918", albumartist="Adele\U0001f918", album="Now 54", tracknumber=1),
        "Song 2": make_track(music / "f", "02.mp3", title="Song 2", artist="A1", album="Now 54", tracknumber=2),
        "Song 3": make_track(music / "f", "03.mp3", title="Song 3", artist="A2", album="Now 54", tracknumber=3),
        "Hello": make_track(music / "g", "01.mp3", title="Hello", artist="Adele", album="25", tracknumber=1),
        "Water Under the Bridge": make_track(music / "g", "02.mp3", title="Water Under the Bridge", artist="Adele", album="25", tracknumber=2),
    }
    web = build_web(tmp_path, music)
    scan(web)
    return web, files


@pytest.mark.parametrize("order", [[0, 1], [1, 0]], ids=["as they were looked for", "the other way round"])
def test_the_fixes_are_applied_in_the_order_they_were_looked_for_so_that_the_last_word_is_the_albums_whatever_order_they_are_asked_for_in(conflict, order: list[int]) -> None:
    web, files = conflict
    found = look(web)
    assert found["kinds"] == {"artists": 1, "join": 0, "compilation": 1, "years": 0, "numbered": 0, "names": 0}

    done = finished(web, web.client.post(f"{URL}/apply", json={"job_id": found["job_id"], "ids": order}))

    assert done["edited"] == 3  # (the song that both write to is written once)
    assert {key: album_tags(files["Adele song"])[key] for key in ("artist", "albumartist")} == {"artist": "Adele", "albumartist": "Various Artists"}



# ============================================================================================================================== titles that start with their own track number


@pytest.fixture
def numbered(tmp_path: Path):
    """Static Hearts, whose three titles start with their own track number; Odd Titles, of which one does and three start with a number that is the title's own; and Clean, which says nothing of one."""
    music = tmp_path / "music"
    files: dict[str, Path] = {}
    for number, title in enumerate(["01 - Intro", "02 - Static", "03 - Hearts"], start=1):
        files[title] = make_track(music / "Static Hearts", f"{number:02d}.mp3", title=title, artist="Mara Quinn", albumartist="Mara Quinn", album="Static Hearts", tracknumber=number)
    for track, title in ((4, "04 - Fourth"), (99, "99 Problems"), (7, "7 Rings"), (1, "1234 - Year")):
        files[title] = make_track(music / "Odd Titles", f"{track:02d}.mp3", title=title, artist="Mara Quinn", albumartist="Mara Quinn", album="Odd Titles", tracknumber=track)
    for number, title in enumerate(["Intro", "Outro"], start=1):
        files[title] = make_track(music / "Clean", f"{number:02d}.mp3", title=title, artist="Mara Quinn", albumartist="Mara Quinn", album="Clean", tracknumber=number)
    web = build_web(tmp_path, music)
    scan(web)
    return web, files


def test_the_titles_that_start_with_their_own_number_are_listed_by_album_each_with_the_title_before_and_after(numbered) -> None:
    web, _ = numbered

    found = look(web)

    assert found["kinds"] == {"artists": 0, "join": 0, "compilation": 0, "years": 0, "numbered": 2, "names": 0}
    assert (found["songs"], found["fixes"], found["edited_songs"], found["named_songs"], found["unwritable"], found["left"]) == (9, 2, 4, 0, 0, 0)
    assert (found["albums_before"], found["albums_after"]) == (3, 3)  # (a title makes no album whole)
    page = web.client.get(f"{URL}/fixes/{found['job_id']}").json()
    assert [(item["kind"], item["album"], item["artist"], item["songs"], item["changed"], item["title_set"]) for item in page["items"]] == [
        ("numbered", "Static Hearts", "Mara Quinn", 3, 3, 3), ("numbered", "Odd Titles", "Mara Quinn", 4, 1, 1),
    ]
    assert [(row["title_from"], row["title_to"], row["track_from"]) for row in page["items"][0]["rows"]] == [("01 - Intro", "Intro", 1), ("02 - Static", "Static", 2), ("03 - Hearts", "Hearts", 3)]
    assert [(row["title_from"], row["title_to"], row["track_from"]) for row in page["items"][1]["rows"]] == [("04 - Fourth", "Fourth", 4)]


def test_the_list_can_be_narrowed_to_the_titles_and_the_index_says_which_songs_each_album_writes_to(numbered) -> None:
    web, _ = numbered
    job_id = look(web)["job_id"]

    only = web.client.get(f"{URL}/fixes/{job_id}", params={"kind": "numbered"}).json()
    none = web.client.get(f"{URL}/fixes/{job_id}", params={"kind": "join"}).json()
    index = web.client.get(f"{URL}/index/{job_id}").json()

    assert (only["total"], none) == (2, {"total": 0, "items": []})
    with web.ctx.db() as conn:
        ids = {row["title"]: row["id"] for row in conn.execute("SELECT id, title FROM tracks")}
    assert index["items"] == [
        {"id": 0, "kind": "numbered", "suggested": False, "changed": 3, "song_ids": [ids["01 - Intro"], ids["02 - Static"], ids["03 - Hearts"]]},
        {"id": 1, "kind": "numbered", "suggested": False, "changed": 1, "song_ids": [ids["04 - Fourth"]]},
    ]


def test_the_titles_that_are_chosen_are_written_without_their_number_and_nothing_else_is_written(numbered) -> None:
    web, files = numbered
    job_id = look(web)["job_id"]
    before = {title: album_tags(path) for title, path in files.items()}

    response = web.client.post(f"{URL}/apply", json={"job_id": job_id, "ids": [0]})
    job = web.ctx.jobs.wait(response.json()["job"]["id"], timeout=60)

    assert (job.kind, job.title, job.status) == ("tags", "Writing titles to 3 songs", "done")
    assert (job.result["edited"], job.result["unchanged"], job.result["errors"], job.result["albums"], job.result["stale"]) == (3, 0, [], 1, 0)
    for title, clean in (("01 - Intro", "Intro"), ("02 - Static", "Static"), ("03 - Hearts", "Hearts")):
        assert album_tags(files[title]) == {**before[title], "title": clean}, title  # (the title, and no other tag)
    assert album_tags(files["04 - Fourth"]) == before["04 - Fourth"]  # (the other album was not chosen)
    with web.ctx.db() as conn:
        assert {row["title"] for row in conn.execute("SELECT title FROM tracks WHERE album = 'Static Hearts'")} == {"Intro", "Static", "Hearts"}


def test_a_number_that_is_part_of_the_title_is_never_written(numbered) -> None:
    web, files = numbered
    before = {title: album_tags(path) for title, path in files.items()}

    done = finished(web, web.client.post(f"{URL}/apply", json={"job_id": look(web)["job_id"], "everything": True}))

    assert (done["edited"], done["albums"]) == (4, 2)
    for title in ("99 Problems", "7 Rings", "1234 - Year", "Intro", "Outro"):
        assert album_tags(files[title]) == before[title], title
    assert album_tags(files["04 - Fourth"])["title"] == "Fourth"


def test_what_is_written_is_one_batch_of_titles_that_the_tag_undo_puts_back(numbered) -> None:
    web, files = numbered
    job_id = look(web)["job_id"]
    before = {title: album_tags(path) for title, path in files.items()}

    done = finished(web, web.client.post(f"{URL}/apply", json={"job_id": job_id, "everything": True, "kind": "numbered"}))

    assert (done["edited"], done["albums"]) == (4, 2)
    batches = web.client.get(f"{URL}/info").json()["batches"]
    assert [(batch["batch_id"], batch["tracks"], batch["fields"]) for batch in batches] == [(done["batch_id"], 4, ["title"])]
    assert look(web)["fixes"] == 0  # (no title starts with its number any more)
    undone = finished(web, web.client.post("/api/tags/undo", json={"batch_id": done["batch_id"]}))
    assert undone["undo"] is True and undone["edited"] == 4
    assert {title: album_tags(path) for title, path in files.items()} == before
    assert look(web)["kinds"]["numbered"] == 2  # (and they are offered again)
    with web.ctx.db() as conn:
        assert {row["title"] for row in conn.execute("SELECT title FROM tracks WHERE album = 'Static Hearts'")} == {"01 - Intro", "02 - Static", "03 - Hearts"}


def test_a_song_that_an_album_fix_and_a_title_both_write_to_is_written_once_with_both_and_one_undo_puts_both_back(tmp_path: Path) -> None:
    music = tmp_path / "music"
    files = {title: make_track(music / "Hits", f"{number:02d}.mp3", title=title, artist=artist, album="Hits", tracknumber=number)
             for number, (title, artist) in enumerate([("01 - Intro", "A"), ("Two", "A"), ("Three", "A"), ("04 - Four", "A, C")], start=1)}
    web = build_web(tmp_path, music)
    scan(web)
    found = look(web)
    assert (found["kinds"]["join"], found["kinds"]["numbered"], found["edited_songs"]) == (1, 1, 2)  # (two songs: the fourth is written to by both)
    before = {title: album_tags(path) for title, path in files.items()}

    response = web.client.post(f"{URL}/apply", json={"job_id": found["job_id"], "everything": True})
    done = finished(web, response)

    assert response.json()["job"]["title"] == "Writing album tags and titles to 2 songs"
    assert (done["edited"], done["albums"]) == (2, 2)
    assert {key: album_tags(files["04 - Four"])[key] for key in ("albumartist", "title")} == {"albumartist": "A", "title": "Four"}
    assert album_tags(files["01 - Intro"])["title"] == "Intro" and "albumartist" not in album_tags(files["01 - Intro"])
    assert [(batch["tracks"], batch["fields"]) for batch in web.client.get(f"{URL}/info").json()["batches"]] == [(2, ["albumartist", "title"])]
    finished(web, web.client.post("/api/tags/undo", json={"batch_id": done["batch_id"]}))
    assert {title: album_tags(path) for title, path in files.items()} == before


def test_the_album_fixes_alone_are_still_told_as_album_tags(library) -> None:
    web, _ = library

    response = web.client.post(f"{URL}/apply", json={"job_id": look(web)["job_id"], "everything": True, "kind": "compilation"})

    assert response.json()["job"]["title"] == "Writing album tags to 3 songs"
    web.ctx.jobs.wait(response.json()["job"]["id"], timeout=60)


def test_a_title_that_is_not_what_was_shown_any_more_is_skipped_and_told(numbered) -> None:
    web, files = numbered
    job_id = look(web)["job_id"]
    with web.ctx.db() as conn:  # (another title of the album is changed after the look)
        conn.execute("UPDATE tracks SET title = '02 - Static (Live)' WHERE title = '02 - Static'")
        conn.commit()

    done = finished(web, web.client.post(f"{URL}/apply", json={"job_id": job_id, "everything": True}))

    assert (done["albums"], done["stale"], done["edited"]) == (1, 1, 1)
    assert album_tags(files["01 - Intro"])["title"] == "01 - Intro" and album_tags(files["04 - Fourth"])["title"] == "Fourth"


def test_a_song_that_cannot_be_written_is_told_and_the_titles_of_the_others_are_written(tmp_path: Path) -> None:
    music = tmp_path / "music"
    files = {title: make_track(music / "Static Hearts", f"{number:02d}.mp3", title=title, artist="Mara Quinn", albumartist="Mara Quinn", album="Static Hearts", tracknumber=number)
             for number, title in enumerate(["01 - Intro", "02 - Static", "03 - Hearts"], start=1)}
    files["03 - Hearts"] = files["03 - Hearts"].rename(music / "Static Hearts" / "03.wma")  # (a format whose tags this app does not write)
    web = build_web(tmp_path, music)
    scan(web)

    found = look(web)

    assert (found["unwritable"], found["edited_songs"], found["kinds"]["numbered"]) == (1, 2, 1)
    (item,) = web.client.get(f"{URL}/fixes/{found['job_id']}").json()["items"]
    assert (item["songs"], item["changed"]) == (3, 2) and [row["title_from"] for row in item["rows"]] == ["01 - Intro", "02 - Static"]
    done = finished(web, web.client.post(f"{URL}/apply", json={"job_id": found["job_id"], "everything": True}))
    assert (done["edited"], done["errors"]) == (2, [])
    assert album_tags(files["01 - Intro"])["title"] == "Intro" and album_tags(files["03 - Hearts"])["title"] == "03 - Hearts"

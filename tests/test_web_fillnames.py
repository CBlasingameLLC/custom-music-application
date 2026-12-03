"""Fill in from file names over HTTP: looking, the list of what would be written, writing what is chosen (as the one undoable batch of tag edits that Edit tags makes), and what is refused."""

from __future__ import annotations

from pathlib import Path

import mutagen
import pytest

from musictoolkit.ingest import tagwrite
from musictoolkit.web.routers import fillnames
from tests.conftest import build_web, make_track, scan

URL = "/api/tools/names"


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


def tags(path: Path) -> dict[str, str]:
    audio = mutagen.File(path, easy=True)
    if audio is None or audio.tags is None:
        return {}
    return {key: audio.tags[key][0] for key in audio.tags.keys()}


def build_library(root: Path) -> dict[str, Path]:
    """Twelve songs that are tagged and filed Artist/Album (so the library says how it is filed), an album and a folder of Artist - Title names that have no tags at all, and a name that says nothing."""
    files: dict[str, Path] = {}
    for artist in ("Aurora Vale", "The Fernwoods", "Mara Quinn"):
        for n in range(1, 5):
            files[f"{artist} {n}"] = make_track(root / artist / f"{artist} Album", f"{n:02d} - Tune {n}.mp3", title=f"Tune {n}", artist=artist, album=f"{artist} Album", tracknumber=n)
    for n, title in enumerate(["In the Flesh", "The Thin Ice", "Another Brick in the Wall"], 1):
        files[title] = make_track(root / "Pink Floyd" / "The Wall", f"{n:02d} - {title}.mp3")
    for name in ("Queen - Bohemian Rhapsody", "Aurora Vale - Tune 9", "Some Unknown - Thing"):
        files[name] = make_track(root / "Downloads" / "Mix", f"{name}.mp3")
    files["Track 01"] = make_track(root / "Misc Tapes" / "Tape 1", "Track 01.mp3")
    return files


@pytest.fixture
def library(tmp_path: Path):
    files = build_library(tmp_path / "music")
    web = build_web(tmp_path, tmp_path / "music")
    scan(web)
    return web, files


def fix_ids(web, job_id: str) -> dict[tuple[str, str], int]:
    items = web.client.get(f"{URL}/fixes/{job_id}", params={"limit": 100}).json()["items"]
    return {(item["kind"], item["folder"]): item["id"] for item in items}


def untouched(files: dict[str, Path]) -> dict[str, dict[str, str]]:
    return {name: tags(path) for name, path in files.items()}


# ============================================================================================================================== looking


def test_before_a_look_the_page_is_told_how_many_songs_have_blanks_and_that_there_is_no_list(library) -> None:
    web, _ = library

    info = web.client.get(f"{URL}/info").json()

    assert info == {"has_folders": True, "blanks": {"songs": 19, "titles": 7, "numbers": 7, "artists": 7, "albums": 7}, "batches": [], "scan": None}


def test_a_look_tells_what_it_found_and_runs_as_its_own_kind_of_job(library) -> None:
    web, _ = library

    response = web.client.post(f"{URL}/scan")
    job = web.ctx.jobs.wait(response.json()["job"]["id"], timeout=60)

    assert (job.kind, job.title, job.status) == ("names-scan", "Reading file names", "done")
    assert job.result == {
        "songs": 19, "unwritable": 0, "fixes": 6, "edited_songs": 7, "left": 1, "layout": {"albums": 12, "album_hits": 12, "album_sure": True, "minimum": 10},
        "kinds": {"titles": 2, "details": 1, "guesses": 3}, "totals": {"title": 6, "track_number": 3, "disc_number": 0, "artist": 7, "album": 7},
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


def test_the_list_has_the_folders_certainties_first_with_what_will_be_written(library) -> None:
    web, _ = library
    job_id = look(web)["job_id"]

    page = web.client.get(f"{URL}/fixes/{job_id}").json()

    assert page["total"] == 6
    assert [(item["id"], item["kind"], item["folder"], item["songs"], item["changed"], item["counts"]) for item in page["items"]] == [
        (1, "titles", "Downloads / Mix", 3, 3, {"title": 3, "artist": 1, "album": 3}),
        (2, "titles", "Pink Floyd / The Wall", 3, 3, {"title": 3, "track_number": 3, "album": 3}),
        (3, "details", "Misc Tapes / Tape 1", 1, 1, {"album": 1}),
        (4, "guesses", "Downloads / Mix", 3, 2, {"artist": 2}),
        (5, "guesses", "Misc Tapes / Tape 1", 1, 1, {"artist": 1}),
        (6, "guesses", "Pink Floyd / The Wall", 3, 3, {"artist": 3}),
    ]
    wall = page["items"][1]
    assert wall["path"].endswith(str(Path("Pink Floyd") / "The Wall"))
    assert [(row["file"], row["title"], row["track_number"], row["album"]) for row in wall["rows"]] == [
        ("01 - In the Flesh.mp3", "In the Flesh", 1, "The Wall"), ("02 - The Thin Ice.mp3", "The Thin Ice", 2, "The Wall"),
        ("03 - Another Brick in the Wall.mp3", "Another Brick in the Wall", 3, "The Wall"),
    ]
    assert page["items"][0]["rows"][0]["artist"] == "Aurora Vale", "the library has this artist: it is a certainty"


def test_the_list_is_cut_into_pages_and_can_be_narrowed_to_a_kind(library) -> None:
    web, _ = library
    job_id = look(web)["job_id"]

    first = web.client.get(f"{URL}/fixes/{job_id}", params={"limit": 4}).json()
    rest = web.client.get(f"{URL}/fixes/{job_id}", params={"offset": 4, "limit": 4}).json()
    guesses = web.client.get(f"{URL}/fixes/{job_id}", params={"kind": "guesses"}).json()
    nothing = web.client.get(f"{URL}/fixes/{job_id}", params={"offset": 99}).json()

    assert (first["total"], len(first["items"]), [item["id"] for item in rest["items"]]) == (6, 4, [5, 6])
    assert (guesses["total"], [item["id"] for item in guesses["items"]]) == (3, [4, 5, 6])
    assert nothing == {"total": 6, "items": []}
    assert len(web.client.get(f"{URL}/fixes/{job_id}", params={"limit": 0}).json()["items"]) == 1  # (at least one)
    assert web.client.get(f"{URL}/fixes/{job_id}", params={"kind": "other"}).status_code == 422


def test_every_folder_of_the_list_is_told_in_a_few_figures_so_that_a_choice_can_be_counted(library) -> None:
    web, _ = library
    job_id = look(web)["job_id"]

    index = web.client.get(f"{URL}/index/{job_id}").json()

    assert index == {"items": [
        {"id": 1, "kind": "titles", "changed": 3, "with": 0, "shared": 0}, {"id": 2, "kind": "titles", "changed": 3, "with": 0, "shared": 0},
        {"id": 3, "kind": "details", "changed": 1, "with": 0, "shared": 0}, {"id": 4, "kind": "guesses", "changed": 2, "with": 1, "shared": 2},
        {"id": 5, "kind": "guesses", "changed": 1, "with": 3, "shared": 1}, {"id": 6, "kind": "guesses", "changed": 3, "with": 2, "shared": 3},
    ]}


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


def test_what_was_left_alone_is_listed_with_the_reason(library) -> None:
    web, _ = library
    job_id = look(web)["job_id"]

    left = web.client.get(f"{URL}/left/{job_id}").json()

    assert left == {"total": 1, "items": [{"folder": "Misc Tapes / Tape 1", "songs": 1, "why": "the file names say no title: they are only numbers, or words like Track 01 or Untitled"}]}


# ============================================================================================================================== writing


def test_the_folders_that_are_chosen_are_written_and_the_others_are_not(library) -> None:
    web, files = library
    job_id = look(web)["job_id"]
    ids = fix_ids(web, job_id)

    response = web.client.post(f"{URL}/apply", json={"job_id": job_id, "ids": [ids[("titles", "Pink Floyd / The Wall")]]})
    job = web.ctx.jobs.wait(response.json()["job"]["id"], timeout=60)

    assert (job.kind, job.title, job.status) == ("tags", "Writing names to the tags of 3 songs", "done")
    assert (job.result["edited"], job.result["unchanged"], job.result["errors"], job.result["folders"], job.result["stale"]) == (3, 0, [], 1, 0)
    assert tags(files["The Thin Ice"]) == {"title": "The Thin Ice", "tracknumber": "2", "album": "The Wall"}
    assert tags(files["Queen - Bohemian Rhapsody"]) == {} and tags(files["Track 01"]) == {}, "the folders that were not chosen are not written to"
    with web.ctx.db() as conn:
        row = conn.execute("SELECT title, track_number, album, artist FROM tracks WHERE file_path LIKE '%Thin Ice%'").fetchone()
    assert (row["title"], row["track_number"], row["album"], row["artist"]) == ("The Thin Ice", 2, "The Wall", None), "the library has it too, and an artist was not chosen"


def test_what_the_certainties_and_the_guesses_of_a_song_say_is_written_to_its_file_once(library, monkeypatch: pytest.MonkeyPatch) -> None:
    web, files = library
    job_id = look(web)["job_id"]
    ids = fix_ids(web, job_id)
    writes: list[tuple[str, dict]] = []
    real = tagwrite.apply_changes

    def noting(path, changes):
        writes.append((Path(path).name, dict(changes)))
        return real(path, changes)

    monkeypatch.setattr(tagwrite, "apply_changes", noting)

    done = finished(web, web.client.post(f"{URL}/apply", json={"job_id": job_id, "ids": [ids[("titles", "Pink Floyd / The Wall")], ids[("guesses", "Pink Floyd / The Wall")]]}))

    assert done["edited"] == 3 and done["folders"] == 2
    assert [name for name, _ in writes].count("02 - The Thin Ice.mp3") == 1, "one write for each song, with all of it"
    assert tags(files["The Thin Ice"]) == {"title": "The Thin Ice", "tracknumber": "2", "album": "The Wall", "artist": "Pink Floyd"}
    batch = web.client.get(f"{URL}/info").json()["batches"]
    assert [(entry["tracks"], sorted(entry["fields"])) for entry in batch] == [(3, ["album", "artist", "title", "tracknumber"])]


def test_the_job_says_how_many_songs_it_writes_to_not_how_many_folders_ask_for_one(library) -> None:
    web, _ = library
    job_id = look(web)["job_id"]
    ids = fix_ids(web, job_id)
    chosen = [ids[("titles", "Pink Floyd / The Wall")], ids[("guesses", "Pink Floyd / The Wall")]]

    response = web.client.post(f"{URL}/apply", json={"job_id": job_id, "ids": chosen})
    job = web.ctx.jobs.wait(response.json()["job"]["id"], timeout=60)

    assert job.title == "Writing names to the tags of 3 songs" and job.result["edited"] == 3


def test_a_folder_whose_songs_are_gone_since_the_look_is_skipped_and_told(library) -> None:
    web, _ = library
    job_id = look(web)["job_id"]
    ids = fix_ids(web, job_id)
    with web.ctx.db() as conn:
        conn.execute("UPDATE tracks SET is_missing = 1 WHERE file_path LIKE '%The Wall%'")
        conn.commit()

    done = finished(web, web.client.post(f"{URL}/apply", json={"job_id": job_id, "ids": [ids[("titles", "Pink Floyd / The Wall")]]}))

    assert (done["folders"], done["stale"], done["edited"], done["errors"]) == (0, 1, 0, [])


def test_a_kind_that_is_not_one_is_refused_in_words(library) -> None:
    web, _ = library
    job_id = look(web)["job_id"]

    asked = web.client.get(f"{URL}/fixes/{job_id}", params={"kind": "other"})
    chosen = web.client.post(f"{URL}/apply", json={"job_id": job_id, "everything": True, "kind": "other"})

    assert asked.status_code == chosen.status_code == 422
    assert asked.json()["detail"] == chosen.json()["detail"] == "kind must be one of titles, details, guesses"


def test_what_is_written_is_one_batch_that_the_tag_undo_puts_back(library) -> None:
    web, files = library
    job_id = look(web)["job_id"]
    before = untouched(files)

    done = finished(web, web.client.post(f"{URL}/apply", json={"job_id": job_id, "everything": True}))

    assert done["edited"] == 7 and done["folders"] == 6
    assert tags(files["Queen - Bohemian Rhapsody"]) == {"title": "Bohemian Rhapsody", "album": "Mix", "artist": "Queen"}
    assert tags(files["Track 01"]) == {"album": "Tape 1", "artist": "Misc Tapes"}
    undone = finished(web, web.client.post("/api/tags/undo", json={"batch_id": done["batch_id"]}))
    assert undone["undo"] is True and undone["edited"] == 7
    assert untouched(files) == before


def test_everything_of_one_kind_can_be_chosen(library) -> None:
    web, files = library
    job_id = look(web)["job_id"]

    done = finished(web, web.client.post(f"{URL}/apply", json={"job_id": job_id, "everything": True, "kind": "titles"}))

    assert (done["edited"], done["folders"]) == (6, 2)
    assert tags(files["Some Unknown - Thing"]) == {"title": "Thing", "album": "Mix"}
    assert tags(files["Track 01"]) == {}, "a different kind"


def test_the_list_that_was_shown_is_used_up_by_writing(library) -> None:
    web, _ = library
    job_id = look(web)["job_id"]
    finished(web, web.client.post(f"{URL}/apply", json={"job_id": job_id, "everything": True}))

    again = web.client.post(f"{URL}/apply", json={"job_id": job_id, "everything": True})

    assert again.status_code == 409 and web.client.get(f"{URL}/info").json()["scan"] is None


def test_a_second_look_after_writing_finds_the_blanks_gone(library) -> None:
    web, _ = library
    job_id = look(web)["job_id"]
    finished(web, web.client.post(f"{URL}/apply", json={"job_id": job_id, "everything": True}))

    after = look(web)

    assert after["fixes"] == 0 and after["edited_songs"] == 0
    assert web.client.get(f"{URL}/info").json()["blanks"] == {"songs": 19, "titles": 1, "numbers": 4, "artists": 0, "albums": 0}


def test_a_folder_that_is_not_what_was_shown_any_more_is_skipped_and_told_not_written_in_another_form(library) -> None:
    web, files = library
    job_id = look(web)["job_id"]
    ids = fix_ids(web, job_id)
    with web.ctx.db() as conn:  # (a song of the album is given a title after the look)
        conn.execute("UPDATE tracks SET title = 'Thin Ice' WHERE file_path LIKE '%Thin Ice%'")
        conn.commit()

    done = finished(web, web.client.post(f"{URL}/apply", json={"job_id": job_id, "ids": [ids[("titles", "Pink Floyd / The Wall")], ids[("titles", "Downloads / Mix")]]}))

    assert (done["folders"], done["stale"], done["edited"]) == (1, 1, 3)
    assert tags(files["Some Unknown - Thing"])["title"] == "Thing" and tags(files["In the Flesh"]) == {}


def test_a_song_that_cannot_be_written_is_told_and_the_rest_are_written(library, monkeypatch: pytest.MonkeyPatch) -> None:
    web, files = library
    job_id = look(web)["job_id"]
    real = tagwrite.apply_changes

    def refuse_one(path, changes):
        if Path(path) == files["The Thin Ice"]:
            raise tagwrite.TagWriteError("The file is read-only or in use by another program")
        return real(path, changes)

    monkeypatch.setattr(tagwrite, "apply_changes", refuse_one)

    done = finished(web, web.client.post(f"{URL}/apply", json={"job_id": job_id, "everything": True, "kind": "titles"}))

    assert done["edited"] == 5 and [error["error"] for error in done["errors"]] == ["The file is read-only or in use by another program"]
    assert tags(files["The Thin Ice"]) == {} and tags(files["In the Flesh"])["title"] == "In the Flesh"


def test_a_song_whose_tags_cannot_be_written_is_counted_in_the_look_and_not_written_to(tmp_path: Path) -> None:
    files = build_library(tmp_path / "music")
    wma = tmp_path / "music" / "Pink Floyd" / "The Wall" / "04 - Hey You.wma"
    wma.write_bytes(files["In the Flesh"].read_bytes())
    web = build_web(tmp_path, tmp_path / "music")
    scan(web)

    seen = look(web)

    assert seen["unwritable"] == 1 and seen["edited_songs"] == 7, "the song in a format whose tags cannot be written is counted once and not written to"
    done = finished(web, web.client.post(f"{URL}/apply", json={"job_id": seen["job_id"], "everything": True}))
    assert done["edited"] == 7


# ============================================================================================================================== what is refused


@pytest.mark.parametrize("body", [{}, {"ids": [1], "everything": True}, {"ids": []}, {"ids": [99]}, {"ids": [1, 99]}, {"everything": True, "kind": "other"}])
def test_a_choice_that_is_not_one_is_refused_and_nothing_is_written(library, body: dict) -> None:
    web, files = library
    job_id = look(web)["job_id"]
    before = untouched(files)

    refused = web.client.post(f"{URL}/apply", json={"job_id": job_id, **body})

    assert refused.status_code == 422, refused.text
    assert untouched(files) == before
    assert web.client.get(f"{URL}/info").json()["scan"] is not None


def test_a_kind_that_has_no_folder_in_the_list_is_nothing_to_choose(tmp_path: Path) -> None:
    for n in range(1, 5):
        make_track(tmp_path / "music" / "A" / "A Album", f"{n:02d} - Tune {n}.mp3", title=f"Tune {n}", artist="A", album="A Album", tracknumber=n)
    web = build_web(tmp_path, tmp_path / "music")
    scan(web)
    job_id = look(web)["job_id"]

    refused = web.client.post(f"{URL}/apply", json={"job_id": job_id, "everything": True})

    assert refused.status_code == 422 and refused.json()["detail"] == "Choose folders, or everything"


def test_a_choice_from_another_list_is_refused(library) -> None:
    web, _ = library
    look(web)

    refused = web.client.post(f"{URL}/apply", json={"job_id": "an-old-one", "everything": True})

    assert refused.status_code == 409 and refused.json()["detail"] == "That list is out of date. Look again."


def test_nothing_is_written_while_other_songs_are_being_written_or_moved(library, monkeypatch: pytest.MonkeyPatch) -> None:
    web, files = library
    job_id = look(web)["job_id"]
    before = untouched(files)

    for kind in ("tags", "organize", "organize-undo", "dedupe", "dedupe-restore", "dedupe-purge"):
        monkeypatch.setattr(web.ctx.jobs, "is_busy", lambda asked=None, busy=kind: asked == busy)
        refused = web.client.post(f"{URL}/apply", json={"job_id": job_id, "everything": True})

        assert refused.status_code == 409, kind
        assert refused.json()["detail"] == "Songs are already being written or moved. Try again when that is done."
    assert untouched(files) == before
    assert web.client.get(f"{URL}/info").json()["scan"] is not None  # (what was shown is still there)


def test_the_same_folder_asked_for_twice_is_written_once(library) -> None:
    web, _ = library
    job_id = look(web)["job_id"]
    ids = fix_ids(web, job_id)
    wall = ids[("titles", "Pink Floyd / The Wall")]

    done = finished(web, web.client.post(f"{URL}/apply", json={"job_id": job_id, "ids": [wall, wall]}))

    assert (done["edited"], done["folders"]) == (3, 1)


# ============================================================================================================================== paging


@pytest.fixture
def many(tmp_path: Path):
    """Twenty-two folders of two songs that have no tags: twenty-two folders to fill in."""
    for album in range(22):
        for n in (1, 2):
            make_track(tmp_path / "music" / f"Folder {album:02d}", f"{n:02d} - Tune {album}-{n}.mp3")
    web = build_web(tmp_path, tmp_path / "music")
    scan(web)
    return web


def test_a_page_of_the_list_is_twenty_folders_unless_more_or_fewer_are_asked_for(many) -> None:
    job_id = look(many)["job_id"]

    first = many.client.get(f"{URL}/fixes/{job_id}").json()
    rest = many.client.get(f"{URL}/fixes/{job_id}", params={"offset": 20, "kind": "titles"}).json()

    assert (first["total"], len(first["items"])) == (44, 20), "twenty-two folders of certainties and twenty-two of guesses"
    assert [item["id"] for item in rest["items"]] == [21, 22]
    assert fillnames.PAGE == 20 and len(many.client.get(f"{URL}/fixes/{job_id}", params={"limit": 21}).json()["items"]) == 21


def test_the_biggest_page_is_a_hundred_folders_and_a_negative_start_is_the_start(many, monkeypatch: pytest.MonkeyPatch) -> None:
    job_id = look(many)["job_id"]
    assert fillnames.MAX_PAGE == 100
    monkeypatch.setattr(fillnames, "MAX_PAGE", 3)

    page = many.client.get(f"{URL}/fixes/{job_id}", params={"limit": 50, "offset": -4}).json()

    assert [item["id"] for item in page["items"]] == [1, 2, 3]


def test_the_folders_that_were_left_alone_are_listed_up_to_a_limit_and_all_are_counted(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    for folder in ("One", "Two", "Three"):
        make_track(tmp_path / "music" / folder, "Track 01.mp3")
    web = build_web(tmp_path, tmp_path / "music")
    scan(web)
    job_id = look(web)["job_id"]
    assert fillnames.namefill.SHOWN_LEFT == 200
    monkeypatch.setattr(fillnames.namefill, "SHOWN_LEFT", 2)

    left = web.client.get(f"{URL}/left/{job_id}").json()

    assert left["total"] == 3 and len(left["items"]) == 2

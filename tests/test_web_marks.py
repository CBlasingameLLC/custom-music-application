"""Mark and fix by hand over HTTP: the marks, and the albums that were cut into pieces (looking, writing what is chosen as one undoable batch, what is refused)."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import mutagen
import pytest

from musictoolkit.ingest import mixfacts, tagedit
from tests.conftest import build_web, make_track, scan

URL = "/api/tools/marks"
PIANIST = "Composer A/Pianist One"


def tags(path: Path) -> dict[str, str]:
    audio = mutagen.File(path, easy=True)
    return {key: audio.tags[key][0] for key in audio.tags.keys()}


@pytest.fixture
def library(tmp_path: Path) -> tuple[SimpleNamespace, dict[str, Path]]:
    """An artist whose every part of two works is an album of its own (twelve études of one opus, five of another), one that is as it should be, and a plain album."""
    music = tmp_path / "music"
    files: dict[str, Path] = {}
    for opus, count in ((10, 12), (25, 5)):
        for n in range(1, count + 1):
            title = f"Etudes, Op. {opus}: No. {n} in C Major"
            files[title] = make_track(music / "Composer A", f"{opus}-{n:02d}.mp3", title=title, artist=PIANIST, albumartist="Composer A", album=title)
    for n in range(1, 4):
        title = f"Plain Song {n}"
        files[title] = make_track(music / "Band" / "Plain Album", f"{n}.mp3", title=title, artist="Band", albumartist="Band", album="Plain Album", tracknumber=n)
    web = build_web(tmp_path, music)
    mixfacts.forget()
    scan(web)
    return web, files


def finished(web, response) -> dict:
    assert response.status_code == 200, response.text
    job = web.ctx.jobs.wait(response.json()["job"]["id"], timeout=60)
    assert job.status == "done", job.error
    return job.result


def look(web, artist: str = "Composer A", **more: object) -> dict:
    response = web.client.post(f"{URL}/pieces/look", json={"artist": artist, **more})
    assert response.status_code == 200, response.text
    return response.json()


def track_id(web, title: str) -> int:
    with web.ctx.db() as conn:
        return conn.execute("SELECT id FROM tracks WHERE title = ?", (title,)).fetchone()["id"]


# ============================================================================================================================== what the page is told


def test_the_page_is_told_the_marks_the_kinds_of_music_and_the_artists_that_were_cut_into_pieces(library) -> None:
    web, _ = library

    info = web.client.get(f"{URL}/info").json()

    assert info["marks"] == [] and info["summary"]["marks"] == 0 and info["batches"] == []
    assert [family["key"] for family in info["families"]][:3] == ["classical", "metal", "hip-hop"] and all(family["label"] for family in info["families"])
    assert info["pieces"] == [{"artist": "Composer A", "songs": 17, "albums_now": 17, "one_song_now": 17, "albums_after": 2, "saved": 15, "untouched": 0}]


# ============================================================================================================================== looking


def test_looking_shows_the_albums_that_the_works_make_and_what_each_song_would_be(library) -> None:
    web, _ = library

    found = look(web)

    assert (found["artist"], found["songs"], found["albums_now"], found["albums_after"], found["saved"]) == ("Composer A", 17, 17, 2, 15)
    assert [(album["album"], album["songs"], album["changed"], album["was_albums"]) for album in found["albums"]] == [("Etudes, Op. 10", 12, 12, 12), ("Etudes, Op. 25", 5, 5, 5)]
    first = found["albums"][0]
    assert first["named_from"] == "work" and first["performer"] == PIANIST and first["artist"] == "Composer A"
    assert [row["track"] for row in first["rows"]] == list(range(1, 13)) and first["rows"][9]["part"] == "No. 10 in C Major", "numbers, not letters: ten comes after nine"
    assert found["token"] and web.ctx.previews["marks"]["token"] == found["token"]


def test_an_artist_can_be_looked_at_by_the_name_as_the_page_shows_it_and_by_the_name_with_guests(library) -> None:
    web, _ = library
    assert look(web, "composer a")["songs"] == 17 and look(web, "Composer A/Somebody")["songs"] == 17 and look(web, "Composer A feat. X")["songs"] == 17
    assert look(web, "Band")["albums"] == [] and look(web, "Band")["saved"] == 0, "an artist with nothing cut into pieces has no albums to propose"


def test_the_names_the_songs_already_have_can_be_left_unused(library) -> None:
    web, files = library
    with web.ctx.db() as conn:
        conn.execute("UPDATE tracks SET album = 'The Record' WHERE title = 'Etudes, Op. 10: No. 1 in C Major'")
        conn.commit()
    assert [album["album"] for album in look(web)["albums"]] == ["The Record", "Etudes, Op. 25"]
    assert [album["album"] for album in look(web, use_names=False)["albums"]] == ["Etudes, Op. 10", "Etudes, Op. 25"]
    assert files


@pytest.mark.parametrize("artist", ["Nobody At All", "", "   "])
def test_an_artist_that_is_not_in_the_library_is_refused(library, artist: str) -> None:
    web, _ = library
    response = web.client.post(f"{URL}/pieces/look", json={"artist": artist})
    assert response.status_code == 404 and "not in the library" in response.json()["detail"]
    assert "marks" not in web.ctx.previews


# ============================================================================================================================== writing


def test_writing_everything_makes_the_albums_in_the_files_and_the_library_and_one_undo_puts_them_back(library) -> None:
    web, files = library
    before = {title: tags(path) for title, path in files.items()}
    found = look(web)

    response = web.client.post(f"{URL}/pieces/apply", json={"token": found["token"], "everything": True})
    done = finished(web, response)

    assert response.json()["job"]["title"] == "Writing 2 albums of Composer A to 17 songs"
    assert (done["edited"], done["albums"], done["stale"], done["errors"]) == (17, 2, 0, [])
    assert tags(files["Etudes, Op. 10: No. 3 in C Major"])["album"] == "Etudes, Op. 10"
    assert tags(files["Etudes, Op. 10: No. 3 in C Major"])["tracknumber"] == "3" and tags(files["Etudes, Op. 25: No. 5 in C Major"])["tracknumber"] == "5"
    assert tags(files["Etudes, Op. 10: No. 10 in C Major"])["tracknumber"] == "10"
    assert {title: tags(path) for title, path in files.items() if title.startswith("Plain")} == {title: before[title] for title in before if title.startswith("Plain")}, "nothing else is touched"
    with web.ctx.db() as conn:
        albums = {row["album"]: row["n"] for row in conn.execute("SELECT album, COUNT(*) AS n FROM tracks WHERE artist LIKE 'Composer A%' GROUP BY album")}
    assert albums == {"Etudes, Op. 10": 12, "Etudes, Op. 25": 5}
    assert web.client.get(f"{URL}/info").json()["pieces"] == [], "nothing is cut into pieces any more"
    assert [(batch["batch_id"], batch["tracks"]) for batch in web.client.get(f"{URL}/info").json()["batches"]] == [(done["batch_id"], 17)]
    assert "marks" not in web.ctx.previews, "what was shown is used up"

    undone = finished(web, web.client.post("/api/tags/undo", json={"batch_id": done["batch_id"]}))

    assert undone["undo"] is True and undone["edited"] == 17
    assert {title: tags(path) for title, path in files.items()} == before
    assert len(web.client.get(f"{URL}/info").json()["pieces"]) == 1


def test_only_the_albums_that_are_chosen_are_written(library) -> None:
    web, files = library
    found = look(web)
    second = next(album["id"] for album in found["albums"] if album["album"] == "Etudes, Op. 25")

    done = finished(web, web.client.post(f"{URL}/pieces/apply", json={"token": found["token"], "ids": [second, second]}))

    assert (done["edited"], done["albums"]) == (5, 1)
    assert tags(files["Etudes, Op. 25: No. 1 in C Major"])["album"] == "Etudes, Op. 25"
    assert tags(files["Etudes, Op. 10: No. 1 in C Major"])["album"] == "Etudes, Op. 10: No. 1 in C Major"


def test_an_album_that_is_not_what_was_shown_when_it_is_written_is_skipped_and_told(library) -> None:
    web, files = library
    found = look(web)
    with web.ctx.db() as conn:  # (a song of the first album was numbered by something else since the look)
        conn.execute("UPDATE tracks SET disc_number = 1 WHERE title = 'Etudes, Op. 10: No. 4 in C Major'")
        conn.commit()

    done = finished(web, web.client.post(f"{URL}/pieces/apply", json={"token": found["token"], "everything": True}))

    assert (done["albums"], done["stale"], done["edited"]) == (1, 1, 5)
    assert tags(files["Etudes, Op. 10: No. 4 in C Major"])["album"] == "Etudes, Op. 10: No. 4 in C Major", "not written: it is not what the person saw"


def test_what_is_refused_is_told_why_and_nothing_is_written(library, monkeypatch: pytest.MonkeyPatch) -> None:
    web, files = library
    post = lambda **body: web.client.post(f"{URL}/pieces/apply", json=body)  # noqa: E731
    assert post(token="nothing", everything=True).status_code == 409 and "out of date" in post(token="nothing", everything=True).json()["detail"]
    found = look(web)
    token = found["token"]
    assert post(token="other", everything=True).status_code == 409, "the list that was looked at last is the only one"
    assert post(token=token).status_code == 422 and post(token=token, everything=True, ids=[1]).status_code == 422, "albums, or everything"
    assert post(token=token, ids=[]).status_code == 422 and post(token=token, ids=[99]).status_code == 422
    monkeypatch.setattr(web.ctx.jobs, "is_busy", lambda kind: kind == "tags")
    busy = post(token=token, everything=True)
    assert busy.status_code == 409 and "already being written" in busy.json()["detail"]
    assert all(tags(path)["album"] == title for title, path in files.items() if title.startswith("Etudes"))
    monkeypatch.undo()
    assert finished(web, post(token=token, everything=True))["albums"] == 2


# ============================================================================================================================== marks


def test_an_artist_is_marked_with_a_kind_of_music_and_the_mixes_take_it_at_once(library) -> None:
    web, _ = library
    placed = mixfacts.index
    with web.ctx.db() as conn:
        song = conn.execute("SELECT id FROM tracks WHERE artist = 'Band' LIMIT 1").fetchone()["id"]
        assert placed(conn).facets[song].family == ""

    response = web.client.post(URL, json={"kind": "artist", "artist": "band", "field": "family", "value": "Metal"})

    assert response.status_code == 200
    saved = response.json()
    assert (saved["kind"], saved["field"], saved["value"], saved["label"]) == ("artist", "family", "metal", "Band"), "named as the library names it"
    with web.ctx.db() as conn:
        assert (placed(conn).facets[song].family, placed(conn).facets[song].family_source) == ("metal", "mark")
    info = web.client.get(f"{URL}/info").json()
    assert [(mark["id"], mark["value"]) for mark in info["marks"]] == [(saved["id"], "metal")] and info["summary"]["artist_family"] == 1

    again = web.client.post(URL, json={"kind": "artist", "artist": "Band", "field": "family", "value": "none"}).json()
    assert again["id"] == saved["id"] and again["value"] == "none", "said again, it is one mark"
    with web.ctx.db() as conn:
        assert placed(conn).facets[song].family_source == "none"

    assert web.client.delete(f"{URL}/{saved['id']}").json() == {"removed": saved["id"]}
    assert web.client.delete(f"{URL}/{saved['id']}").status_code == 404
    with web.ctx.db() as conn:
        assert placed(conn).facets[song].family_source != "mark"


def test_an_album_and_a_song_are_marked_with_a_year(library) -> None:
    web, _ = library
    album = web.client.post(URL, json={"kind": "album", "artist": "Band", "album": "plain album", "field": "year", "value": "1988"})
    assert album.status_code == 200 and album.json()["label"] == "Band: Plain Album" and album.json()["value"] == "1988"
    one = track_id(web, "Plain Song 2")
    song = web.client.post(URL, json={"kind": "song", "track_id": one, "field": "year", "value": "none"})
    assert song.status_code == 200 and song.json()["label"] == "Plain Song 2 - Band" and song.json()["key"] == str(one)
    with web.ctx.db() as conn:
        placed = mixfacts.index(conn)
        ids = [conn.execute("SELECT id FROM tracks WHERE title = ?", (f"Plain Song {n}",)).fetchone()["id"] for n in (1, 2, 3)]
    assert [(placed.facets[i].year, placed.facets[i].year_source) for i in ids] == [(1988, "mark"), (0, "none"), (1988, "mark")], "the song over the album"


@pytest.mark.parametrize(
    ("body", "status", "problem"),
    [
        ({"kind": "artist", "artist": "Nobody", "field": "family", "value": "rock"}, 404, "artist is not in the library"),
        ({"kind": "artist", "artist": "", "field": "family", "value": "rock"}, 404, "artist is not in the library"),
        ({"kind": "album", "artist": "Band", "album": "Not There", "field": "family", "value": "rock"}, 404, "album is not in the library"),
        ({"kind": "album", "artist": "Band", "album": "", "field": "family", "value": "rock"}, 404, "album is not in the library"),
        ({"kind": "song", "track_id": 99999, "field": "family", "value": "rock"}, 404, "song is not in the library"),
        ({"kind": "song", "field": "family", "value": "rock"}, 404, "song is not in the library"),
        ({"kind": "artist", "artist": "Band", "field": "family", "value": "grunge"}, 422, "not a kind of music"),
        ({"kind": "artist", "artist": "Band", "field": "year", "value": "1066"}, 422, "not a year"),
        ({"kind": "artist", "artist": "Band", "field": "colour", "value": "red"}, 422, ""),
        ({"kind": "playlist", "artist": "Band", "field": "family", "value": "rock"}, 422, ""),
    ],
)
def test_what_cannot_be_marked_is_refused_and_nothing_is_kept(library, body: dict, status: int, problem: str) -> None:
    web, _ = library
    response = web.client.post(URL, json=body)
    assert response.status_code == status and problem in str(response.json()["detail"])
    assert web.client.get(f"{URL}/info").json()["marks"] == []



def test_the_page_is_told_the_last_five_changes_of_tags(library, monkeypatch: pytest.MonkeyPatch) -> None:
    web, _ = library
    asked: list[int] = []
    real = tagedit.list_batches
    monkeypatch.setattr(tagedit, "list_batches", lambda conn, limit: asked.append(limit) or real(conn, limit))
    assert web.client.get(f"{URL}/info").status_code == 200
    assert asked == [5]


def test_a_song_that_is_missing_from_the_library_cannot_be_marked(library) -> None:
    web, _ = library
    ident = track_id(web, "Plain Song 1")
    with web.ctx.db() as conn:
        conn.execute("UPDATE tracks SET is_missing = 1 WHERE id = ?", (ident,))
        conn.commit()
    assert web.client.post(URL, json={"kind": "song", "track_id": ident, "field": "family", "value": "rock"}).status_code == 404


def test_every_look_has_a_token_of_its_own_and_an_older_look_is_out_of_date(library) -> None:
    web, _ = library
    first = look(web)
    second = look(web)
    assert first["token"] != second["token"]
    assert web.client.post(f"{URL}/pieces/apply", json={"token": first["token"], "everything": True}).status_code == 409
    assert web.client.post(f"{URL}/pieces/apply", json={"token": second["token"], "ids": [1]}).status_code == 200


def test_writing_is_a_job_of_tags_like_every_other_write_of_tags(library) -> None:
    web, _ = library
    found = look(web)
    response = web.client.post(f"{URL}/pieces/apply", json={"token": found["token"], "ids": [1]})
    assert response.status_code == 200 and response.json()["job"]["kind"] == "tags"
    web.ctx.jobs.wait(response.json()["job"]["id"], timeout=60)


def test_an_album_that_is_not_in_the_library_any_more_when_it_is_written_is_skipped_and_told(library) -> None:
    web, _ = library
    found = look(web)
    with web.ctx.db() as conn:  # (the songs of the second work are gone since the look)
        conn.execute("DELETE FROM tracks WHERE title LIKE 'Etudes, Op. 25%'")
        conn.commit()
    done = finished(web, web.client.post(f"{URL}/pieces/apply", json={"token": found["token"], "everything": True}))
    assert (done["albums"], done["stale"], done["edited"], done["errors"]) == (1, 1, 12, [])


def test_a_look_made_without_the_names_is_written_without_them(tmp_path: Path) -> None:
    music = tmp_path / "music"
    files = {}
    for number in range(1, 4):
        title = f"Suite No. 1: Part {number}"
        files[title] = make_track(music / "Composer B", f"{number}.mp3", title=title, artist="Composer B/Cellist", albumartist="Composer B", album="Cello Suites")
    web = build_web(tmp_path, music)
    mixfacts.forget()
    scan(web)
    named = look(web, "Composer B")
    assert [album["album"] for album in named["albums"]] == ["Cello Suites"] and named["albums"][0]["named_from"] == "album"
    found = look(web, "Composer B", use_names=False)
    assert [album["album"] for album in found["albums"]] == ["Suite No. 1"]
    done = finished(web, web.client.post(f"{URL}/pieces/apply", json={"token": found["token"], "everything": True}))
    assert (done["albums"], done["stale"], done["edited"]) == (1, 0, 3)
    assert {tags(path)["album"] for path in files.values()} == {"Suite No. 1"}


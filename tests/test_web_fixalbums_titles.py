"""Fix albums over HTTP, the titles that start with the number of the song itself ("01 - Intro" on track 1): the look, the list that shows each song with its title before and after, what is
written (the title and nothing else, as one batch that the tag undo puts back), what is left alone, and what is told and not written."""

from __future__ import annotations

from pathlib import Path

import pytest

from musictoolkit.ingest import tagwrite
from tests.conftest import build_web, make_track, scan
from tests.test_web_fixalbums import URL, album_tags, finished, fix_ids, look

LATE = [("01 - Wake Up Mr. West", 1), ("02 - Heard 'Em Say", 2), ("3. Touch the Sky", 3), ("99 Problems", 4), ("7 Rings", 5), ("5 - Hey Mama", 6)]
NEVERMIND = [("01 - Smells Like Teen Spirit", 1), ("02 - In Bloom", 2), ("Come as You Are", 3)]


def add(files: dict[str, Path], music: Path, artist: str, album: str, songs: list[tuple[str, int]], **more: object) -> None:
    for title, number in songs:
        files[title] = make_track(music / artist / album, f"{number:02d}.mp3", title=title, artist=artist, albumartist=artist, album=album, tracknumber=number, **more)


@pytest.fixture
def numbered(tmp_path: Path):
    """Three albums and a single, nothing else wrong with them. Late Registration has three songs whose title starts with their own number ("01 - ", "02 - " and "3. ") and three that start
    with a number that is not theirs ("99 Problems" has no mark after the number, "7 Rings" has none either, "5 - Hey Mama" is the sixth song). Nevermind has two and a song that is clean,
    and the single has one ("1) ")."""
    music = tmp_path / "music"
    files: dict[str, Path] = {}
    add(files, music, "Kanye West", "Late Registration", LATE)
    add(files, music, "Nirvana", "Nevermind", NEVERMIND)
    add(files, music, "Someone", "Solo", [("1) Alone", 1)])
    web = build_web(tmp_path, music)
    scan(web)
    return web, files


@pytest.fixture
def mixed(tmp_path: Path):
    """Late Registration with a guest after the artist on two of its songs (the library holds it in pieces: Fix albums joins it) and a title that starts with its number on two songs: the
    second song is in both fixes."""
    music = tmp_path / "music" / "Kanye West" / "Late Registration"
    files = {
        "01 - Wake Up Mr. West": make_track(music, "01.mp3", title="01 - Wake Up Mr. West", artist="Kanye West", album="Late Registration", tracknumber=1),
        "02 - Heard 'Em Say": make_track(music, "02.mp3", title="02 - Heard 'Em Say", artist="Kanye West, Adam Levine", album="Late Registration", tracknumber=2),
        "Touch the Sky": make_track(music, "03.mp3", title="Touch the Sky", artist="Kanye West, Lupe Fiasco", album="Late Registration", tracknumber=3),
        "Gold Digger": make_track(music, "04.mp3", title="Gold Digger", artist="Kanye West", album="Late Registration", tracknumber=4),
    }
    web = build_web(tmp_path, tmp_path / "music")
    scan(web)
    return web, files


def tags_of_all(files: dict[str, Path]) -> dict[str, dict[str, str]]:
    return {title: album_tags(path) for title, path in files.items()}


def titles_in_the_library(web) -> set[str]:
    with web.ctx.db() as conn:
        return {row["title"] for row in conn.execute("SELECT title FROM tracks")}


# ============================================================================================================================== looking


def test_a_look_finds_the_albums_that_have_titles_that_start_with_their_number_and_counts_the_songs_to_write_to(numbered) -> None:
    web, _ = numbered

    found = look(web)

    assert found["kinds"] == {"artists": 0, "join": 0, "compilation": 0, "years": 0, "titles": 3, "names": 0}
    assert (found["songs"], found["fixes"], found["edited_songs"], found["unwritable"], found["left"]) == (10, 3, 6, 0, 0)
    assert (found["albums_before"], found["albums_after"], found["one_song_before"], found["one_song_after"]) == (3, 3, 1, 1)  # (no album is joined: the titles are all there is to write)


def test_a_library_whose_titles_do_not_start_with_their_own_number_has_nothing_to_look_at(tmp_path: Path) -> None:
    files: dict[str, Path] = {}
    add(files, tmp_path / "music", "Kanye West", "Late Registration", [("99 Problems", 4), ("7 Rings", 5), ("5 - Hey Mama", 6), ("1234 - Long", 1), ("Intro", 2), ("2 Chainz", 3)])
    web = build_web(tmp_path, tmp_path / "music")
    scan(web)

    found = look(web)

    assert (found["fixes"], found["edited_songs"], found["kinds"]["titles"]) == (0, 0, 0)
    assert web.client.get(f"{URL}/fixes/{found['job_id']}").json() == {"total": 0, "items": []}


# ============================================================================================================================== the list


def test_the_list_shows_every_song_of_an_album_with_its_title_before_and_after_and_not_the_songs_that_stay(numbered) -> None:
    web, _ = numbered
    job_id = look(web)["job_id"]

    page = web.client.get(f"{URL}/fixes/{job_id}").json()

    assert [(item["id"], item["kind"], item["album"], item["artist"], item["songs"], item["changed"], item["title_set"]) for item in page["items"]] == [
        (0, "titles", "Late Registration", "Kanye West", 6, 3, 3), (1, "titles", "Nevermind", "Nirvana", 3, 2, 2), (2, "titles", "Solo", "Someone", 1, 1, 1),
    ]
    late, nevermind, solo = page["items"]
    assert [(row["track_from"], row["title_from"], row["title_to"]) for row in late["rows"]] == [
        (1, "01 - Wake Up Mr. West", "Wake Up Mr. West"), (2, "02 - Heard 'Em Say", "Heard 'Em Say"), (3, "3. Touch the Sky", "Touch the Sky"),
    ]
    assert [(row["title_from"], row["title_to"]) for row in nevermind["rows"]] == [("01 - Smells Like Teen Spirit", "Smells Like Teen Spirit"), ("02 - In Bloom", "In Bloom")]
    assert [(row["title_from"], row["title_to"], row["file"]) for row in solo["rows"]] == [("1) Alone", "Alone", "01.mp3")]
    assert all((row["artist_from"], row["artist_to"], row["album_from"], row["album_to"]) == ("Kanye West",) * 2 + ("Late Registration",) * 2 for row in late["rows"])  # (nothing else is written)
    assert (late["artist_set"], late["album_set"], late["disc_set"], late["named"], late["sources"], late["folders"]) == (0, 0, 0, 0, [], ["Late Registration"])


def test_the_list_can_be_narrowed_to_the_titles_and_the_kind_is_one_the_page_can_ask_for(numbered) -> None:
    web, _ = numbered
    job_id = look(web)["job_id"]

    titles = web.client.get(f"{URL}/fixes/{job_id}", params={"kind": "titles"}).json()
    joined = web.client.get(f"{URL}/fixes/{job_id}", params={"kind": "join"}).json()
    other = web.client.get(f"{URL}/fixes/{job_id}", params={"kind": "other"})

    assert (titles["total"], joined) == (3, {"total": 0, "items": []})
    assert other.status_code == 422 and other.json()["detail"] == "kind must be one of artists, join, compilation, years, titles, names"


def test_every_card_of_the_index_is_told_in_a_few_figures_so_that_a_choice_can_be_counted(numbered) -> None:
    web, files = numbered
    job_id = look(web)["job_id"]

    index = web.client.get(f"{URL}/index/{job_id}").json()

    assert [(item["id"], item["kind"], item["suggested"], item["changed"], len(item["song_ids"])) for item in index["items"]] == [(0, "titles", False, 3, 3), (1, "titles", False, 2, 2), (2, "titles", False, 1, 1)]
    with web.ctx.db() as conn:
        ids = {row["title"]: row["id"] for row in conn.execute("SELECT id, title FROM tracks")}
    assert set(index["items"][0]["song_ids"]) == {ids["01 - Wake Up Mr. West"], ids["02 - Heard 'Em Say"], ids["3. Touch the Sky"]}  # (the three, and not the three that stay)


# ============================================================================================================================== writing


def test_the_titles_that_are_chosen_are_written_without_their_number_and_nothing_else_of_any_song_changes(numbered) -> None:
    web, files = numbered
    job_id = look(web)["job_id"]
    before = tags_of_all(files)

    response = web.client.post(f"{URL}/apply", json={"job_id": job_id, "ids": [fix_ids(web, job_id)["Late Registration"]]})
    job = web.ctx.jobs.wait(response.json()["job"]["id"], timeout=60)

    assert (job.kind, job.title, job.status) == ("tags", "Writing titles to 3 songs", "done")
    assert (job.result["edited"], job.result["unchanged"], job.result["errors"], job.result["albums"], job.result["stale"]) == (3, 0, [], 1, 0)
    written = {"01 - Wake Up Mr. West": "Wake Up Mr. West", "02 - Heard 'Em Say": "Heard 'Em Say", "3. Touch the Sky": "Touch the Sky"}
    expected = {title: ({**tags, "title": written[title]} if title in written else tags) for title, tags in before.items()}
    assert tags_of_all(files) == expected  # (the title of three songs and no other tag of any song: "99 Problems", "7 Rings" and "5 - Hey Mama" stay, and so does the album that was not chosen)
    assert titles_in_the_library(web) == {
        "Wake Up Mr. West", "Heard 'Em Say", "Touch the Sky", "99 Problems", "7 Rings", "5 - Hey Mama", "01 - Smells Like Teen Spirit", "02 - In Bloom", "Come as You Are", "1) Alone",
    }  # (the library says what the files say)


def test_everything_of_the_kind_is_written_as_one_batch_that_the_tag_undo_puts_back(numbered) -> None:
    web, files = numbered
    job_id = look(web)["job_id"]
    before = tags_of_all(files)
    library_before = titles_in_the_library(web)

    response = web.client.post(f"{URL}/apply", json={"job_id": job_id, "everything": True, "kind": "titles"})
    done = finished(web, response)

    assert response.json()["job"]["title"] == "Writing titles to 6 songs"
    assert (done["edited"], done["albums"], done["stale"], done["errors"]) == (6, 3, 0, [])
    assert [(batch["batch_id"], batch["tracks"], batch["fields"]) for batch in web.client.get(f"{URL}/info").json()["batches"]] == [(done["batch_id"], 6, ["title"])]
    assert [tags["title"] for tags in tags_of_all(files).values()] == ["Wake Up Mr. West", "Heard 'Em Say", "Touch the Sky", "99 Problems", "7 Rings", "5 - Hey Mama", "Smells Like Teen Spirit", "In Bloom", "Come as You Are", "Alone"]
    undone = finished(web, web.client.post("/api/tags/undo", json={"batch_id": done["batch_id"]}))
    assert undone["undo"] is True and undone["edited"] == 6
    assert tags_of_all(files) == before
    assert titles_in_the_library(web) == library_before
    assert look(web)["kinds"]["titles"] == 3  # (the undo put the numbers back: they are there to be found again)


def test_a_single_song_is_told_as_one_song(numbered) -> None:
    web, files = numbered
    job_id = look(web)["job_id"]

    response = web.client.post(f"{URL}/apply", json={"job_id": job_id, "ids": [fix_ids(web, job_id)["Solo"]]})
    done = finished(web, response)

    assert response.json()["job"]["title"] == "Writing titles to 1 song" and done["edited"] == 1
    assert album_tags(files["1) Alone"])["title"] == "Alone"


def test_when_the_titles_are_written_a_new_look_has_none_to_write(numbered) -> None:
    web, _ = numbered
    job_id = look(web)["job_id"]
    finished(web, web.client.post(f"{URL}/apply", json={"job_id": job_id, "everything": True}))

    again = look(web)

    assert (again["fixes"], again["edited_songs"], again["kinds"]["titles"]) == (0, 0, 0)  # (a number that was taken out is not taken out twice, and "99 Problems" is still not a fix)


def test_a_title_that_started_with_two_numbers_has_the_first_one_taken_out_and_a_second_look_finds_the_other(tmp_path: Path) -> None:
    files: dict[str, Path] = {}
    add(files, tmp_path / "music", "Kanye West", "Late Registration", [("01 - 01 - Twice", 1)])
    web = build_web(tmp_path, tmp_path / "music")
    scan(web)
    finished(web, web.client.post(f"{URL}/apply", json={"job_id": look(web)["job_id"], "everything": True}))

    assert album_tags(files["01 - 01 - Twice"])["title"] == "01 - Twice"  # (once: what is left is a title that a person may mean)
    assert look(web)["kinds"]["titles"] == 1


# ============================================================================================================================== what is told and not written


def test_a_song_whose_file_cannot_be_written_to_is_told_and_is_not_in_the_list_and_the_others_are_written(numbered, monkeypatch: pytest.MonkeyPatch) -> None:
    web, files = numbered
    real = tagwrite.can_write
    monkeypatch.setattr(tagwrite, "can_write", lambda path: Path(path) != files["02 - Heard 'Em Say"] and real(path))
    found = look(web)
    before = tags_of_all(files)

    page = web.client.get(f"{URL}/fixes/{found['job_id']}").json()
    done = finished(web, web.client.post(f"{URL}/apply", json={"job_id": found["job_id"], "everything": True}))

    assert (found["unwritable"], found["edited_songs"], found["kinds"]["titles"]) == (1, 5, 3)
    late = page["items"][0]
    assert (late["songs"], late["changed"], [row["title_from"] for row in late["rows"]]) == (6, 2, ["01 - Wake Up Mr. West", "3. Touch the Sky"])
    assert done["edited"] == 5
    assert album_tags(files["02 - Heard 'Em Say"]) == before["02 - Heard 'Em Say"]


def test_an_album_of_which_no_song_can_be_written_to_is_not_a_card(numbered, monkeypatch: pytest.MonkeyPatch) -> None:
    web, files = numbered
    real = tagwrite.can_write
    monkeypatch.setattr(tagwrite, "can_write", lambda path: Path(path) != files["1) Alone"] and real(path))

    found = look(web)

    assert (found["unwritable"], found["kinds"]["titles"], found["edited_songs"]) == (1, 2, 5)
    assert [item["album"] for item in web.client.get(f"{URL}/fixes/{found['job_id']}").json()["items"]] == ["Late Registration", "Nevermind"]


def test_a_file_that_fails_to_be_written_is_told_with_its_title_and_the_others_are_written(numbered, monkeypatch: pytest.MonkeyPatch) -> None:
    web, files = numbered
    job_id = look(web)["job_id"]
    real = tagwrite.apply_changes

    def refuse_one(path, changes):
        if path == files["02 - Heard 'Em Say"]:
            raise tagwrite.TagWriteError("The file is read-only or in use by another program")
        return real(path, changes)

    monkeypatch.setattr(tagwrite, "apply_changes", refuse_one)

    done = finished(web, web.client.post(f"{URL}/apply", json={"job_id": job_id, "everything": True, "kind": "titles"}))

    assert done["edited"] == 5 and [(error["title"], error["error"]) for error in done["errors"]] == [("02 - Heard 'Em Say", "The file is read-only or in use by another program")]
    assert album_tags(files["02 - Heard 'Em Say"])["title"] == "02 - Heard 'Em Say" and album_tags(files["01 - Wake Up Mr. West"])["title"] == "Wake Up Mr. West"


def test_a_title_that_is_not_what_was_shown_any_more_is_skipped_and_told_and_the_other_albums_are_written(numbered) -> None:
    web, files = numbered
    job_id = look(web)["job_id"]
    ids = fix_ids(web, job_id)
    with web.ctx.db() as conn:  # (a title of the first album is changed after the look: the album is not what the person was shown)
        conn.execute("UPDATE tracks SET title = 'Wake Up (Mr. West)' WHERE title = '01 - Wake Up Mr. West'")
        conn.commit()

    done = finished(web, web.client.post(f"{URL}/apply", json={"job_id": job_id, "ids": [ids["Late Registration"], ids["Nevermind"]]}))

    assert (done["albums"], done["stale"], done["edited"]) == (1, 1, 2)
    assert album_tags(files["01 - Smells Like Teen Spirit"])["title"] == "Smells Like Teen Spirit"
    assert [album_tags(files[title])["title"] for title in ("01 - Wake Up Mr. West", "02 - Heard 'Em Say", "3. Touch the Sky")] == ["01 - Wake Up Mr. West", "02 - Heard 'Em Say", "3. Touch the Sky"]


def test_an_album_whose_titles_are_clean_by_the_time_of_writing_is_skipped(numbered) -> None:
    web, files = numbered
    job_id = look(web)["job_id"]
    ids = fix_ids(web, job_id)
    with web.ctx.db() as conn:  # (made clean by something else after the look: it is not in a new look at all)
        conn.execute("UPDATE tracks SET title = 'Alone' WHERE title = '1) Alone'")
        conn.commit()

    done = finished(web, web.client.post(f"{URL}/apply", json={"job_id": job_id, "ids": [ids["Solo"]]}))

    assert (done["albums"], done["stale"], done["edited"]) == (0, 1, 0)
    assert album_tags(files["1) Alone"])["title"] == "1) Alone"


# ============================================================================================================================== with the other fixes


def test_the_album_that_is_joined_and_has_numbered_titles_is_a_card_of_each_and_the_titles_are_of_the_album_once_it_is_joined(mixed) -> None:
    web, _ = mixed

    found = look(web)

    assert found["kinds"] == {"artists": 0, "join": 1, "compilation": 0, "years": 0, "titles": 1, "names": 0}
    assert (found["albums_before"], found["albums_after"], found["edited_songs"]) == (3, 1, 3)  # (the songs of the guests are in the album; the second song is in two fixes and is one song)
    items = web.client.get(f"{URL}/fixes/{found['job_id']}").json()["items"]
    assert [(item["kind"], item["album"], item["artist"], item["songs"], item["changed"]) for item in items] == [("join", "Late Registration", "Kanye West", 4, 2), ("titles", "Late Registration", "Kanye West", 4, 2)]
    index = web.client.get(f"{URL}/index/{found['job_id']}").json()["items"]
    assert len(set(index[0]["song_ids"]) & set(index[1]["song_ids"])) == 1 and len(set(index[0]["song_ids"]) | set(index[1]["song_ids"])) == 3


def test_a_song_that_a_join_and_a_title_both_write_to_is_written_once_with_both_and_one_undo_puts_both_back(mixed) -> None:
    web, files = mixed
    found = look(web)
    before = tags_of_all(files)

    response = web.client.post(f"{URL}/apply", json={"job_id": found["job_id"], "everything": True})
    done = finished(web, response)

    assert response.json()["job"]["title"] == "Writing album tags and titles to 3 songs"
    assert (done["edited"], done["albums"], done["stale"]) == (3, 2, 0)
    heard = album_tags(files["02 - Heard 'Em Say"])
    assert (heard["title"], heard["albumartist"]) == ("Heard 'Em Say", "Kanye West")
    assert album_tags(files["01 - Wake Up Mr. West"])["title"] == "Wake Up Mr. West" and "albumartist" not in album_tags(files["Gold Digger"])
    batches = web.client.get(f"{URL}/info").json()["batches"]
    assert [(batch["tracks"], batch["fields"]) for batch in batches] == [(3, ["albumartist", "title"])]  # (one record to undo for the song that has both)
    undone = finished(web, web.client.post("/api/tags/undo", json={"batch_id": done["batch_id"]}))
    assert undone["edited"] == 3 and tags_of_all(files) == before
    assert look(web)["kinds"] == found["kinds"]


def test_of_the_joined_album_and_its_titles_the_one_that_is_chosen_is_the_only_one_written(mixed) -> None:
    web, files = mixed
    found = look(web)

    titles = finished(web, web.client.post(f"{URL}/apply", json={"job_id": found["job_id"], "everything": True, "kind": "titles"}))

    assert titles["edited"] == 2 and "albumartist" not in album_tags(files["02 - Heard 'Em Say"])
    assert [album_tags(files[title])["title"] for title in files] == ["Wake Up Mr. West", "Heard 'Em Say", "Touch the Sky", "Gold Digger"]
    after = look(web)
    assert after["kinds"] == {"artists": 0, "join": 1, "compilation": 0, "years": 0, "titles": 0, "names": 0}
    joined = finished(web, web.client.post(f"{URL}/apply", json={"job_id": after["job_id"], "everything": True}))
    assert joined["edited"] == 2 and album_tags(files["02 - Heard 'Em Say"])["albumartist"] == "Kanye West" and album_tags(files["02 - Heard 'Em Say"])["title"] == "Heard 'Em Say"


@pytest.mark.parametrize(("kind", "named"), [("titles", "Writing titles to 2 songs"), ("join", "Writing album tags to 2 songs")])
def test_the_job_is_named_for_what_is_chosen_and_not_for_what_the_look_holds(mixed, kind: str, named: str) -> None:
    web, _ = mixed
    found = look(web)
    assert (found["kinds"]["join"], found["kinds"]["titles"]) == (1, 1)  # (the look holds both)

    response = web.client.post(f"{URL}/apply", json={"job_id": found["job_id"], "everything": True, "kind": kind})

    assert response.json()["job"]["title"] == named
    assert finished(web, response)["edited"] == 2

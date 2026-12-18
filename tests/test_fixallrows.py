"""What Fix everything says in words (static/js/fixallrows.js, run under node: it has no imports): what each step would do, how long, what the person is asked, and what each step did."""

from __future__ import annotations

import json
import shutil
import subprocess

import pytest

from musictoolkit.web.app import STATIC_DIR

NODE = shutil.which("node")
pytestmark = pytest.mark.skipif(NODE is None, reason="node is not installed")

HARNESS = r"""
import fs from 'node:fs';
const source = fs.readFileSync(process.argv[2], 'utf8');
const m = await import('data:text/javascript,' + encodeURIComponent(source));
const cases = JSON.parse(fs.readFileSync(process.argv[3], 'utf8'));
const out = {};
for (const [name, calls] of Object.entries(cases)) out[name] = calls.map((args) => m[name](...args));
out.notHere = m.NOT_HERE;
console.log(JSON.stringify(out));
"""

TITLES = {
    "names": "Names from file names", "tags": "Missing tags from MusicBrainz", "songalbums": "Albums of songs that have none, from MusicBrainz", "albums": "Albums and artists",
    "years": "Years from MusicBrainz", "tracklists": "What each album holds",
}


def step(key: str, **more) -> dict:
    return {
        "key": key, "title": TITLES[key], "network": key in ("tags", "songalbums", "years", "tracklists"), "available": True, "why": "", "work": True, "questions": 0, "minutes": 0, "count": 0,
        "suggested": key == "songalbums", **more,
    }


def result(key: str, status: str = "done", songs: int = 0, note: str = "", **detail) -> dict:
    return {"key": key, "title": TITLES[key], "status": status, "songs": songs, "batches": [], "detail": detail, "note": note}


KINDS = {"artists": 0, "join": 0, "compilation": 0, "years": 0}
ALL_FIVE = [step("names", minutes=0), step("tags", minutes=6), step("albums"), step("years", minutes=1), step("tracklists", minutes=5)]

CASES = {
    "piecesLine": [
        [{"artists": 1, "saved": 15, "top": []}],
        [{"artists": 3, "saved": 1234, "top": []}],
        [{"artists": 0, "saved": 0, "top": []}],
        [None],
    ],
    "piecesArtistLine": [[{"artist": "Composer A", "albums_now": 17, "albums_after": 2}], [{"artist": "Solo", "albums_now": 1, "albums_after": 1}]],
    "piecesMoreLine": [
        [{"artists": 7, "saved": 30, "top": [{}] * 5}],
        [{"artists": 6, "saved": 30, "top": [{}] * 5}],
        [{"artists": 2, "saved": 30, "top": [{}] * 2}],
        [None],
    ],
    "stepHelp": [["names"], ["tags"], ["albums"], ["years"], ["tracklists"], ["other"], ["songalbums"]],
    "startsTicked": [
        [step("names")], [step("names", work=False)], [step("tags", available=False, why="x")], [step("tags", available=False, work=False)], [{"key": "names"}], [step("years", available=True, work=True, network=True)],
        [step("songalbums")], [step("songalbums", suggested=False)], [step("songalbums", available=False)], [step("songalbums", work=False, suggested=False)],
    ],
    "stepLine": [
        [step("names", count=3, songs=7, guesses=3)],
        [step("names", count=1, songs=1, guesses=0)],
        [step("names", count=2, songs=1, guesses=1)],
        [step("names", count=0, songs=0, guesses=2)],
        [step("names", count=0, songs=0, guesses=1)],
        [step("names", count=0, songs=0, guesses=0)],
        [step("names", count=1200, songs=3400, guesses=0)],
        [step("tags", count=7, waiting=0)],
        [step("tags", count=1, waiting=0)],
        [step("tags", count=0, waiting=2)],
        [step("tags", count=0, waiting=1)],
        [step("tags", count=300, waiting=40)],
        [step("tags", count=1, waiting=1)],
        [step("tags", count=0, waiting=0)],
        [step("albums", songs=10, left=0, kinds={**KINDS, "join": 2, "compilation": 1})],
        [step("albums", songs=11, left=0, kinds={**KINDS, "join": 2, "artists": 1, "compilation": 1, "years": 1})],
        [step("albums", songs=1, left=1, kinds={**KINDS, "join": 1})],
        [step("albums", songs=4, left=3, kinds={**KINDS, "artists": 2})],
        [step("albums", songs=0, left=0, kinds=KINDS)],
        [step("albums", songs=0, left=2, kinds=KINDS)],
        [step("albums", songs=0, left=1)],
        [step("albums", songs=3, left=0, kinds={**KINDS, "years": 1})],
        [step("years", count=1)],
        [step("years", count=12)],
        [step("years", count=0)],
        [step("tracklists", count=3)],
        [step("tracklists", count=1)],
        [step("tracklists", count=1500)],
        [step("tracklists", count=0)],
        [{"key": "other"}],
        [step("songalbums", count=705, waiting=0)],
        [step("songalbums", count=1, waiting=0)],
        [step("songalbums", count=0, waiting=40)],
        [step("songalbums", count=0, waiting=1)],
        [step("songalbums", count=300, waiting=40)],
        [step("songalbums", count=1, waiting=1)],
        [step("songalbums", count=0, waiting=0)],
        [step("albums", songs=10, left=0, kinds={**KINDS, "join": 2, "compilation": 1}, titles=76)],
        [step("albums", songs=0, left=0, kinds=KINDS, titles=1)],
        [step("albums", songs=1, left=1, kinds={**KINDS, "join": 1}, titles=3)],
        [step("albums", songs=0, left=2, kinds=KINDS, titles=0)],
        [step("albums", songs=0, left=0, kinds=KINDS, titles=1200)],
    ],
    "timeLine": [
        [step("names")],
        [step("tags", minutes=1)],
        [step("tags", minutes=20)],
        [step("tags", available=False, why="MusicBrainz asks every app to send a contact email with its requests. Add yours in Settings first.", minutes=3)],
        [step("tags", available=False)],
        [step("years", available=False, why="x", minutes=0)],
    ],
    "lookLine": [
        [{"songs": 19, "steps": ALL_FIVE}],
        [{"songs": 1, "steps": [step("names"), step("tags", work=False)]}],
        [{"songs": 2201, "steps": [step("names", work=False), step("tags", work=False)]}],
        [{"songs": 0, "steps": []}],
        [{"songs": 19, "steps": [step("names"), step("tags", available=False), step("albums", work=False), step("years", work=False, available=False), step("tracklists", available=False)]}],
        [{"songs": 19, "steps": [step("names", work=False), step("tags", available=False), step("tracklists", available=False)]}],
        [{"songs": 19, "steps": [step("names", work=False), step("tags", available=False)]}],
        [{"songs": 19, "steps": [step("names"), step("albums"), step("tags", available=False)]}],
        [{"songs": 19, "steps": [step("names"), step("songalbums")]}],
        [{"songs": 19, "steps": [step("names", work=False), step("songalbums")]}],
        [{"songs": 19, "steps": [step("names", work=False), step("songalbums", available=False)]}],
        [{"songs": 19, "steps": [step("names", work=False), step("songalbums", work=False)]}],
        [{"songs": 19, "steps": [step("names"), step("songalbums", suggested=False)]}],
    ],
    "totalMinutes": [[ALL_FIVE, []], [ALL_FIVE, ["names"]], [ALL_FIVE, ["tags", "tracklists"]], [ALL_FIVE, ["names", "tags", "albums", "years", "tracklists"]], [ALL_FIVE, ["other"]], [[{"key": "names"}], ["names"]]],
    "chosenLine": [[ALL_FIVE, []], [ALL_FIVE, ["names"]], [ALL_FIVE, ["names", "albums"]], [ALL_FIVE, ["tags"]], [ALL_FIVE, ["names", "tags", "albums", "years", "tracklists"]], [ALL_FIVE, ["years"]]],
    "confirmText": [[ALL_FIVE, ["names"]], [ALL_FIVE, ["names", "albums"]], [ALL_FIVE, ["names", "tags", "albums"]], [ALL_FIVE, ["names", "tags", "albums", "years", "tracklists"]], [ALL_FIVE, ["years"]]],
    "notHereLine": [[]],
    "statusLabel": [["done"], ["partial"], ["failed"], ["stopped"], ["other"]],
    "statusClass": [["done"], ["partial"], ["failed"], ["stopped"], ["other"]],
    "resultLine": [
        [result("names", songs=7, edited=7, guesses=3)],
        [result("names", songs=1, edited=1, guesses=1)],
        [result("names", edited=0, guesses=0)],
        [result("names", edited=0, guesses=2)],
        [result("names", "partial", songs=6, edited=6, guesses=0, note="1 song could not be written to. For example 02 - The Thin Ice.mp3: the file is read only")],
        [result("tags", songs=2, edited=2, matches=3, no_match=1, left=1)],
        [result("tags", songs=1, edited=1, matches=1, no_match=0, left=0)],
        [result("tags", songs=0, edited=0, matches=0, no_match=2, left=2)],
        [result("tags", edited=0, no_match=0, left=0)],
        [result("tags", "partial", songs=2, edited=2, no_match=0, left=0, note="1 song could not be looked up (MusicBrainz did not answer).")],
        [result("albums", songs=10, edited=10, kinds={**KINDS, "join": 2, "compilation": 1}, left=0)],
        [result("albums", songs=1, edited=1, kinds={**KINDS, "artists": 1}, left=0)],
        [result("albums", edited=0, kinds=KINDS, left=0)],
        [result("years", songs=4, edited=4, asked=1, found=1)],
        [result("years", songs=1, edited=1, asked=0, found=0)],
        [result("years", edited=0, asked=0, found=0)],
        [result("years", songs=3, edited=3, asked=5, found=3)],
        [result("years", "partial", edited=0, asked=0, found=0, note="MusicBrainz did not answer for 1 album.")],
        [result("tracklists", asked=3, found=2)],
        [result("tracklists", asked=0, found=0)],
        [result("tracklists", "partial", asked=0, found=0, note="MusicBrainz did not answer (TimeoutError); stopped after 0 albums of 3.")],
        [result("albums", "failed", note="ValueError: the disk said no")],
        [result("albums", "failed", songs=2, note="RuntimeError: the drive went away")],
        [result("names", "stopped", songs=1, note="Stopped here.")],
        [result("names", "stopped", songs=0, note="Stopped here.")],
        [result("names", "stopped", songs=5, note="")],
        [{"key": "names", "status": "done", "songs": 0, "note": ""}],
        [{"key": "other", "status": "done", "detail": {}, "note": ""}],
        [result("songalbums", songs=2, edited=2, asked=3, found=2, none=1, named=2)],
        [result("songalbums", songs=1, edited=1, asked=1, found=1, none=0, named=1)],
        [result("songalbums", edited=0, asked=3, found=0, none=3, named=0)],
        [result("songalbums", songs=40, edited=40, asked=0, found=0, none=0, named=40)],
        [result("songalbums", edited=0, asked=0, found=0, none=0, named=0)],
        [result("songalbums", "partial", edited=0, asked=0, found=0, none=0, named=0, note="MusicBrainz did not answer (ConnectionError); stopped after 0 songs of 3.")],
    ],
    "runTitle": [
        [{"cancelled": False, "finished_at": "2026-12-04T01:00:00+00:00"}],
        [{"cancelled": True, "finished_at": "2026-12-04T01:00:00+00:00"}],
        [{"cancelled": False, "finished_at": None}],
        [{"cancelled": True, "finished_at": None}],
        [{"cancelled": False, "finished_at": None}, True],
        [{"cancelled": True, "finished_at": None}, True],
        [{"cancelled": False, "finished_at": "2026-12-04T01:00:00+00:00"}, True],
        [{"cancelled": True, "finished_at": "2026-12-04T01:00:00+00:00"}, True],
        [{"cancelled": False, "finished_at": None}, False],
    ],
    "finishedLine": [
        [{"cancelled": False, "steps": [{"status": "done"}, {"status": "done"}, {"status": "done"}]}],
        [{"cancelled": False, "steps": [{"status": "done"}]}],
        [{"cancelled": False, "steps": [{"status": "done"}, {"status": "partial"}, {"status": "failed"}]}],
        [{"cancelled": False, "steps": [{"status": "partial"}]}],
        [{"cancelled": True, "steps": [{"status": "done"}, {"status": "done"}, {"status": "stopped"}]}],
        [{"cancelled": True, "steps": [{"status": "stopped"}]}],
        [{"cancelled": True, "steps": [{"status": "done"}, {"status": "stopped"}]}],
        [{}],
    ],
}


@pytest.fixture(scope="module")
def said(tmp_path_factory: pytest.TempPathFactory) -> dict:
    folder = tmp_path_factory.mktemp("fixallrows")
    (folder / "harness.mjs").write_text(HARNESS, encoding="utf-8")
    (folder / "cases.json").write_text(json.dumps(CASES), encoding="utf-8")
    done = subprocess.run(
        [NODE or "node", str(folder / "harness.mjs"), str(STATIC_DIR / "js" / "fixallrows.js"), str(folder / "cases.json")], capture_output=True, encoding="utf-8", timeout=60, check=False
    )
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout)


def test_every_step_has_a_help_that_says_what_it_does_and_where_the_rest_is_left(said: dict) -> None:
    helps = dict(zip(["names", "tags", "albums", "years", "tracklists", "other", "songalbums"], said["stepHelp"], strict=True))

    assert all(helps[key] for key in ("names", "tags", "albums", "years", "tracklists", "songalbums")) and helps["other"] == ""
    assert "Fill in from file names" in helps["names"] and "guesses" in helps["names"]
    assert "90%" in helps["tags"] and "Fix missing tags" in helps["tags"]
    assert "Fix albums" in helps["albums"] and "listening history" in helps["albums"]
    assert "the titles that start with the number of the song (“01 - Intro” on track 1)" in helps["albums"] and "Fix albums shows each song with its title before and after" in helps["albums"]
    assert "1970" in helps["years"] and "MusicBrainz" in helps["years"]
    assert "Complete albums" in helps["tracklists"] and "Nothing is written" in helps["tracklists"]
    assert "first released on" in helps["songalbums"] and "starts unticked" in helps["songalbums"] and "Fix albums" in helps["songalbums"] and "undo" in helps["songalbums"]


def test_a_step_starts_ticked_when_it_can_be_run_and_has_something_to_do_unless_it_writes_what_a_database_suggests(said: dict) -> None:
    assert said["startsTicked"] == [True, False, False, False, False, True, False, True, False, False]  # (the suggestion is ticked by the person; one that is not marked is like the others)


def test_what_a_step_would_do_is_said_in_a_sentence_for_each_step(said: dict) -> None:
    names, tags, albums, years, tracklists = said["stepLine"][0:7], said["stepLine"][7:14], said["stepLine"][14:22], said["stepLine"][22:25], said["stepLine"][25:29]
    assert names == [
        "7 songs in 3 folders get what their file names say. 3 folders of guesses are left to Fill in from file names.",
        "1 song in 1 folder gets what its file name says.",
        "1 song in 2 folders gets what its file name says. 1 folder of guesses is left to Fill in from file names.",
        "Nothing that the names say for sure. 2 folders of guesses are left to Fill in from file names.",
        "Nothing that the names say for sure. 1 folder of guesses is left to Fill in from file names.",
        "Nothing that the names say for sure.",
        "3,400 songs in 1,200 folders get what their file names say.",
    ]
    assert tags == [
        "7 songs with no title, artist or album will be looked up on MusicBrainz.",
        "1 song with no title, artist or album will be looked up on MusicBrainz.",
        "2 matches of 90% or more already wait to be written.",
        "1 match of 90% or more already waits to be written.",
        "300 songs with no title, artist or album will be looked up on MusicBrainz, and 40 matches of 90% or more already wait to be written.",
        "1 song with no title, artist or album will be looked up on MusicBrainz, and 1 match of 90% or more already waits to be written.",
        "No song needs looking up.",
    ]
    assert albums == [
        "2 albums in pieces and 1 compilation: 10 songs are written to.",
        "2 albums in pieces, 1 artist written two ways, 1 compilation and 1 album year: 11 songs are written to.",
        "1 album in pieces: 1 song is written to. 1 album is left alone.",
        "2 artists written two ways: 4 songs are written to. 3 albums are left alone.",
        "Every album is whole.",
        "Every album is whole. 2 albums are left alone.",
        "Every album is whole. 1 album is left alone.",
        "1 album year: 3 songs are written to.",
    ]
    assert years == [
        "MusicBrainz is asked the year of 1 album whose songs say a year that cannot be right.",
        "MusicBrainz is asked the year of 12 albums whose songs say a year that cannot be right.",
        "No album needs MusicBrainz to say its year.",
    ]
    assert tracklists == [
        "MusicBrainz is asked what 3 albums hold. Nothing is written to your songs.",
        "MusicBrainz is asked what 1 album holds. Nothing is written to your songs.",
        "MusicBrainz is asked what 1,500 albums hold. Nothing is written to your songs.",
        "MusicBrainz was asked about every album already.",
    ]
    assert said["stepLine"][29] == ""


def test_what_the_step_that_names_the_albums_of_songs_would_do_is_said_in_a_sentence(said: dict) -> None:
    assert said["stepLine"][30:37] == [
        "MusicBrainz is asked which album each of 705 songs that have lost their album was first released on. Each song is given that album, its number on it and the year it came out.",
        "MusicBrainz is asked which album 1 song that has lost its album was first released on. Each song is given that album, its number on it and the year it came out.",
        "40 songs already have an answer that is not written. Each song is given that album, its number on it and the year it came out.",
        "1 song already has an answer that is not written. Each song is given that album, its number on it and the year it came out.",
        "MusicBrainz is asked which album each of 300 songs that have lost their album was first released on, and 40 songs already have an answer that is not written. Each song is given that album, its number on it and the year it came out.",
        "MusicBrainz is asked which album 1 song that has lost its album was first released on, and 1 song already has an answer that is not written. Each song is given that album, its number on it and the year it came out.",
        "No song has lost its album.",
    ]


def test_the_titles_that_start_with_a_number_are_counted_and_left_to_fix_albums(said: dict) -> None:
    joined, whole, left, none, many = said["stepLine"][37:]
    assert joined == "2 albums in pieces and 1 compilation: 10 songs are written to. 76 songs have a title that starts with their own number, left to Fix albums."
    assert whole == "Every album is whole. 1 song has a title that starts with its own number, left to Fix albums."
    assert left == "1 album in pieces: 1 song is written to. 1 album is left alone. 3 songs have a title that starts with their own number, left to Fix albums."
    assert none == "Every album is whole. 2 albums are left alone."  # (no title to leave: nothing is said of it, as of a plan from before there were titles)
    assert many == "Every album is whole. 1,200 songs have a title that starts with their own number, left to Fix albums."


def test_a_step_says_how_long_it_takes_or_why_it_cannot_be_run(said: dict) -> None:
    contact = "MusicBrainz asks every app to send a contact email with its requests. Add yours in Settings first."

    assert said["timeLine"] == ["", "About 1 minute", "About 20 minutes", contact, "", "x"]


def test_the_look_says_how_many_songs_were_looked_at_and_how_many_steps_have_something_to_do(said: dict) -> None:
    assert said["lookLine"] == [
        "19 songs looked at: 5 steps have something to do.",
        "1 song looked at: 1 step has something to do.",
        "2,201 songs looked at: nothing needs fixing.",
        "0 songs looked at: nothing needs fixing.",
        "19 songs looked at: 1 step has something to do. 2 steps need MusicBrainz, which asks for a contact address first (Settings).",
        "19 songs looked at: nothing can be done yet. 2 steps need MusicBrainz, which asks for a contact address first (Settings).",
        "19 songs looked at: nothing can be done yet. 1 step needs MusicBrainz, which asks for a contact address first (Settings).",
        "19 songs looked at: 2 steps have something to do. 1 step needs MusicBrainz, which asks for a contact address first (Settings).",
        "19 songs looked at: 1 step has something to do. 1 step is a suggestion and starts unticked: tick it if you want it run.",
        "19 songs looked at: nothing is ticked. 1 step is a suggestion and starts unticked: tick it if you want it run.",
        "19 songs looked at: nothing can be done yet. 1 step needs MusicBrainz, which asks for a contact address first (Settings).",
        "19 songs looked at: nothing needs fixing.",
        "19 songs looked at: 2 steps have something to do.",
    ]


def test_the_chosen_steps_take_the_minutes_of_each_of_them_together(said: dict) -> None:
    assert said["totalMinutes"] == [0, 0, 11, 12, 0, 0]


def test_the_bar_says_how_many_steps_are_ticked_and_how_long_they_take(said: dict) -> None:
    assert said["chosenLine"] == [
        "No step is ticked", "1 step ticked", "2 steps ticked", "1 step ticked, about 6 minutes", "5 steps ticked, about 12 minutes", "1 step ticked, about 1 minute",
    ]


def test_the_person_is_asked_before_the_files_are_written_to_and_told_how_long_it_takes_and_that_it_can_be_stopped(said: dict) -> None:
    ask = said["confirmText"]
    body = "one after the other. What is written goes into the files themselves, so every other program sees it too; each step is one batch that you can undo from this page afterwards."
    asking = "It takes about {n}, most of it waiting for MusicBrainz, and you can stop it at any time: what was written stays written."

    assert ask[0] == {"title": "Fix everything?", "message": f"Names from file names, {body}", "confirm": "Fix everything"}
    assert ask[1]["message"] == f"Names from file names and Albums and artists, {body}"
    assert ask[2]["message"] == f"Names from file names, Missing tags from MusicBrainz and Albums and artists, {body} {asking.format(n='6 minutes')}"
    assert ask[3]["message"] == f"Names from file names, Missing tags from MusicBrainz, Albums and artists, Years from MusicBrainz and What each album holds, {body} {asking.format(n='12 minutes')}"
    assert ask[4]["message"] == f"Years from MusicBrainz, {body} {asking.format(n='1 minute')}"
    assert all(item["title"] == "Fix everything?" and item["confirm"] == "Fix everything" for item in ask)


def test_the_tools_that_are_not_run_are_the_four_that_move_copy_or_delete_files_and_the_page_says_why(said: dict) -> None:
    assert said["notHere"] == [
        {"path": "/tools/organize", "title": "Organize files"},
        {"path": "/tools/duplicates", "title": "Find duplicates"},
        {"path": "/tools/convert", "title": "Convert songs"},
        {"path": "/tools/unplayable", "title": "Files that cannot be played"},
    ]
    assert said["notHereLine"] == ["Organize files, Find duplicates, Convert songs and Files that cannot be played are not part of this: they move, copy or delete files, so each of them shows you what it will do first."]


def test_a_status_has_a_label_and_a_colour(said: dict) -> None:
    assert said["statusLabel"] == ["Done", "Done, with a problem", "Failed", "Stopped", "other"]
    assert said["statusClass"] == ["good", "ok", "low", "low", "ok"]


def test_what_a_step_did_is_said_from_its_figures_and_then_what_went_wrong(said: dict) -> None:
    lines = said["resultLine"]
    assert lines[0:5] == [
        "7 songs filled in from their file names. 3 folders of guesses are left to Fill in from file names.",
        "1 song filled in from their file names. 1 folder of guesses is left to Fill in from file names.",
        "Nothing to fill in.",
        "Nothing to fill in. 2 folders of guesses are left to Fill in from file names.",
        "6 songs filled in from their file names. 1 song could not be written to. For example 02 - The Thin Ice.mp3: the file is read only.",
    ]
    assert lines[5:10] == [
        "2 songs written from MusicBrainz. 1 match less sure waits in Fix missing tags. 1 song not found.",
        "1 song written from MusicBrainz.",
        "Nothing written. 2 matches less sure wait in Fix missing tags. 2 songs not found.",
        "Nothing written.",
        "2 songs written from MusicBrainz. 1 song could not be looked up (MusicBrainz did not answer).",
    ]
    assert lines[10:13] == ["2 albums in pieces and 1 compilation: 10 songs written to.", "1 artist written two ways: 1 song written to.", "Every album was whole."]
    assert lines[13:18] == [
        "MusicBrainz was asked about 1 album: 1 gave a year. 4 songs given a year.",
        "No album needed MusicBrainz. 1 song given a year.",
        "No album needed MusicBrainz.",
        "MusicBrainz was asked about 5 albums: 3 gave a year. 3 songs given a year.",
        "No album needed MusicBrainz. MusicBrainz did not answer for 1 album.",
    ]
    assert lines[18:21] == [
        "MusicBrainz was asked about 3 albums: 2 of 3 albums found.",
        "Every album had been asked about already.",
        "Every album had been asked about already. MusicBrainz did not answer (TimeoutError); stopped after 0 albums of 3.",
    ]


def test_a_step_that_failed_or_was_stopped_says_what_went_wrong_and_what_it_wrote_before(said: dict) -> None:
    lines = said["resultLine"]

    assert lines[21:26] == [
        "ValueError: the disk said no.",
        "RuntimeError: the drive went away. 2 songs were written to before that.",
        "Stopped here. 1 song was written to before that.",
        "Stopped here.",
        "5 songs were written to before that.",
    ]


def test_a_step_with_no_figures_or_one_that_is_not_known_is_said_as_far_as_it_goes(said: dict) -> None:
    assert said["resultLine"][26:28] == ["Nothing to fill in.", ""]


def test_what_the_step_that_names_the_albums_of_songs_did_is_said_from_its_figures(said: dict) -> None:
    assert said["resultLine"][28:] == [
        "MusicBrainz was asked about 3 songs: it knows an album of 2. 2 songs given an album.",
        "MusicBrainz was asked about 1 song: it knows an album of 1. 1 song given an album.",
        "MusicBrainz was asked about 3 songs: it knows an album of 0. No song was given an album.",
        "No song needed MusicBrainz. 40 songs given an album.",
        "No song needed MusicBrainz. No song was given an album.",
        "No song needed MusicBrainz. No song was given an album. MusicBrainz did not answer (ConnectionError); stopped after 0 songs of 3.",
    ]


def test_the_last_run_is_titled_by_whether_it_was_stopped_or_did_not_finish(said: dict) -> None:
    assert said["runTitle"][:4] == ["The last run", "The last run was stopped", "The last run did not finish", "The last run was stopped"]
    assert said["runTitle"][8] == "The last run did not finish"  # (a run that is not going and was not finished: the program was closed in the middle)


def test_a_run_that_is_going_is_titled_so_far_unless_what_is_kept_is_the_run_before_it(said: dict) -> None:
    # a run is kept after each of its steps and is not finished until the last: a page opened in the middle shows it, and it is not one that did not finish
    assert said["runTitle"][4:6] == ["This run, so far", "This run, so far"]
    # and before its first step is kept, what is kept is the run before it, which is over, and is told as it was
    assert said["runTitle"][6:8] == ["The last run", "The last run was stopped"]


def test_when_a_run_is_over_it_says_how_many_steps_were_done_and_whether_something_went_wrong(said: dict) -> None:
    assert said["finishedLine"] == [
        "Done: 3 steps.",
        "Done: 1 step.",
        "3 steps run, 2 with a problem.",
        "1 step run, 1 with a problem.",
        "Stopped. 2 steps done before that; what was written stays written.",
        "Stopped. 0 steps done before that; what was written stays written.",
        "Stopped. 1 step done before that; what was written stays written.",
        "Done: 0 steps.",
    ]


def test_the_albums_cut_into_pieces_are_said_as_a_suggestion_that_is_looked_at_by_hand(said: dict) -> None:
    one, many, none, missing = said["piecesLine"]

    assert one.startswith("1 artist has albums cut into a piece for every part of a work: as one album for each work, that is 15 albums fewer. ")
    assert many.startswith("3 artists have albums cut into a piece for every part of a work: as one album for each work, that is 1,234 albums fewer. ")
    assert "Fix everything does not write this" in one and "Mark and fix by hand" in one
    assert none == "" and missing == ""


def test_each_artist_says_its_albums_now_and_as_works(said: dict) -> None:
    assert said["piecesArtistLine"] == ["Composer A: 17 albums now, 2 albums as works", "Solo: 1 album now, 1 album as works"]


def test_the_artists_that_are_not_named_are_counted(said: dict) -> None:
    assert said["piecesMoreLine"] == ["and 2 artists more", "and 1 artist more", "", ""]

"""What Fix albums says in words (static/js/albumrows.js, run under node: it has no imports): what is written to an album, what a song is given, and the lines for the page."""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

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
out.kinds = m.KINDS;
out.titles = m.KIND_TITLES;
console.log(JSON.stringify(out));
"""

FIX = {"id": 1, "album": "Late Registration", "artist": "Kanye West", "kind": "join", "songs": 4, "changed": 3, "artist_set": 3, "album_set": 0, "disc_set": 0, "named": 0,
       "sources": [{"credit": "Kanye West feat. Adam Levine", "songs": 1}, {"credit": "Kanye West, Rihanna", "songs": 2}], "folders": ["Late Registration"], "rows": []}


def fix(**changes) -> dict:
    return {**FIX, **changes}


CASES = {
    "kindTitle": [["join"], ["compilation"], ["names"], ["other"], ["artists"]],
    "kindHelp": [["join"], ["compilation"], ["names"], ["other"], ["artists"]],
    "startsTicked": [["join"], ["compilation"], ["names"], ["artists"]],
    "by": [[fix()], [fix(kind="compilation", artist="Various Artists")], [fix(kind="compilation", artist="")], [fix(kind="names", artist="")], [fix(kind="names", artist="Dead Kennedys")], [fix(kind="artists", artist="Metallica")]],
    "howMany": [[fix()], [fix(songs=4, changed=4)], [fix(songs=1, changed=1)], [fix(songs=1200, changed=1000)]],
    "written": [
        [fix()],
        [fix(artist_set=1)],
        [fix(kind="compilation", artist="Various Artists", artist_set=3, songs=3, changed=3)],
        [fix(artist_set=0, album_set=2, album="The Wall", artist="Pink Floyd")],
        [fix(artist_set=0, album_set=1, disc_set=1)],
        [fix(artist_set=0, album_set=4, disc_set=4, album="The Wall")],
        [fix(kind="names", artist_set=0, named=1, album="Give Me Convenience or Give Me Death")],
        [fix(kind="names", artist_set=0, named=3, album="LP!")],
        [fix(artist_set=1, album_set=1, disc_set=1, named=1)],
        [fix(artist_set=0)],
        [fix(artist_set=1, copies=1)],
        [fix(artist_set=0, album_set=2, copies=3, album="The Wall")],
        [fix(artist_set=0, copies=0)],
        [fix(kind="artists", album="Metallica", artist="Metallica", artist_set=1)],
        [fix(kind="artists", album="Metallica", artist="Metallica", artist_set=3)],
    ],
    "replaced": [[fix()], [fix(sources=[])], [{"sources": None}], [fix(sources=[{"credit": "A", "songs": 1200}])]],
    "rowChanges": [
        [{"artist_from": "Kanye West feat. Jamie Foxx", "artist_to": "Kanye West", "album_from": "Late Registration", "album_to": "Late Registration", "disc_to": 0}],
        [{"artist_from": "Pink Floyd", "artist_to": "Pink Floyd", "album_from": "The Wall [Disc 2]", "album_to": "The Wall", "disc_to": 2}],
        [{"artist_from": "", "artist_to": "Various Artists", "album_from": "", "album_to": "Now 54", "disc_to": 0}],
        [{"artist_from": "A", "artist_to": "A", "album_from": "Same", "album_to": "Same", "disc_to": 0}],
        [{"artist_from": "A", "artist_to": "A", "album_from": "Same", "album_to": "Same", "disc_to": 1}],
        [{"artist_from": "Metallica🤘", "artist_to": "Metallica", "album_from": "Ride the Lightning", "album_to": "Ride the Lightning", "disc_to": 0}],
    ],
    "rowNotes": [
        [{"plays": 0, "also": []}],
        [{"plays": 1, "also": []}],
        [{"plays": 4, "also": [{"album": "Greatest Hits", "plays": 9}, {"album": "Live", "plays": 1}]}],
        [{"plays": 2}],
        [{}],
    ],
    "moreSongs": [[fix(changed=10), 6], [fix(changed=7), 6], [fix(changed=6), 6], [fix(changed=3), 3], [fix(changed=3), 6]],
    "lookLine": [
        [{"fixes": 4, "edited_songs": 11, "albums_before": 12, "albums_after": 5, "one_song_before": 9, "one_song_after": 1, "left": 0}],
        [{"fixes": 1, "edited_songs": 1, "albums_before": 2, "albums_after": 1, "one_song_before": 1, "one_song_after": 0, "left": 3}],
        [{"fixes": 1200, "edited_songs": 3400, "albums_before": 5000, "albums_after": 3000, "one_song_before": 2500, "one_song_after": 100, "left": 0}],
        [{"fixes": 0, "left": 0}],
        [{"fixes": 0, "left": 1}],
        [{"fixes": 0, "left": 5}],
        [{"fixes": 3, "edited_songs": 5, "albums_before": 10, "albums_after": 8, "one_song_before": 6, "one_song_after": 4, "left": 0, "kinds": {"artists": 1, "join": 2}}],
        [{"fixes": 2, "edited_songs": 4, "albums_before": 10, "albums_after": 8, "one_song_before": 6, "one_song_after": 4, "left": 0, "kinds": {"artists": 2, "join": 0}}],
        [{"fixes": 1, "edited_songs": 1, "albums_before": 2, "albums_after": 1, "one_song_before": 2, "one_song_after": 1, "left": 0, "kinds": {"artists": 1}}],
        [{"fixes": 2, "edited_songs": 3, "albums_before": 5, "albums_after": 4, "one_song_before": 3, "one_song_after": 2, "left": 0, "kinds": {"artists": 0, "join": 2}}],
    ],
    "historyLine": [[None], [{"plays": 0, "with_album": 0}], [{"plays": 5, "with_album": 0}], [{"plays": 78278, "with_album": 78000}], [{"plays": 1, "with_album": 1}]],
    "unwritableLine": [[1], [2], [1500]],
    "leftLine": [[{"album": "Hits", "songs": 4, "why": "two of the songs have the same disc and track number"}], [{"album": "Hits", "songs": 1, "why": "x"}]],
    "staleLine": [[{"stale": 1}], [{"stale": 3}], [{"stale": 0}], [{}], [None]],
    "chosenLine": [[0], [1], [4], [1200], [0, 1], [3, 1], [0, 2], [2, 0]],
    "songsWritten": [
        [[]],
        [[{"id": 1, "song_ids": [1, 2, 3]}]],
        [[{"id": 0, "song_ids": [1, 2]}, {"id": 2, "song_ids": [1, 2]}]],
        [[{"id": 2, "song_ids": [1, 2]}]],
        [[{"id": 0, "song_ids": [1, 2]}, {"id": 1, "song_ids": [3]}, {"id": 2, "song_ids": [1, 2, 3, 7]}, {"id": 3, "song_ids": [8, 9, 10, 11]}]],
        [[{"id": 5, "song_ids": [1, 2, 3, 4, 5]}, {"id": 6, "song_ids": [1]}, {"id": 7, "song_ids": [1, 9]}]],
        [[{"id": 5}]],
        [[{"id": 5, "song_ids": []}, {"id": 6, "song_ids": [4, 4]}]],
    ],
    "confirmText": [[1, 1], [4, 11], [1200, 3400], [0, 2, 1], [3, 5, 2], [2, 4, 0]],
    "batchLine": [
        [{"tracks": 11, "fields": ["album", "albumartist", "discnumber"]}],
        [{"tracks": 1, "fields": ["albumartist"]}],
        [{"tracks": 2, "fields": ["title", "artist", "date", "tracknumber", "genre"]}],
        [{"tracks": 2, "fields": ["something"]}],
        [{"tracks": 2}],
    ],
}


@pytest.fixture(scope="module")
def said(tmp_path_factory: pytest.TempPathFactory) -> dict:
    folder = tmp_path_factory.mktemp("albumrows")
    (folder / "harness.mjs").write_text(HARNESS, encoding="utf-8")
    (folder / "cases.json").write_text(json.dumps(CASES), encoding="utf-8")
    done = subprocess.run(
        [NODE or "node", str(folder / "harness.mjs"), str(STATIC_DIR / "js" / "albumrows.js"), str(folder / "cases.json")], capture_output=True, encoding="utf-8", timeout=60, check=False
    )
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout)


def test_the_kinds_are_in_the_order_they_are_listed_and_have_a_title_and_a_help_each(said: dict) -> None:
    assert said["kinds"] == ["artists", "join", "compilation", "names"]
    assert said["titles"] == {"artists": "Artists written two ways", "join": "Albums in pieces", "compilation": "Compilations", "names": "Named from your listening history"}
    assert said["kindTitle"] == ["Albums in pieces", "Compilations", "Named from your listening history", "other", "Artists written two ways"]
    assert said["kindHelp"][0].startswith("The songs of one album are filed under different artists")
    assert "with an edition in it (“Dirt” and “Dirt (2022 Remaster)”)" in said["kindHelp"][0]
    assert said["kindHelp"][1].startswith("Songs of one folder that share an album name and have no artist in common. “Various Artists” is written")
    assert said["kindHelp"][2].endswith("These are suggestions, so they start unticked.")
    assert said["kindHelp"][3] == ""
    assert said["kindHelp"][4].startswith("One artist is written two ways in your files") and said["kindHelp"][4].endswith("The spelling most of the songs use is written to the others.")


def test_what_the_history_suggests_starts_unticked_and_the_rest_ticked(said: dict) -> None:
    assert said["startsTicked"] == [True, True, False, True]


def test_an_album_is_by_its_album_artist_or_various_artists_or_nobody(said: dict) -> None:
    assert said["by"] == ["Kanye West", "Various Artists", "Various Artists", "", "Dead Kennedys", ""]


def test_how_many_of_the_songs_are_written_to(said: dict) -> None:
    assert said["howMany"] == ["3 of 4 songs", "All 4 songs", "All 1 song", "1,000 of 1,200 songs"]


def test_what_is_written_is_said_for_each_thing_that_is_written(said: dict) -> None:
    written = said["written"]
    assert written[0] == ["The Album artist “Kanye West” is written to 3 songs."]
    assert written[1] == ["The Album artist “Kanye West” is written to 1 song."]
    assert written[2] == ["“Various Artists” is written as the Album artist of 3 songs."]
    assert written[3] == ["The album name “The Wall” is written to 2 songs."]
    assert written[4] == ["The album name “Late Registration” is written to 1 song.", "The disc number is written to 1 song."]
    assert written[5] == ["The album name “The Wall” is written to 4 songs.", "The disc number is written to 4 songs."]
    assert written[6] == ["1 song is given the album “Give Me Convenience or Give Me Death” from your listening history."]
    assert written[7] == ["3 songs are given the album “LP!” from your listening history."]
    assert written[8] == [
        "The Album artist “Kanye West” is written to 1 song.", "The album name “Late Registration” is written to 1 song.", "The disc number is written to 1 song.",
        "1 song is given the album “Late Registration” from your listening history.",
    ]
    assert written[9] == []
    assert written[10] == [
        "The Album artist “Kanye West” is written to 1 song.",
        "1 song is a copy of another song of this album (the same disc, number and title). It is joined with the album too; Find duplicates can move the extra copy away.",
    ]
    assert written[11] == [
        "The album name “The Wall” is written to 2 songs.",
        "3 songs are a copy of another song of this album (the same disc, number and title). They are joined with the album too; Find duplicates can move the extra copies away.",
    ]
    assert written[12] == []
    assert written[13] == ["The artist is written as “Metallica” in 1 song."]
    assert written[14] == ["The artist is written as “Metallica” in 3 songs."]


def test_what_is_replaced_is_listed_with_how_many_songs_had_it(said: dict) -> None:
    assert said["replaced"] == ["Kanye West feat. Adam Levine (1), Kanye West, Rihanna (2)", "", "", "A (1,200)"]


def test_what_a_song_is_given_is_listed_as_changes_side_by_side_and_what_it_keeps_is_not(said: dict) -> None:
    changes = said["rowChanges"]
    assert changes[0] == [{"label": "Filed under", "from": "Kanye West feat. Jamie Foxx", "to": "Kanye West"}]
    assert changes[1] == [{"label": "Album", "from": "The Wall [Disc 2]", "to": "The Wall"}, {"label": "Disc", "from": "", "to": "2"}]
    assert changes[2] == [{"label": "Filed under", "from": "(no artist)", "to": "Various Artists"}, {"label": "Album", "from": "(no album)", "to": "Now 54"}]
    assert changes[3] == []
    assert changes[4] == [{"label": "Disc", "from": "", "to": "1"}]
    assert changes[5] == [{"label": "Filed under", "from": "Metallica🤘", "to": "Metallica"}]


def test_what_the_history_says_of_a_song_it_names(said: dict) -> None:
    assert said["rowNotes"] == [
        [],
        ["Played 1 time on this album in your history."],
        ["Played 4 times on this album in your history.", "Also played on Greatest Hits (9), Live (1)."],
        ["Played 2 times on this album in your history."],
        [],
    ]


def test_the_songs_that_are_not_listed_are_counted(said: dict) -> None:
    assert said["moreSongs"] == ["and 4 more songs", "and 1 more song", "", "", ""]


def test_a_look_says_what_would_be_written_and_what_the_albums_become(said: dict) -> None:
    look = said["lookLine"]
    assert look[0] == "11 songs would be written to, in 4 albums. That makes 12 albums into 5, and the albums with one song from 9 to 1."
    assert look[1] == "1 song would be written to, in 1 album. That makes 2 albums into 1, and the albums with one song from 1 to 0."
    assert look[2] == "3,400 songs would be written to, in 1,200 albums. That makes 5,000 albums into 3,000, and the albums with one song from 2,500 to 100."
    assert look[3] == "Every album in your library is already one album."
    assert look[4] == "Nothing could be fixed safely. 1 album is left alone, with the reason for each below."
    assert look[5] == "Nothing could be fixed safely. 5 albums are left alone, with the reason for each below."
    assert look[6] == "5 songs would be written to, in 2 albums and 1 artist. That makes 10 albums into 8, and the albums with one song from 6 to 4."
    assert look[7] == "4 songs would be written to, in 2 artists. That makes 10 albums into 8, and the albums with one song from 6 to 4."
    assert look[8] == "1 song would be written to, in 1 artist. That makes 2 albums into 1, and the albums with one song from 2 to 1."
    assert look[9] == "3 songs would be written to, in 2 albums. That makes 5 albums into 4, and the albums with one song from 3 to 2."


def test_the_page_says_whether_the_history_can_name_songs(said: dict) -> None:
    line = said["historyLine"]
    assert line[0] == line[1] == "Your Spotify listening history is not imported on this server, so songs that have no album of their own cannot be named. Import it from History."
    assert line[2] == "Your listening history has 5 plays, but none of them says an album, so no song can be named from it."
    assert line[3] == "Songs that have no album of their own are named from your listening history (78,278 plays)."
    assert line[4] == "Songs that have no album of their own are named from your listening history (1 play)."


def test_songs_that_cannot_be_written_are_told(said: dict) -> None:
    assert said["unwritableLine"] == [
        "1 song is in a format whose tags cannot be written, so it stays as it is.",
        "2 songs are in a format whose tags cannot be written, so they stay as they are.",
        "1,500 songs are in a format whose tags cannot be written, so they stay as they are.",
    ]


def test_an_album_that_was_left_alone_is_told_with_its_reason(said: dict) -> None:
    assert said["leftLine"] == ["4 songs: two of the songs have the same disc and track number.", "1 song: x."]


def test_albums_that_changed_since_the_look_are_told(said: dict) -> None:
    assert said["staleLine"] == [
        "1 album changed since you looked and was skipped. Look again to see it.",
        "3 albums changed since you looked and were skipped. Look again to see them.",
        "", "", "",
    ]


def test_the_choice_is_told_in_albums_and_songs(said: dict) -> None:
    assert said["chosenLine"] == ["No album is ticked", "1 album ticked", "4 albums ticked", "1,200 albums ticked", "1 artist ticked", "3 albums and 1 artist ticked", "2 artists ticked", "2 albums ticked"]


def test_a_song_that_two_albums_write_to_is_counted_once(said: dict) -> None:
    # (nothing; three songs of one fix; two fixes that write to the same two songs; the second alone; four fixes with 3 songs in common; three fixes, 5 songs and 1 and 2 of them again;
    # a fix that has no list; no song in one and the same song twice in another)
    assert said["songsWritten"] == [0, 3, 2, 2, 8, 6, 0, 1]


def test_the_question_before_writing_says_what_is_written_and_where_it_can_be_undone(said: dict) -> None:
    one, some, many, only_artists, both, none_of_them = said["confirmText"]
    assert one == {
        "title": "Write to 1 song?",
        "message": "The artist, the Album artist, the album name and the disc number shown for 1 album are written into the files themselves, so every other program sees them too. "
                   "You can undo this from the “Updated tags” message, or from Recent changes on this page.",
        "confirm": "Write to 1 song",
    }
    assert some["title"] == "Write to 11 songs?" and "shown for 4 albums are written" in some["message"] and some["confirm"] == "Write to 11 songs"
    assert many["title"] == "Write to 3,400 songs?" and "shown for 1,200 albums are written" in many["message"]
    assert "shown for 1 artist are written" in only_artists["message"] and only_artists["title"] == "Write to 2 songs?"
    assert "shown for 3 albums and 2 artists are written" in both["message"] and both["confirm"] == "Write to 5 songs"
    assert "shown for 2 albums are written" in none_of_them["message"]


def test_a_recent_change_is_told_by_its_songs_and_the_names_of_its_tags(said: dict) -> None:
    assert said["batchLine"] == [
        "11 songs · album, album artist, disc",
        "1 song · album artist",
        "2 songs · title, artist, year, track, genre",
        "2 songs · something",
        "2 songs · ",
    ]


def test_the_file_has_no_imports_so_that_node_can_run_it() -> None:
    source = Path(STATIC_DIR / "js" / "albumrows.js").read_text(encoding="utf-8")

    assert "import " not in source.split("export", 1)[0].replace("// ", "")

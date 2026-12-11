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
    "kindTitle": [["join"], ["compilation"], ["names"], ["other"], ["artists"], ["years"], ["numbered"]],
    "kindHelp": [["join"], ["compilation"], ["names"], ["other"], ["artists"], ["years"], ["numbered"]],
    "startsTicked": [["join"], ["compilation"], ["names"], ["artists"], ["years"], ["numbered"]],
    "startsTickedItem": [[{"kind": "join"}], [{"kind": "join", "suggested": True}], [{"kind": "names"}], [{"kind": "names", "suggested": True}], [{"kind": "years", "suggested": False}], [{"kind": "artists"}],
                         [{"kind": "numbered"}], [{"kind": "numbered", "suggested": False}]],
    "suggestionLabel": [[fix()], [fix(suggested=True)], [fix(kind="names", suggested=True)], [fix(kind="compilation", suggested=True)], [fix(kind="names", suggested=False)], [fix(kind="numbered")]],
    "by": [[fix()], [fix(kind="compilation", artist="Various Artists")], [fix(kind="compilation", artist="")], [fix(kind="names", artist="")], [fix(kind="names", artist="Dead Kennedys")], [fix(kind="artists", artist="Metallica")], [fix(kind="numbered", artist="Mara Quinn")]],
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
        [fix(kind="years", album="Dirt", artist="Alice In Chains", artist_set=0, year=1992, year_set=3, source="musicbrainz")],
        [fix(kind="years", album="Dirt", artist="Alice In Chains", artist_set=0, year=1992, year_set=1, source="songs")],
        [fix(artist_set=0, album_set=2, year=1992, year_set=2, source="songs", album="Dirt", artist="A")],
        [fix(kind="names", artist_set=0, named=2, source="musicbrainz", track_set=2, year=2004, year_set=2, album="The College Dropout")],
        [fix(kind="names", artist_set=0, named=1, source="both", album="LP!")],
        [fix(artist_set=1, named=1, source="musicbrainz", track_set=1, year=2005, year_set=1, album="Late Registration")],
        [fix(kind="names", artist_set=0, named=1, source="history", album="Dirt")],
        [fix(kind="names", artist_set=0, named=1, source="both", year=2005, year_set=1, album="LP!")],
        [fix(kind="names", artist_set=0, named=1, source="", album="LP!")],
        [fix(kind="numbered", artist="Mara Quinn", album="Static Hearts", artist_set=0, title_set=3, songs=3, changed=3)],
        [fix(kind="numbered", artist="Mara Quinn", album="Static Hearts", artist_set=0, title_set=1, songs=4, changed=1)],
        [fix(artist_set=1, title_set=2)],
        [fix(kind="numbered", artist="Mara Quinn", album="Static Hearts", artist_set=0, title_set=2, songs=9, changed=7)],
    ],
    "replaced": [[fix()], [fix(sources=[])], [{"sources": None}], [fix(sources=[{"credit": "A", "songs": 1200}])]],
    "rowChanges": [
        [{"artist_from": "Kanye West feat. Jamie Foxx", "artist_to": "Kanye West", "album_from": "Late Registration", "album_to": "Late Registration", "disc_to": 0}],
        [{"artist_from": "Pink Floyd", "artist_to": "Pink Floyd", "album_from": "The Wall [Disc 2]", "album_to": "The Wall", "disc_to": 2}],
        [{"artist_from": "", "artist_to": "Various Artists", "album_from": "", "album_to": "Now 54", "disc_to": 0}],
        [{"artist_from": "A", "artist_to": "A", "album_from": "Same", "album_to": "Same", "disc_to": 0}],
        [{"artist_from": "A", "artist_to": "A", "album_from": "Same", "album_to": "Same", "disc_to": 1}],
        [{"artist_from": "Metallica🤘", "artist_to": "Metallica", "album_from": "Ride the Lightning", "album_to": "Ride the Lightning", "disc_to": 0}],
        [{"artist_from": "A", "artist_to": "A", "album_from": "Dirt", "album_to": "Dirt", "disc_to": 0, "year_from": 1970, "year_to": 1992}],
        [{"artist_from": "A", "artist_to": "A", "album_from": "Dirt", "album_to": "Dirt", "disc_to": 0, "year_from": 0, "year_to": 1992}],
        [{"artist_from": "A", "artist_to": "A", "album_from": "Dirt", "album_to": "Dirt", "disc_to": 0, "year_from": 1992, "year_to": 1992}],
        [{"artist_from": "A", "artist_to": "A", "album_from": "Dirt", "album_to": "Dirt", "disc_to": 0}],
        [{"artist_from": "Kanye West", "artist_to": "Kanye West", "album_from": "Jesus Walks", "album_to": "The College Dropout", "disc_to": 0, "track_from": 1, "track_to": 4, "year_from": 0, "year_to": 2004}],
        [{"artist_from": "A", "artist_to": "A", "album_from": "", "album_to": "Hits", "disc_to": 2, "track_from": 0, "track_to": 7}],
        [{"artist_from": "A", "artist_to": "A", "album_from": "Dirt", "album_to": "Dirt", "disc_to": 0, "track_from": 3, "track_to": 0}],
        [{"artist_from": "A", "artist_to": "A", "album_from": "Hits", "album_to": "Hits", "disc_to": 0, "track_from": 1, "track_to": 0, "title_from": "01 - Intro", "title_to": "Intro"}],
        [{"artist_from": "A", "artist_to": "A", "album_from": "Hits", "album_to": "Hits", "disc_to": 0, "track_from": 1, "track_to": 0, "title_from": "Intro", "title_to": "Intro"}],
        [{"artist_from": "A", "artist_to": "A", "album_from": "Hits", "album_to": "Hits", "disc_to": 0, "title_from": "", "title_to": "Intro"}],
        [{"artist_from": "A feat. B", "artist_to": "A", "album_from": "Hits", "album_to": "Hits", "disc_to": 0, "title_from": "04 - Four", "title_to": "Four"}],
        [{"artist_from": "A", "artist_to": "A", "album_from": "Hits", "album_to": "Hits", "disc_to": 0, "title_from": "Intro", "title_to": ""}],
    ],
    "rowNotes": [
        [{"plays": 0, "also": []}],
        [{"plays": 1, "also": []}],
        [{"plays": 4, "also": [{"album": "Greatest Hits", "plays": 9}, {"album": "Live", "plays": 1}]}],
        [{"plays": 2}],
        [{}],
        [{"plays": 0, "also": [], "named_by": "musicbrainz"}],
        [{"plays": 3, "also": [], "named_by": "history"}],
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
        [{"fixes": 3, "edited_songs": 7, "albums_before": 9, "albums_after": 7, "one_song_before": 5, "one_song_after": 3, "left": 0, "kinds": {"artists": 1, "join": 1, "years": 1}}],
        [{"fixes": 2, "edited_songs": 5, "albums_before": 9, "albums_after": 9, "one_song_before": 5, "one_song_after": 5, "left": 0, "kinds": {"years": 2}}],
        [{"fixes": 1, "edited_songs": 4, "albums_before": 9, "albums_after": 9, "one_song_before": 5, "one_song_after": 5, "left": 0, "kinds": {"join": 0, "years": 1}}],
        [{"fixes": 2, "edited_songs": 4, "albums_before": 3, "albums_after": 3, "one_song_before": 0, "one_song_after": 0, "left": 0, "kinds": {"numbered": 2}}],
        [{"fixes": 1, "edited_songs": 1, "albums_before": 3, "albums_after": 3, "one_song_before": 0, "one_song_after": 0, "left": 0, "kinds": {"numbered": 1}}],
        [{"fixes": 4, "edited_songs": 9, "albums_before": 10, "albums_after": 8, "one_song_before": 6, "one_song_after": 4, "left": 0, "kinds": {"artists": 1, "join": 1, "numbered": 2}}],
        [{"fixes": 5, "edited_songs": 12, "albums_before": 10, "albums_after": 8, "one_song_before": 6, "one_song_after": 4, "left": 0, "kinds": {"artists": 1, "join": 1, "years": 1, "numbered": 2}}],
        [{"fixes": 6, "edited_songs": 76, "albums_before": 40, "albums_after": 40, "one_song_before": 3, "one_song_after": 3, "left": 0, "kinds": {"numbered": 6}}],
        [{"fixes": 0, "left": 2, "kinds": {"numbered": 0}}],
    ],
    "askLine": [[0, True], [1, True], [7, True], [1, False], [7, False], [7, True, True], [1, False, True], [0, True, True], [7, True, False]],
    "askLabel": [[1], [7], [1200]],
    "foundLine": [[0, True], [1, True], [705, True], [1, False], [705, False]],
    "foundLabel": [[1], [705]],
    "foundAskedLine": [[{"asked": 7, "found": 7}], [{"asked": 1, "found": 1}], [{"asked": 7, "found": 5}], [{"asked": 7, "found": 6}], [{"asked": 3, "found": 0}], [{"asked": 0, "found": 0}],
                       [{"asked": 4, "found": 2, "stopped": "MusicBrainz did not answer (TimeoutError); stopped after 4 songs of 9."}], [{"asked": 0, "found": 0, "stopped": "MusicBrainz did not answer (TimeoutError); stopped after 0 songs of 9."}], [None]],
    "foundSoFarLine": [[None], [{"asked": 0, "found": 0, "none": 0}], [{"asked": 1, "found": 1, "none": 0}], [{"asked": 705, "found": 512, "none": 193}]],
    "askedLine": [[{"asked": 7, "found": 7}], [{"asked": 1, "found": 1}], [{"asked": 7, "found": 5}], [{"asked": 7, "found": 6}], [{"asked": 3, "found": 0}], [{"asked": 0, "found": 0}],
                  [{"asked": 4, "found": 2, "stopped": "MusicBrainz did not answer (TimeoutError); stopped after 4 albums of 9."}], [{"asked": 0, "found": 0, "stopped": "MusicBrainz did not answer (TimeoutError); stopped after 0 albums of 9."}], [None]],
    "nowLabel": [[{"kind": "years"}], [{"kind": "join"}], [{"kind": "artists"}]],
    "historyLine": [[None], [{"plays": 0, "with_album": 0}], [{"plays": 5, "with_album": 0}], [{"plays": 78278, "with_album": 78000}], [{"plays": 1, "with_album": 1}]],
    "unwritableLine": [[1], [2], [1500]],
    "leftLine": [[{"album": "Hits", "songs": 4, "why": "two of the songs have the same disc and track number"}], [{"album": "Hits", "songs": 1, "why": "x"}]],
    "staleLine": [[{"stale": 1}], [{"stale": 3}], [{"stale": 0}], [{}], [None]],
    "chosenLine": [[0], [1], [4], [1200], [0, 1], [3, 1], [0, 2], [2, 0], [0, 0, 1], [0, 0, 3], [3, 1, 2], [2, 0, 1], [0, 1, 1], [0, 0, 0, 1], [0, 0, 0, 3], [2, 1, 1, 2], [1, 0, 0, 1], [0, 0, 0, 0]],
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
    "confirmText": [[1, 1], [4, 11], [1200, 3400], [0, 2, 1], [3, 5, 2], [2, 4, 0], [0, 3, 0, 3], [2, 9, 1, 1], [0, 4, 0, 0, 2], [3, 7, 0, 0, 1], [0, 1, 0, 0, 1], [2, 12, 1, 1, 3]],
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
    assert said["kinds"] == ["artists", "join", "compilation", "years", "numbered", "names"]
    assert said["titles"] == {
        "artists": "Artists written two ways", "join": "Albums in pieces", "compilation": "Compilations", "years": "Years that cannot be right", "numbered": "Track numbers in titles",
        "names": "Albums for songs that have none",
    }
    assert said["kindTitle"] == ["Albums in pieces", "Compilations", "Albums for songs that have none", "other", "Artists written two ways", "Years that cannot be right", "Track numbers in titles"]
    assert said["kindHelp"][0].startswith("The songs of one album are filed under different artists")
    assert "with a remaster in it (“Dirt” and “Dirt (2022 Remaster)”)" in said["kindHelp"][0] and "A deluxe edition is an album of its own" in said["kindHelp"][0]
    assert said["kindHelp"][1].startswith("Songs of one folder that share an album name and have no artist in common. “Various Artists” is written")
    assert said["kindHelp"][2].startswith("These songs have no album of their own: it is empty, or it only repeats the name of the song. Your listening history says which album you played them on, and where it says nothing MusicBrainz says which album each was first released on")
    assert said["kindHelp"][2].endswith("These are suggestions, so they start unticked.")
    assert said["kindHelp"][3] == ""
    assert said["kindHelp"][5].startswith("Some songs of these albums have the year 1970 (what a program writes when it does not know the year)")
    assert said["kindHelp"][5].endswith("or the year MusicBrainz gives for the album.")
    assert said["kindHelp"][4].startswith("One artist is written two ways in your files") and said["kindHelp"][4].endswith("The spelling most of the songs use is written to the others.")
    assert said["kindHelp"][6] == (
        "The title of each of these songs starts with the number the song has on its album (“01 - Intro” at track 1). The number is taken out of the title and nothing else is written. "
        "A number that is not the number of the song is part of its title: “99 Problems” and “7 Rings” stay as they are. Some players sort an album by title, and a number at the front is how "
        "some people keep it in order there, so these start unticked: tick the albums whose titles you want without the number."
    )


def test_what_the_history_suggests_starts_unticked_and_the_rest_ticked(said: dict) -> None:
    assert said["startsTicked"] == [True, True, False, True, True, False]  # (the years are ticked: what the songs say or MusicBrainz says is written with its source on the card)


def test_the_titles_start_unticked_because_a_number_at_the_front_is_taste_and_writing_it_away_overwrites_the_file(said: dict) -> None:
    assert said["startsTicked"][5] is False and said["startsTickedItem"][6:] == [False, False]


def test_an_album_that_has_songs_named_by_musicbrainz_starts_unticked_whatever_its_kind(said: dict) -> None:
    assert said["startsTickedItem"] == [True, False, False, False, True, True, False, False]


def test_a_card_that_has_songs_named_by_musicbrainz_says_so_unless_its_kind_does(said: dict) -> None:
    assert said["suggestionLabel"] == ["", "With songs named by MusicBrainz", "", "With songs named by MusicBrainz", "", ""]


def test_an_album_is_by_its_album_artist_or_various_artists_or_nobody(said: dict) -> None:
    assert said["by"] == ["Kanye West", "Various Artists", "Various Artists", "", "Dead Kennedys", "", "Mara Quinn"]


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
    assert written[15] == ["The year 1992 is written to 3 songs: the year MusicBrainz gives for this album."]
    assert written[16] == ["The year 1992 is written to 1 song: the year that the other songs of this album have."]
    assert written[17] == ["The album name “Dirt” is written to 2 songs.", "The year 1992 is written to 2 songs: the year that the other songs of this album have."]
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
    assert written[18] == [
        "The number of the song on the album is written to 2 songs.", "The year 2004 is written to 2 songs: the year this album came out, as MusicBrainz has it.",
        "2 songs are given the album “The College Dropout” that MusicBrainz knows them first on.",
    ]
    assert written[19] == ["1 song is given the album “LP!” from your listening history, or the first album that MusicBrainz knows it on."]
    assert written[20] == [
        "The Album artist “Kanye West” is written to 1 song.", "The number of the song on the album is written to 1 song.",
        "The year 2005 is written to 1 song: the year this album came out, as MusicBrainz has it.", "1 song is given the album “Late Registration” that MusicBrainz knows it first on.",
    ]
    assert written[21] == ["1 song is given the album “Dirt” from your listening history."]
    assert written[22] == [
        "The year 2005 is written to 1 song: the year this album came out, as MusicBrainz has it.",
        "1 song is given the album “LP!” from your listening history, or the first album that MusicBrainz knows it on.",
    ]
    assert written[23] == ["1 song is given the album “LP!” from your listening history."]  # (a card from before there were sources is the history's)
    assert written[24] == ["The number the title starts with is taken out of 3 titles."]
    assert written[25] == ["The number the title starts with is taken out of 1 title."]
    assert written[26] == ["The Album artist “Kanye West” is written to 1 song.", "The number the title starts with is taken out of 2 titles."]
    assert written[27] == ["The number the title starts with is taken out of 2 titles."]  # (of the songs that have their title written, and not of those that are written to)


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
    assert changes[6] == [{"label": "Year", "from": "1970", "to": "1992"}]
    assert changes[7] == [{"label": "Year", "from": "(no year)", "to": "1992"}]
    assert changes[8] == [] and changes[9] == []  # (a year that is what it was, and a row from before there were years, are no change)
    assert changes[10] == [
        {"label": "Album", "from": "Jesus Walks", "to": "The College Dropout"}, {"label": "Track", "from": "1", "to": "4"}, {"label": "Year", "from": "(no year)", "to": "2004"},
    ]
    assert changes[11] == [{"label": "Album", "from": "(no album)", "to": "Hits"}, {"label": "Disc", "from": "", "to": "2"}, {"label": "Track", "from": "(no number)", "to": "7"}]
    assert changes[12] == []  # (a song that keeps its number is not told to have one)
    assert changes[13] == [{"label": "Title", "from": "01 - Intro", "to": "Intro"}]
    assert changes[14] == []  # (a title that is what it was is no change)
    assert changes[15] == [{"label": "Title", "from": "(no title)", "to": "Intro"}]
    assert changes[16] == [{"label": "Title", "from": "04 - Four", "to": "Four"}, {"label": "Filed under", "from": "A feat. B", "to": "A"}]  # (the title comes first)
    assert changes[17] == []  # (a title is never written away)


def test_what_the_history_says_of_a_song_it_names(said: dict) -> None:
    assert said["rowNotes"] == [
        [],
        ["Played 1 time on this album in your history."],
        ["Played 4 times on this album in your history.", "Also played on Greatest Hits (9), Live (1)."],
        ["Played 2 times on this album in your history."],
        [],
        ["The first album that MusicBrainz knows this song on."],
        ["Played 3 times on this album in your history."],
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
    assert look[10] == "7 songs would be written to, in 1 album, 1 artist and 1 album year. That makes 9 albums into 7, and the albums with one song from 5 to 3."
    assert look[11] == "5 songs would be written to, in 2 album years. That makes 9 albums into 9, and the albums with one song from 5 to 5."
    assert look[12] == "4 songs would be written to, in 1 album year. That makes 9 albums into 9, and the albums with one song from 5 to 5."
    assert look[13] == "4 songs would be written to, in 2 albums with numbered titles."  # (a title makes no album whole: nothing is said of how many albums there are)
    assert look[14] == "1 song would be written to, in 1 album with numbered titles."
    assert look[15] == "9 songs would be written to, in 1 album, 1 artist and 2 albums with numbered titles. That makes 10 albums into 8, and the albums with one song from 6 to 4."
    assert look[16] == "12 songs would be written to, in 1 album, 1 artist, 1 album year and 2 albums with numbered titles. That makes 10 albums into 8, and the albums with one song from 6 to 4."
    assert look[17] == "76 songs would be written to, in 6 albums with numbered titles."
    assert look[18] == "Nothing could be fixed safely. 2 albums are left alone, with the reason for each below."


def test_a_card_says_what_the_songs_have_now_by_its_kind(said: dict) -> None:
    assert said["nowLabel"] == ["The year now", "Filed under now", "Filed under now"]


def test_the_albums_that_musicbrainz_could_be_asked_about_are_told_with_what_asking_needs(said: dict) -> None:
    nothing, one, many, one_without, many_without, *songs_first_cases = said["askLine"]
    assert nothing == ""
    assert one == "1 album has songs with the year 1970 (or another that cannot be right) and nothing in the songs says what year it is. MusicBrainz may know."
    assert many == "7 albums have songs with the year 1970 (or another that cannot be right) and nothing in the songs says what year they are. MusicBrainz may know."
    assert one_without == one + " MusicBrainz asks every app to send a contact email with its requests: add yours in Settings first."
    assert many_without == many + " MusicBrainz asks every app to send a contact email with its requests: add yours in Settings first."
    songs_first, one_without_first, nothing_first, not_first = songs_first_cases
    first = " Ask about the songs above first: once they are on their real albums, fewer albums are left to ask about."
    assert songs_first == many.replace(" MusicBrainz may know.", " MusicBrainz may know." + first)
    assert one_without_first == one.replace(" MusicBrainz may know.", " MusicBrainz may know." + first) + " MusicBrainz asks every app to send a contact email with its requests: add yours in Settings first."
    assert nothing_first == "" and not_first == many
    assert said["askLabel"] == ["Ask MusicBrainz about 1 album", "Ask MusicBrainz about 7 albums", "Ask MusicBrainz about 1,200 albums"]


def test_the_songs_that_musicbrainz_could_be_asked_the_album_of_are_told_with_what_asking_needs(said: dict) -> None:
    nothing, one, many, one_without, many_without = said["foundLine"]
    assert nothing == ""
    assert one == "1 song has no album of its own (it is empty, or only the name of the song) and your listening history does not say which. MusicBrainz may know which album it was first released on."
    assert many == "705 songs have no album of their own (it is empty, or only the name of the song) and your listening history does not say which. MusicBrainz may know which album each was first released on."
    assert one_without == one + " MusicBrainz asks every app to send a contact email with its requests: add yours in Settings first."
    assert many_without == many + " MusicBrainz asks every app to send a contact email with its requests: add yours in Settings first."
    assert said["foundLabel"] == ["Ask MusicBrainz about 1 song", "Ask MusicBrainz about 705 songs"]


def test_what_musicbrainz_answered_of_the_albums_of_songs_is_told(said: dict) -> None:
    every, the_one, some, all_but_one, none, nobody, stopped, stopped_with_none, no_result = said["foundAskedLine"]
    assert every == "MusicBrainz knows an album of all 7 songs." and the_one == "MusicBrainz knows an album of the song."
    assert some == "MusicBrainz knows an album of 5 of the 7 songs it was asked about; it has none for the other 2."
    assert all_but_one == "MusicBrainz knows an album of 6 of the 7 songs it was asked about; it has none for the other."
    assert none == "MusicBrainz knows an album of 0 of the 3 songs it was asked about; it has none for the other 3."
    assert nobody == "MusicBrainz was not asked about any song." and no_result == "MusicBrainz was not asked about any song."
    assert stopped == "MusicBrainz did not answer (TimeoutError); stopped after 4 songs of 9. It knows an album of 2 songs."
    assert stopped_with_none == "MusicBrainz did not answer (TimeoutError); stopped after 0 songs of 9."


def test_what_musicbrainz_has_been_asked_so_far_is_told(said: dict) -> None:
    assert said["foundSoFarLine"] == [
        "", "", "MusicBrainz has been asked about 1 song that had lost its album: it knows an album of 1.",
        "MusicBrainz has been asked about 705 songs that had lost their album: it knows an album of 512.",
    ]


def test_what_musicbrainz_answered_is_told(said: dict) -> None:
    every, the_one, some, all_but_one, none, nobody, stopped, stopped_with_none, no_result = said["askedLine"]
    assert every == "MusicBrainz gave the year of all 7 albums." and the_one == "MusicBrainz gave the year of the album."
    assert some == "MusicBrainz gave the year of 5 of the 7 albums it was asked about; it has nothing for the other 2."
    assert all_but_one == "MusicBrainz gave the year of 6 of the 7 albums it was asked about; it has nothing for the other."
    assert none == "MusicBrainz gave the year of 0 of the 3 albums it was asked about; it has nothing for the other 3."
    assert nobody == "MusicBrainz was not asked about any album." and no_result == "MusicBrainz was not asked about any album."
    assert stopped == "MusicBrainz did not answer (TimeoutError); stopped after 4 albums of 9. It gave the year of 2 albums."
    assert stopped_with_none == "MusicBrainz did not answer (TimeoutError); stopped after 0 albums of 9."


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
    assert said["chosenLine"] == ["No album is ticked", "1 album ticked", "4 albums ticked", "1,200 albums ticked", "1 artist ticked", "3 albums and 1 artist ticked", "2 artists ticked", "2 albums ticked",
                                    "1 album year ticked", "3 album years ticked", "3 albums, 1 artist and 2 album years ticked", "2 albums and 1 album year ticked", "1 artist and 1 album year ticked",
                                    "1 album with numbered titles ticked", "3 albums with numbered titles ticked", "2 albums, 1 artist, 1 album year and 2 albums with numbered titles ticked",
                                    "1 album and 1 album with numbered titles ticked", "No album is ticked"]


def test_a_song_that_two_albums_write_to_is_counted_once(said: dict) -> None:
    # (nothing; three songs of one fix; two fixes that write to the same two songs; the second alone; four fixes with 3 songs in common; three fixes, 5 songs and 1 and 2 of them again;
    # a fix that has no list; no song in one and the same song twice in another)
    assert said["songsWritten"] == [0, 3, 2, 2, 8, 6, 0, 1]


def test_the_question_before_writing_says_what_is_written_and_where_it_can_be_undone(said: dict) -> None:
    one, some, many, only_artists, both, none_of_them, *_ = said["confirmText"]
    assert one == {
        "title": "Write to 1 song?",
        "message": "The artist, the Album artist, the album name, the disc number, the number of the song and the year shown for 1 album are written into the files themselves, so every other program sees them too. "
                   "You can undo this from the “Updated tags” message, or from Recent changes on this page.",
        "confirm": "Write to 1 song",
    }
    assert some["title"] == "Write to 11 songs?" and "shown for 4 albums are written" in some["message"] and some["confirm"] == "Write to 11 songs"
    assert many["title"] == "Write to 3,400 songs?" and "shown for 1,200 albums are written" in many["message"]
    assert "shown for 1 artist are written" in only_artists["message"] and only_artists["title"] == "Write to 2 songs?"
    assert "shown for 3 albums and 2 artists are written" in both["message"] and both["confirm"] == "Write to 5 songs"
    assert "shown for 2 albums are written" in none_of_them["message"]
    assert "the album name, the disc number, the number of the song and the year shown for" in one["message"]
    years_only, all_three = said["confirmText"][6:8]
    assert "shown for 3 album years are written" in years_only["message"] and years_only["title"] == "Write to 3 songs?"
    assert "shown for 2 albums, 1 artist and 1 album year are written" in all_three["message"] and all_three["confirm"] == "Write to 9 songs"
    assert "title" not in one["message"] and "title" not in all_three["message"]  # (the question is what it was where no title is written)


def test_the_question_before_writing_titles_says_that_the_title_is_written_without_its_number(said: dict) -> None:
    titles_only, with_albums, one_title, everything = said["confirmText"][8:]
    undo = "You can undo this from the “Updated tags” message, or from Recent changes on this page."
    assert titles_only == {
        "title": "Write to 4 songs?",
        "message": f"The title shown for each song of 2 albums with numbered titles is written into the files themselves, so every other program sees it too. {undo}",
        "confirm": "Write to 4 songs",
    }
    assert with_albums["message"] == (
        "The artist, the Album artist, the album name, the disc number, the number of the song and the year shown for 3 albums are written into the files themselves, so every other program "
        f"sees them too. The title shown for each song of 1 album with numbered titles is written as well. {undo}"
    )
    assert one_title["message"].startswith("The title shown for each song of 1 album with numbered titles is written into the files themselves") and one_title["title"] == "Write to 1 song?"
    assert everything["message"] == (
        "The artist, the Album artist, the album name, the disc number, the number of the song and the year shown for 2 albums, 1 artist and 1 album year are written into the files themselves, "
        f"so every other program sees them too. The title shown for each song of 3 albums with numbered titles is written as well. {undo}"
    ) and everything["confirm"] == "Write to 12 songs"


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

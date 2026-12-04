"""What the album tracklists say (static/js/tracklistrows.js, run under node: it has no imports)."""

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
const used = (extra = {}) => ({ used: true, title: 'The Wall', year: 1979, have: 3, total: 26, missing: 23, extra: 0, ...extra });
const album = (tracklist, lookup = 'found', songs = 3) => ({ tracklist, lookup, tracks: new Array(songs).fill(0) });
const out = {};
out.missing = m.MISSING;
out.of = [m.ofLine(7, 12), m.ofLine(1, 1), m.ofLine(0, 1), m.ofLine(1234, 2345), m.ofLine(12, 12)];
out.songs = [m.songsLine(album(used())), m.songsLine(album(null, 'never', 1)), m.songsLine(album(null, 'never', 1234)), m.songsLine(album({ used: false, title: 'X' }, 'found', 5)), m.songsLine(album(undefined, 'none', 2))];
out.missingLine = [m.missingLine(used()), m.missingLine(used({ missing: 1 })), m.missingLine(used({ missing: 0 })), m.missingLine({ used: false, missing: 4 }), m.missingLine(null), m.missingLine(undefined), m.missingLine(used({ missing: 1500 }))];
out.source = [m.sourceLine(used()), m.sourceLine(used({ year: null })), m.sourceLine(used({ extra: 1 })), m.sourceLine(used({ extra: 3 })), m.sourceLine({ used: false }), m.sourceLine(null)];
out.lent = [m.sourceLine(used({ elsewhere: 1 })), m.sourceLine(used({ elsewhere: 2, extra: 1 })), m.sourceLine(used({ elsewhere: 0 }))];
out.also = [m.alsoLabel({ album: 'The Metallica Collection' }), m.alsoTitle({ album: 'The Metallica Collection' })];
out.notice = [m.noticeLine(album(used())), m.noticeLine(album({ used: false, title: 'The Wall' }, 'found', 5)), m.noticeLine(album(null, 'none')), m.noticeLine(album(null, 'never')), m.noticeLine(album(undefined, 'never'))];
out.ask = [m.askLabel(album(null, 'never')), m.askLabel(album(null, 'none')), m.askLabel(album(used()))];
out.intro = [m.introLine(null), m.introLine({ albums: 0, found: 0, none: 0 }), m.introLine({ albums: 1200, found: 0, none: 0 }), m.introLine({ albums: 1200, found: 1000, none: 20 }), m.introLine({ albums: 1, found: 1, none: 0 }), m.introLine({ albums: 3, found: 0, none: 2 })];
out.start = [m.startLabel(null), m.startLabel({ due: 0 }), m.startLabel({ due: 1 }), m.startLabel({ due: 1200 })];
out.short = [m.shortLine(null), m.shortLine({}), m.shortLine({ incomplete: { albums: 0, songs: 0 } }), m.shortLine({ incomplete: { albums: 1, songs: 1 } }), m.shortLine({ incomplete: { albums: 1234, songs: 5678 } }), m.shortLine({ incomplete: { albums: 2, songs: 1 } })];
out.item = [m.albumLine({ have: 3, total: 26, missing: 23 }), m.albumLine({ have: 25, total: 26, missing: 1 })];
out.done = [m.doneLine(null), m.doneLine({ found: 3, none: 0, failed: 0, stopped: '' }), m.doneLine({ found: 1, none: 1, failed: 1, stopped: '' }), m.doneLine({ found: 0, none: 2, failed: 0, stopped: 'MusicBrainz did not answer (OSError); stopped after 3 albums of 9.' })];
out.task = [m.taskLine(null), m.taskLine({ found: 2, none: 1, failed: 0 }), m.taskLine({ found: 1, none: 0, failed: 2 })];
out.card = [m.cardStatus(null), m.cardStatus({ albums: 0, found: 0, incomplete: { albums: 0 } }), m.cardStatus({ albums: 5, found: 0, incomplete: { albums: 0 } }), m.cardStatus({ albums: 5, found: 1, incomplete: { albums: 0 } }), m.cardStatus({ albums: 5, found: 3, incomplete: { albums: 1 } }), m.cardStatus({ albums: 5, found: 3, incomplete: { albums: 1234 } })];
console.log(JSON.stringify(out));
"""


@pytest.fixture(scope="module")
def said(tmp_path_factory: pytest.TempPathFactory) -> dict:
    harness = tmp_path_factory.mktemp("tracklistrows") / "harness.mjs"
    harness.write_text(HARNESS, encoding="utf-8")
    done = subprocess.run([NODE or "node", str(harness), str(STATIC_DIR / "js" / "tracklistrows.js")], capture_output=True, encoding="utf-8", timeout=60, check=False)
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout)


def test_a_track_the_library_does_not_have_says_so(said: dict) -> None:
    assert said["missing"] == "Not in your library"


def test_how_much_of_an_album_the_library_has(said: dict) -> None:
    assert said["of"] == ["7 of 12 songs", "1 of 1 song", "0 of 1 song", "1,234 of 2,345 songs", "12 of 12 songs"]


def test_the_line_under_the_name_of_an_album_counts_its_songs_by_the_tracklist_only_when_it_is_used(said: dict) -> None:
    assert said["songs"] == ["3 of 26 songs", "1 song", "1,234 songs", "5 songs", "2 songs"]


def test_what_the_album_lacks_is_told_only_when_there_is_something_and_the_tracklist_is_used(said: dict) -> None:
    assert said["missingLine"] == ["23 songs are not in your library", "1 song is not in your library", "", "", "", "", "1,500 songs are not in your library"]


def test_where_the_tracklist_is_from_is_told_with_the_songs_that_are_not_on_it(said: dict) -> None:
    assert said["source"][0] == "The tracklist is that of “The Wall” (1979) on MusicBrainz, and your songs are in its order."
    assert said["source"][1] == "The tracklist is that of “The Wall” on MusicBrainz, and your songs are in its order."
    assert said["source"][2] == "The tracklist is that of “The Wall” (1979) on MusicBrainz, and your songs are in its order. 1 song of yours is not on it, and follows the rest."
    assert said["source"][3].endswith("3 songs of yours are not on it, and follow the rest.")
    assert said["source"][4] == said["source"][5] == ""


def test_the_songs_that_are_on_another_album_are_told_before_the_ones_that_are_on_no_track(said: dict) -> None:
    base = "The tracklist is that of “The Wall” (1979) on MusicBrainz, and your songs are in its order."
    assert said["lent"][0] == base + " 1 song is on another album of yours and is listed here too."
    assert said["lent"][1] == base + " 2 songs are on another album of yours and are listed here too. 1 song of yours is not on it, and follows the rest."
    assert said["lent"][2] == base  # (none: nothing to say)


def test_a_song_that_is_on_another_album_says_which_with_a_label_and_a_hint(said: dict) -> None:
    assert said["also"][0] == "On The Metallica Collection"
    assert said["also"][1] == "This song is a track of this album as well as of “The Metallica Collection”, where the file is. Opening “The Metallica Collection” shows it there too."


def test_the_page_says_why_there_is_no_tracklist_when_there_is_none(said: dict) -> None:
    notice = said["notice"]
    assert notice[0] == ""
    assert notice[1] == "MusicBrainz has an album called “The Wall”, but only some of your songs are on it, so its tracklist is not used."
    assert notice[2] == "MusicBrainz has no album that fits this one, so there is no tracklist to show."
    assert notice[3] == notice[4] == "The full tracklist of this album, with the songs you do not have greyed out, comes from MusicBrainz."


def test_the_button_asks_for_the_tracklist_or_asks_again(said: dict) -> None:
    assert said["ask"] == ["Find the full tracklist", "Look up again", "Look up again"]


def test_the_page_opens_with_how_far_the_look_up_has_got(said: dict) -> None:
    intro = said["intro"]
    assert intro[0] == intro[1] == "There are no albums with two songs or more in the library yet."
    assert intro[2].startswith("1,200 albums could be looked up. MusicBrainz is asked one thing a second")
    assert intro[3] == "1,020 albums of 1,200 have been looked up: 1,000 found, 20 that MusicBrainz has nothing for."
    assert intro[4] == "1 album of 1 has been looked up: 1 found, 0 that MusicBrainz has nothing for."
    assert intro[5] == "2 albums of 3 have been looked up: 0 found, 2 that MusicBrainz has nothing for."


def test_the_button_says_how_many_albums_it_will_look_up_and_asks_again_when_there_are_none_left(said: dict) -> None:
    assert said["start"] == ["Ask about every album again", "Ask about every album again", "Look up 1 album", "Look up 1,200 albums"]


def test_what_the_albums_in_part_come_to(said: dict) -> None:
    short = said["short"]
    assert short[:3] == ["", "", ""]
    assert short[3] == "1 album is in part: 1 song is not in your library."
    assert short[4] == "1,234 albums are in part: 5,678 songs are not in your library."
    assert short[5] == "2 albums are in part: 1 song is not in your library."


def test_an_album_in_part_says_how_much_it_has_and_how_much_is_missing(said: dict) -> None:
    assert said["item"] == ["3 of 26 songs · 23 songs missing", "25 of 26 songs · 1 song missing"]


def test_a_look_up_that_is_over_says_what_it_found(said: dict) -> None:
    done = said["done"]
    assert done[0] == ""
    assert done[1] == "3 tracklists found."
    assert done[2] == "1 tracklist found, 1 album MusicBrainz has nothing for, 1 answer failed."
    assert done[3] == "0 tracklists found, 2 albums MusicBrainz has nothing for. MusicBrainz did not answer (OSError); stopped after 3 albums of 9."


def test_the_list_of_tasks_says_what_a_look_up_came_to(said: dict) -> None:
    assert said["task"] == ["0 tracklists found · 0 albums with nothing", "2 tracklists found · 1 album with nothing", "1 tracklist found · 0 albums with nothing · 2 failed"]


def test_the_card_on_the_tools_page_says_how_many_albums_are_in_part_or_how_many_were_checked(said: dict) -> None:
    assert said["card"] == ["", "Nothing to look up yet", "5 albums to look up", "1 album checked", "1 album in part", "1,234 albums in part"]

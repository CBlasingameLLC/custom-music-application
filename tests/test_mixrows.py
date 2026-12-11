"""What the mixes say of the library (static/js/mixrows.js, run under node: it has no imports)."""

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
const cov = (extra = {}) => ({ songs: 2539, family: 1435, family_tag: 921, family_artist: 514, family_musicbrainz: 0, family_mark: 0, decade: 2013, decade_original: 0, ...extra });
const info = (extra = {}) => ({ coverage: cov(), artists: { asked: 0, found: 0, none: 0, to_ask: 53 }, songs: { asked: 0, found: 0, none: 0, to_ask: 614 }, ...extra });
const out = {};
out.percent = [m.percent(1435, 2539), m.percent(0, 10), m.percent(5, 0), m.percent(1, 3), m.percent(2, 3), m.percent(10, 10), m.percent(1, 200)];
out.minutes = [m.minutes(0), m.minutes(1), m.minutes(30), m.minutes(50), m.minutes(667), m.minutes(-4)];
out.questions = [m.questionsLine(info()), m.questionsLine(info({ songs: { to_ask: 0 } })), m.questionsLine(info({ artists: { to_ask: 0 } })), m.questionsLine(info({ artists: { to_ask: 1 }, songs: { to_ask: 1 } })), m.questionsLine(info({ artists: { to_ask: 0 }, songs: { to_ask: 0 } })), m.questionsLine(null), m.questionsLine({})];
out.intro = [m.introLine(null), m.introLine({}), m.introLine(info({ coverage: cov({ songs: 0, family: 0, decade: 0 }) })), m.introLine(info()), m.introLine(info({ coverage: cov({ songs: 1, family: 1, decade: 0 }) }))];
out.ask = [m.askLine(info()), m.askLine(info({ songs: { asked: 5, to_ask: 0 }, artists: { asked: 3, to_ask: 0 } })), m.askLine(info({ songs: { asked: 0, to_ask: 0 }, artists: { asked: 0, to_ask: 0 } })), m.askLine(info({ artists: { to_ask: 1 }, songs: { to_ask: 0 } })), m.askLine(null)];
out.sources = [m.sourcesLine(info()), m.sourcesLine(info({ coverage: cov({ family_musicbrainz: 1104, family_mark: 3 }) })), m.sourcesLine(info({ coverage: cov({ family: 0 }) })), m.sourcesLine(null), m.sourcesLine(info({ coverage: cov({ family_tag: 0, family_artist: 514 }) })), m.sourcesLine(info({ coverage: cov({ family_tag: 921, family_artist: 0 }) }))];
out.years = [m.yearsLine(info()), m.yearsLine(info({ coverage: cov({ decade_original: 500 }) })), m.yearsLine(info({ coverage: cov({ decade: 0 }) })), m.yearsLine(null), m.yearsLine(info({ coverage: cov({ decade_original: 500, decade_mark: 13 }) }))];
out.start = [m.startLabel(info()), m.startLabel(info({ songs: { to_ask: 0 } })), m.startLabel(info({ artists: { to_ask: 0 } })), m.startLabel(info({ artists: { to_ask: 0 }, songs: { to_ask: 0 } })), m.startLabel(null)];
out.done = [m.doneLine(null), m.doneLine({ artists: 53, placed: 41, songs: 614, dated: 512, failed: 0, stopped: '' }), m.doneLine({ artists: 0, placed: 0, songs: 1, dated: 1, failed: 0, stopped: '' }), m.doneLine({ artists: 1, placed: 0, songs: 0, dated: 0, failed: 2, stopped: '' }), m.doneLine({ artists: 0, placed: 0, songs: 0, dated: 0, failed: 3, stopped: 'MusicBrainz did not answer (OSError); stopped after 0 questions of 9.' }), m.doneLine({})];
out.task = [m.taskLine(null), m.taskLine({ artists: 53, placed: 41, songs: 614, dated: 512, failed: 0 }), m.taskLine({ artists: 1, placed: 1, songs: 1, dated: 0, failed: 2 })];
out.card = [m.cardStatus(null), m.cardStatus({ coverage: cov({ songs: 0 }) }), m.cardStatus(info()), m.cardStatus(info({ artists: { to_ask: 1 }, songs: { to_ask: 0 } })), m.cardStatus(info({ artists: { to_ask: 0 }, songs: { to_ask: 0 } }))];
out.improve = [m.improveLine(null), m.improveLine(info({ artists: { to_ask: 0 }, songs: { to_ask: 0 } })), m.improveLine(info()), m.improveLine(info({ coverage: cov({ songs: 0 }) }))];
out.why = [m.whyLine({ why: 'Because.' }), m.whyLine({ why: '' }), m.whyLine({}), m.whyLine(null)];
const auto = (a = {}, extra = {}) => ({ ...info(), contact_set: true, auto: { setting: 'on', asked: true, on: true, contact_set: true, last: null, next_after: null, ...a }, ...extra });
const last = (l = {}) => ({ started: 'S', finished: 'F', how: 'auto', outcome: 'done', result: { artists: 1, placed: 1, songs: 0, dated: 0, failed: 0, stopped: '' }, ...l });
const w = (iso) => `<${iso}>`;
out.auto = [
  m.autoLine(null), m.autoLine(info()), m.autoLine(auto({}, { contact_set: false })),
  m.autoLine(auto({ setting: 'off', on: false }), w),
  m.autoLine(auto({ setting: 'after_asking', asked: false, on: false }), w),
  m.autoLine(auto(), w),
  m.autoLine(auto({ last: last({ finished: null, outcome: null, result: null }) }), w),
  m.autoLine(auto({ last: last() }), w),
  m.autoLine(auto({ last: last({ how: 'manual', result: null }) }), w),
  m.autoLine(auto({ last: last({ outcome: 'stopped', result: null }), next_after: 'N' }), w),
  m.autoLine(auto({ last: last({ outcome: 'no answer', result: { artists: 0, placed: 0, songs: 0, dated: 0, failed: 3, stopped: 'MusicBrainz did not answer.' } }) }), w),
  m.autoLine(auto({ last: last({ outcome: 'failed', result: null }), next_after: 'N' }), w),
  m.autoLine(auto({ last: last({ result: { artists: 2, placed: 1, songs: 3, dated: 2, failed: 1, stopped: 'Cut short.' } }) }), w),
  m.autoLine(auto({ last: last() })),
  m.autoLine(auto({ setting: 'after_asking', asked: true, on: true, last: last({ how: 'manual' }) }), w),
];
console.log(JSON.stringify(out));
"""


@pytest.fixture(scope="module")
def said(tmp_path_factory: pytest.TempPathFactory) -> dict:
    harness = tmp_path_factory.mktemp("mixrows") / "harness.mjs"
    harness.write_text(HARNESS, encoding="utf-8")
    done = subprocess.run([NODE or "node", str(harness), str(STATIC_DIR / "js" / "mixrows.js")], capture_output=True, encoding="utf-8", timeout=60, check=False)
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout)


def test_a_share_is_a_whole_percent_and_nothing_is_a_share_of_nothing(said: dict) -> None:
    assert said["percent"] == ["57%", "0%", "0%", "33%", "67%", "100%", "1%"]


def test_the_questions_take_about_a_second_each_and_at_least_a_minute_when_there_are_any(said: dict) -> None:
    assert said["minutes"] == [0, 1, 1, 1, 13, 0]


def test_the_questions_that_are_left_are_told_in_artists_and_songs(said: dict) -> None:
    assert said["questions"] == ["53 artists and 614 songs", "53 artists", "614 songs", "1 artist and 1 song", "", "", ""]


def test_the_page_opens_with_how_much_of_the_library_the_mixes_can_use(said: dict) -> None:
    assert said["intro"][:3] == ["", "", "There are no songs in the library yet."]
    assert said["intro"][3] == (
        "1,435 of 2,539 songs (57%) are known to be of a kind of music, and 2,013 (79%) of a decade. A mix of a kind or of a decade holds only songs that are known to be of it, so the others are in none of them: "
        "they are left out, and never put in by luck."
    )
    assert said["intro"][4].startswith("1 of 1 song (100%) are known to be of a kind of music, and 0 (0%) of a decade.")


def test_what_is_left_to_ask_is_told_with_the_time_it_takes_and_what_is_over_is_told_as_over(said: dict) -> None:
    assert said["ask"][0] == (
        "MusicBrainz knows the kind of music of an artist, and the year a song first came out. It can be asked about 53 artists and 614 songs: one question a second, so about 13 minutes. "
        "It goes on in the background and keeps each answer."
    )
    assert said["ask"][1] == "MusicBrainz has been asked everything that it can be asked."
    assert said["ask"][2] == "There is nothing to ask MusicBrainz."
    assert said["ask"][3].endswith("It can be asked about 1 artist: one question a second, so about 1 minute. It goes on in the background and keeps each answer.")
    assert said["ask"][4] == "There is nothing to ask MusicBrainz."


def test_where_the_kinds_of_music_and_the_decades_come_from_is_told(said: dict) -> None:
    assert said["sources"][0] == "Kind of music: 921 by the genre of the song itself, 514 by what most of its artist's songs are."
    assert said["sources"][1].endswith("514 by what most of its artist's songs are, 1,104 by what MusicBrainz says of the artist, 3 by what you said.")
    assert said["sources"][2] == said["sources"][3] == ""
    assert said["sources"][4] == "Kind of music: 514 by what most of its artist's songs are." and said["sources"][5] == "Kind of music: 921 by the genre of the song itself.", "(a source with none is not told)"
    assert said["years"][0] == "Decade: 2,013 by the year in the tags (leaving out 1970, which only means that no date is known, and the years of collections)."
    assert said["years"][1].startswith("Decade: 500 by the year MusicBrainz says the song first came out, and 1,513 by the year in the tags")
    assert said["years"][2] == said["years"][3] == ""
    assert said["years"][4].startswith("Decade: 13 by what you said, and 500 by the year MusicBrainz says the song first came out, and 1,500 by the year in the tags")


def test_the_button_says_what_it_will_ask(said: dict) -> None:
    assert said["start"] == ["Ask about 53 artists and 614 songs", "Ask about 53 artists", "Ask about 614 songs", "Nothing to ask", "Nothing to ask"]


def test_what_asking_came_to_is_told_with_what_failed_and_why_it_stopped(said: dict) -> None:
    assert said["done"] == [
        "",
        "53 artists asked, 41 given a kind of music. 614 songs asked, 512 given a year.",
        "1 song asked, 1 given a year.",
        "1 artist asked, 0 given a kind of music. 2 answers failed.",
        "Nothing was answered. 3 answers failed. MusicBrainz did not answer (OSError); stopped after 0 questions of 9.",
        "Nothing was answered.",
    ]
    assert said["task"] == ["0 artists · 0 placed · 0 songs · 0 dated", "53 artists · 41 placed · 614 songs · 512 dated", "1 artist · 1 placed · 1 song · 0 dated · 2 failed"]


def test_the_card_on_the_tools_page_says_what_is_left_or_how_much_is_known(said: dict) -> None:
    assert said["card"] == ["", "", "667 questions to ask", "1 question to ask", "57% have a kind of music"]


def test_the_page_of_the_mixes_says_how_many_songs_are_in_no_kind_and_what_can_be_done(said: dict) -> None:
    assert said["improve"][0] == said["improve"][1] == said["improve"][3] == ""
    assert said["improve"][2] == "1,104 of 2,539 songs are in no mix of a kind of music, because nothing says which it is. MusicBrainz can be asked about 53 artists and 614 songs."


def test_a_mix_says_why_only_when_it_has_something_to_say(said: dict) -> None:
    assert said["why"] == ["Because.", "", "", ""]


ALWAYS = "It also asks by itself, in the background, whenever new music comes in."


def test_the_page_says_whether_it_asks_by_itself_and_what_the_last_time_came_to(said: dict) -> None:
    assert said["auto"] == [
        "", "", "",
        "It does not ask by itself: MusicBrainz is asked only when you press the button.",
        "After the first time you ask, it also asks by itself, in the background, whenever new music comes in.",
        ALWAYS,
        ALWAYS,
        f"{ALWAYS} It was last asked by itself on <F>: 1 artist asked, 1 given a kind of music.",
        f"{ALWAYS} It was last asked by you on <F>.",
        f"{ALWAYS} It was last asked by itself on <F>, and it was stopped. It asks again after <N>.",
        f"{ALWAYS} It was last asked by itself on <F>, and MusicBrainz did not answer.",
        f"{ALWAYS} It was last asked by itself on <F>, and it failed. It asks again after <N>.",
        f"{ALWAYS} It was last asked by itself on <F>: 2 artists asked, 1 given a kind of music. 3 songs asked, 2 given a year. 1 answer failed.",
        f"{ALWAYS} It was last asked by itself on F: 1 artist asked, 1 given a kind of music.",
        f"{ALWAYS} It was last asked by you on <F>: 1 artist asked, 1 given a kind of music.",
    ]

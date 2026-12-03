"""Where a shuffle starts (static/js/transitions.js, run under node: it has no imports).

A shuffle used to keep the song at the top of the list first, so every Shuffle button opened with the same song and only the skips were new. These tests give the functions their own
"random" (a fixed value, or a seeded sequence), so every answer is exact and none of them can fail by chance.
"""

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

const fixed = (value) => () => value;
const seeded = (seed) => () => { // mulberry32: the same numbers for the same seed, spread evenly over [0, 1)
  seed = (seed + 0x6D2B79F5) | 0;
  let t = Math.imul(seed ^ (seed >>> 15), 1 | seed);
  t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
  return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
};
const song = (title, hidden = false) => ({ id: title.charCodeAt(0), title, ...(hidden ? { no_audio: true } : {}) });
const list = (names) => [...names].map((n) => song(n));
const view = (r) => ('refused' in r
  ? { refused: r.refused && r.refused.title }
  : { songs: r.tracks.map((t) => t.title).join(''), order: r.order, pos: r.pos, opens: r.tracks[r.order[r.pos]].title });
const out = {};

// randomStart
out.start = [0, 0.19, 0.2, 0.39, 0.4, 0.59, 0.6, 0.79, 0.8, 0.99, 0.999999, 1].map((v) => m.randomStart(5, fixed(v)));
out.startNone = [m.randomStart(0), m.randomStart(-3), m.randomStart(0, fixed(0.5))];
out.startOne = [0, 0.5, 0.999999].map((v) => m.randomStart(1, fixed(v)));
const spread = [0, 0, 0, 0];
for (let i = 0; i < 1000; i++) spread[m.randomStart(4, fixed((i + 0.5) / 1000))]++;
out.spread = spread;

// shuffledOrder
out.order = {
  low: m.shuffledOrder(4, 2, fixed(0)),
  high: m.shuffledOrder(4, 2, fixed(0.999999)),
  noFirstLow: m.shuffledOrder(3, undefined, fixed(0)),
  negativeFirst: m.shuffledOrder(3, -1, fixed(0)),
  none: m.shuffledOrder(0),
  one: m.shuffledOrder(1, 0),
  firstAtEnd: m.shuffledOrder(4, 3, fixed(0.999999)),
};
let notPermutations = 0;
let firstMoved = 0;
for (let seed = 1; seed <= 300; seed++) {
  const k = seed % 8;
  const pinned = m.shuffledOrder(8, k, seeded(seed));
  const free = m.shuffledOrder(8, undefined, seeded(seed));
  for (const o of [pinned, free]) if ([...o].sort((a, b) => a - b).join() !== '0,1,2,3,4,5,6,7') notPermutations++;
  if (pinned[0] !== k) firstMoved++;
}
out.permutations = { notPermutations, firstMoved };
const firsts = [0, 0, 0, 0];
for (let seed = 1; seed <= 8000; seed++) firsts[m.shuffledOrder(4, undefined, seeded(seed))[0]]++;
out.firsts = firsts;
const seconds = [0, 0, 0, 0];
for (let seed = 1; seed <= 8000; seed++) seconds[m.shuffledOrder(4, 0, seeded(seed))[1]]++;
out.seconds = seconds;
out.defaultRandom = new Set(Array.from({ length: 300 }, () => m.shuffledOrder(9)[0])).size;

// startingQueue: a list that is not shuffled
const abcdef = list('ABCDEF');
out.inOrder = {
  none: view(m.startingQueue(abcdef, undefined)),
  nullIndex: view(m.startingQueue(abcdef, null)),
  named: view(m.startingQueue(abcdef, 3)),
  last: view(m.startingQueue(abcdef, 5)),
  tooFar: view(m.startingQueue(abcdef, 99)),
  negative: view(m.startingQueue(abcdef, -5)),
  notWhole: [1.5, '2', NaN, Infinity, {}].map((x) => view(m.startingQueue(abcdef, x)).opens),
  randomIsNotAsked: [0, 0.5, 0.999999].map((v) => view(m.startingQueue(abcdef, undefined, { random: fixed(v) })).opens),
};

// startingQueue: a shuffled list
const shuffled = (index, extra = {}, items = abcdef) => view(m.startingQueue(items, index, { shuffle: true, ...extra }));
out.shuffledNamed = [0, 0.5, 0.999999].map((v) => shuffled(3, { random: fixed(v) }));
out.shuffledNone = [0, 0.5, 0.999999].map((v) => [shuffled(undefined, { random: fixed(v) }), shuffled(null, { random: fixed(v) })]);
out.shuffledButton = [0, 0.5, 0.999999].map((v) => [shuffled(3, { button: true, random: fixed(v) }), shuffled(undefined, { button: true, random: fixed(v) })]);
out.shuffledNotWhole = [1.5, '2', NaN].map((x) => shuffled(x, { random: fixed(0.999999) }).opens);
let badOrders = 0;
for (let seed = 1; seed <= 200; seed++) {
  for (const r of [m.startingQueue(abcdef, seed % 6, { shuffle: true, random: seeded(seed) }), m.startingQueue(abcdef, undefined, { shuffle: true, random: seeded(seed) })]) {
    if ([...r.order].sort((a, b) => a - b).join() !== '0,1,2,3,4,5' || r.pos !== 0) badOrders++;
  }
}
out.badOrders = badOrders;
out.givenRandom = { // the random that a test gives is the one that makes the order (and the start): nothing in it is left to Math.random
  named: m.startingQueue(abcdef, 3, { shuffle: true, random: fixed(0) }).order,
  unnamed: m.startingQueue(abcdef, undefined, { shuffle: true, random: fixed(0) }).order,
  unnamedLast: m.startingQueue(abcdef, undefined, { shuffle: true, random: fixed(0.999999) }).order,
};
const opens = {};
for (let seed = 1; seed <= 9000; seed++) {
  const r = m.startingQueue(list('ABCDEFGHI'), undefined, { shuffle: true, random: seeded(seed) });
  const name = r.tracks[r.order[0]].title;
  opens[name] = (opens[name] || 0) + 1;
}
out.opens = opens;
out.defaultOpens = new Set(Array.from({ length: 300 }, () => view(m.startingQueue(list('ABCDEFGHI'), undefined, { shuffle: true })).opens)).size;

// startingQueue: songs that are only tags
const hidden = [song('A', true), song('B'), song('C', true), song('D'), song('E')];
out.hidden = {
  noneInOrder: view(m.startingQueue(hidden, undefined)),
  askedBefore: view(m.startingQueue(hidden, 3)),
  askedOnly: view(m.startingQueue(hidden, 0)),
  askedOther: view(m.startingQueue(hidden, 2)),
  shuffleNone: [0, 0.4, 0.5, 0.999999].map((v) => shuffled(undefined, { random: fixed(v) }, hidden)),
  shuffleNamed: shuffled(3, { random: fixed(0.999999) }, hidden),
  shuffleNamedHidden: view(m.startingQueue(hidden, 0, { shuffle: true })),
  button: shuffled(0, { button: true, random: fixed(0) }, hidden),
};
const allHidden = [song('A', true), song('B', true)];
out.allHidden = {
  none: view(m.startingQueue(allHidden, undefined)),
  nullIndex: view(m.startingQueue(allHidden, null, { shuffle: true })),
  button: view(m.startingQueue(allHidden, 1, { shuffle: true, button: true })),
  named: view(m.startingQueue(allHidden, 1)),
  one: view(m.startingQueue([song('A', true)], undefined)),
};
console.log(JSON.stringify(out));
"""


@pytest.fixture(scope="module")
def said(tmp_path_factory: pytest.TempPathFactory) -> dict:
    harness = tmp_path_factory.mktemp("shuffle") / "harness.mjs"
    harness.write_text(HARNESS, encoding="utf-8")
    done = subprocess.run([NODE or "node", str(harness), str(STATIC_DIR / "js" / "transitions.js")], capture_output=True, encoding="utf-8", timeout=120, check=False)
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout)


# ---------------------------------------------------------------------------------------------------------- where it starts


def test_a_shuffle_that_asks_for_no_song_starts_at_any_song_each_as_likely_as_the_others(said: dict) -> None:
    assert said["start"] == [0, 0, 1, 1, 2, 2, 3, 3, 4, 4, 4, 4], "the fifths of [0, 1) are the five songs, and a 1 that a random never gives stays inside the list"
    assert said["startNone"] == [-1, -1, -1]
    assert said["startOne"] == [0, 0, 0]
    assert said["spread"] == [250, 250, 250, 250]


def test_every_song_opens_a_shuffle_about_as_often_as_the_others(said: dict) -> None:
    assert sorted(said["opens"]) == list("ABCDEFGHI"), "all nine songs opened a shuffle, not the one at the top"
    assert all(900 <= count <= 1100 for count in said["opens"].values()), said["opens"]  # (9,000 shuffles, 1,000 each; one in ten either way is far more than chance allows)
    assert said["defaultOpens"] >= 5, "with the real random, 300 shuffles of nine songs did not open with the same song"


# ---------------------------------------------------------------------------------------------------------- the order itself


def test_the_order_of_a_shuffle_is_exact_for_a_given_random(said: dict) -> None:
    order = said["order"]
    assert order["low"] == [2, 1, 3, 0] and order["high"] == [2, 0, 1, 3]
    assert order["noFirstLow"] == [1, 2, 0] and order["negativeFirst"] == [1, 2, 0], "no song first, or a place that is not in the list, is a plain shuffle"
    assert order["none"] == [] and order["one"] == [0] and order["firstAtEnd"] == [3, 0, 1, 2]


def test_a_shuffle_holds_every_song_once_and_keeps_the_song_that_was_asked_for_first(said: dict) -> None:
    assert said["permutations"] == {"notPermutations": 0, "firstMoved": 0}
    assert said["badOrders"] == 0


def test_a_shuffle_with_no_song_first_gives_every_song_the_same_chance_of_coming_first_and_of_coming_second_after_a_pinned_one(said: dict) -> None:
    assert all(1800 <= count <= 2200 for count in said["firsts"]), said["firsts"]
    assert said["seconds"][0] == 0 and all(2400 <= count <= 2950 for count in said["seconds"][1:]), said["seconds"]  # (the pinned song is never second)
    assert said["defaultRandom"] >= 5, "with the real random, 300 shuffles of nine songs did not all open with the same song"


# ---------------------------------------------------------------------------------------------------------- the queue that is made


def test_a_list_that_is_not_shuffled_starts_at_the_song_asked_for_or_at_its_first(said: dict) -> None:
    played = said["inOrder"]
    inorder = list(range(6))
    assert played["none"] == {"songs": "ABCDEF", "order": inorder, "pos": 0, "opens": "A"} == played["nullIndex"]
    assert played["named"] == {"songs": "ABCDEF", "order": inorder, "pos": 3, "opens": "D"}
    assert played["last"]["opens"] == "F" and played["tooFar"]["opens"] == "F", "a place past the end is the last song"
    assert played["negative"]["opens"] == "A"
    assert played["notWhole"] == ["A", "A", "A", "A", "A"], "an index that is not a whole number names no song"
    assert played["randomIsNotAsked"] == ["A", "A", "A"], "a list that is not shuffled is not started anywhere at random"


def test_a_shuffle_with_a_song_asked_for_starts_there_and_shuffles_the_rest(said: dict) -> None:
    for result in said["shuffledNamed"]:
        assert result["opens"] == "D" and result["pos"] == 0 and result["order"][0] == 3 and sorted(result["order"]) == list(range(6)), result


def test_a_shuffle_with_no_song_asked_for_starts_anywhere(said: dict) -> None:
    for (undefined, null), expected in zip(said["shuffledNone"], ("A", "D", "F"), strict=True):
        assert undefined["opens"] == null["opens"] == expected, "the sixths of [0, 1): A to F"
        assert undefined["pos"] == 0 and undefined["order"][0] == "ABCDEF".index(expected) and sorted(undefined["order"]) == list(range(6))
    assert said["shuffledNotWhole"] == ["F", "F", "F"], "an index that is not a whole number names no song"


def test_the_random_that_is_given_makes_the_whole_queue(said: dict) -> None:
    given = said["givenRandom"]
    assert given["named"] == [3, 1, 2, 4, 5, 0], "the song asked for first, and the others as the shuffle of a random that is always 0 puts them"
    assert given["unnamed"] == [0, 2, 3, 4, 5, 1], "the first song starts (the first sixth of [0, 1)), the others as that shuffle puts them"
    assert given["unnamedLast"] == [5, 0, 1, 2, 3, 4], "the last sixth: the last song starts, and a random just under 1 leaves the others where they were"


def test_a_shuffle_button_asks_for_no_song_whatever_index_it_was_given(said: dict) -> None:
    for (indexed, unindexed), expected in zip(said["shuffledButton"], ("A", "D", "F"), strict=True):
        assert indexed["opens"] == unindexed["opens"] == expected, "the song at 3 was not kept first"


# ---------------------------------------------------------------------------------------------------------- songs that are only tags


def test_a_list_that_is_not_shuffled_starts_at_its_first_song_that_has_sound(said: dict) -> None:
    hidden = said["hidden"]
    assert hidden["noneInOrder"] == {"songs": "BDE", "order": [0, 1, 2], "pos": 0, "opens": "B"}, "the file that is only tags is not in the queue, and is not where it starts"
    assert hidden["askedBefore"] == {"songs": "BDE", "order": [0, 1, 2], "pos": 1, "opens": "D"}, "the place of a song in the queue is not its place in the list"
    assert hidden["askedOnly"] == {"refused": "A"} and hidden["askedOther"] == {"refused": "C"}, "a file that is only tags, asked for, is refused by name"


def test_a_shuffle_never_starts_at_a_file_that_is_only_tags(said: dict) -> None:
    hidden = said["hidden"]
    assert [r["opens"] for r in hidden["shuffleNone"]] == ["B", "D", "D", "E"], "the thirds of [0, 1) are the three songs that have sound"
    assert all(r["songs"] == "BDE" for r in hidden["shuffleNone"])
    assert hidden["shuffleNamed"]["opens"] == "D" and hidden["shuffleNamed"]["order"][0] == 1
    assert hidden["shuffleNamedHidden"] == {"refused": "A"}
    assert hidden["button"]["opens"] == "B", "a Shuffle button over a list that begins with a file that is only tags is not refused for it"


def test_a_list_with_no_song_that_has_sound_is_refused_and_says_which_if_one_was_asked_for(said: dict) -> None:
    everything = said["allHidden"]
    assert everything["none"] == {"refused": None} and everything["nullIndex"] == {"refused": None} and everything["button"] == {"refused": None}
    assert everything["named"] == {"refused": "B"}
    assert everything["one"] == {"refused": None}

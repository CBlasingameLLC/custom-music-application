"""The mini player: what the player tells the small window and what the small window asks (static/js/minirows.js, run under node: it has no imports)."""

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
const out = {};
const state = (extra = {}) => ({ playing: true, loading: false, position: 12.34, duration: 200.06, volume: 0.804, muted: false, shuffle: true, repeat: 'all', ...extra });
const shown = { title: 'Glacier', subtitle: 'Aurora Vale', name: 'Northern Lights' };
const song = { id: 1, title: 'Glacier', duration: 180, favorite: true };
const snap = (extra = {}) => m.snapshotOf({ state: state(), item: song, shown, art: '/api/art/track/1?size=512', kind: 'track', ...extra });

out.constants = { channel: m.CHANNEL, version: m.VERSION, gap: m.POSITION_GAP_MS, beat: m.HEARTBEAT_MS, stale: m.STALE_MS, size: m.SIZE, commands: m.COMMANDS };
out.empty = m.snapshotOf({ state: state({ volume: 0.5, muted: true, shuffle: false, repeat: 'one' }), item: null, shown: null, art: null, kind: 'track' });
out.song = snap();
out.songNoDuration = snap({ state: state({ duration: 0 }) });
out.songRounding = snap({ state: state({ position: 0.04, duration: 0.049, volume: 0.994 }) });
out.station = snap({ item: { id: 5, name: 'Radio', favorite: false }, kind: 'station', shown: { title: 'On air', subtitle: 'Radio', name: 'Radio' }, art: null });
out.episode = snap({ item: { id: 9, title: 'Talk', duration: 600 }, kind: 'episode' });
out.voice = snap({ item: { id: 'v', text: 'hello' }, kind: 'voice' });
out.strange = snap({ kind: 'nonsense', state: state({ repeat: 'sideways', playing: 1, loading: 0, muted: 'yes', shuffle: 'yes' }), shown: { title: 5, subtitle: null } });
out.strangeArt = snap({ art: 7 }).art;

const junk = [null, undefined, 5, 'x', [], {}, { has: 1, title: { a: 1 }, art: 'https://elsewhere.example/x.png', position: -4, duration: 'abc', volume: 7, repeat: 'x', kind: 'x', canSeek: 'yes' }];
out.clean = junk.map((j) => m.clean(j));
out.cleanArt = [m.clean({ art: '/api/art/track/1?size=64' }).art, m.clean({ art: '/static/x.png' }).art, m.clean({ art: '//evil.example/a' }).art, m.clean({ art: 3 }).art];
out.cleanKeepsTheRest = m.clean(snap());
out.cleanNumbers = [m.clean({ duration: -3 }).duration, m.clean({ position: -2 }).position, m.clean({ volume: '0.5' }).volume, m.clean({ volume: null }).volume, m.clean({ volume: -2 }).volume];
out.cleanTypes = Object.entries(m.clean({ has: 1, playing: 'y', loading: 1, muted: 1, shuffle: 1, favorite: 1, canFavorite: 1, canSeek: 1, live: 1 })).filter(([, v]) => v === true || v === 1 || v === 'y').map(([k, v]) => [k, typeof v]);

// the feed
function feed() {
  let t = 1000;
  const sent = [];
  const f = m.createFeed({ send: (s) => sent.push([t, s.position, s.playing, s.title]), now: () => t });
  return { f, sent, at: (n) => { t = n; } };
}
{
  const { f, sent, at } = feed();
  at(1000); f.offer(snap({ state: state({ position: 10 }) }));       // the first: sent
  at(1100); f.offer(snap({ state: state({ position: 10.1 }) }));     // the place moved, too soon
  at(1499); f.offer(snap({ state: state({ position: 10.4 }) }));     // 499 ms: not yet
  at(1500); f.offer(snap({ state: state({ position: 10.5 }) }));     // 500 ms exactly: sent
  at(1600); f.offer(snap({ state: state({ position: 10.6, playing: false }) })); // paused: at once
  at(1700); f.offer(snap({ state: state({ position: 10.6, playing: false }), shown: { ...shown, title: 'Drift' } })); // another song: at once
  at(1800); f.offer(snap({ state: state({ position: 10.6, playing: false }), shown: { ...shown, title: 'Drift' } })); // nothing: not sent
  at(3699); f.offer(snap({ state: state({ position: 10.6, playing: false }), shown: { ...shown, title: 'Drift' } })); // 1999 ms of nothing: not yet
  at(3700); f.offer(snap({ state: state({ position: 10.6, playing: false }), shown: { ...shown, title: 'Drift' } })); // 2000 ms: the heartbeat
  at(3800); f.offer(snap({ state: state({ position: 99, playing: false }), shown: { ...shown, title: 'Drift' } })); // a seek while paused, 100 ms after: held
  at(4200); f.offer(snap({ state: state({ position: 99, playing: false }), shown: { ...shown, title: 'Drift' } })); // and sent when the gap has passed
  at(4210); f.hello(snap({ state: state({ position: 99.4, playing: false }), shown: { ...shown, title: 'Drift' } })); // a window opens: at once, and told what there is now
  out.feed = sent;
}
{
  const { f, sent, at } = feed();
  at(0); f.hello(snap());
  at(10); f.offer(snap());
  out.feedHello = sent.length;
}

// the small window
const say = (n) => ({ v: m.VERSION, type: 'state', now: n });
let view = m.BLANK;
out.blank = [view.seenAt, m.isGone(view, 100), m.isGone(view, 0)];
view = m.receive(view, say(snap()), 1000);
out.afterState = [view.seenAt, view.now.title, m.isGone(view, 1000), m.isGone(view, 7000), m.isGone(view, 7001)];
out.ignored = [m.receive(view, null, 5) === view, m.receive(view, 'x', 5) === view, m.receive(view, { v: 2, type: 'state', now: snap() }, 5) === view, m.receive(view, { v: 1, type: 'other' }, 5) === view, m.receive(view, { type: 'state', now: snap() }, 5) === view];
out.afterBye = (() => { const v = m.receive(view, { v: m.VERSION, type: 'bye' }, 2000); return [v.seenAt, v.now.has, m.isGone(v, 2000)]; })();
out.dirty = m.receive(m.BLANK, say({ title: 'x', art: 'https://elsewhere.example/x.png', volume: 9 }), 5).now;
const at = (extra, seen = 1000) => m.receive(m.BLANK, say(snap(extra)), seen);
out.position = [
  m.positionAt(at({}), 1000), m.positionAt(at({}), 1500), m.positionAt(at({}), 3000), m.positionAt(at({}), 999999),         // (cannot pass the end)
  m.positionAt(at({ state: state({ playing: false }) }), 3000), m.positionAt(at({ state: state({ loading: true }) }), 3000),   // paused, loading
  m.positionAt(at({ item: { id: 5, name: 'R' }, kind: 'station', shown, art: null }), 3000),                                   // live
  m.positionAt(at({ state: state({ duration: 0 }), item: { id: 1, title: 'x' } }), 13000), m.positionAt(m.BLANK, 3000), m.positionAt(at({}), 0),   // no length, nothing, a clock that went back
  m.positionAt({ now: m.clean({ has: false, playing: true, position: 5, duration: 100 }), seenAt: 1000 }, 3000),                    // says it plays, has nothing
  m.positionAt({ now: m.clean(snap()), seenAt: null }, 3000),                                                                        // never heard from
];

// commands
out.cmd = [m.commandMessage('toggle'), m.commandMessage('next'), m.commandMessage('seek', 33.5), m.commandMessage('volume', 0.4), m.commandMessage('seek'), m.commandMessage('volume', null), m.commandMessage('volume', ''), m.commandMessage('seek', 'x'), m.commandMessage('delete'), m.commandMessage('show'), m.commandMessage('seek', '12')];
out.accept = [
  m.accept({ v: 1, type: 'cmd', cmd: 'toggle' }), m.accept({ v: 1, type: 'cmd', cmd: 'seek', value: 12 }), m.accept({ v: 1, type: 'cmd', cmd: 'seek', value: -1 }), m.accept({ v: 1, type: 'cmd', cmd: 'seek', value: 'x' }),
  m.accept({ v: 1, type: 'cmd', cmd: 'seek' }), m.accept({ v: 1, type: 'cmd', cmd: 'volume', value: 7 }), m.accept({ v: 1, type: 'cmd', cmd: 'volume', value: -3 }), m.accept({ v: 1, type: 'cmd', cmd: 'volume', value: NaN }),
  m.accept({ v: 1, type: 'cmd', cmd: 'format' }), m.accept({ v: 2, type: 'cmd', cmd: 'toggle' }), m.accept({ v: 1, type: 'state', cmd: 'toggle' }), m.accept(null), m.accept('toggle'), m.accept({ v: 1, type: 'cmd', cmd: 'favorite', value: 'junk' }),
  m.accept({ v: 1, type: 'cmd', cmd: 'seek', value: 0 }), m.accept({ v: 1, type: 'cmd', cmd: 'seek', value: null }), m.accept({ v: 1, type: 'cmd', cmd: 'seek', value: '5' }),
];
out.keys = [Object.keys(m.commandMessage('toggle')), Object.keys(m.commandMessage('seek', 1)), Object.keys(m.accept({ v: 1, type: 'cmd', cmd: 'favorite', value: 3 })), Object.keys(m.accept({ v: 1, type: 'cmd', cmd: 'volume', value: 0.5 }))];

// the shape
out.layout = [[240, 72], [360, 103], [360, 104], [360, 119], [360, 120], [360, 132], [300, 229], [300, 230], [500, 230], [367, 229], [368, 230], [800, 300], [420, 420], [420, 419], [479, 200], [480, 200], [0, 0], [null, undefined], [320.4, 119.6], [479.6, 200], [-5, -5], [-5, 300]].map(([w, h]) => [w, h, m.layoutFor(w, h)]);

// the words
out.time = [0, 5, 59.9, 60, 61, 599, 3599, 3600, 3661, -4, 'x', null, 7200.5].map((n) => m.timeLabel(n));
const n = (extra = {}) => ({ ...snap(), ...extra });
out.title = [m.titleLine(m.EMPTY), m.titleLine(n()), m.titleLine(n({ subtitle: '' })), m.windowTitle(m.EMPTY), m.windowTitle(n()), m.windowTitle(n({ playing: false })), m.windowTitle(n({ subtitle: '' }))];
out.labels = [m.playLabel(n()), m.playLabel(n({ playing: false })), m.shuffleLabel(n()), m.shuffleLabel(n({ shuffle: false })), m.repeatLabel(n()), m.repeatLabel(n({ repeat: 'one' })), m.favoriteLabel(n()), m.favoriteLabel(n({ favorite: false })), m.muteLabel(n()), m.muteLabel(n({ muted: true })), m.pinLabel(true), m.pinLabel(false)];
out.volumeText = [m.volumeText(n()), m.volumeText(n({ volume: 0.5 })), m.volumeText(n({ muted: true })), m.volumeText(n({ volume: 0 }))];
out.seekText = [m.seekText(65, 200), m.seekText(0, 0)];
out.percent = [m.percent(50, 200), m.percent(0, 200), m.percent(200, 200), m.percent(250, 200), m.percent(-5, 200), m.percent(10, 0), m.percent(10, -1), m.percent('x', 100), m.percent(10, null), m.percent(1, 3)];
out.idle = [m.idleLine(false), m.idleLine(true), m.idleHelp(false), m.idleHelp(true)];
console.log(JSON.stringify(out));
"""


@pytest.fixture(scope="module")
def said(tmp_path_factory: pytest.TempPathFactory) -> dict:
    harness = tmp_path_factory.mktemp("minirows") / "harness.mjs"
    harness.write_text(HARNESS, encoding="utf-8")
    done = subprocess.run([NODE or "node", str(harness), str(STATIC_DIR / "js" / "minirows.js")], capture_output=True, encoding="utf-8", timeout=60, check=False)
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout)


def test_the_two_windows_talk_over_one_channel_at_these_paces_and_these_commands_are_all_there_is(said: dict) -> None:
    assert said["constants"] == {
        "channel": "mtk-mini-v1", "version": 1, "gap": 500, "beat": 2000, "stale": 6000, "size": {"min": {"width": 240, "height": 72}, "start": {"width": 360, "height": 132}},
        "commands": ["toggle", "next", "previous", "seek", "volume", "mute", "shuffle", "repeat", "favorite"],
    }


def test_when_nothing_plays_the_snapshot_is_empty_but_for_what_the_player_keeps(said: dict) -> None:
    assert said["empty"] == {
        "has": False, "kind": "track", "title": "", "subtitle": "", "art": None, "name": "", "playing": False, "loading": False, "position": 0, "duration": 0, "volume": 0.5, "muted": True,
        "shuffle": False, "repeat": "one", "favorite": False, "canFavorite": False, "canSeek": False, "live": False,
    }


def test_a_song_is_told_with_its_title_its_picture_its_place_and_what_can_be_done_with_it(said: dict) -> None:
    assert said["song"] == {
        "has": True, "kind": "track", "title": "Glacier", "subtitle": "Aurora Vale", "art": "/api/art/track/1?size=512", "name": "Northern Lights", "playing": True, "loading": False, "position": 12.3,
        "duration": 200.1, "volume": 0.8, "muted": False, "shuffle": True, "repeat": "all", "favorite": True, "canFavorite": True, "canSeek": True, "live": False,
    }
    assert said["songNoDuration"]["duration"] == 180, "the length of the song, when the player has not read it yet"
    assert (said["songRounding"]["position"], said["songRounding"]["duration"], said["songRounding"]["volume"]) == (0, 0, 0.99)


def test_a_station_is_live_has_no_length_and_cannot_be_sought_but_can_be_a_favorite(said: dict) -> None:
    station = said["station"]
    assert (station["kind"], station["live"], station["duration"], station["canSeek"], station["canFavorite"], station["art"], station["title"], station["favorite"]) == ("station", True, 0, False, True, None, "On air", False)


def test_an_episode_can_be_sought_but_is_no_favorite_and_the_djs_voice_is_neither(said: dict) -> None:
    episode, voice = said["episode"], said["voice"]
    assert (episode["canSeek"], episode["canFavorite"], episode["live"], episode["duration"]) == (True, False, False, 200.1)
    assert (voice["canSeek"], voice["canFavorite"], voice["live"]) == (False, False, False)


def test_what_is_not_of_a_known_kind_is_a_song_and_what_is_not_the_right_type_is_made_so(said: dict) -> None:
    strange = said["strange"]
    assert (strange["kind"], strange["repeat"], strange["playing"], strange["loading"], strange["muted"], strange["title"], strange["subtitle"]) == ("track", "off", True, False, True, "5", "")
    assert all(type(strange[key]) is bool for key in ("playing", "loading", "muted", "shuffle", "has", "favorite", "canFavorite", "canSeek", "live")), "yes or no, not whatever was truthy"
    assert said["strangeArt"] == "7", "the address of a picture is text"


def test_a_snapshot_from_another_page_is_made_safe_to_draw(said: dict) -> None:
    empty = said["empty"] | {"volume": 0.8, "muted": False, "shuffle": False, "repeat": "off"}
    assert said["clean"][:6] == [empty] * 6, "(nothing, a number, a word, a list, an empty object: nothing is playing)"
    wild = said["clean"][6]
    assert wild == empty | {"has": True, "title": "[object Object]", "volume": 1, "canSeek": True}
    assert said["cleanKeepsTheRest"] == said["song"]
    assert [c["volume"] for c in said["clean"]] == [0.8] * 6 + [1], "(a volume that is no number is the usual one)"
    assert said["cleanNumbers"] == [0, 0, 0.8, 0.8, 0], "no length or place below nothing, a volume that is a word or nothing is the usual one, a volume below nothing is none"
    assert all(kind == "boolean" or kind == "string" for _, kind in []) and said["cleanTypes"] == [["has", "boolean"], ["playing", "boolean"], ["loading", "boolean"], ["muted", "boolean"], ["shuffle", "boolean"], ["favorite", "boolean"], ["canFavorite", "boolean"], ["canSeek", "boolean"], ["live", "boolean"]], "every yes or no is one"


def test_a_picture_is_only_one_of_this_apps_own_api(said: dict) -> None:
    assert said["cleanArt"] == ["/api/art/track/1?size=64", None, None, None]


def test_the_player_sends_at_once_what_is_not_the_place_and_the_place_every_half_second_and_a_beat_when_all_is_still(said: dict) -> None:
    assert said["feed"] == [
        [1000, 10, True, "Glacier"],  # the first
        [1500, 10.5, True, "Glacier"],  # the place: after the gap, at exactly the gap
        [1600, 10.6, False, "Glacier"],  # paused: at once
        [1700, 10.6, False, "Drift"],  # another song: at once
        [3700, 10.6, False, "Drift"],  # nothing for two seconds: the beat
        [4200, 99, False, "Drift"],  # a seek while paused, held until the gap had passed (the player offers again on its timer)
        [4210, 99.4, False, "Drift"],  # a window that has opened and said hello: at once, told what there is now
    ]
    assert said["feedHello"] == 1


def test_the_small_window_knows_the_player_is_gone_when_it_has_been_silent_for_six_seconds_or_said_goodbye(said: dict) -> None:
    assert said["blank"] == [None, True, True]
    assert said["afterState"] == [1000, "Glacier", False, False, True]
    assert said["afterBye"] == [None, False, True]


def test_the_small_window_takes_in_only_what_is_a_state_of_this_version(said: dict) -> None:
    assert said["ignored"] == [True] * 5
    assert said["dirty"]["art"] is None and said["dirty"]["volume"] == 1 and said["dirty"]["title"] == "x" and said["dirty"]["has"] is False


def test_the_place_in_a_song_moves_on_between_messages_while_it_plays_and_never_past_its_end(said: dict) -> None:
    assert said["position"] == [12.3, 12.8, 14.3, 200.1, 12.3, 12.3, 12.3, 24.3, 0, 12.3, 5, 12.3]
    # now, half a second on, two seconds on, the end, paused, loading, live, a song with no length (no end to stop at), nothing, a clock that went back,
    # one that says it plays and has nothing, one that was never heard from


def test_the_small_window_asks_only_for_commands_that_exist_and_with_what_they_need(said: dict) -> None:
    cmd = lambda name, **more: {"v": 1, "type": "cmd", "cmd": name, **more}  # noqa: E731
    assert said["cmd"] == [cmd("toggle"), cmd("next"), cmd("seek", value=33.5), cmd("volume", value=0.4), None, None, None, None, None, None, cmd("seek", value=12)]


def test_the_player_takes_a_command_it_knows_with_the_value_made_fit_and_nothing_else(said: dict) -> None:
    assert said["accept"] == [
        {"cmd": "toggle"}, {"cmd": "seek", "value": 12}, None, None, None, {"cmd": "volume", "value": 1}, {"cmd": "volume", "value": 0}, None,
        None, None, None, None, None, {"cmd": "favorite"}, {"cmd": "seek", "value": 0}, None, None,
    ]
    assert said["keys"] == [["v", "type", "cmd"], ["v", "type", "cmd", "value"], ["cmd"], ["cmd", "value"]], "a command has a value only where it needs one"


def test_the_small_window_is_a_line_a_bar_or_a_card_by_its_size(said: dict) -> None:
    named = {(w, h): (layout["name"], layout["volume"]) for w, h, layout in said["layout"]}
    assert named[(240, 72)] == ("micro", False) and named[(360, 103)] == ("micro", False) and named[(360, 104)] == ("micro", False), "a line under 120 pixels tall"
    assert named[(360, 119)] == ("micro", False) and named[(360, 120)] == ("bar", False) and named[(360, 132)] == ("bar", False), "a bar from 120 (it needs 98 inside the window), and the size it opens at"
    assert named[(300, 229)] == ("bar", False) and named[(300, 230)] == ("card", False), "a bar until 230 pixels tall, unless it is wide"
    assert named[(500, 230)] == ("bar", True) and named[(367, 229)] == ("bar", False) and named[(368, 230)] == ("bar", False), "wide: one and six tenths as wide as it is tall"
    assert named[(800, 300)] == ("bar", True) and named[(420, 420)] == ("card", True) and named[(420, 419)] == ("card", False), "a card has the volume from 420 pixels tall"
    assert named[(479, 200)] == ("bar", False) and named[(480, 200)] == ("bar", True), "a bar has the volume from 480 pixels wide"
    assert named[(0, 0)] == ("micro", False) and named[(320.4, 119.6)] == ("bar", False)
    assert named[(479.6, 200)] == ("bar", True), "a size is rounded to a whole number of pixels first"
    assert named[(-5, -5)] == ("micro", False) and named[(-5, 300)] == ("card", False), "a size below nothing is nothing"


def test_a_time_is_minutes_and_seconds_and_hours_from_an_hour_and_never_less_than_nothing(said: dict) -> None:
    assert said["time"] == ["0:00", "0:05", "0:59", "1:00", "1:01", "9:59", "59:59", "1:00:00", "1:01:01", "0:00", "0:00", "0:00", "2:00:00"]


def test_the_title_of_the_window_says_what_plays_and_whether_it_does(said: dict) -> None:
    assert said["title"] == ["Nothing playing", "Glacier · Aurora Vale", "Glacier", "Music Toolkit", "▶ Glacier · Aurora Vale · Music Toolkit", "❚❚ Glacier · Aurora Vale · Music Toolkit", "▶ Glacier · Music Toolkit"]


def test_every_button_says_what_it_does_now(said: dict) -> None:
    assert said["labels"] == [
        "Pause", "Play", "Shuffle: on", "Shuffle: off", "Repeat: all", "Repeat: one", "Remove from favorites", "Add to favorites", "Mute", "Unmute",
        "Stop keeping this window on top", "Keep this window on top",
    ]
    assert said["volumeText"] == ["80 percent", "50 percent", "Muted", "0 percent"]
    assert said["seekText"] == ["1:05 of 3:20", "0:00 of 0:00"]


def test_the_share_of_a_song_that_has_played_is_from_nothing_to_all_of_it(said: dict) -> None:
    assert said["percent"] == [25, 0, 100, 100, 0, 0, 0, 0, 0, 33.33333333333333]


def test_the_small_window_says_when_there_is_nothing_to_show_and_why(said: dict) -> None:
    assert said["idle"] == [
        "Nothing playing", "Waiting for Music Toolkit to answer…", "Play something in Music Toolkit and it shows here.",
        "The window that plays the music is closed or not answering. Open Music Toolkit and play something.",
    ]

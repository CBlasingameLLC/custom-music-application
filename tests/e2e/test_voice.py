"""The DJ's voice in the browser: a few words before some of the songs it adds, in the queue right before their song, and what the player does with them.

The server is the real app with a stand-in for the voice program (see tests/fake_speak.py): it writes a tone as long as FAKE_SPEAK_SECONDS and keeps what it was asked to say, so that what is
said can be read, and nothing needs a voice installed.
"""

from __future__ import annotations

import re
import sys
import threading
import time
from pathlib import Path
from types import SimpleNamespace

import pytest
import uvicorn
from playwright.sync_api import expect

from musictoolkit.config import Config
from musictoolkit.voice.words import OPENINGS, Facts, sentence
from musictoolkit.web.app import create_app
from tests.conftest import build_music_dir
from tests.e2e.conftest import PHONE, TOKEN, add_library, api, play, signed_in_page, wait_until
from tests.fake_speak import command_line

expect.set_options(timeout=15_000)
FAKE = Path(__file__).resolve().parents[1] / "fake_speak.py"
PLAYER = "import('/static/js/player.js')"
VOICE = "import('/static/js/voice.js')"
LONG = 6  # seconds that a clip lasts here: long enough to look at it while it is said
WHY = "Added today and not played yet"  # what the DJ says of a song that was never played


def serve(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, mode: str = "ok"):
    """The app on a real port, with a voice made by the stand-in program (`mode` is what it is told to do) and a library of songs that can be played."""
    monkeypatch.setenv("FAKE_SPEAK_LOG", str(tmp_path / "said.log"))
    monkeypatch.setenv("FAKE_SPEAK_SECONDS", str(LONG))
    library = build_music_dir(tmp_path / "music", source="tone_12s.mp3")
    config = Config()
    config.database.path = str(tmp_path / "data" / "library.db")
    config.logging.dir = str(tmp_path / "logs")
    config.voice.speak_command = command_line(sys.executable, str(FAKE), "{out}", mode)
    app = create_app(db_path=Path(config.database.path), config_path=tmp_path / "config.toml", config=config, token=TOKEN)
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=0, log_level="warning"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    deadline = time.time() + 15
    while not server.started:
        assert time.time() < deadline, "the test server did not start"
        time.sleep(0.02)
    port = server.servers[0].sockets[0].getsockname()[1]
    yield SimpleNamespace(base=f"http://127.0.0.1:{port}", url=f"http://127.0.0.1:{port}/?token={TOKEN}", ctx=app.state.ctx, library=library, said=tmp_path / "said.log")
    server.should_exit = True
    thread.join(timeout=15)
    app.state.ctx.voice.close()


@pytest.fixture
def voiced(tmp_path, monkeypatch):
    yield from serve(tmp_path, monkeypatch)


@pytest.fixture
def broken(tmp_path, monkeypatch):
    yield from serve(tmp_path, monkeypatch, "fail")


@pytest.fixture
def voiced_page(browser, voiced):
    yield from signed_in_page(browser, voiced)


@pytest.fixture
def broken_page(browser, broken):
    yield from signed_in_page(browser, broken)


@pytest.fixture
def voiced_phone(browser, voiced):
    yield from signed_in_page(browser, voiced, device=PHONE)


def overflow(page) -> int:
    return page.evaluate("document.documentElement.scrollWidth - window.innerWidth")


def turn_on(page) -> None:
    """Switch the voice on, on this device (it is off until somebody does)."""
    wait_until(page, f"{VOICE}.then((m) => m.voice.get().available === true)")
    page.evaluate(f"{VOICE}.then((m) => m.setVoice(true))")


def start_dj(page) -> None:
    page.evaluate("location.hash = '#/'")
    expect(page.locator(".dj-strip")).to_be_visible()
    page.get_by_role("button", name="Start the DJ").click()
    wait_until(page, f"{PLAYER}.then((m) => m.player.get().source === 'DJ' && m.player.get().items.filter((t) => t.kind !== 'voice').length >= 9 && m.player.get().playing)", 20)


def queue(page) -> dict:
    """The queue as it will play: where the player is, and each item (the DJ's words are `voice`, with the song they are about)."""
    return page.evaluate(
        f"""{PLAYER}.then((m) => {{ const s = m.player.get(); return {{ pos: s.pos, rows: s.order.map((i) => s.items[i]).map((t) => t.kind === 'voice'
            ? {{ voice: true, id: t.id, text: t.text, before: t.before }} : {{ id: t.id, title: t.title, artist: t.artist, album: t.album, why: t.dj && t.dj.why }}) }}; }})"""
    )


def words(page, count: int = 2) -> None:
    """Wait until the DJ's few words are in the queue."""
    wait_until(page, f"{PLAYER}.then((m) => m.player.get().items.filter((t) => t.kind === 'voice').length >= {count})", 40)


def current(page) -> dict:
    return page.evaluate(f"{PLAYER}.then((m) => {{ const t = m.current(); return t && {{ kind: t.kind || 'track', id: t.id, title: t.title, text: t.text }}; }})")


def song_queue(page, titles: int = 3) -> list[dict]:
    """The songs of the queue from the one playing on, as the page has them (for the tests that put words into it by hand)."""
    rows = queue(page)
    return [r for r in rows["rows"][rows["pos"] : rows["pos"] + titles] if not r.get("voice")]


def put_words(page, before: int, after_pos: int, text: str = "Up next: a song. Said by hand.") -> None:
    """Put a clip (the one that Settings makes, which is on disk) in the queue after the place `after_pos`, as the song `before`'s."""
    page.evaluate(f"{PLAYER}.then((m) => m.insertAfter([{{ kind: 'voice', id: 'try', text: {text!r}, before: {before} }}], {after_pos}))")


def audio_requests(page) -> list[str]:
    seen: list[str] = []
    page.on("request", lambda r: seen.append(r.url) if "/api/voice/" in r.url and r.url.split("?")[0].endswith("/audio") else None)
    return seen


# ------------------------------------------------------------------------------------------- the words in the queue


def test_the_dj_says_a_few_words_before_every_fourth_song_it_adds_and_they_are_what_it_counted(voiced_page, voiced):
    page = voiced_page
    add_library(page, voiced)
    turn_on(page)
    start_dj(page)
    words(page)
    rows = queue(page)["rows"]
    assert len(rows) == 11 and [i for i, r in enumerate(rows) if r.get("voice")] == [3, 8], "nine songs, and the words before the fourth and the eighth"
    said = []
    for at in (3, 8):
        clip, song = rows[at], rows[at + 1]
        assert clip["before"] == song["id"], "right before the song they are about"
        assert clip["text"].split(":")[0] in OPENINGS
        assert clip["text"] == sentence(Facts.of(song["title"], song["artist"], song["album"], WHY), song["id"]), "the title, the artist and what the DJ counted: nothing else"
        said.append(clip["text"])
    assert all(WHY in text for text in said)
    assert voiced.said.read_text(encoding="utf-8").splitlines() == said, "the program ran once for each, in the order they were asked for"


def test_the_queue_lists_the_words_and_does_not_count_them_as_songs(voiced_page, voiced):
    page = voiced_page
    add_library(page, voiced)
    turn_on(page)
    start_dj(page)
    words(page)
    page.evaluate("location.hash = '#/now'")
    page.get_by_role("tab", name="Up next").click()
    expect(page.locator(".qrow")).to_have_count(11)
    expect(page.locator(".qrow .t1", has_text=re.compile(r"^DJ$"))).to_have_count(2)
    expect(page.locator(".queue-head")).to_contain_text("Playing from DJ · 9 songs, 8 up next")
    first = page.locator(".qrow", has=page.locator(".t1", has_text=re.compile(r"^DJ$"))).first
    expect(first.locator(".t2")).to_contain_text(WHY)
    expect(first.locator(".t3")).to_have_count(0)


def test_the_voice_is_told_the_reason_of_the_song_itself_and_not_the_set_it_is_in(voiced_page, voiced):
    page = voiced_page
    add_library(page, voiced)
    turn_on(page)
    play(page, "Glacier")
    wait_until(page, f"{PLAYER}.then((m) => m.player.get().playing && m.player.get().items.length >= 6)")
    page.evaluate(f"{VOICE}.then((m) => m.voice.set({{ every: 1 }}))")  # (a word before every song that is announced)
    bodies: list[dict] = []
    page.on("request", lambda r: bodies.append(r.post_data_json) if r.url.endswith("/api/voice/prepare") and r.method == "POST" else None)

    page.evaluate(
        f"""Promise.all([{PLAYER}, {VOICE}]).then(([p, v]) => {{ const s = p.player.get(); const item = s.items[s.order[s.pos + 2]];
            item.dj = {{ kind: 'new', why: 'From the album “X” (2 of 4): You played it 41 times', reason: 'You played it 41 times',
                set: {{ type: 'album', key: 'A | X', title: 'From the album “X”', n: 2, of: 4, why: 'You have played 3 of its 12 songs' }} }};
            v.announce([item]); }})"""
    )
    words(page, 1)

    assert [body["why"] for body in bodies] == ["You played it 41 times"], "the song's own reason, and not the name of the set it is in"


def test_nothing_is_said_until_the_voice_is_switched_on_on_this_device(voiced_page, voiced):
    page = voiced_page
    add_library(page, voiced)
    asked: list[str] = []
    page.on("request", lambda r: asked.append(r.url) if r.url.endswith("/api/voice/prepare") else None)
    wait_until(page, f"{VOICE}.then((m) => m.voice.get().available === true)")
    assert page.evaluate(f"{VOICE}.then((m) => m.voice.get().on)") is False
    start_dj(page)
    page.wait_for_timeout(2500)
    assert asked == [] and not any(r.get("voice") for r in queue(page)["rows"])


def test_a_voice_that_cannot_make_a_clip_says_so_once_and_the_music_goes_on(broken_page, broken):
    page = broken_page
    add_library(page, broken)
    turn_on(page)
    start_dj(page)
    toast = page.locator(".toast", has_text="The DJ's voice could not make a clip")
    expect(toast).to_contain_text("The voice program failed: espeak: cannot find the voice")
    expect(toast).to_contain_text("Settings, DJ voice, can try it.")
    page.wait_for_timeout(4500)  # (the second clip fails as well, and is not said again)
    expect(toast).to_have_count(1)
    assert not any(r.get("voice") for r in queue(page)["rows"]) and page.evaluate(f"{PLAYER}.then((m) => m.player.get().playing)") is True


def test_a_clip_is_said_right_before_its_song_and_the_song_follows_it(voiced_page, voiced):
    page = voiced_page
    add_library(page, voiced)
    turn_on(page)
    start_dj(page)
    words(page)
    rows = queue(page)["rows"]
    at = next(i for i, r in enumerate(rows) if r.get("voice"))
    clip, song = rows[at], rows[at + 1]
    page.evaluate(f"{PLAYER}.then((m) => m.jumpTo({at - 1}))")
    wait_until(page, f"{PLAYER}.then((m) => m.player.get().playing && m.current().id === {rows[at - 1]['id']})")
    with page.expect_response(lambda r: r.url.endswith(f"/api/voice/{clip['id']}/audio")) as sound:
        shown = page.evaluate(f"{PLAYER}.then((m) => {{ m.next(); const t = m.current(); return [t.kind, t.id]; }})")
    assert shown == ["voice", clip["id"]]
    assert sound.value.status in (200, 206) and sound.value.headers["content-type"] == "audio/wav"
    expect(page.locator(".playerbar .pb-text .t1")).to_have_text("DJ")
    expect(page.locator(".playerbar .pb-text .t2")).to_have_text(clip["text"])
    expect(page.locator(".playerbar .heart")).to_have_count(0)  # (nothing to favorite)
    wait_until(page, f"{PLAYER}.then((m) => m.player.get().playing && m.current().id === {song['id']} && m.current().kind !== 'voice')", LONG + 15)
    expect(page.locator(".playerbar .pb-text .t1")).to_have_text(song["title"])


def test_the_words_are_on_the_now_playing_page_while_they_are_said(voiced_page, voiced):
    page = voiced_page
    add_library(page, voiced)
    turn_on(page)
    start_dj(page)
    words(page)
    rows = queue(page)["rows"]
    at = next(i for i, r in enumerate(rows) if r.get("voice"))
    page.evaluate(f"{PLAYER}.then((m) => {{ m.jumpTo({at - 1}); }})")
    wait_until(page, f"{PLAYER}.then((m) => m.player.get().playing && m.current().id === {rows[at - 1]['id']})")
    page.evaluate(f"{PLAYER}.then((m) => m.next())")
    page.evaluate("location.hash = '#/now'")
    expect(page.locator(".np-meta h1")).to_have_text("DJ")
    expect(page.locator(".np-meta .np-said")).to_have_text(rows[at]["text"])
    expect(page.locator(".np-meta .np-why")).to_have_count(0)
    expect(page.locator(".np-meta a")).to_have_count(0)  # (no artist, no album: the DJ is not a song)
    expect(page.get_by_role("tab", name="Lyrics")).to_have_count(0)
    expect(page.get_by_role("tab", name="Up next")).to_be_visible()


def test_the_lock_screen_shows_the_dj_and_what_it_says_and_has_the_buttons_of_a_song(voiced_page, voiced):
    page = voiced_page
    add_library(page, voiced)
    turn_on(page)
    start_dj(page)
    words(page)
    rows = queue(page)["rows"]
    at = next(i for i, r in enumerate(rows) if r.get("voice"))
    page.evaluate(f"{PLAYER}.then((m) => m.jumpTo({at - 1}))")
    wait_until(page, f"{PLAYER}.then((m) => m.player.get().playing && m.current().id === {rows[at - 1]['id']})")
    pictures: list[str] = []
    page.on("request", lambda r: pictures.append(r.url) if "/api/art/" in r.url else None)
    page.evaluate(f"{PLAYER}.then((m) => m.next())")
    wait_until(page, "navigator.mediaSession.metadata && navigator.mediaSession.metadata.title === 'DJ'")
    page.wait_for_timeout(1500)
    assert pictures == [], "nothing is asked for as the picture of the DJ"
    assert page.evaluate("navigator.mediaSession.metadata.artist") == rows[at]["text"]
    assert page.evaluate("navigator.mediaSession.metadata.artwork.length") == 0, "the DJ has no picture, and does not borrow the song's"
    report = page.evaluate(f"{PLAYER}.then((m) => m.lockScreenReport())")
    assert report["kind"] == "voice" and {"play", "pause", "previoustrack", "nexttrack", "seekto"} <= set(report["actions"]) and not {"seekforward", "seekbackward"} & set(report["actions"])


def asked_for_songs(page) -> list[dict]:
    """What the page asks the DJ for, as the asks are made."""
    calls: list[dict] = []
    page.on("request", lambda r: calls.append(r.post_data_json) if r.url.endswith("/api/dj/next") and r.method == "POST" else None)
    return calls


def test_words_are_put_only_before_the_pick_of_the_dj_they_were_asked_for(voiced_page, voiced):
    page = voiced_page
    add_library(page, voiced)
    turn_on(page)
    play(page, "Glacier")
    wait_until(page, f"{PLAYER}.then((m) => m.player.get().playing && m.player.get().items.length >= 6)")
    page.evaluate(f"{VOICE}.then((m) => m.voice.set({{ every: 1 }}))")  # (a word before every song that is announced)
    # The same song, asked for as if the DJ had picked it, but not the pick that is in the queue (it came there some other way): its words are not put in.
    page.evaluate(
        f"""Promise.all([{PLAYER}, {VOICE}]).then(([p, v]) => {{ const s = p.player.get(); const waiting = s.items[s.order[s.pos + 2]];
            v.announce([{{ ...waiting, dj: {{ why: 'another pick', kind: 'new' }} }}]); }})"""
    )
    page.wait_for_timeout(5000)
    assert not any(r.get("voice") for r in queue(page)["rows"])
    # The pick that is in the queue is the one that gets its words, right before it.
    page.evaluate(f"""Promise.all([{PLAYER}, {VOICE}]).then(([p, v]) => {{ const s = p.player.get(); v.announce([s.items[s.order[s.pos + 2]]]); }})""")
    words(page, 1)
    rows = queue(page)
    voices = [i for i, r in enumerate(rows["rows"]) if r.get("voice")]
    assert voices == [rows["pos"] + 2] and rows["rows"][voices[0]]["before"] == rows["rows"][voices[0] + 1]["id"]


def test_the_songs_the_dj_adds_later_get_their_words_too(voiced_page, voiced):
    page = voiced_page
    add_library(page, voiced)
    turn_on(page)
    page.evaluate(f"{VOICE}.then((m) => m.voice.set({{ every: 2 }}))")
    play(page, "Glacier")
    wait_until(page, f"{PLAYER}.then((m) => m.player.get().playing && m.player.get().items.length >= 6)")
    page.evaluate(f"{PLAYER}.then((m) => m.playQueue(m.player.get().items.slice(0, 4), 0, {{ shuffle: false, source: 'DJ' }}))")
    page.evaluate("import('/static/js/dj.js').then((d) => d.carryOn())")  # (three songs are left: it adds what the small library has besides them)
    wait_until(page, f"{PLAYER}.then((m) => m.player.get().items.filter((t) => t.dj).length >= 4)", 20)
    words(page, 2)
    rows = queue(page)["rows"]
    voices = [i for i, r in enumerate(rows) if r.get("voice")]
    assert len(voices) >= 2 and all(i >= 5 for i in voices), "the words are before the songs that were added, every second one"
    assert all(rows[i]["before"] == rows[i + 1]["id"] and rows[i + 1]["why"] for i in voices)


def test_the_dj_asks_for_more_songs_by_the_songs_that_are_left_and_not_by_its_words(voiced_page, voiced):
    page = voiced_page
    add_library(page, voiced)
    assert api(page, "/voice/try", "POST")["ok"] is True
    calls = asked_for_songs(page)
    play(page, "Glacier")
    wait_until(page, f"{PLAYER}.then((m) => m.player.get().playing && m.player.get().items.length >= 6)")
    # Four songs, the first playing, with the DJ's words before two of them: three songs are left, and five things.
    page.evaluate(
        f"""{PLAYER}.then((m) => {{ const items = m.player.get().items.slice(0, 4); m.playQueue(items, 0, {{ shuffle: false, source: 'DJ' }});
            const s = m.player.get(); m.insertAfter([{{ kind: 'voice', id: 'try', text: 'x', before: s.items[s.order[1]].id }}], 0);
            const t = m.player.get(); m.insertAfter([{{ kind: 'voice', id: 'try', text: 'y', before: t.items[t.order[3]].id }}], 2); }})"""
    )
    assert [("voice" if r.get("voice") else "song") for r in queue(page)["rows"]] == ["song", "voice", "song", "voice", "song", "song"]
    assert calls == []
    page.evaluate("import('/static/js/dj.js').then((d) => d.carryOn())")
    for _ in range(60):
        if calls:
            break
        page.wait_for_timeout(100)
    assert len(calls) == 1 and len(calls[0]["queued"]) == 3, "three songs were left to play, whatever stood between them"


# ------------------------------------------------------------------------------------------- words that are not about the song that follows


def test_words_are_passed_over_when_the_song_that_follows_them_is_not_the_one_they_are_about(voiced_page, voiced):
    page = voiced_page
    add_library(page, voiced)
    assert api(page, "/voice/try", "POST")["ok"] is True
    play(page, "Glacier")
    wait_until(page, f"{PLAYER}.then((m) => m.player.get().playing && m.player.get().items.length >= 4)")
    a, b, c = song_queue(page)
    seen = audio_requests(page)
    put_words(page, before=c["id"], after_pos=queue(page)["pos"])  # (the words for the third song, with the second right after them)
    assert [("voice" if r.get("voice") else r["title"]) for r in queue(page)["rows"][queue(page)["pos"] : queue(page)["pos"] + 4]] == [a["title"], "voice", b["title"], c["title"]]
    page.evaluate(f"{PLAYER}.then((m) => m.next())")
    wait_until(page, f"{PLAYER}.then((m) => m.current().id === {b['id']} && m.current().kind !== 'voice')")
    page.wait_for_timeout(500)
    assert seen == [], "the sentence that is about another song is never said"


def test_two_lots_of_words_in_a_row_that_are_not_about_the_next_song_are_both_passed_over(voiced_page, voiced):
    page = voiced_page
    add_library(page, voiced)
    assert api(page, "/voice/try", "POST")["ok"] is True
    play(page, "Glacier")
    wait_until(page, f"{PLAYER}.then((m) => m.player.get().playing && m.player.get().items.length >= 5)")
    a, b, c = song_queue(page)
    seen = audio_requests(page)
    at = queue(page)["pos"]
    put_words(page, before=c["id"], after_pos=at)
    put_words(page, before=c["id"], after_pos=at)
    assert [("voice" if r.get("voice") else r["title"]) for r in queue(page)["rows"][at : at + 5]] == [a["title"], "voice", "voice", b["title"], c["title"]]
    page.evaluate(f"{PLAYER}.then((m) => m.next())")
    wait_until(page, f"{PLAYER}.then((m) => m.current().id === {b['id']} && m.current().kind !== 'voice')")
    page.wait_for_timeout(500)
    assert seen == []


def test_songs_put_in_the_queue_while_the_dj_speaks_go_after_the_song_it_is_speaking_of(voiced_page, voiced):
    page = voiced_page
    add_library(page, voiced)
    assert api(page, "/voice/try", "POST")["ok"] is True
    play(page, "Glacier")
    wait_until(page, f"{PLAYER}.then((m) => m.player.get().playing && m.player.get().items.length >= 6)")
    a, b, c = song_queue(page)
    at = queue(page)["pos"]
    put_words(page, before=b["id"], after_pos=at)
    last, next_to_last = queue(page)["rows"][-1], queue(page)["rows"][-2]
    page.evaluate(f"{PLAYER}.then((m) => m.jumpTo({at + 1}))")  # (the words are playing)
    wait_until(page, f"{PLAYER}.then((m) => m.current().kind === 'voice')")
    # What a guest of a Jam asks for ("insertAfter") and what "Play next" does ("addToQueue"): neither may come between the words and the song they are about.
    page.evaluate(f"{PLAYER}.then((m) => {{ const s = m.player.get(); m.insertAfter([s.items.find((t) => t.id === {last['id']})], s.pos); }})")
    page.evaluate(f"{PLAYER}.then((m) => {{ const s = m.player.get(); m.addToQueue([s.items.find((t) => t.id === {next_to_last['id']})], {{ next: true }}); }})")
    rows = queue(page)["rows"]
    assert rows[at + 1].get("voice") and rows[at + 2]["id"] == b["id"], "the words are still right before their song"
    assert {rows[at + 3]["id"], rows[at + 4]["id"]} == {last["id"], next_to_last["id"]} and rows[at + 5]["id"] == c["id"], "what was added comes after the song"


def test_words_asked_for_twice_are_put_in_once(voiced_page, voiced):
    page = voiced_page
    add_library(page, voiced)
    turn_on(page)
    play(page, "Glacier")
    wait_until(page, f"{PLAYER}.then((m) => m.player.get().playing && m.player.get().items.length >= 6)")
    page.evaluate(f"{VOICE}.then((m) => m.voice.set({{ every: 1 }}))")
    page.evaluate(f"""Promise.all([{PLAYER}, {VOICE}]).then(([p, v]) => {{ const s = p.player.get(); window.__song = s.items[s.order[s.pos + 2]]; v.announce([window.__song]); }})""")
    words(page, 1)
    page.evaluate(f"{VOICE}.then((v) => v.announce([window.__song]))")  # (the same song again, with its words already in the queue)
    page.wait_for_timeout(4500)
    assert sum(1 for r in queue(page)["rows"] if r.get("voice")) == 1


def test_a_jams_guests_are_told_of_the_song_the_dj_is_speaking_of_and_not_that_nothing_is_playing(voiced_page, voiced):
    page = voiced_page
    add_library(page, voiced)
    assert api(page, "/voice/try", "POST")["ok"] is True
    play(page, "Glacier")
    wait_until(page, f"{PLAYER}.then((m) => m.player.get().playing && m.player.get().items.length >= 6)")
    a, b, c = song_queue(page)
    at = queue(page)["pos"]
    now = "import('/static/js/jam.js').then((m) => m.nowPlaying())"
    assert page.evaluate(now)["track_id"] == a["id"]
    put_words(page, before=b["id"], after_pos=at)
    page.evaluate(f"{PLAYER}.then((m) => m.next())")
    wait_until(page, f"{PLAYER}.then((m) => m.current().kind === 'voice' && m.player.get().position > 0.8)")  # (the words have been going for a moment)
    told = page.evaluate(now)
    length = page.evaluate(f"{PLAYER}.then((m) => m.player.get().items.find((t) => t.id === {b['id']}).duration)")
    assert told["track_id"] == b["id"] and told["title"] == b["title"] and told["playing"] is True
    assert told["position"] == 0, "the song has not begun, whatever the words have got to"
    assert told["duration"] == length and abs(told["duration"] - LONG) > 1, "and it is the song's length, not the words'"
    assert told["upcoming"][0]["title"] == c["title"], "the song that is being introduced is not also the first of those that come after it"
    # Words that are about another song say nothing of any: no song is shown as playing (the host's phone is playing something that is not a song of the library's).
    page.evaluate(f"{PLAYER}.then((m) => m.removeFromQueue({at + 2}))")  # (the song the words are about is taken out)
    assert page.evaluate(now)["track_id"] is None
    # Words that are the last thing in the queue.
    page.evaluate(f"{PLAYER}.then((m) => {{ const s = m.player.get(); for (let i = s.order.length - 1; i > s.pos; i -= 1) m.removeFromQueue(i); }})")
    assert page.evaluate(now)["track_id"] is None


def test_words_are_said_when_the_song_that_follows_them_is_the_one_they_are_about(voiced_page, voiced):
    page = voiced_page
    add_library(page, voiced)
    assert api(page, "/voice/try", "POST")["ok"] is True
    play(page, "Glacier")
    wait_until(page, f"{PLAYER}.then((m) => m.player.get().playing && m.player.get().items.length >= 4)")
    a, b, _ = song_queue(page)
    put_words(page, before=b["id"], after_pos=queue(page)["pos"])
    kind = page.evaluate(f"{PLAYER}.then((m) => {{ m.next(); return m.current().kind; }})")
    assert kind == "voice"
    wait_until(page, f"{PLAYER}.then((m) => m.current().id === {b['id']} && m.current().kind !== 'voice' && m.player.get().playing)", LONG + 15)


def test_taking_the_song_out_of_the_queue_leaves_words_that_are_not_said(voiced_page, voiced):
    page = voiced_page
    add_library(page, voiced)
    assert api(page, "/voice/try", "POST")["ok"] is True
    play(page, "Glacier")
    wait_until(page, f"{PLAYER}.then((m) => m.player.get().playing && m.player.get().items.length >= 4)")
    a, b, c = song_queue(page)
    seen = audio_requests(page)
    at = queue(page)["pos"]
    put_words(page, before=b["id"], after_pos=at)
    page.evaluate(f"{PLAYER}.then((m) => m.removeFromQueue({at + 2}))")  # (the song the words are about)
    assert [("voice" if r.get("voice") else r["title"]) for r in queue(page)["rows"][at : at + 3]] == [a["title"], "voice", c["title"]]
    page.evaluate(f"{PLAYER}.then((m) => m.next())")
    wait_until(page, f"{PLAYER}.then((m) => m.current().id === {c['id']} && m.current().kind !== 'voice')")
    assert seen == []


def test_previous_goes_back_to_the_song_before_the_words_and_not_to_the_words(voiced_page, voiced):
    page = voiced_page
    add_library(page, voiced)
    assert api(page, "/voice/try", "POST")["ok"] is True
    play(page, "Glacier")
    wait_until(page, f"{PLAYER}.then((m) => m.player.get().playing && m.player.get().items.length >= 4)")
    a, b, _ = song_queue(page)
    at = queue(page)["pos"]
    put_words(page, before=b["id"], after_pos=at)
    page.evaluate(f"{PLAYER}.then((m) => m.jumpTo({at + 2}))")
    wait_until(page, f"{PLAYER}.then((m) => m.current().id === {b['id']} && m.player.get().playing)")
    page.evaluate(f"{PLAYER}.then((m) => {{ m.seek(0); m.previous(); }})")  # (a song that has played for more than three seconds is only started again by Previous)
    wait_until(page, f"{PLAYER}.then((m) => m.current().id === {a['id']} && m.current().kind !== 'voice')")


def test_the_queue_comes_back_after_a_reload_on_the_song_it_was_on_whatever_was_not_a_song_before_it(voiced_page, voiced):
    page = voiced_page
    add_library(page, voiced)
    assert api(page, "/voice/try", "POST")["ok"] is True
    play(page, "Glacier")
    wait_until(page, f"{PLAYER}.then((m) => m.player.get().playing && m.player.get().items.length >= 4)")
    a, b, c = song_queue(page)
    at = queue(page)["pos"]
    put_words(page, before=b["id"], after_pos=at)
    page.evaluate(f"{PLAYER}.then((m) => m.jumpTo({at + 2}))")
    wait_until(page, f"{PLAYER}.then((m) => m.current().id === {b['id']} && m.player.get().playing)")
    page.wait_for_timeout(1300)  # (the queue is written down a second after it changes, and when the page is left)
    page.reload()
    page.wait_for_selector("#main")
    wait_until(page, f"{PLAYER}.then((m) => m.current() && m.current().id === {b['id']})", 20)
    rows = queue(page)
    assert not any(r.get("voice") for r in rows["rows"]), "the words are not kept: they were about a moment"
    assert rows["rows"][rows["pos"]]["title"] == b["title"] and rows["rows"][rows["pos"] + 1]["title"] == c["title"]


# ------------------------------------------------------------------------------------------- Settings


def test_settings_says_the_voice_is_ready_and_a_try_makes_a_clip_and_plays_it(voiced_page, voiced):
    page = voiced_page
    page.evaluate("location.hash = '#/settings'")
    expect(page.get_by_role("heading", name="DJ voice")).to_be_visible()
    card = page.locator(".card-panel", has=page.get_by_role("heading", name="DJ voice"))
    expect(card.get_by_text("The voice program is installed")).to_be_visible()
    expect(card.locator(".diag.ok")).to_have_count(1)
    switch = card.get_by_label("Let the DJ speak on this device, before one song in 4")
    assert not switch.is_checked() and page.evaluate("localStorage.getItem('mtk.voice.v1')") in (None, '{"on":false}')
    switch.check()
    assert page.evaluate("JSON.parse(localStorage.getItem('mtk.voice.v1')).on") is True
    card.get_by_role("button", name="Try it now").click()
    result = card.locator(".voice-try")
    expect(result).to_contain_text("“Up next: Test Song, by Test Artist. You played it 3 times.”")
    expect(result).to_contain_text("the DJ’s own sentence: no model is set")
    expect(result).to_contain_text(re.compile(r"the voice \d+\.\d s for a clip of 6\.0 s"))
    audio = result.locator("audio")
    expect(audio).to_have_attribute("src", re.compile(r"^/api/voice/try/audio\?made="))
    wait_until(page, "document.querySelector('.voice-try audio').readyState >= 1")
    assert abs(page.evaluate("document.querySelector('.voice-try audio').duration") - LONG) < 0.5
    assert voiced.said.read_text(encoding="utf-8").splitlines()[-1] == "Up next: Test Song, by Test Artist. You played it 3 times."


def test_a_try_that_fails_says_what_the_program_said(broken_page, broken):
    page = broken_page
    page.evaluate("location.hash = '#/settings'")
    card = page.locator(".card-panel", has=page.get_by_role("heading", name="DJ voice"))
    card.get_by_role("button", name="Try it now").click()
    expect(card.get_by_role("alert")).to_have_text("The voice program failed: espeak: cannot find the voice")
    expect(card.locator("audio")).to_have_count(0)
    expect(card.get_by_role("button", name="Try it now")).to_be_enabled()


def test_a_server_with_no_voice_says_how_to_set_one_up_and_the_dj_asks_for_nothing(page, live):
    add_library(page, live)
    asked: list[str] = []
    page.on("request", lambda r: asked.append(r.url) if "/api/voice/" in r.url and "/status" not in r.url else None)
    page.evaluate("localStorage.setItem('mtk.voice.v1', JSON.stringify({ on: true }))")
    page.reload()
    page.wait_for_selector("#main")
    wait_until(page, f"{VOICE}.then((m) => m.voice.get().available === false)")
    page.evaluate("location.hash = '#/settings'")
    card = page.locator(".card-panel", has=page.get_by_role("heading", name="DJ voice"))
    expect(card).to_contain_text("This server has no voice yet.")
    expect(card.get_by_role("button", name="Try it now")).to_have_count(0)
    start_dj(page)
    page.wait_for_timeout(2500)
    assert asked == []


# ------------------------------------------------------------------------------------------- phones, and accessibility


def test_the_voice_pages_fit_a_phone(voiced_phone, voiced):
    page = voiced_phone
    add_library(page, voiced)
    turn_on(page)
    page.evaluate("location.hash = '#/settings'")
    card = page.locator(".card-panel", has=page.get_by_role("heading", name="DJ voice"))
    expect(card).to_be_visible()
    card.get_by_role("button", name="Try it now").click()
    expect(card.locator(".voice-try audio")).to_be_visible()
    assert overflow(page) <= 0
    start_dj(page)
    words(page)
    rows = queue(page)["rows"]
    at = next(i for i, r in enumerate(rows) if r.get("voice"))
    page.evaluate(f"{PLAYER}.then((m) => {{ m.jumpTo({at - 1}); }})")
    wait_until(page, f"{PLAYER}.then((m) => m.player.get().playing && m.current().id === {rows[at - 1]['id']})")
    page.evaluate(f"{PLAYER}.then((m) => m.next())")
    page.evaluate("location.hash = '#/now'")
    expect(page.locator(".np-meta h1")).to_have_text("DJ")
    assert overflow(page) <= 0
    page.get_by_role("tab", name="Up next").click()
    expect(page.locator(".qrow").first).to_be_visible()
    assert overflow(page) <= 0


@pytest.mark.parametrize("theme", ["light", "dark"])
def test_the_voice_screens_pass_axe_in_both_themes(browser, voiced, theme):
    """Settings with the voice card (before and after a try), Now Playing while the DJ speaks, and the queue with the words in it."""
    from tests.e2e.test_accessibility import CLEAR, violations  # (skips this test too when axe is not installed)

    pages = signed_in_page(browser, voiced)
    page = next(pages)
    page.emulate_media(reduced_motion="reduce")
    add_library(page, voiced)
    page.evaluate(f"import('/static/js/state.js').then((s) => s.setTheme('{theme}'))")
    turn_on(page)
    found: list[str] = []

    def look(where: str) -> None:
        page.evaluate(CLEAR)
        found.extend(f"{theme} {where}: {line}" for line in violations(page))

    page.evaluate("location.hash = '#/settings'")
    card = page.locator(".card-panel", has=page.get_by_role("heading", name="DJ voice"))
    expect(card).to_be_visible()
    look("Settings, the voice")
    card.get_by_role("button", name="Try it now").click()
    expect(card.locator(".voice-try audio")).to_be_visible()
    look("Settings, after a try")
    start_dj(page)
    words(page)
    rows = queue(page)["rows"]
    at = next(i for i, r in enumerate(rows) if r.get("voice"))
    page.evaluate(f"{PLAYER}.then((m) => {{ m.jumpTo({at - 1}); }})")
    wait_until(page, f"{PLAYER}.then((m) => m.player.get().playing && m.current().id === {rows[at - 1]['id']})")
    page.evaluate(f"{PLAYER}.then((m) => m.next())")
    page.evaluate("location.hash = '#/now'")
    expect(page.locator(".np-meta h1")).to_have_text("DJ")
    look("Now Playing, the DJ speaking")
    page.get_by_role("tab", name="Up next").click()
    expect(page.locator(".qrow").first).to_be_visible()
    look("the queue, with the words in it")
    assert not found, "\n".join(found)
    next(pages, None)

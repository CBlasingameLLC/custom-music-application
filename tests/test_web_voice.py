"""The DJ's voice over HTTP: whether there is one, a clip asked for ahead of time and found out about, its sound, and the try in Settings. What is said is read from the library, never taken from the page."""

from __future__ import annotations

import sys
import time
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from musictoolkit.config import Config
from musictoolkit.voice.words import Facts, sentence
from musictoolkit.web.app import create_app
from musictoolkit.web.routers.voice import NOT_SET_UP
from tests.conftest import ids_by_title, scan
from tests.fake_speak import command_line

FAKE = Path(__file__).parent / "fake_speak.py"


def make_web(tmp_path: Path, music_dir: Path, *, mode: str | None = "ok", token: str | None = None) -> SimpleNamespace:
    """An app over a library, with a voice (the stand-in for the voice program) unless `mode` is None."""
    config = Config()
    config.database.path = str(tmp_path / "data" / "library.db")
    config.logging.dir = str(tmp_path / "logs")
    config.library.roots = [str(music_dir)]
    if mode is not None:
        config.voice.speak_command = command_line(sys.executable, str(FAKE), "{out}", mode)
    app = create_app(db_path=Path(config.database.path), config_path=tmp_path / "config.toml", config=config, token=token)
    return SimpleNamespace(app=app, client=TestClient(app, raise_server_exceptions=False), ctx=app.state.ctx, config=config)


@pytest.fixture
def web(tmp_path: Path, music_dir: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("FAKE_SPEAK_LOG", str(tmp_path / "said.log"))
    made = make_web(tmp_path, music_dir)
    scan(made)
    yield made
    made.ctx.voice.close()


@pytest.fixture
def silent(tmp_path: Path, music_dir: Path):
    made = make_web(tmp_path, music_dir, mode=None)
    scan(made)
    return made


def said(tmp_path: Path) -> list[str]:
    log = tmp_path / "said.log"
    return log.read_text(encoding="utf-8").splitlines() if log.exists() else []


def made(web: SimpleNamespace, clip: str) -> dict:
    end = time.monotonic() + 15
    while time.monotonic() < end:
        answer = web.client.get(f"/api/voice/{clip}")
        assert answer.status_code == 200, answer.text
        if answer.json()["state"] != "pending":
            return answer.json()
        time.sleep(0.02)
    raise AssertionError("the clip was not made in time")


# ------------------------------------------------------------------------------------------------------------------------- a server that has no voice


def test_with_no_voice_the_status_says_so_and_why(silent) -> None:
    answer = silent.client.get("/api/voice/status")
    assert answer.status_code == 200 and answer.json() == {"configured": False, "reason": NOT_SET_UP}
    assert "speak_command" in NOT_SET_UP


@pytest.mark.parametrize("method,path,body", [
    ("POST", "/api/voice/prepare", {"track_id": 1}),
    ("POST", "/api/voice/try", None),
    ("GET", "/api/voice/" + "a" * 24, None),
    ("GET", "/api/voice/" + "a" * 24 + "/audio", None),
    ("GET", "/api/voice/try", None),
    ("GET", "/api/voice/try/audio", None),
])
def test_with_no_voice_everything_else_is_a_conflict_that_says_what_to_set_up(silent, method: str, path: str, body: dict | None) -> None:
    answer = silent.client.request(method, path, json=body)
    assert answer.status_code == 409 and answer.json()["detail"] == NOT_SET_UP


# ------------------------------------------------------------------------------------------------------------------------- a server that has one


def test_the_status_says_there_is_a_voice_and_whether_its_program_is_there(web) -> None:
    found = web.client.get("/api/voice/status").json()
    assert found["configured"] is True and found["every"] == 4 and found["model"] is False
    assert [(c["id"], c["ok"]) for c in found["checks"]] == [("speak", True)]


def test_a_clip_is_asked_for_by_the_song_and_the_words_are_the_librarys(web, tmp_path: Path) -> None:
    song = ids_by_title(web.client)["Glacier"]
    asked = web.client.post("/api/voice/prepare", json={"track_id": song, "why": "You played it 3 times in 2023", "title": "Something Else", "artist": "Somebody Else"})
    assert asked.status_code == 200 and asked.json()["state"] in ("pending", "ready")
    clip = asked.json()["id"]
    assert len(clip) == 24
    done = made(web, clip)
    words = sentence(Facts.of("Glacier", "Aurora Vale", "Northern Lights", "You played it 3 times in 2023"), song)  # (how it starts goes by the number of the song)
    assert done["state"] == "ready" and done["text"] == words and words.endswith(": Glacier, by Aurora Vale. You played it 3 times in 2023.")
    assert said(tmp_path) == [words], "what the page called the song is not what was said"


def test_the_same_song_with_the_same_reason_is_one_clip(web, tmp_path: Path) -> None:
    song = ids_by_title(web.client)["Glacier"]
    body = {"track_id": song, "why": "You played it 3 times"}
    first = web.client.post("/api/voice/prepare", json=body).json()["id"]
    made(web, first)
    second = web.client.post("/api/voice/prepare", json=body).json()
    assert second["id"] == first and second["state"] == "ready" and len(said(tmp_path)) == 1
    other = web.client.post("/api/voice/prepare", json={"track_id": song, "why": "You played it 4 times"}).json()["id"]
    assert other != first


def test_a_song_may_be_asked_for_with_no_reason(web) -> None:
    song = ids_by_title(web.client)["Drift"]
    clip = web.client.post("/api/voice/prepare", json={"track_id": song}).json()["id"]
    assert made(web, clip)["text"] == sentence(Facts.of("Drift", "Aurora Vale"), song)
    assert made(web, clip)["text"].endswith(": Drift, by Aurora Vale.")


def test_a_song_that_is_not_in_the_library_is_not_found(web) -> None:
    answer = web.client.post("/api/voice/prepare", json={"track_id": 999999})
    assert answer.status_code == 404 and answer.json()["detail"] == "That song is not in the library"


@pytest.mark.parametrize("body", [{}, {"track_id": "x"}, {"track_id": None}, {"track_id": 1, "why": "x" * 241}, {"track_id": 1, "why": 5}])
def test_a_question_that_is_not_one_is_refused(web, body: dict) -> None:
    assert web.client.post("/api/voice/prepare", json=body).status_code == 422


def test_a_reason_of_the_longest_length_is_taken(web) -> None:
    song = ids_by_title(web.client)["Glacier"]
    assert web.client.post("/api/voice/prepare", json={"track_id": song, "why": "x" * 240}).status_code == 200


def test_the_sound_of_a_clip_is_a_wav_file_that_answers_a_range(web) -> None:
    song = ids_by_title(web.client)["Glacier"]
    clip = web.client.post("/api/voice/prepare", json={"track_id": song, "why": "You played it 3 times"}).json()["id"]
    made(web, clip)
    whole = web.client.get(f"/api/voice/{clip}/audio")
    assert whole.status_code == 200 and whole.headers["content-type"] == "audio/wav" and whole.content[:4] == b"RIFF" and whole.content[8:12] == b"WAVE"
    assert whole.headers["cache-control"] == "private, max-age=86400" and whole.headers.get("accept-ranges") == "bytes"
    part = web.client.get(f"/api/voice/{clip}/audio", headers={"Range": "bytes=0-99"})
    assert part.status_code == 206 and part.content == whole.content[:100] and part.headers["content-range"] == f"bytes 0-99/{len(whole.content)}"


def test_the_sound_of_a_clip_that_is_not_ready_is_not_found(web) -> None:
    answer = web.client.get("/api/voice/" + "0" * 24 + "/audio")
    assert answer.status_code == 404 and answer.json()["detail"] == "That clip is not ready"
    assert web.client.get("/api/voice/" + "0" * 24).status_code == 404


def test_the_number_of_a_clip_is_exactly_twenty_four_small_hex_digits() -> None:
    from musictoolkit.web.routers.voice import CLIP_ID

    for good in ("0" * 24, "abcdef0123456789abcdef01", "f" * 24):
        assert CLIP_ID.fullmatch(good), good
    for bad in ("0" * 23, "0" * 25, "A" * 24, "g" * 24, "0" * 24 + "\n", "\n" + "0" * 24, "0" * 24 + "zz", "zz" + "0" * 24, " " + "0" * 24, "../" + "0" * 21, "..\\" + "0" * 22, "", "0" * 12 + "-" + "0" * 11):
        assert CLIP_ID.fullmatch(bad) is None, repr(bad)


def test_a_number_that_is_not_a_clips_is_never_looked_for(web, monkeypatch: pytest.MonkeyPatch) -> None:
    looked: list[str] = []
    monkeypatch.setattr(web.ctx.voice, "info", lambda clip: looked.append(clip))
    monkeypatch.setattr(web.ctx.voice, "path", lambda clip: looked.append(clip))
    for clip in ("zz", "A" * 24, "0" * 25, "0" * 24 + "zz"):
        assert web.client.get(f"/api/voice/{clip}").status_code == 404
        assert web.client.get(f"/api/voice/{clip}/audio").status_code == 404
    assert looked == []
    web.client.get("/api/voice/try")
    web.client.get("/api/voice/try/audio")
    web.client.get("/api/voice/" + "a" * 24)
    assert looked == ["try", "try", "a" * 24]


@pytest.mark.parametrize("clip", ["../../etc/passwd", "ABCDEF" * 4, "g" * 24, "a" * 23, "a" * 25, "try2", "TRY", "x"])
def test_a_clip_is_found_by_its_number_only(web, clip: str) -> None:
    assert web.client.get(f"/api/voice/{clip}").status_code == 404
    assert web.client.get(f"/api/voice/{clip}/audio").status_code == 404


def test_a_clip_that_failed_says_why(tmp_path: Path, music_dir: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FAKE_SPEAK_LOG", str(tmp_path / "said.log"))
    broken = make_web(tmp_path, music_dir, mode="fail")
    try:
        scan(broken)
        song = ids_by_title(broken.client)["Glacier"]
        clip = broken.client.post("/api/voice/prepare", json={"track_id": song}).json()["id"]
        done = made(broken, clip)
        assert done == {"id": clip, "state": "failed", "error": "The voice program failed: espeak: cannot find the voice"}
        assert broken.client.get(f"/api/voice/{clip}/audio").status_code == 404
    finally:
        broken.ctx.voice.close()


# ------------------------------------------------------------------------------------------------------------------------- Settings, Try it now


def test_a_try_makes_a_clip_and_says_how_long_each_part_took(web, tmp_path: Path) -> None:
    done = web.client.post("/api/voice/try")
    assert done.status_code == 200
    body = done.json()
    assert body["ok"] is True and body["id"] == "try" and body["text"] == "Up next: Test Song, by Test Artist. You played it 3 times."
    assert body["used_model"] is False and body["model"] == "no model is set" and body["took"]["model"] is None and body["took"]["voice"] > 0
    assert said(tmp_path) == [body["text"]]
    sound = web.client.get("/api/voice/try/audio")
    assert sound.status_code == 200 and sound.headers["content-type"] == "audio/wav" and sound.content[:4] == b"RIFF"
    assert web.client.get("/api/voice/try").json()["state"] == "ready"


def test_a_try_that_fails_is_an_answer_that_says_why_and_not_an_error(tmp_path: Path, music_dir: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FAKE_SPEAK_LOG", str(tmp_path / "said.log"))
    broken = make_web(tmp_path, music_dir, mode="fail")
    try:
        answer = broken.client.post("/api/voice/try")
        assert answer.status_code == 200 and answer.json() == {"ok": False, "error": "The voice program failed: espeak: cannot find the voice"}
        assert broken.client.get("/api/voice/try/audio").status_code == 404
    finally:
        broken.ctx.voice.close()


def test_a_try_while_another_is_being_made_says_so(web) -> None:
    held = web.ctx.voice._trying.acquire()
    assert held
    try:
        answer = web.client.post("/api/voice/try")
        assert answer.status_code == 200 and answer.json() == {"ok": False, "error": "Somebody is trying it right now: wait a moment and try again"}
    finally:
        web.ctx.voice._trying.release()


# ------------------------------------------------------------------------------------------------------------------------- who may


def test_nothing_of_the_voice_is_open_to_somebody_who_has_not_signed_in(tmp_path: Path, music_dir: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FAKE_SPEAK_LOG", str(tmp_path / "said.log"))
    guarded = make_web(tmp_path, music_dir, token="secret-token")
    try:
        for method, path in (("GET", "/api/voice/status"), ("POST", "/api/voice/prepare"), ("POST", "/api/voice/try"), ("GET", "/api/voice/try"), ("GET", "/api/voice/try/audio")):
            answer = guarded.client.request(method, path, json={"track_id": 1} if method == "POST" else None)
            assert answer.status_code == 401, (method, path, answer.status_code)
        signed = guarded.client.get("/api/voice/status", headers={"x-mtk-token": "secret-token"})
        assert signed.status_code == 200 and signed.json()["configured"] is True
    finally:
        guarded.ctx.voice.close()

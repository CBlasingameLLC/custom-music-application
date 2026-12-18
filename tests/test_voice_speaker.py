"""Making the sound: a sentence is turned into a clip by a program the owner of the server names, in the background and one at a time, kept by what it says and who says it, and never holding up the music."""

from __future__ import annotations

import os
import subprocess
import sys
import threading
import time
import urllib.error
from pathlib import Path
from types import SimpleNamespace

import pytest

from musictoolkit.voice import speaker as speaker_module
from musictoolkit.voice.settings import Settings
from musictoolkit.voice.speaker import MIN_BYTES, NICE, RETRY_AFTER, Speaker, VoiceError
from musictoolkit.voice.words import Facts, sentence
from tests.fake_model import ModelServer

FAKE = Path(__file__).parent / "fake_speak.py"
GLACIER = Facts.of("Glacier", "Aurora Vale", "Northern Lights", "You played it 41 times in 2023")


def settings(mode: str = "ok", *, url: str = "", name: str = "", speak_timeout: float = 30.0, cache_mb: int = 64, model_timeout: float = 5.0, speak: tuple[str, ...] | None = None, every: int = 4) -> Settings:
    return Settings(speak if speak is not None else (sys.executable, str(FAKE), "{out}", mode), url, name, model_timeout, speak_timeout, every, cache_mb)


def until(done, seconds: float = 15.0):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        found = done()
        if found:
            return found
        time.sleep(0.02)
    raise AssertionError("it did not come about in time")


@pytest.fixture
def said(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """The file that the stand-in for the voice program adds each sentence it is given to."""
    log = tmp_path / "said.log"
    monkeypatch.setenv("FAKE_SPEAK_LOG", str(log))
    return log


def lines(log: Path) -> list[str]:
    return log.read_text(encoding="utf-8").splitlines() if log.exists() else []


@pytest.fixture
def make(tmp_path: Path):
    made: list[Speaker] = []

    def build(conf: Settings | None = None, **options) -> Speaker:
        made.append(Speaker(conf or settings(), tmp_path / "voice", **options))
        return made[-1]

    yield build
    for each in made:
        each.close()


def ready(voice: Speaker, clip: str) -> dict:
    return until(lambda: (voice.info(clip) or {}).get("state") == "ready" and voice.info(clip))


# ------------------------------------------------------------------------------------------------------------------------- asking, and a clip made


def test_a_clip_is_asked_for_and_made_in_the_background_and_kept(make, said: Path) -> None:
    voice = make()
    asked = voice.prepare(GLACIER, seed=3)
    assert asked["id"] == voice.clip_id(GLACIER, 3) and asked["state"] in ("pending", "ready")
    done = ready(voice, asked["id"])
    assert done["text"] == "Here comes: Glacier, by Aurora Vale. You played it 41 times in 2023." == sentence(GLACIER, 3)
    assert done["seconds"] == 0.5, "(what the stand-in for the voice program writes: half a second at the least)"
    wav = voice.path(asked["id"])
    assert wav is not None and wav.read_bytes()[:4] == b"RIFF" and wav.read_bytes()[8:12] == b"WAVE" and wav.stat().st_size >= MIN_BYTES
    assert lines(said) == ["Here comes: Glacier, by Aurora Vale. You played it 41 times in 2023."]
    assert not list(voice.dir.glob("*.part.wav")), "no half-made file is left"


def test_asking_returns_at_once_and_says_pending_until_it_is_made(make) -> None:
    release = threading.Event()
    calls: list[list[str]] = []

    def blocked(argv, **kwargs):
        calls.append(argv)
        release.wait(10)
        Path(argv[-1] if argv[-1].endswith(".wav") else next(a for a in argv if a.endswith(".part.wav"))).write_bytes(b"RIFF\0\0\0\0WAVE" + bytes(2000))
        return SimpleNamespace(returncode=0, stderr=b"")

    voice = make(run=blocked)
    began = time.monotonic()
    first = voice.prepare(GLACIER, seed=1)
    assert time.monotonic() - began < 1 and first["state"] == "pending"
    until(lambda: calls)
    again = voice.prepare(GLACIER, seed=1)
    assert again == {"id": first["id"], "state": "pending"} and len(calls) == 1, "asking for what is being made asks for nothing"
    assert voice.path(first["id"]) is None
    release.set()
    assert ready(voice, first["id"])["state"] == "ready" and len(calls) == 1
    until(lambda: voice._wake.empty() and not voice._jobs)  # (nothing is left over: no second go at the same clip, and no failure of it)


def test_a_clip_that_is_made_is_not_made_again_and_is_found_again_after_a_restart(make, said: Path) -> None:
    voice = make()
    clip = voice.prepare(GLACIER, seed=0)["id"]
    ready(voice, clip)
    assert voice.prepare(GLACIER, seed=0)["state"] == "ready"
    assert len(lines(said)) == 1
    other = Speaker(settings(), voice.dir)  # (the server was started again: what is on disk is the same voice)
    assert other.info(clip)["state"] == "ready" and other.prepare(GLACIER, seed=0)["state"] == "ready" and len(lines(said)) == 1
    other.close()


def test_nobody_asked_and_nothing_on_disk_is_nothing(make) -> None:
    voice = make()
    assert voice.info("0" * 24) is None and voice.path("0" * 24) is None


def test_a_note_that_cannot_be_read_still_lets_the_clip_be_heard(make) -> None:
    voice = make()
    voice.dir.mkdir(parents=True)
    (voice.dir / "abc.wav").write_bytes(b"RIFF\0\0\0\0WAVE" + bytes(2000))
    (voice.dir / "abc.json").write_text("{not json", encoding="utf-8")
    assert voice.info("abc") == {"id": "abc", "state": "ready", "text": "", "seconds": None}
    assert voice.path("abc") is not None


def test_a_clip_with_no_note_is_not_ready(make) -> None:
    voice = make()
    voice.dir.mkdir(parents=True)
    (voice.dir / "abc.wav").write_bytes(b"RIFF\0\0\0\0WAVE" + bytes(2000))
    assert voice.info("abc") is None and voice.path("abc") is None, "the note is written last: a clip without one was cut short"


def test_the_words_are_said_as_they_are_written_with_letters_that_are_not_ascii(make, said: Path) -> None:
    voice = make()
    clip = voice.prepare(Facts.of("Hunter", "Björk", "Homogenic", ""), seed=0)["id"]
    assert ready(voice, clip)["text"] == "Up next: Hunter, by Björk."
    assert lines(said) == ["Up next: Hunter, by Björk."]


# ------------------------------------------------------------------------------------------------------------------------- what a clip is called


def test_a_clip_is_called_by_what_it_says_and_who_says_it() -> None:
    voice = Speaker(settings(), Path("/nowhere"))
    base = voice.clip_id(GLACIER, 1)
    assert base == voice.clip_id(GLACIER, 1) and len(base) == 24 and all(c in "0123456789abcdef" for c in base)
    assert len({base, voice.clip_id(GLACIER, 2), voice.clip_id(Facts.of("Glacier", "Aurora Vale", "Northern Lights", "You played it 42 times"), 1), voice.clip_id(Facts.of("Glacier", "Aurora Vale"), 1),
                voice.clip_id(Facts.of("Glacier", "Other"), 1), voice.clip_id(Facts.of("Other", "Aurora Vale", "Northern Lights", "You played it 41 times in 2023"), 1),
                voice.clip_id(Facts.of("Glacier", "Aurora Vale", "Else", "You played it 41 times in 2023"), 1)}) == 7


def test_a_song_whose_title_has_a_bar_in_it_is_not_taken_for_another_with_the_bar_in_its_artist() -> None:
    voice = Speaker(settings(), Path("/nowhere"))
    assert voice.clip_id(Facts.of("a|b", "c"), 0) != voice.clip_id(Facts.of("a", "b|c"), 0)
    assert voice.clip_id(Facts.of("a", "", "b", ""), 0) != voice.clip_id(Facts.of("a", "b", "", ""), 0)


def test_another_voice_or_another_model_makes_another_clip_of_the_same_words() -> None:
    one = Speaker(settings(), Path("/nowhere"))
    assert one.clip_id(GLACIER, 0) != Speaker(settings(speak=("other", "{out}")), Path("/nowhere")).clip_id(GLACIER, 0)
    assert one.clip_id(GLACIER, 0) != Speaker(settings(url="http://127.0.0.1:1/x"), Path("/nowhere")).clip_id(GLACIER, 0)
    assert one.clip_id(GLACIER, 0) != Speaker(settings(name="qwen"), Path("/nowhere")).clip_id(GLACIER, 0)
    assert one.clip_id(GLACIER, 0) == Speaker(settings(speak_timeout=99, cache_mb=1), Path("/nowhere")).clip_id(GLACIER, 0), "how long it may take, and how much room it has, do not change the sound"


# ------------------------------------------------------------------------------------------------------------------------- the program is run the way it should be


def test_the_program_is_run_at_a_low_priority_with_the_sentence_on_its_input_and_the_file_to_write(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    seen: dict = {}

    def run(argv, **kwargs):
        seen.update(argv=argv, kwargs=kwargs)
        Path(argv[-1]).write_bytes(b"RIFF\0\0\0\0WAVE" + bytes(2000))
        return SimpleNamespace(returncode=0, stderr=b"")

    monkeypatch.setattr(speaker_module, "WINDOWS", False)
    monkeypatch.setattr(speaker_module.shutil, "which", lambda name: f"/usr/bin/{name}" if name in ("nice", "piper") else None)
    voice = Speaker(settings(speak=("piper", "--model", "/m/en.onnx", "--output_file", "{out}"), speak_timeout=44), tmp_path, run=run)
    made = voice.make_now(GLACIER, 0, "abc")
    part = str(tmp_path / "abc.part.wav")
    assert seen["argv"] == ["nice", "-n", NICE, "piper", "--model", "/m/en.onnx", "--output_file", part] and NICE == "10"
    assert seen["kwargs"]["input"] == sentence(GLACIER, 0).encode("utf-8")
    assert seen["kwargs"]["timeout"] == 44 and seen["kwargs"]["check"] is False and seen["kwargs"]["capture_output"] is True
    assert "creationflags" not in seen["kwargs"], "(a Windows thing)"
    assert made["ok"] is True and made["id"] == "abc" and made["bytes"] == 12 + 2000 and (tmp_path / "abc.wav").is_file() and not (tmp_path / "abc.part.wav").exists()


def test_on_windows_the_program_has_a_low_priority_and_no_window_and_nice_is_not_used(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    seen: dict = {}

    def run(argv, **kwargs):
        seen.update(argv=argv, kwargs=kwargs)
        Path(argv[-1]).write_bytes(b"RIFF\0\0\0\0WAVE" + bytes(2000))
        return SimpleNamespace(returncode=0, stderr=b"")

    monkeypatch.setattr(speaker_module, "WINDOWS", True)
    monkeypatch.setattr(speaker_module, "NO_WINDOW", 0x08000000)
    monkeypatch.setattr(speaker_module, "BELOW_NORMAL", 0x00004000)
    monkeypatch.setattr(speaker_module.shutil, "which", lambda name: f"C:/Git/usr/bin/{name}.exe" if name in ("nice", "piper") else None)  # (Git for Windows has put a `nice` on the path)
    Speaker(settings(speak=("piper", "{out}")), tmp_path, run=run).make_now(GLACIER, 0, "abc")
    assert seen["argv"] == ["piper", str(tmp_path / "abc.part.wav")], "nice would start the program as a child and leave it running when it is stopped"
    assert seen["kwargs"]["creationflags"] == 0x08004000


def test_without_nice_the_program_is_run_as_it_is(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    seen: dict = {}

    def run(argv, **kwargs):
        seen["argv"] = argv
        Path(argv[-1]).write_bytes(b"RIFF\0\0\0\0WAVE" + bytes(2000))
        return SimpleNamespace(returncode=0, stderr=b"")

    monkeypatch.setattr(speaker_module, "WINDOWS", False)
    monkeypatch.setattr(speaker_module.shutil, "which", lambda name: "/usr/bin/piper" if name == "piper" else None)
    Speaker(settings(speak=("piper", "{out}")), tmp_path, run=run).make_now(GLACIER, 0, "abc")
    assert seen["argv"] == ["piper", str(tmp_path / "abc.part.wav")]


def test_the_file_may_be_part_of_an_argument(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    seen: dict = {}

    def run(argv, **kwargs):
        seen["argv"] = argv
        Path(argv[-1].split("=", 1)[1]).write_bytes(b"RIFF\0\0\0\0WAVE" + bytes(2000))
        return SimpleNamespace(returncode=0, stderr=b"")

    monkeypatch.setattr(speaker_module.shutil, "which", lambda name: "/usr/bin/speak" if name == "speak" else None)
    Speaker(settings(speak=("speak", "--out={out}")), tmp_path, run=run).make_now(GLACIER, 0, "abc")
    assert seen["argv"] == ["speak", f"--out={tmp_path / 'abc.part.wav'}"]


# ------------------------------------------------------------------------------------------------------------------------- when it goes wrong


def test_a_program_that_fails_says_why_in_the_first_line_it_wrote(make) -> None:
    voice = make(settings("fail"))
    with pytest.raises(VoiceError, match=r"^The voice program failed: espeak: cannot find the voice$"):
        voice.make_now(GLACIER, 0)
    assert not list(voice.dir.glob("*.wav")), "nothing is left of it"


def test_a_program_that_fails_and_says_nothing_is_told_by_the_number_it_exited_with(make) -> None:
    voice = make(settings(speak=(sys.executable, "-c", "import sys; sys.exit(3)", "{out}")))
    with pytest.raises(VoiceError, match=r"^The voice program failed \(it exited with 3\)$"):
        voice.make_now(GLACIER, 0)


@pytest.mark.parametrize("header", [b"RIFF\0\0\0\0AVI " + bytes(2000), b"RIFX\0\0\0\0WAVE" + bytes(2000), b"RIFF\0\0\0\0WAVE" + bytes(MIN_BYTES - 13), b"RIFF\0\0\0"])
def test_a_file_that_is_not_a_wav_file_with_something_in_it_is_refused(tmp_path: Path, header: bytes) -> None:
    def writes(argv, **kwargs):
        Path(argv[-1]).write_bytes(header)
        return SimpleNamespace(returncode=0, stderr=b"")

    voice = Speaker(settings(speak=(sys.executable, "{out}")), tmp_path, run=writes)  # (the file to write is the last thing on the line)
    with pytest.raises(VoiceError, match="did not write a WAV file with speech in it"):
        voice.make_now(GLACIER, 0, "abc")
    assert not list(tmp_path.glob("*.wav"))


def test_a_wav_file_of_the_least_size_is_taken(tmp_path: Path) -> None:
    def writes(argv, **kwargs):
        Path(argv[-1]).write_bytes(b"RIFF\0\0\0\0WAVE" + bytes(MIN_BYTES - 12))
        return SimpleNamespace(returncode=0, stderr=b"")

    assert Speaker(settings(speak=(sys.executable, "{out}")), tmp_path, run=writes).make_now(GLACIER, 0, "abc")["bytes"] == MIN_BYTES == 1024


@pytest.mark.parametrize("mode", ["empty", "junk", "silent"])
def test_a_program_that_does_not_write_a_sound_is_told_so_and_leaves_nothing(make, mode: str) -> None:
    voice = make(settings(mode))
    with pytest.raises(VoiceError, match=r"^The voice program did not write a WAV file with speech in it \(to \{out\}, which is the file it has to write\)$"):
        voice.make_now(GLACIER, 0)
    assert not list(voice.dir.glob("*.wav"))


def test_a_program_that_takes_too_long_is_stopped(make) -> None:
    voice = make(settings("slow", speak_timeout=0.5))
    began = time.monotonic()
    with pytest.raises(VoiceError, match=r"^The voice program took more than 0\.5 seconds$"):
        voice.make_now(GLACIER, 0)
    assert time.monotonic() - began < 20 and not list(voice.dir.glob("*.wav"))


@pytest.mark.parametrize("program", ["/no/such/program", "no-such-voice-program"])
def test_a_program_that_is_not_there_is_named(make, program: str) -> None:
    voice = make(settings(speak=(program, "{out}")))
    with pytest.raises(VoiceError) as error:
        voice.make_now(GLACIER, 0)
    assert str(error.value) == f"The voice program was not found: {program}"


def test_a_program_that_cannot_be_started_says_what_the_system_said(make) -> None:
    def refusing(argv, **kwargs):
        raise PermissionError(13, "Permission denied")

    voice = make(settings(), run=refusing)
    with pytest.raises(VoiceError, match=r"^The voice program could not be started: \[Errno 13\] Permission denied$"):
        voice.make_now(GLACIER, 0)


def test_a_program_that_is_there_but_may_not_be_run_is_not_said_to_be_missing(make, tmp_path: Path) -> None:
    program = tmp_path / "speak.sh"
    program.write_text("#!/bin/sh\n", encoding="utf-8")
    program.chmod(0o644)  # (a file that is there, and cannot be run)

    def refusing(argv, **kwargs):
        raise PermissionError(13, "Permission denied")

    voice = make(settings(speak=(str(program), "{out}")), run=refusing)
    with pytest.raises(VoiceError, match=r"^The voice program could not be started: \[Errno 13\] Permission denied$"):
        voice.make_now(GLACIER, 0)
    assert voice.status()["checks"][0]["ok"] is True, "it is there: that it cannot be run is for the first clip to say"


def test_what_a_program_wrote_before_it_failed_or_took_too_long_is_not_kept(tmp_path: Path) -> None:
    def fails(argv, **kwargs):
        Path(next(a for a in argv if a.endswith(".part.wav"))).write_bytes(b"RIFF\0\0\0\0WAVE" + bytes(100))
        return SimpleNamespace(returncode=1, stderr=b"it broke\nmore")

    def too_slow(argv, **kwargs):
        Path(next(a for a in argv if a.endswith(".part.wav"))).write_bytes(b"RIFF\0\0\0\0WAVE" + bytes(100))
        raise subprocess.TimeoutExpired(argv, 1)

    for run, said in ((fails, "The voice program failed: it broke"), (too_slow, "The voice program took more than 30 seconds")):
        voice = Speaker(settings(), tmp_path / run.__name__, run=run)
        with pytest.raises(VoiceError) as error:
            voice.make_now(GLACIER, 0, "abc")
        assert str(error.value) == said
        assert not list((tmp_path / run.__name__).glob("*")), "nothing of a clip that was not made is left"


def test_a_program_that_fails_with_no_error_output_at_all_is_told_by_its_number(tmp_path: Path) -> None:
    for stderr in (None, b"", b"\n  \n"):
        voice = Speaker(settings(), tmp_path / "x", run=lambda argv, **kwargs: SimpleNamespace(returncode=2, stderr=stderr))
        with pytest.raises(VoiceError, match=r"^The voice program failed \(it exited with 2\)$"):
            voice.make_now(GLACIER, 0, "abc")


def test_a_program_that_has_gone_between_the_check_and_the_run_is_named_too(make) -> None:
    def vanished(argv, **kwargs):
        raise FileNotFoundError(2, "No such file")

    voice = make(settings(), run=vanished)
    with pytest.raises(VoiceError, match=r"^The voice program was not found: "):
        voice.make_now(GLACIER, 0)


def test_a_clip_that_could_not_be_made_says_so_and_is_not_tried_again_at_once_but_is_after_a_while(make, said: Path) -> None:
    now = [100.0]
    voice = make(settings("fail"), clock=lambda: now[0])
    clip = voice.prepare(GLACIER, seed=0)["id"]
    failed = until(lambda: (voice.info(clip) or {}).get("state") == "failed" and voice.info(clip))
    assert failed == {"id": clip, "state": "failed", "error": "The voice program failed: espeak: cannot find the voice"}
    assert len(lines(said)) == 1
    now[0] += RETRY_AFTER - 1
    assert voice.prepare(GLACIER, seed=0)["state"] == "failed" and len(lines(said)) == 1, "a minute has not gone by"
    now[0] += 1
    voice.prepare(GLACIER, seed=0)
    until(lambda: len(lines(said)) == 2)
    assert RETRY_AFTER == 60, "a minute, to the second"


def test_the_worker_does_not_keep_the_program_from_ending(make) -> None:
    voice = make()
    ready(voice, voice.prepare(GLACIER, seed=0)["id"])
    assert voice._thread is not None and voice._thread.daemon is True and voice._thread.name == "voice"


def test_a_clip_that_is_being_made_is_not_forgotten_however_long_it_takes(make) -> None:
    release = threading.Event()
    calls: list[list[str]] = []

    def slow(argv, **kwargs):
        calls.append(argv)
        release.wait(10)
        Path(next(a for a in argv if a.endswith(".part.wav"))).write_bytes(b"RIFF\0\0\0\0WAVE" + bytes(2000))
        return SimpleNamespace(returncode=0, stderr=b"")

    now = [100.0]
    voice = make(settings(), run=slow, clock=lambda: now[0])
    first = voice.prepare(GLACIER, seed=0)["id"]
    until(lambda: calls)
    now[0] += 10 * RETRY_AFTER
    voice.prepare(Facts.of("Hunter", "Björk"), seed=0)
    assert first in voice._jobs and voice.info(first) == {"id": first, "state": "pending"}
    release.set()
    assert ready(voice, first)["state"] == "ready"


def test_a_note_without_its_sound_is_not_a_clip(make) -> None:
    voice = make()
    voice.dir.mkdir(parents=True)
    (voice.dir / "abc.json").write_text('{"text": "Up next."}', encoding="utf-8")
    assert voice.info("abc") is None and voice.path("abc") is None


def test_a_failure_is_forgotten_once_the_minute_in_which_it_is_not_tried_again_is_over(make) -> None:
    now = [100.0]
    voice = make(settings("fail"), clock=lambda: now[0])
    first = voice.prepare(GLACIER, seed=0)["id"]
    until(lambda: (voice.info(first) or {}).get("state") == "failed")
    now[0] += RETRY_AFTER - 1
    voice.prepare(Facts.of("Hunter", "Björk"), seed=0)  # (another clip is asked for: nothing is forgotten yet)
    assert first in voice._jobs
    until(lambda: all(job["state"] == "failed" for job in voice._jobs.values()) and len(voice._jobs) == 2)
    now[0] += 2
    voice.prepare(Facts.of("Drift", "Aurora Vale"), seed=0)  # (the first failure is now a minute old; the second, two seconds)
    until(lambda: all(job["state"] == "failed" for job in voice._jobs.values()) and len(voice._jobs) == 2)
    assert first not in voice._jobs and voice.info(first) is None


def test_a_clip_that_goes_wrong_in_a_way_nobody_thought_of_does_not_stop_the_next_one(make, monkeypatch: pytest.MonkeyPatch) -> None:
    voice = make()
    real = voice.make_now
    count = {"n": 0}

    def sometimes(facts, seed, clip=None):
        count["n"] += 1
        if count["n"] == 1:
            raise RuntimeError("a bug")
        return real(facts, seed, clip)

    monkeypatch.setattr(voice, "make_now", sometimes)
    first = voice.prepare(GLACIER, seed=0)["id"]
    until(lambda: (voice.info(first) or {}).get("state") == "failed")
    assert voice.info(first) == {"id": first, "state": "failed", "error": "Something went wrong making it"}
    second = voice.prepare(Facts.of("Hunter", "Björk"), seed=0)["id"]
    assert ready(voice, second)["state"] == "ready"


def test_clips_are_made_one_at_a_time_in_the_order_they_were_asked_for(make, said: Path) -> None:
    voice = make()
    clips = [voice.prepare(Facts.of(f"Song {n}", "Artist"), seed=n)["id"] for n in range(4)]
    for clip in clips:
        ready(voice, clip)
    assert [line.split(":")[1].split(",")[0].strip() for line in lines(said)] == ["Song 0", "Song 1", "Song 2", "Song 3"]


# ------------------------------------------------------------------------------------------------------------------------- the model's say


def test_what_the_model_says_is_said_when_it_may_be_and_the_djs_own_sentence_when_it_may_not(make, said: Path) -> None:
    good = ModelServer(["Glacier by Aurora Vale is next, and you have played it 41 times."])
    try:
        voice = make(settings(url=good.url, name="qwen"))
        made = voice.make_now(GLACIER, 0)
        assert made["text"] == "Glacier by Aurora Vale is next, and you have played it 41 times." and made["used_model"] is True and made["model"].startswith("the model answered in")
        assert lines(said) == [made["text"]] and made["took"]["model"] is not None and made["took"]["voice"] > 0
        assert good.asked[0]["model"] == "qwen"
    finally:
        good.close()
    bad = ModelServer(["Glacier is next, a favorite since 1999."])
    try:
        voice = make(settings(url=bad.url))
        made = voice.make_now(GLACIER, 0)
        assert made["text"] == sentence(GLACIER, 0) and made["used_model"] is False
        assert made["model"] == "the model's answer was not used: it has the number 1999, which is not in the facts"
    finally:
        bad.close()


def test_a_model_that_is_not_running_does_not_stop_the_dj_speaking(make) -> None:
    gone = ModelServer(["x"])
    url = gone.url
    gone.close()
    made = make(settings(url=url)).make_now(GLACIER, 0)
    assert made["text"] == sentence(GLACIER, 0) and made["used_model"] is False and made["model"].startswith("the model did not answer")


def test_with_no_model_it_says_so_and_does_not_time_it(make) -> None:
    made = make().make_now(GLACIER, 0)
    assert made["model"] == "no model is set" and made["took"]["model"] is None and isinstance(made["took"]["voice"], float)
    assert set(made) == {"ok", "id", "text", "model", "used_model", "seconds", "took", "bytes"}


# ------------------------------------------------------------------------------------------------------------------------- Settings, Try it now


def test_a_try_makes_a_clip_of_a_made_up_song_that_can_be_heard(make, said: Path) -> None:
    voice = make()
    made = voice.try_now()
    assert made["id"] == "try" and made["text"] == "Up next: Test Song, by Test Artist. You played it 3 times."
    assert voice.path("try") is not None and voice.info("try")["state"] == "ready"
    assert lines(said) == [made["text"]]
    voice.try_now()
    assert len(lines(said)) == 2 and voice.path("try") is not None, "a second try is made again"


def test_two_tries_at_once_are_not_made_at_once(make) -> None:
    voice = make()
    held = voice._trying.acquire()
    assert held
    with pytest.raises(VoiceError, match=r"^Somebody is trying it right now: wait a moment and try again$"):
        voice.try_now()
    voice._trying.release()
    assert voice.try_now()["ok"] is True


def test_a_try_that_fails_lets_the_next_one_be_made(make) -> None:
    voice = make(settings(speak=(sys.executable, "-c", "import sys; sys.exit(1)", "{out}")))
    for _ in range(2):
        with pytest.raises(VoiceError, match=r"^The voice program failed"):
            voice.try_now()


# ------------------------------------------------------------------------------------------------------------------------- room


def test_the_folder_is_kept_to_its_size_as_clips_are_made(make, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FAKE_SPEAK_SECONDS", "6")  # (96 000 bytes each: eleven of them are more than a megabyte)
    voice = make(settings(cache_mb=1))
    clips = [voice.prepare(Facts.of(f"Song {n}", "Artist"), seed=n)["id"] for n in range(14)]
    until(lambda: all((voice.info(c) or {}).get("state") in ("ready", None) for c in clips) and not voice._jobs and (voice.dir / f"{clips[-1]}.json").is_file(), 90)  # (fourteen programs, one after the other: a slow machine takes its time)
    wavs = list(voice.dir.glob("*.wav"))
    assert 1 <= len(wavs) < 14 and sum(w.stat().st_size for w in wavs) <= 1024 * 1024
    assert (voice.dir / f"{clips[-1]}.wav").is_file(), "the newest is the one that stays"
    assert len(list(voice.dir.glob("*.json"))) == len(wavs)



def test_a_clip_is_done_only_once_the_folder_is_kept_to_its_size(make) -> None:
    voice = make()
    during: list[set[str]] = []
    keep = voice.prune

    def watched() -> int:
        during.append(set(voice._jobs))
        return keep()

    voice.prune = watched
    clip = voice.prepare(Facts.of("Song", "Artist"), seed=1)["id"]
    until(lambda: not voice._jobs and (voice.dir / f"{clip}.json").is_file(), 30)

    assert during == [{clip}], "the folder is kept to its size before the clip stops being one that is being made (so that nobody who waits for it sees the folder over its size)"


def write_clip(folder: Path, name: str, size: int, age: float) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    wav = folder / f"{name}.wav"
    wav.write_bytes(bytes(size))
    note = folder / f"{name}.json"
    note.write_text("{}", encoding="utf-8")
    stamp = time.time() - age
    os.utime(wav, (stamp, stamp))


def test_the_oldest_clips_go_when_the_folder_is_over_its_size_and_the_newest_stays(make, tmp_path: Path) -> None:
    voice = make(settings(cache_mb=1))
    for name, age in (("old", 300), ("older", 200), ("new", 100)):
        write_clip(voice.dir, name, 600_000, age)
    assert voice.prune() == 2
    assert sorted(p.name for p in voice.dir.iterdir()) == ["new.json", "new.wav"], "a clip goes with its note"


def test_only_as_many_clips_go_as_it_takes_to_be_within_the_size(make) -> None:
    voice = make(settings(cache_mb=1))  # (1 048 576 bytes: three clips of 400 000 are over it, and two are not)
    for name, age in (("a", 300), ("b", 200), ("c", 100)):
        write_clip(voice.dir, name, 400_000, age)
    assert voice.prune() == 1
    assert sorted(p.name for p in voice.dir.glob("*.wav")) == ["b.wav", "c.wav"]


IN_USE = PermissionError(32, "The process cannot access the file because it is being used by another process")  # (what Windows says of a file that is open)


def open_elsewhere(monkeypatch: pytest.MonkeyPatch, *names: str) -> None:
    """Files that may not be removed while something has them open, as on Windows: the ones with these names."""
    real = Path.unlink

    def unlink(self, *args, **kwargs):
        if self.name in names:
            raise IN_USE
        return real(self, *args, **kwargs)

    monkeypatch.setattr(Path, "unlink", unlink)


def test_a_clip_whose_note_is_open_stays_whole_and_the_next_older_ones_go_instead(make, monkeypatch: pytest.MonkeyPatch) -> None:
    voice = make(settings(cache_mb=1))  # (1 048 576 bytes: four clips of 400 000 are over it by two clips)
    for name, age in (("a", 400), ("b", 300), ("c", 200), ("d", 100)):
        write_clip(voice.dir, name, 400_000, age)
    open_elsewhere(monkeypatch, "a.json")

    assert voice.prune() == 2

    assert sorted(p.name for p in voice.dir.iterdir()) == ["a.json", "a.wav", "d.json", "d.wav"], "the one that is open is whole, the two after it went, the newest stays"


def test_a_clip_whose_sound_is_open_loses_its_note_and_goes_with_the_next_look_that_needs_the_room(make, monkeypatch: pytest.MonkeyPatch) -> None:
    voice = make(settings(cache_mb=1))
    for name, age in (("a", 400), ("b", 300), ("c", 200), ("d", 100)):
        write_clip(voice.dir, name, 400_000, age)
    with monkeypatch.context() as inside:
        open_elsewhere(inside, "a.wav")
        assert voice.prune() == 2
    assert (voice.dir / "a.wav").is_file() and not (voice.dir / "a.json").exists() and voice.path("a") is None, "a sound with no note is no clip"
    write_clip(voice.dir, "e", 400_000, 10)

    assert voice.prune() == 1  # (it is not open now: it is the oldest, and it is the one that goes: 1 200 000 bytes are over the size by one clip)

    assert sorted(p.name for p in voice.dir.iterdir()) == ["d.json", "d.wav", "e.json", "e.wav"]


def test_a_half_made_file_that_cannot_be_removed_is_not_a_crash(make, monkeypatch: pytest.MonkeyPatch) -> None:
    voice = make()
    voice.dir.mkdir(parents=True)
    old = voice.dir / "a.part.wav"
    old.write_bytes(b"x")
    stamp = time.time() - 7200
    os.utime(old, (stamp, stamp))
    open_elsewhere(monkeypatch, "a.part.wav")

    assert voice.prune() == 0 and old.exists()


def test_a_clip_that_was_made_is_ready_though_an_old_one_cannot_be_thrown_away(make, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FAKE_SPEAK_SECONDS", "6")  # (96 000 bytes)
    voice = make(settings(cache_mb=1))
    for name, age in (("old", 400), ("older", 300), ("oldest", 200)):
        write_clip(voice.dir, name, 400_000, age)
    open_elsewhere(monkeypatch, "old.json")  # (the oldest is open: before, throwing it away failed the clip that had just been made)

    clip = voice.prepare(GLACIER, seed=5)["id"]
    voice.close()  # (the worker finishes what it was asked for, and ends)

    assert voice.path(clip) is not None
    assert voice._jobs == {}, "a clip that was made is not left as failed because an old one could not be thrown away (a test that waits for the jobs to be done would wait for ever)"


def test_a_clip_that_goes_while_it_is_being_looked_at_is_not_a_crash(make, monkeypatch: pytest.MonkeyPatch) -> None:
    voice = make(settings(cache_mb=1))
    write_clip(voice.dir, "a", 400_000, 300)
    real = Path.stat

    def vanishing(self, *args, **kwargs):
        if self.suffix == ".wav":
            raise FileNotFoundError(2, "gone")
        return real(self, *args, **kwargs)

    with monkeypatch.context() as inside:
        inside.setattr(Path, "stat", vanishing)
        assert voice.prune() == 0


def test_nothing_goes_while_the_folder_is_within_its_size(make) -> None:
    voice = make(settings(cache_mb=2))
    for name, age in (("a", 300), ("b", 200), ("c", 100)):
        write_clip(voice.dir, name, 600_000, age)
    assert voice.prune() == 0 and len(list(voice.dir.glob("*.wav"))) == 3


def test_a_folder_that_is_exactly_its_size_keeps_every_clip(make) -> None:
    voice = make(settings(cache_mb=1))
    write_clip(voice.dir, "a", 1024 * 1024 // 2, 200)
    write_clip(voice.dir, "b", 1024 * 1024 // 2, 100)
    assert voice.prune() == 0


def test_a_single_clip_is_kept_even_when_it_is_over_the_size_on_its_own(make) -> None:
    voice = make(settings(cache_mb=1))
    write_clip(voice.dir, "big", 3 * 1024 * 1024, 10)
    assert voice.prune() == 0 and (voice.dir / "big.wav").is_file()


def test_a_half_made_file_that_has_been_left_for_an_hour_goes_and_a_new_one_stays(make) -> None:
    voice = make()
    voice.dir.mkdir(parents=True)
    old, fresh = voice.dir / "a.part.wav", voice.dir / "b.part.wav"
    old.write_bytes(b"x")
    fresh.write_bytes(b"x")
    stamp = time.time() - 7200
    os.utime(old, (stamp, stamp))
    assert voice.prune() == 0
    assert not old.exists() and fresh.exists()
    recent = voice.dir / "c.part.wav"
    recent.write_bytes(b"x")
    stamp = time.time() - 3500
    os.utime(recent, (stamp, stamp))
    voice.prune()
    assert recent.exists(), "an hour is an hour: a file that is a little younger is a clip that is being made"


def test_a_half_made_file_is_not_counted_among_the_clips(make) -> None:
    voice = make(settings(cache_mb=1))
    write_clip(voice.dir, "a", 400_000, 300)
    (voice.dir / "b.part.wav").write_bytes(bytes(2_000_000))
    assert voice.prune() == 0 and (voice.dir / "a.wav").exists()


def test_a_folder_that_does_not_exist_has_nothing_to_throw_away(make) -> None:
    assert make().prune() == 0


# ------------------------------------------------------------------------------------------------------------------------- what is known beforehand


def test_the_status_says_how_often_the_dj_speaks(make) -> None:
    assert make(settings(every=7)).status()["every"] == 7


def test_the_status_says_whether_the_program_is_there(make) -> None:
    found = make().status()
    assert found["configured"] is True and found["every"] == 4 and found["model"] is False
    assert found["checks"] == [{"id": "speak", "ok": True, "label": "The voice program is installed", "detail": sys.executable, "fix": ""}]
    missing = make(settings(speak=("no-such-voice-program", "{out}"))).status()["checks"][0]
    assert missing["ok"] is False and missing["detail"] == "no-such-voice-program was not found"
    assert missing["fix"] == "Install it (Piper, for example) and give its whole path in [voice] speak_command in config.toml"


def test_the_status_says_whether_the_model_answers_without_making_it_say_anything(make) -> None:
    fake = ModelServer(["x"])
    try:
        voice = make(settings(url=fake.url))
        found = voice.status()
        assert found["model"] is True
        check = found["checks"][1]
        assert check["id"] == "model" and check["ok"] is True and check["detail"].startswith("127.0.0.1:") and check["detail"].endswith("answered (200)") and check["fix"] == ""
        assert fake.paths == ["/health"] and fake.asked == [], "it is asked whether it is there, not for a sentence"
    finally:
        fake.close()


def test_the_status_says_when_the_model_does_not_answer_and_what_to_do(make) -> None:
    fake = ModelServer(["x"])
    url = fake.url
    fake.close()
    check = make(settings(url=url)).status()["checks"][1]
    assert check["ok"] is False and "did not answer (" in check["detail"]
    assert check["fix"] == "Start it (llama.cpp's server, for example) or empty [voice] model_url: the DJ then says its own sentences"


def test_a_model_server_that_has_no_health_address_is_still_there(make) -> None:
    def opener(request, timeout):
        assert request.full_url.endswith("/health") and request.get_method() == "GET" and timeout == 2
        raise urllib.error.HTTPError(request.full_url, 404, "not found", {}, None)

    check = make(settings(url="http://127.0.0.1:8081/v1/chat/completions"), opener=opener).status()["checks"][1]
    assert check["ok"] is True and check["detail"] == "127.0.0.1:8081 answered (404)"


@pytest.mark.parametrize("url,health", [
    ("http://127.0.0.1:8081/v1/chat/completions", "http://127.0.0.1:8081/health"),
    ("https://models.example.com:8443/v1/chat/completions?x=1", "https://models.example.com:8443/health"),
    ("http://pi.local/chat", "http://pi.local/health"),
])
def test_the_health_of_a_model_is_asked_at_the_same_scheme_and_host_with_a_get(make, url: str, health: str) -> None:
    asked: list[tuple[str, str, float]] = []

    class Answer:
        status = 200

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

    def opener(request, timeout):
        asked.append((request.full_url, request.get_method(), timeout))
        return Answer()

    check = make(settings(url=url), opener=opener).status()["checks"][1]
    assert asked == [(health, "GET", 2)] and check["ok"] is True


def test_a_model_that_is_still_loading_is_said_to_be_loading_and_not_ready(make) -> None:
    def opener(request, timeout):
        raise urllib.error.HTTPError(request.full_url, 503, "loading", {}, None)

    check = make(settings(url="http://127.0.0.1:8081/v1/chat/completions"), opener=opener).status()["checks"][1]
    assert check["ok"] is False and check["detail"] == "127.0.0.1:8081 is still loading the model (503)"
    assert check["fix"] == "Wait a moment and look again: until it has loaded the model, the DJ says its own sentences"


def test_a_model_server_that_answers_with_another_error_is_still_there(make) -> None:
    def opener(request, timeout):
        raise urllib.error.HTTPError(request.full_url, 500, "oops", {}, None)

    check = make(settings(url="http://127.0.0.1:8081/v1/chat/completions"), opener=opener).status()["checks"][1]
    assert check["ok"] is True and check["detail"] == "127.0.0.1:8081 answered (500)" and check["fix"] == ""


# ------------------------------------------------------------------------------------------------------------------------- the end


def test_closing_ends_the_worker_and_closing_one_that_never_started_is_nothing(make) -> None:
    idle = make()
    idle.close()
    busy = make()
    ready(busy, busy.prepare(GLACIER, seed=0)["id"])
    thread = busy._thread
    assert thread is not None and thread.is_alive()
    busy.close()
    assert not thread.is_alive()

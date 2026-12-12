"""Making the sound: a sentence is turned into a clip by a program the owner of the server names (Piper, for example), one at a time, in the background, at a low priority.

A clip is asked for ahead of time (the DJ asks while the songs before it play), is made once and kept (by what it says and who says it), and is thrown away when the folder is over its size.
Nothing here ever holds up the music: a clip that is not ready when its turn comes is not played. How long each part took is kept, so that Settings can say how fast this computer is.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import queue
import shutil
import subprocess
import threading
import time
import urllib.error
import urllib.request
import wave
from pathlib import Path
from typing import Any, Callable
from urllib.parse import urlsplit

from musictoolkit.voice import model, words
from musictoolkit.voice.settings import Settings
from musictoolkit.voice.words import Facts

logger = logging.getLogger("musictoolkit")

NICE = "10"  # how much of the processor's attention the voice program gives way: the songs that are streaming come first
RETRY_AFTER = 60.0  # seconds before a clip that could not be made is tried again
MIN_BYTES = 1024  # a WAV file that is smaller than this holds no speech
WINDOWS = os.name == "nt"
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)  # (Windows: no console window for the voice program)
BELOW_NORMAL = getattr(subprocess, "BELOW_NORMAL_PRIORITY_CLASS", 0)  # (Windows: the same low priority that `nice` gives elsewhere; `nice` itself, where Git has put one, would start the program as a child and leave it behind when it is stopped)


class VoiceError(Exception):
    """The sound could not be made, in words that say what to do."""


def _first_line(text: str) -> str:
    return next((line.strip() for line in text.splitlines() if line.strip()), "")


def _seconds_of(path: Path) -> float | None:
    """How long a WAV file lasts, or None if the standard library cannot read its header (some programs write kinds of WAV that it does not know)."""
    try:
        with wave.open(str(path), "rb") as clip:
            return round(clip.getnframes() / float(clip.getframerate()), 2)
    except (wave.Error, EOFError, ZeroDivisionError, OSError):
        return None


class Speaker:
    def __init__(
        self,
        settings: Settings,
        cache_dir: Path,
        *,
        run: Callable[..., Any] = subprocess.run,
        opener: Callable[..., Any] = urllib.request.urlopen,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.settings = settings
        self.dir = Path(cache_dir)
        self._run = run
        self._open = opener
        self._clock = clock
        self._lock = threading.RLock()
        self._jobs: dict[str, dict[str, Any]] = {}
        self._wake: queue.Queue[str | None] = queue.Queue()
        self._thread: threading.Thread | None = None
        self._trying = threading.Lock()  # (one try at a time: they all write the same file)
        # A clip made by another voice, or another model, is another clip: what it is made with is part of its name.
        self._signature = hashlib.sha256(json.dumps([settings.speak, settings.model_url, settings.model_name]).encode("utf-8")).hexdigest()[:8]

    # ------------------------------------------------------------------------------------------- asking, and finding out

    def clip_id(self, facts: Facts, seed: int) -> str:
        text = json.dumps([self._signature, seed, facts.title, facts.artist, facts.album, facts.why], ensure_ascii=False)  # (a list: a title with a bar in it cannot be mistaken for an artist)
        return hashlib.sha256(text.encode("utf-8")).hexdigest()[:24]

    def _wav(self, clip: str) -> Path:
        return self.dir / f"{clip}.wav"

    def _note(self, clip: str) -> Path:
        return self.dir / f"{clip}.json"

    def prepare(self, facts: Facts, seed: int = 0) -> dict[str, Any]:
        """Ask for a clip (it is made in the background) and say how it stands now: {id, state}, state being pending, ready or failed. Asking again for what is made, or being made, asks for nothing."""
        clip = self.clip_id(facts, seed)
        with self._lock:
            now = self._clock()
            self._jobs = {key: job for key, job in self._jobs.items() if job["state"] != "failed" or now - job["at"] < RETRY_AFTER}  # (a failure is remembered for the minute in which it is not tried again, and then forgotten)
            found = self.info(clip)
            if found and found["state"] == "ready":
                return found
            if self._jobs.get(clip):  # (being made, or a failure that is still remembered: the minute in which it is not tried again is not over)
                return found or {}
            self._jobs[clip] = {"state": "pending", "facts": facts, "seed": seed, "at": self._clock()}
            self._start()
        self._wake.put(clip)
        return self.info(clip) or {}

    def info(self, clip: str) -> dict[str, Any] | None:
        """How a clip stands: {id, state, text?, error?, seconds?}; None for one that nobody asked for (and that is not on disk)."""
        with self._lock:
            job = self._jobs.get(clip)
            if job and job["state"] in ("pending", "working"):
                return {"id": clip, "state": "pending"}
            if self._wav(clip).is_file() and self._note(clip).is_file():
                try:
                    note = json.loads(self._note(clip).read_text(encoding="utf-8"))
                except (OSError, ValueError):
                    note = {}
                return {"id": clip, "state": "ready", "text": note.get("text", ""), "seconds": note.get("seconds")}
            if job and job["state"] == "failed":
                return {"id": clip, "state": "failed", "error": job.get("error", "")}
            return None

    def path(self, clip: str) -> Path | None:
        """The sound of a clip that is ready."""
        wav = self._wav(clip)
        return wav if wav.is_file() and self._note(clip).is_file() else None

    # ------------------------------------------------------------------------------------------- the worker

    def _start(self) -> None:
        if self._thread is None or not self._thread.is_alive():
            self._thread = threading.Thread(target=self._work, name="voice", daemon=True)
            self._thread.start()

    def _work(self) -> None:
        while True:
            clip = self._wake.get()
            if clip is None:
                return
            try:
                self._make(clip)
            except Exception:  # noqa: BLE001 - one clip that cannot be made must not end the worker
                logger.error("A clip of the DJ's voice failed", exc_info=True)
                with self._lock:
                    self._jobs[clip] = {**self._jobs.get(clip, {}), "state": "failed", "error": "Something went wrong making it", "at": self._clock()}

    def close(self) -> None:
        self._wake.put(None)
        thread = self._thread
        if thread is not None:
            thread.join(timeout=5)

    def _make(self, clip: str) -> None:
        with self._lock:
            job = self._jobs[clip]
            job["state"] = "working"
        try:
            self.make_now(job["facts"], job["seed"], clip)
        except VoiceError as error:
            with self._lock:
                self._jobs[clip] = {**job, "state": "failed", "error": str(error), "at": self._clock()}
            logger.warning("The DJ's voice could not make a clip: %s", error)
            return
        try:
            self.prune()  # (before the job is done: a clip that is no longer being made has its folder already kept to its size)
        finally:
            with self._lock:
                self._jobs.pop(clip, None)

    # ------------------------------------------------------------------------------------------- making one

    def make_now(self, facts: Facts, seed: int, clip: str | None = None) -> dict[str, Any]:
        """Make a clip, here and now: the words (the model's, if it has them and they may be said, and else the DJ's own), and the sound of them. Says how long each took."""
        clip = clip or self.clip_id(facts, seed)
        began = self._clock()
        said, how = model.ask(self.settings, facts, self._open)
        asked = self._clock() - began
        text = said or words.sentence(facts, seed)
        self.dir.mkdir(parents=True, exist_ok=True)
        target = self._wav(clip)
        part = target.with_name(f"{clip}.part.wav")
        spoke = self._speak(text, part)
        part.replace(target)
        seconds = _seconds_of(target)
        self._note(clip).write_text(json.dumps({"text": text, "model": how, "seconds": seconds, "made": time.time()}), encoding="utf-8")
        return {"ok": True, "id": clip, "text": text, "model": how, "used_model": said is not None, "seconds": seconds,
                "took": {"model": round(asked, 2) if self.settings.model_url else None, "voice": round(spoke, 2)}, "bytes": target.stat().st_size}

    def try_now(self) -> dict[str, Any]:
        """A clip of a made-up song, made here and now (for Settings): how long each part took says whether this computer is fast enough."""
        if not self._trying.acquire(blocking=False):
            raise VoiceError("Somebody is trying it right now: wait a moment and try again")
        try:
            return self.make_now(Facts.of("Test Song", "Test Artist", "", "You played it 3 times"), seed=0, clip="try")
        finally:
            self._trying.release()

    def _speak(self, text: str, target: Path) -> float:
        """Run the voice program with the text on its standard input; it has to write a WAV file to `target`. Returns how long it took."""
        program = self.settings.speak[0]
        if not (shutil.which(program) or Path(program).is_file()):
            raise VoiceError(f"The voice program was not found: {program}")  # (said here: `nice` would say it in its own words, and with a status of 127)
        argv = [part.replace("{out}", str(target)) for part in self.settings.speak]
        if not WINDOWS and shutil.which("nice"):
            argv = ["nice", "-n", NICE, *argv]
        options: dict[str, Any] = {"creationflags": NO_WINDOW | BELOW_NORMAL} if WINDOWS else {}
        began = self._clock()
        try:
            done = self._run(argv, input=text.encode("utf-8"), capture_output=True, timeout=self.settings.speak_timeout, check=False, **options)
        except FileNotFoundError:
            target.unlink(missing_ok=True)
            raise VoiceError(f"The voice program was not found: {self.settings.speak[0]}") from None
        except subprocess.TimeoutExpired:
            target.unlink(missing_ok=True)
            raise VoiceError(f"The voice program took more than {self.settings.speak_timeout:g} seconds") from None
        except OSError as error:
            raise VoiceError(f"The voice program could not be started: {error}") from None
        if done.returncode != 0:
            target.unlink(missing_ok=True)
            said = _first_line((done.stderr or b"").decode("utf-8", "replace"))
            raise VoiceError("The voice program failed" + (f": {said}" if said else f" (it exited with {done.returncode})"))
        header = target.read_bytes()[:12] if target.is_file() else b""
        if header[:4] != b"RIFF" or header[8:12] != b"WAVE" or target.stat().st_size < MIN_BYTES:  # (a file too short to have a header has neither word)
            target.unlink(missing_ok=True)
            raise VoiceError("The voice program did not write a WAV file with speech in it (to {out}, which is the file it has to write)")
        return self._clock() - began

    # ------------------------------------------------------------------------------------------- what is kept, and what is known beforehand

    def prune(self) -> int:
        """Throw away the oldest clips while the folder is over its size. Returns how many went. The newest is always kept."""
        limit = self.settings.cache_mb * 1024 * 1024
        try:
            clips = sorted((p for p in self.dir.glob("*.wav") if not p.name.endswith(".part.wav")), key=lambda p: p.stat().st_mtime)
        except OSError:
            return 0
        total = sum(p.stat().st_size for p in clips)
        gone = 0
        for old in clips[:-1]:
            if total <= limit:
                break
            try:
                size = old.stat().st_size
                old.with_suffix(".json").unlink(missing_ok=True)  # (the note first: a sound with no note is no clip, and the next look throws it away)
                old.unlink(missing_ok=True)
            except OSError:  # (Windows will not remove a file that is open, a clip that is being read or played: it stays, the next older one goes instead, and the clip that was just made is not failed by it)
                continue
            total -= size
            gone += 1
        for leftover in self.dir.glob("*.part.wav"):
            try:
                if time.time() - leftover.stat().st_mtime > 3600:
                    leftover.unlink(missing_ok=True)
            except OSError:
                continue
        return gone

    def status(self) -> dict[str, Any]:
        """What is known without making anything: whether the voice program is there, and whether the model answers."""
        program = self.settings.speak[0]
        found = shutil.which(program) or (program if Path(program).is_file() else None)
        checks: list[dict[str, Any]] = [{
            "id": "speak", "ok": bool(found), "label": "The voice program is installed", "detail": found or f"{program} was not found",
            "fix": "" if found else "Install it (Piper, for example) and give its whole path in [voice] speak_command in config.toml",
        }]
        if self.settings.model_url:
            reached, detail, fix = self._model_answers()
            checks.append({"id": "model", "ok": reached, "label": "The small model answers", "detail": detail, "fix": fix})
        return {"configured": True, "every": self.settings.every, "model": bool(self.settings.model_url), "checks": checks}

    def _model_answers(self) -> tuple[bool, str, str]:
        """(whether the model's server is there and ready, what it said, what to do if it is not)."""
        parts = urlsplit(self.settings.model_url)
        health = f"{parts.scheme}://{parts.netloc}/health"
        try:
            with self._open(urllib.request.Request(health, method="GET"), timeout=2) as answer:
                return True, f"{parts.netloc} answered ({getattr(answer, 'status', 200)})", ""
        except urllib.error.HTTPError as error:
            if error.code == 503:  # (llama.cpp's server says so while it is still reading the model in: a minute or so, on a Raspberry Pi)
                return False, f"{parts.netloc} is still loading the model (503)", "Wait a moment and look again: until it has loaded the model, the DJ says its own sentences"
            return True, f"{parts.netloc} answered ({error.code})", ""  # (something is there: the model server has no /health, or wants more than that)
        except (OSError, ValueError) as error:
            return False, f"{parts.netloc} did not answer ({type(error).__name__})", "Start it (llama.cpp's server, for example) or empty [voice] model_url: the DJ then says its own sentences"

"""The remote: every open copy of the app is a *speaker* that the others can see and control.

Each speaker tells the server what it is playing every few seconds (`report`) and is told in the same answer what it
has been asked to do (the commands waiting for it, oldest first). A remote (a phone, usually) lists the speakers that
were heard from lately (`speakers`) and leaves commands for one of them (`command`). Nothing is kept on disk: a speaker
that stops reporting drops out of the list after `GONE_AFTER` seconds, and a command that waited longer than
`STALE_AFTER` seconds is thrown away rather than done late (pressing pause and having the music stop half a minute later
is worse than nothing happening).

While a remote is looking at a speaker (it asked for the list within `WATCHED_FOR` seconds), the speaker is told to
report every second instead of every few, so that a button on the phone acts at once and the phone's view keeps up.
"""

from __future__ import annotations

import threading
import time
from collections import deque
from typing import Any, Callable

GONE_AFTER = 15.0  # seconds without a report before a speaker is no longer listed
STALE_AFTER = 10.0  # seconds a command may wait to be fetched before it is dropped
WATCHED_FOR = 60.0  # seconds after a remote last looked during which speakers report quickly
FAST_EVERY = 1.0  # seconds between reports while a remote is looking
SLOW_EVERY = 5.0  # and otherwise
MAX_SPEAKERS = 32
MAX_WAITING = 20  # commands kept per speaker (the oldest go first)
ACTIONS = {"play", "pause", "toggle", "next", "previous", "seek", "volume", "shuffle", "repeat", "play_tracks", "stop"}


class RemoteError(Exception):
    def __init__(self, status: int, message: str) -> None:
        super().__init__(message)
        self.status = status
        self.message = message


class Speakers:
    def __init__(self, clock: Callable[[], float] = time.monotonic) -> None:
        self._clock = clock
        self._lock = threading.Lock()
        self._speakers: dict[str, dict[str, Any]] = {}
        self._waiting: dict[str, deque[tuple[float, int, dict[str, Any]]]] = {}
        self._watched_until = 0.0
        self._next_id = 0

    def _forget_gone(self, now: float) -> None:
        for speaker_id in [k for k, v in self._speakers.items() if now - v["seen"] > GONE_AFTER]:
            del self._speakers[speaker_id]
            self._waiting.pop(speaker_id, None)

    def report(self, speaker_id: str, name: str, kind: str, controllable: bool, state: dict[str, Any]) -> dict[str, Any]:
        """A speaker says what it is playing. The answer: what it has been asked to do, and when to report next."""
        now = self._clock()
        with self._lock:
            self._forget_gone(now)
            if speaker_id not in self._speakers and len(self._speakers) >= MAX_SPEAKERS:
                oldest = min(self._speakers, key=lambda k: self._speakers[k]["seen"])
                del self._speakers[oldest]
                self._waiting.pop(oldest, None)
            self._speakers[speaker_id] = {"id": speaker_id, "name": name, "kind": kind, "controllable": controllable, "state": state, "seen": now}
            waiting = self._waiting.pop(speaker_id, deque())
            commands = [{"id": n, **command} for at, n, command in waiting if now - at <= STALE_AFTER] if controllable else []
            return {"commands": commands, "every": FAST_EVERY if now < self._watched_until else SLOW_EVERY}

    def leave(self, speaker_id: str) -> None:
        """A speaker that is closing says so, so that it is not listed for the next few seconds."""
        with self._lock:
            self._speakers.pop(speaker_id, None)
            self._waiting.pop(speaker_id, None)

    def speakers(self) -> list[dict[str, Any]]:
        """The speakers heard from lately, the most recently heard first, with how many seconds ago."""
        now = self._clock()
        with self._lock:
            self._forget_gone(now)
            self._watched_until = now + WATCHED_FOR
            ordered = sorted(self._speakers.values(), key=lambda s: (-s["seen"], s["name"]))
            return [{**{k: v for k, v in s.items() if k != "seen"}, "age": round(now - s["seen"], 1)} for s in ordered]

    def command(self, speaker_id: str, action: str, args: dict[str, Any]) -> int:
        """Leave a command for a speaker. Its number, which the speaker's next report will show it was taken."""
        if action not in ACTIONS:
            raise RemoteError(422, f"unknown action: {action}")
        now = self._clock()
        with self._lock:
            self._forget_gone(now)
            speaker = self._speakers.get(speaker_id)
            if speaker is None:
                raise RemoteError(404, "That speaker is not on any more")
            if not speaker["controllable"]:
                raise RemoteError(403, f"{speaker['name']} does not take orders from other devices (its Settings say so)")
            self._next_id += 1
            waiting = self._waiting.setdefault(speaker_id, deque(maxlen=MAX_WAITING))
            waiting.append((now, self._next_id, {"action": action, **args}))
            self._watched_until = now + WATCHED_FOR
            return self._next_id

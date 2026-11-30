"""A Jam as it is kept: the guests, the songs they asked for, the votes to skip, and the rules that apply to them.

This is the whole of the rules, with no network and no clock of its own (the caller gives it the time), so that each rule can be asked of it one at a time. One Jam at a time; it lives in
memory only and ends when the host ends it, when its twelve hours are up, or when the server stops: a Jam is an evening, not a record.

What a guest is, and what a guest may do:

* A guest is somebody who opened the page with the code. The code is eight letters and digits (40 bits) that cannot be mistaken for each other (no 0/O, no 1/I). Joining gives the guest a
  token, a long random number that only the guest's own phone knows, and that every later ask carries. Only a hash of it is kept here.
* A guest may add a song (at most `max_waiting` of that guest's own waiting at once, and no song that is already waiting or playing), vote to skip the song that is playing, and leave.
  A skip needs a majority of the guests who are here (asked within the last half minute); the host can always skip.
* The host may take a guest out, ask to approve each song first, and end the Jam. A guest who was taken out is told so, and cannot come back with the same token.
"""

from __future__ import annotations

import hashlib
import hmac
import re
import secrets
import threading
import time
from dataclasses import dataclass, field
from typing import Any, Callable

CODE_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"  # (no I or O, which look like 1 and 0; no 0 or 1)
CODE_LENGTH = 8
NAME_MAX = 24
TITLE_MAX = 120
PRESENT_SECONDS = 30  # a guest who asked within this long is here
STALE_SECONDS = 25  # what the host said is playing is this old: the host's phone is not telling us any more
ENDED_REMEMBERED = 600  # a Jam that ended is remembered this long, so that a guest who asks is told it ended and not that the code is wrong
MODES = ("auto", "ask")
WAITING = ("pending", "approved", "queued")  # a song that has been asked for and has not started


class JamError(Exception):
    """Something a guest or the host asked for that cannot be done, with the HTTP status that says so and words that a person can read."""

    def __init__(self, status: int, message: str, reason: str = "") -> None:
        super().__init__(message)
        self.status = status
        self.message = message
        self.reason = reason  # a short word for the page to act on ("ended", "removed", "full", ...)


def normalize_code(text: str) -> str:
    """A code as it was typed or pasted: capitals, with the spaces and dashes of "ABCD-EFGH" gone."""
    return re.sub(r"[^A-Za-z0-9]", "", text or "").upper()


def clean_name(text: str | None, fallback: str) -> str:
    """A name a guest gave, made safe to show on another person's screen: no control characters, no angle brackets, one space between words, at most NAME_MAX letters."""
    cleaned = re.sub(r"[\x00-\x1f\x7f<>&\"'`]", "", text or "")
    cleaned = re.sub(r"\s+", " ", cleaned).strip()[:NAME_MAX].strip()
    return cleaned or fallback


def _hash(token: str) -> bytes:
    return hashlib.sha256(token.encode("utf-8")).digest()


@dataclass
class Guest:
    id: str
    name: str
    token_hash: bytes
    joined: float
    seen: float
    removed: bool = False


@dataclass
class Request:
    id: int
    guest_id: str
    track_id: int
    title: str
    artist: str
    album: str
    at: float
    status: str = "approved"  # pending (waiting for the host's yes), approved, queued (in the host's queue), playing (the song that is on now), played, declined


@dataclass
class Session:
    code: str
    name: str
    created: float
    expires: float
    mode: str
    guests: dict[str, Guest] = field(default_factory=dict)
    requests: list[Request] = field(default_factory=list)
    now: dict[str, Any] | None = None  # what the host's phone last said is playing
    now_at: float = 0.0
    votes: set[str] = field(default_factory=set)  # guests who voted to skip the song that is playing
    skip_due: int | None = None  # the song that the guests voted out, until the host's phone has skipped it
    joined_total: int = 0


def _clip(text: Any) -> str:
    return str(text or "").strip()[:TITLE_MAX]


class JamStore:
    def __init__(self, *, hours: float = 12.0, max_guests: int = 12, max_waiting: int = 3, clock: Callable[[], float] = time.time) -> None:
        self.hours = hours
        self.max_guests = max_guests
        self.max_waiting = max_waiting
        self._clock = clock
        self._lock = threading.RLock()
        self._session: Session | None = None
        self._ended: tuple[str, str, float] | None = None  # (code, why, when) of the last Jam that ended

    # ------------------------------------------------------------------------------------------- the Jam itself

    def start(self, mode: str = "auto", name: str = "") -> tuple[Session, bool]:
        """Start a Jam, or find the one that is running. Returns it, and whether it was running already."""
        with self._lock:
            current = self.active()
            if current is not None:
                return current, True
            if mode not in MODES:
                raise JamError(422, "A Jam adds songs straight away, or asks first")
            now = self._clock()
            code = "".join(secrets.choice(CODE_ALPHABET) for _ in range(CODE_LENGTH))
            self._session = Session(code, clean_name(name, "Jam"), now, now + self.hours * 3600, mode)
            return self._session, False

    def end(self, why: str = "host") -> None:
        with self._lock:
            if self._session is not None:
                self._ended = (self._session.code, why, self._clock())
                self._session = None

    def active(self) -> Session | None:
        """The Jam that is running, if its time has not run out."""
        with self._lock:
            session = self._session
            if session is not None and self._clock() >= session.expires:
                self.end("expired")
                return None
            return session

    def _find(self, code: str) -> Session:
        """The running Jam with this code, or an error that says why there is none."""
        wanted = normalize_code(code)
        with self._lock:
            session = self.active()
            if session is not None and hmac.compare_digest(session.code, wanted):
                return session
            if self._ended and hmac.compare_digest(self._ended[0], wanted) and self._clock() - self._ended[2] < ENDED_REMEMBERED:
                raise JamError(410, "This Jam has ended", "ended")
            raise JamError(404, "That code is not right, or the Jam has ended", "unknown")

    # ------------------------------------------------------------------------------------------- guests

    def join(self, code: str, name: str = "") -> tuple[Session, Guest, str]:
        with self._lock:
            session = self._find(code)
            if sum(1 for g in session.guests.values() if not g.removed) >= self.max_guests:
                raise JamError(409, "This Jam is full", "full")
            session.joined_total += 1
            token = secrets.token_urlsafe(24)
            now = self._clock()
            guest = Guest(secrets.token_hex(4), clean_name(name, f"Guest {session.joined_total}"), _hash(token), now, now)
            session.guests[guest.id] = guest
            return session, guest, token

    def guest(self, code: str, token: str) -> tuple[Session, Guest]:
        """The guest this token belongs to (and note that the guest is here now)."""
        with self._lock:
            session = self._find(code)
            digest = _hash(token or "")
            found = next((g for g in session.guests.values() if hmac.compare_digest(g.token_hash, digest)), None)
            if found is None:
                raise JamError(401, "Open the link again to join this Jam", "unknown_guest")
            if found.removed:
                raise JamError(403, "You were taken out of this Jam", "removed")
            found.seen = self._clock()
            return session, found

    def leave(self, code: str, token: str) -> None:
        with self._lock:
            session, guest = self.guest(code, token)
            self._drop(session, guest)

    def remove_guest(self, guest_id: str) -> bool:
        with self._lock:
            session = self.active()
            guest = session.guests.get(guest_id) if session else None
            if session is None or guest is None or guest.removed:
                return False
            self._drop(session, guest)
            return True

    def _drop(self, session: Session, guest: Guest) -> None:
        guest.removed = True
        session.votes.discard(guest.id)
        for request in session.requests:
            if request.guest_id == guest.id and request.status in ("pending", "approved"):
                request.status = "declined"

    def present(self, session: Session) -> list[Guest]:
        now = self._clock()
        return [g for g in session.guests.values() if not g.removed and now - g.seen <= PRESENT_SECONDS]

    # ------------------------------------------------------------------------------------------- songs

    def request(self, code: str, token: str, track: dict[str, Any]) -> Request:
        """A guest asks for a song: `track` is what the library says of it (id, title, artist, album)."""
        with self._lock:
            session, guest = self.guest(code, token)
            waiting = [r for r in session.requests if r.status in WAITING]
            if sum(1 for r in waiting if r.guest_id == guest.id) >= self.max_waiting:
                raise JamError(409, f"You already have {self.max_waiting} songs waiting: they have to play before you add more", "limit")
            if any(r.track_id == track["id"] for r in waiting) or (session.now and session.now.get("track_id") == track["id"]):
                raise JamError(409, "That song is already in the queue", "duplicate")
            request = Request(len(session.requests) + 1, guest.id, track["id"], _clip(track.get("title")), _clip(track.get("artist")), _clip(track.get("album")), self._clock(),
                              "approved" if session.mode == "auto" else "pending")
            session.requests.append(request)
            return request

    def vote_skip(self, code: str, token: str) -> dict[str, Any]:
        with self._lock:
            session, guest = self.guest(code, token)
            track_id = (session.now or {}).get("track_id")
            if track_id is None:
                raise JamError(409, "Nothing is playing to skip", "nothing")
            session.votes.add(guest.id)
            result = self._votes(session, guest.id)
            if result["count"] >= result["needed"]:
                session.skip_due = track_id
            return result

    def _votes(self, session: Session, guest_id: str | None = None) -> dict[str, Any]:
        here = {g.id for g in self.present(session)}
        needed = len(here) // 2 + 1 if here else 1  # (a majority of the guests who are here)
        count = len(session.votes & here) if here else len(session.votes)
        return {"count": count, "needed": needed, "mine": guest_id in session.votes}

    # ------------------------------------------------------------------------------------------- what the guests see

    def view_for_guest(self, code: str, token: str) -> dict[str, Any]:
        with self._lock:
            session, guest = self.guest(code, token)
            now = self._clock()
            playing = session.now
            host_here = playing is not None and now - session.now_at <= STALE_SECONDS
            shown = None
            if playing is not None and playing.get("track_id") is not None:  # (guests are shown songs only: a phone that plays nothing, or an episode or a station, shows them no song)
                position = playing.get("position", 0) + (now - session.now_at if playing.get("playing") and host_here else 0)
                duration = playing.get("duration") or 0
                shown = {"title": playing.get("title", ""), "artist": playing.get("artist", ""), "album": playing.get("album", ""), "duration": duration,
                         "position": min(position, duration) if duration else position, "playing": bool(playing.get("playing")) and host_here}
            return {
                "jam": session.name, "mode": session.mode, "you": {"name": guest.name}, "host_here": host_here, "now": shown,
                "upcoming": [{"title": _clip(u.get("title")), "artist": _clip(u.get("artist")), "by": _clip(u.get("by"))} for u in (playing or {}).get("upcoming", [])[:6]],
                "mine": [{"id": r.id, "title": r.title, "artist": r.artist, "status": r.status} for r in session.requests if r.guest_id == guest.id and r.status != "declined"][-8:],
                "declined": [{"id": r.id, "title": r.title} for r in session.requests if r.guest_id == guest.id and r.status == "declined"][-3:],
                "votes": self._votes(session, guest.id), "guests": len(self.present(session)) or 1, "limit": self.max_waiting,
            }

    # ------------------------------------------------------------------------------------------- the host

    def view_for_host(self) -> dict[str, Any] | None:
        with self._lock:
            session = self.active()
            if session is None:
                return None
            now = self._clock()
            names = {g.id: g.name for g in session.guests.values()}
            here = {g.id for g in self.present(session)}
            return {
                "code": session.code, "name": session.name, "mode": session.mode, "expires": session.expires, "created": session.created,
                "guests": [{"id": g.id, "name": g.name, "here": g.id in here, "waiting": sum(1 for r in session.requests if r.guest_id == g.id and r.status in WAITING)}
                           for g in session.guests.values() if not g.removed],
                "pending": [{"id": r.id, "title": r.title, "artist": r.artist, "by": names.get(r.guest_id, "")} for r in session.requests if r.status == "pending"],
                "waiting": sum(1 for r in session.requests if r.status in WAITING),
                "votes": self._votes(session), "skip_due": session.skip_due,
                "now_fresh": session.now is not None and now - session.now_at <= STALE_SECONDS,
                "queue": [{"request_id": r.id, "track_id": r.track_id, "by": names.get(r.guest_id, "")} for r in session.requests if r.status == "approved"],
            }

    def set_now(self, playing: dict[str, Any]) -> None:
        """What the host's phone says is playing and what is next. A new song is a new vote, and a guest's song that has started is no longer waiting."""
        with self._lock:
            session = self.active()
            if session is None:
                raise JamError(404, "There is no Jam running", "unknown")
            previous = (session.now or {}).get("track_id")
            session.now = playing
            session.now_at = self._clock()
            track_id = playing.get("track_id")
            if track_id != previous:
                session.votes.clear()
                if session.skip_due is not None and session.skip_due != track_id:
                    session.skip_due = None
                for request in session.requests:  # (the guest's song that was playing has been played; the one that is playing now is playing)
                    if request.status == "playing":
                        request.status = "played"
                for request in session.requests:
                    if request.track_id == track_id and request.status in ("queued", "approved"):
                        request.status = "playing"
                        break

    def taken_ids(self) -> set[int]:
        """The songs that are waiting or playing, so that a search can say they are in already."""
        with self._lock:
            session = self.active()
            if session is None:
                return set()
            ids = {r.track_id for r in session.requests if r.status in WAITING}
            if session.now and session.now.get("track_id") is not None:
                ids.add(session.now["track_id"])
            return ids

    def mark_queued(self, request_ids: list[int]) -> None:
        with self._lock:
            session = self.active()
            for request in (session.requests if session else []):
                if request.id in request_ids and request.status == "approved":
                    request.status = "queued"

    def decide(self, request_id: int, approve: bool) -> bool:
        with self._lock:
            session = self.active()
            request = next((r for r in (session.requests if session else []) if r.id == request_id and r.status == "pending"), None)
            if request is None:
                return False
            request.status = "approved" if approve else "declined"
            return True

    def set_mode(self, mode: str) -> None:
        with self._lock:
            session = self.active()
            if session is None:
                raise JamError(404, "There is no Jam running", "unknown")
            if mode not in MODES:
                raise JamError(422, "A Jam adds songs straight away, or asks first")
            session.mode = mode
            if mode == "auto":
                for request in session.requests:
                    if request.status == "pending":
                        request.status = "approved"

    def ack_skip(self, track_id: int) -> None:
        with self._lock:
            session = self.active()
            if session is not None and session.skip_due == track_id:
                session.skip_due = None
                session.votes.clear()

"""Joining another server as a speaker: what the desktop app needs so that a phone using the Pi can control it.

The desktop app's own server listens on this computer only, so a phone cannot reach it. When Settings names another
server (`[remote] server` and its `token`), every report the app's page makes to its own server about what it plays is
also sent on to that server, and what that server's remotes asked for comes back in the same answer. The page needs no
change: to it, the commands simply arrive from its own server.

The other server is one the person set up and named, so it is asked directly (it is on a private network such as
Tailscale, which the guard for addresses from outside would refuse). Nothing else is sent to it. When it does not answer,
it is not asked again for `PAUSE_AFTER_FAILURE` seconds, so a Pi that is off never slows the app down.
"""

from __future__ import annotations

import threading
import time
from collections.abc import Callable
from typing import Any
from urllib.parse import urlsplit

import requests

from musictoolkit import __version__

TIMEOUT = (2.0, 3.0)  # seconds to connect, and to answer
PAUSE_AFTER_FAILURE = 10.0  # seconds without trying again after the other server did not answer or said no


def server_address(text: str) -> str:
    """The address as it is kept: scheme and host (and port), no path, no slash at the end. Empty stays empty (joins nothing)."""
    text = (text or "").strip()
    if not text:
        return ""
    parts = urlsplit(text if "://" in text else f"https://{text}")
    if parts.scheme not in ("http", "https") or not parts.hostname or parts.username or parts.password or parts.query or parts.fragment or parts.path not in ("", "/"):
        raise ValueError("The server's address is its name, such as https://pi.example.ts.net, with nothing after it")
    try:
        port = parts.port
    except ValueError:
        raise ValueError("The port in the server's address is not a number between 1 and 65535") from None
    host = f"[{parts.hostname}]" if ":" in parts.hostname else parts.hostname
    return f"{parts.scheme}://{host}{f':{port}' if port else ''}"


class Upstream:
    """The other server this one reports to, if Settings names one."""

    def __init__(self, settings: Callable[[], Any], clock: Callable[[], float] = time.monotonic, session: requests.Session | None = None) -> None:
        self._settings = settings  # () -> RemoteConfig, read at every call so that a change in Settings applies at once
        self._clock = clock
        self._session = session or requests.Session()
        self._session.trust_env = False  # (a proxy from the environment would not reach a private network, and would see the token)
        self._lock = threading.Lock()
        self._paused_until = 0.0
        self.status: dict[str, Any] = {"state": "off", "message": "", "at": None}

    @property
    def on(self) -> bool:
        cfg = self._settings()
        return bool(cfg.server and cfg.token)

    def reset(self) -> None:
        with self._lock:
            self._paused_until = 0.0
            self.status = {"state": "waiting" if self.on else "off", "message": "", "at": None}

    def _note(self, state: str, message: str = "") -> None:
        with self._lock:
            self.status = {"state": state, "message": message, "at": time.time()}
            if state != "ok":
                self._paused_until = self._clock() + PAUSE_AFTER_FAILURE

    def _call(self, method: str, path: str, body: Any = None) -> requests.Response | None:
        cfg = self._settings()
        if not (cfg.server and cfg.token):
            return None
        with self._lock:
            if self._clock() < self._paused_until:
                return None
        try:
            answer = self._session.request(method, f"{cfg.server}{path}", json=body, timeout=TIMEOUT, allow_redirects=False,
                                           headers={"X-MTK-Token": cfg.token, "User-Agent": f"MusicToolkit/{__version__} (remote speaker)"})
        except requests.RequestException as error:
            self._note("unreachable", f"{cfg.server} did not answer ({type(error).__name__})")
            return None
        if answer.status_code in (401, 429):
            self._note("refused", f"{cfg.server} did not accept the token" if answer.status_code == 401 else f"{cfg.server} refused for a while: too many wrong tokens")
            return None
        if answer.status_code == 404 and path.startswith("/api/remote"):
            self._note("old", f"{cfg.server} has no remote: update it to 0.50 or later")
            return None
        if answer.status_code >= 400:
            self._note("error", f"{cfg.server} answered {answer.status_code}")
            return None
        return answer

    def report(self, speaker_id: str, body: dict[str, Any]) -> dict[str, Any] | None:
        """Pass a speaker's report on. The other server's answer (its commands, and how soon to report again), or None."""
        answer = self._call("PUT", f"/api/remote/speakers/{speaker_id}", body)
        if answer is None:
            return None
        try:
            data = answer.json()
            commands = [c for c in data.get("commands", []) if isinstance(c, dict) and isinstance(c.get("action"), str)]
            every = float(data.get("every", 5))
        except (ValueError, AttributeError, TypeError):
            self._note("error", "the other server's answer was not understood")
            return None
        self._note("ok")
        return {"commands": commands, "every": every}

    def leave(self, speaker_id: str) -> None:
        self._call("DELETE", f"/api/remote/speakers/{speaker_id}")

    def check(self) -> dict[str, Any]:
        """Ask the other server now (Settings' Test button): whether it answers, takes the token and has a remote."""
        self.reset()
        if not self.on:
            return {"ok": False, "message": "Give the server's address and its token first."}
        answer = self._call("GET", "/api/remote/speakers")
        if answer is None:
            return {"ok": False, "message": self.status["message"]}
        self._note("ok")
        try:
            others = len(answer.json().get("items", []))
        except (ValueError, AttributeError):
            others = 0
        on_it = f" Screens on it now: {others}." if others else ""
        return {"ok": True, "message": f"Connected: this app shows up on {self._settings().server} as a speaker.{on_it}"}

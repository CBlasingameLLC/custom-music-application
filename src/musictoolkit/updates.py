"""Updating the server from the app (Settings, Update): what the app looks at, and what it asks for.

The app cannot change its own program. On a server it runs as an account that may write its data and the music and nothing else of the computer
(packaging/linux/musictoolkit.service), and a button that could make it do more would be a way in. So the app only *asks*: the release it wants is written, as one
line such as `v0.24.0`, to `update-request` in its data folder. musictoolkit-update (packaging/linux/, installed once from the guide, runs as root) is started by systemd
when that file appears, does the whole update with a way back (it copies the database first, and puts the old version back if the new one does not start), and
says how it went in /run/musictoolkit-update/status.json, in a folder that only root can write in.

This module is the app's half: which release is the latest (GitHub's own answer for this project, asked now and then), whether this computer has the updater, what
the updater last said (read as untrusted: only the fields that are expected, of the sizes that are expected), and the request. Nothing here runs a program.
"""

from __future__ import annotations

import json
import logging
import os
import re
import sys
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import requests

from musictoolkit import __version__

logger = logging.getLogger("musictoolkit")

REPO = "CBlasingameLLC/custom-music-application"
LATEST_URL = f"https://api.github.com/repos/{REPO}/releases/latest"
PAGE_URL = f"https://github.com/{REPO}/releases/tag/"
USER_AGENT = f"Music Toolkit/{__version__} (https://github.com/{REPO})"
NUMBER = r"(0|[1-9][0-9]{0,3})"
TAG = re.compile(rf"v{NUMBER}\.{NUMBER}\.{NUMBER}")  # the same as the updater's: a request that is anything else is thrown away there
VERSION = re.compile(rf"{NUMBER}\.{NUMBER}\.{NUMBER}")
PUBLISHED = re.compile(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z", re.ASCII)
REQUEST_NAME = "update-request"  # in the data folder: what musictoolkit-update.path watches
HELPER = Path("/usr/local/sbin/musictoolkit-update")
UNITS = (Path("/etc/systemd/system/musictoolkit-update.path"), Path("/etc/systemd/system/musictoolkit-update.service"))
STATUS = Path("/run/musictoolkit-update/status.json")  # root's folder: the app may read it and nothing it does can write there
FORMAT = 1  # of the status file
STATES = ("running", "done", "refused", "rolled-back", "broken")
KEPT_FOR = 3600.0  # seconds that what GitHub said is believed
RETRY_AFTER = 300.0  # seconds before a look that failed is made again by itself
LEAST_BETWEEN = 20.0  # the least time between two questions to GitHub, however often the button is pressed (an address may ask 60 times an hour)
SILENT_FOR = 3000.0  # seconds without news from a run that says it is working: no longer believed (the updater ends itself after 45 minutes)
STALE_REQUEST = 900.0  # seconds after which a request that nobody took is not one that is waiting: the updater throws it away at ten minutes
TIMEOUT = 10.0
DEADLINE = 20.0
MAX_BYTES = 200_000
MAX_STATUS_BYTES = 65_536
LINES = 12


class CheckError(Exception):
    """GitHub could not be asked, or did not say what was expected. The message is for the person."""


class Refused(Exception):
    """The request is not made. `status` is the HTTP status it answers with."""

    def __init__(self, status: int, message: str) -> None:
        super().__init__(message)
        self.status, self.message = status, message


@dataclass(frozen=True)
class Release:
    tag: str  # v0.24.0
    version: str  # 0.24.0
    published: str | None  # as GitHub says it: 2026-11-30T19:03:48Z

    @property
    def url(self) -> str:
        return PAGE_URL + self.tag

    def to_dict(self) -> dict[str, Any]:
        return {"tag": self.tag, "version": self.version, "published": self.published, "url": self.url}


def numbers(version: object) -> tuple[int, int, int] | None:
    """A version as numbers (0.23.0 is (0, 23, 0)), None for anything that is not written that way."""
    if not isinstance(version, str) or not VERSION.fullmatch(version):
        return None
    major, minor, patch = (int(part) for part in version.split("."))
    return major, minor, patch


def newer(version: object, than: object) -> bool:
    """Is the first a later version than the second? A version that cannot be read is never later."""
    a, b = numbers(version), numbers(than)
    return a is not None and b is not None and a > b


def release_from(data: object) -> Release:
    """What GitHub says is the latest release, as a release: only a name written the way releases are, and a date written the way GitHub writes it."""
    if not isinstance(data, dict) or data.get("draft") or data.get("prerelease"):
        raise CheckError("GitHub did not name a release of this program.")
    tag = data.get("tag_name")
    if not isinstance(tag, str) or not TAG.fullmatch(tag):
        raise CheckError("GitHub's latest release is not named like a version of this program.")
    published = data.get("published_at")
    return Release(tag, tag[1:], published if isinstance(published, str) and PUBLISHED.fullmatch(published) else None)


def fetch_latest() -> Release:
    """Ask GitHub for this project's latest release (an address is fixed, no redirect is followed, the answer is read in pieces so that a huge or endless one is cut off;
    what is sent is the usual plain User-Agent and nothing else)."""
    started = time.monotonic()
    try:
        with requests.get(
            LATEST_URL, headers={"User-Agent": USER_AGENT, "Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28"}, timeout=TIMEOUT, stream=True, allow_redirects=False,
        ) as response:
            code = response.status_code
            if code in (403, 429):
                raise CheckError("GitHub is limiting how often this network may ask. Try again in a little while.")
            if code == 404:
                raise CheckError("GitHub has no release of this program to show.")
            if code >= 500:
                raise CheckError("GitHub is busy right now. Try again in a little while.")
            if code != 200:
                raise CheckError(f"GitHub answered with error {code}.")
            pieces, size = [], 0
            for piece in response.iter_content(chunk_size=65536):
                size += len(piece)
                if size > MAX_BYTES or time.monotonic() - started > DEADLINE:
                    raise CheckError("GitHub sent an answer that was too large or too slow to use.")
                pieces.append(piece)
    except requests.RequestException as error:
        raise CheckError(f"Could not reach GitHub ({type(error).__name__}). Is this computer on the internet?") from error
    try:
        data = json.loads(b"".join(pieces))
    except ValueError:  # (includes bytes that are not UTF-8)
        raise CheckError("GitHub sent an answer that could not be read.") from None
    return release_from(data)


def _words(value: object, limit: int) -> str | None:
    return " ".join(value.split())[:limit] if isinstance(value, str) else None


def _lines(value: object) -> list[str]:
    return [line for line in (_words(item, 300) for item in value[:LINES]) if line] if isinstance(value, list) else []


def _number(value: object) -> float | None:
    return float(value) if isinstance(value, (int, float)) and not isinstance(value, bool) and abs(value) < 1e12 else None  # (a NaN or an infinity is not below the bound)


class Updates:
    """What this app knows about updating the server it runs on, and the one thing it can do about it: ask."""

    def __init__(
        self, data_dir: Path, *, current: str = __version__, fetch: Callable[[], Release] = fetch_latest, helper: Path = HELPER, units: tuple[Path, ...] = UNITS,
        status: Path = STATUS, now: Callable[[], float] = time.time, supported: bool | None = None,
    ) -> None:
        self._data_dir, self._current, self._fetch, self._helper, self._units, self._status, self._now = data_dir, current, fetch, helper, units, status, now
        self.supported = sys.platform.startswith("linux") if supported is None else supported
        self._lock = threading.Lock()  # (one question to GitHub at a time)
        self._release: Release | None = None  # the latest release GitHub named, the last time it did
        self._problem: str | None = None  # why the last question did not get an answer
        self._looked = 0.0  # when GitHub was last asked
        self.looking = False

    # -------------------------------------------------------------------------------------------------------------------------- GitHub

    def due(self) -> bool:
        """Is it time to ask again? What was said is believed for an hour; a question that failed is asked again after five minutes."""
        if not self._looked:
            return True
        age = self._now() - self._looked
        return age >= (KEPT_FOR if self._problem is None else RETRY_AFTER)

    def look(self, *, force: bool = False) -> None:
        """Ask GitHub if it is time. `force` (the person pressed the button) asks sooner, but never twice within a few seconds. What was known before is kept when the
        question fails."""
        if not self._lock.acquire(blocking=force):  # (a look that nobody asked for does not wait for another)
            return
        try:
            if force and self._looked and self._now() - self._looked < LEAST_BETWEEN:
                return
            if not force and not self.due():
                return
            self.looking = True
            try:
                release = self._fetch()
            except CheckError as error:
                self._problem = error.args[0]
            except Exception:  # noqa: BLE001 - nothing that goes wrong in here may take a request down
                logger.warning("Looking for a new version failed", exc_info=True)
                self._problem = "Looking for a new version failed (the activity log says why)."
            else:
                self._release, self._problem = release, None
            finally:
                self._looked = self._now()
                self.looking = False
        finally:
            self._lock.release()

    def look_soon(self) -> None:
        """Ask GitHub in the background if it is time (the page that asked is not held up by a slow answer)."""
        if self.looking or not self.due():
            return
        threading.Thread(target=self.look, name="update-look", daemon=True).start()

    # -------------------------------------------------------------------------------------------------------------------------- this computer

    def installed(self) -> bool:
        """Has this server got the updater (the program and the two units that start it)?"""
        return self.supported and self._helper.is_file() and all(unit.is_file() for unit in self._units)

    def pending(self) -> float | None:
        """When the request that is waiting for the updater was written, None if there is none."""
        try:
            return os.lstat(self._data_dir / REQUEST_NAME).st_mtime
        except OSError:
            return None

    def report(self) -> dict[str, Any] | None:
        """What the updater last said, or None. It is root's file, but it is read as if it were not: only the fields that are expected, short, of the right kind."""
        try:
            with open(self._status, "rb") as handle:
                raw = handle.read(MAX_STATUS_BYTES + 1)
        except FileNotFoundError:
            return None
        except OSError:
            return {"state": "unknown", "message": "What the updater said could not be read."}
        try:
            data = json.loads(raw) if len(raw) <= MAX_STATUS_BYTES else None
        except ValueError:
            data = None
        if not isinstance(data, dict) or type(data.get("format")) is not int or data["format"] != FORMAT:  # (true is not 1 here)
            return {"state": "unknown", "message": "What the updater said could not be understood (is it a newer one than this app?)."}
        state = data.get("state") if data.get("state") in STATES else "unknown"
        tag = data.get("tag")
        report: dict[str, Any] = {
            "state": state, "tag": tag if isinstance(tag, str) and TAG.fullmatch(tag) else None, "from": data.get("from") if numbers(data.get("from")) else None,
            "to": data.get("to") if numbers(data.get("to")) else None, "step": _words(data.get("step"), 200), "message": _words(data.get("message"), 600),
            "reason": _words(data.get("reason"), 600), "detail": _lines(data.get("detail")), "notes": _lines(data.get("notes")),
        }
        for key in ("step_number", "steps"):
            value = _number(data.get(key))
            report[key] = int(value) if value is not None and 0 <= value <= 99 else None
        for key in ("started", "finished", "updated"):
            report[key] = _number(data.get(key))
        if state == "running" and (report["updated"] is None or self._now() - report["updated"] > SILENT_FOR):
            report["state"] = "silent"  # (it says it works and has said nothing for a long time: it was stopped, or the computer was)
        return report

    # -------------------------------------------------------------------------------------------------------------------------- the request

    def request(self, version: str) -> Release:
        """Ask for the latest release, which has to be the one that the person was shown (a newer one that came out since is not installed unseen)."""
        if not self.supported:
            raise Refused(409, "Only a server on Linux can update itself from here.")
        if not self.installed():
            raise Refused(409, "This server does not have the updater yet. It is installed once, with the commands in the Linux guide (Update from the app).")
        written = self.pending()
        if written is not None and self._now() - written < STALE_REQUEST:
            raise Refused(409, "An update is already waiting for the updater to start.")  # (one that nobody took for a quarter of an hour is written over: the updater would throw it away as too old)
        report = self.report()
        if report and report["state"] == "running":
            raise Refused(409, "An update is already being made.")
        self.look()
        release = self._release
        if release is None:
            raise Refused(502, f"The latest version could not be found out. {self._problem or ''}".strip())
        if version != release.version:
            raise Refused(409, f"The latest version is now {release.version}, which is not the one that was shown. Look again before updating.")
        if not newer(release.version, self._current):
            raise Refused(409, f"Version {self._current} is the latest.")
        self._write(release.tag)
        return release

    def _write(self, tag: str) -> None:
        """The request, as a whole file or none (the updater is started when the name appears, and must not find half of it)."""
        final = self._data_dir / REQUEST_NAME
        partial = final.with_name("." + REQUEST_NAME + ".partial")
        try:
            partial.unlink(missing_ok=True)
            fd = os.open(partial, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0), 0o640)
            with os.fdopen(fd, "w", encoding="ascii", newline="\n") as handle:  # (one line, ended by a line feed, whatever system writes it)
                handle.write(tag + "\n")
            os.replace(partial, final)
        except OSError as error:
            partial.unlink(missing_ok=True)
            raise Refused(500, f"The request could not be written ({error.strerror or error}).") from None

    def withdraw(self) -> bool:
        """Take back a request that the updater has not taken. True if there was one."""
        try:
            os.unlink(self._data_dir / REQUEST_NAME)
        except FileNotFoundError:
            return False
        except OSError as error:
            raise Refused(500, f"The request could not be taken back ({error.strerror or error}).") from None
        return True

    # -------------------------------------------------------------------------------------------------------------------------- what the page shows

    def view(self, busy: str | None = None) -> dict[str, Any]:
        """Everything the card in Settings needs. `busy` is why pressing the button would be refused right now (what the app itself is doing)."""
        release = self._release
        return {
            "version": self._current, "supported": self.supported, "installed": self.installed(),
            "latest": release.to_dict() if release else None, "newer": bool(release and newer(release.version, self._current)),
            "looked": self._looked or None, "looking": self.looking, "problem": self._problem,
            "pending": self.pending(), "report": self.report(), "busy": busy, "now": self._now(),
        }

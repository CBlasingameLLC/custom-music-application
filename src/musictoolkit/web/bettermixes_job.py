"""Better mixes by itself: MusicBrainz is asked, in the background, about the artists and the songs that the mixes cannot place, as soon as there are some.

There is something to ask when music came in (a scan found new songs, a new artist) and when an answer of nothing is a month old (`mixfacts.plan`). The schedule looks every few minutes; it
asks only when it may (`enabled`: the setting, `app.better_mixes_auto`, is "on", or is left as it came, "after_asking", and the person has asked MusicBrainz once themselves: an online
lookup is never started by the app before the person has started one) and there is a contact for MusicBrainz, never while another job asks MusicBrainz or one writes the library (a scan, a
tag edit: the main lane of the jobs), and it leaves time after a run: half an hour after one that ended well, six hours after one that MusicBrainz did not answer or that failed, a day after one
that the person stopped. What each run did is kept (`kv`), so the page can say it, and a restart of the app keeps the waits.
"""

from __future__ import annotations

import json
import logging
import sqlite3
import threading
from collections.abc import Callable
from datetime import datetime, timedelta, timezone
from typing import Any

from musictoolkit.ingest import mixfacts

logger = logging.getLogger("musictoolkit")

FIRST_LOOK_AFTER = 120.0  # seconds after the app starts: a scan at launch finds what is new first
CHECK_EVERY = 600.0  # seconds between two looks at whether there is anything to ask
AFTER_A_RUN = timedelta(minutes=30)  # a run is not followed by another one sooner (a scan adds songs in more than one go)
AFTER_NO_ANSWER = timedelta(hours=6)  # MusicBrainz did not answer (the network, or the service): ask again this much later
AFTER_A_STOP = timedelta(hours=24)  # the person stopped a run: none starts by itself before this
WRITING = "main"  # the lane of the jobs that write the library (a scan, a tag edit): what there is to ask is not known until they end
KEY = "bettermixes."  # the rows of kv that keep what the last run did
OUTCOMES = ("done", "no answer", "stopped", "failed")


def _now() -> datetime:
    return datetime.now(timezone.utc)


def remember(conn: sqlite3.Connection, **values: Any) -> None:
    """Keep what a run did: when it `started` and `finished`, `how` it was started ("auto" or "manual"), its `outcome` (one of OUTCOMES) and its `result` (the counts the job returns)."""
    for key, value in values.items():
        text = json.dumps(value) if key == "result" else ("" if value is None else str(value))
        conn.execute("INSERT OR REPLACE INTO kv (key, value) VALUES (?, ?)", (KEY + key, text))
    conn.commit()


def last_run(conn: sqlite3.Connection) -> dict[str, Any] | None:
    """What the last run did (manual or by itself), or None when none ever ran."""
    kept = {row["key"][len(KEY):]: row["value"] for row in conn.execute("SELECT key, value FROM kv WHERE key LIKE ?", (KEY + "%",))}
    if not kept.get("started"):
        return None
    try:
        result = json.loads(kept.get("result") or "null")
    except ValueError:
        result = None
    return {
        "started": kept["started"], "finished": kept.get("finished") or None, "how": kept.get("how") or "manual",
        "outcome": kept.get("outcome") or None, "result": result if isinstance(result, dict) else None,
    }


def _when(text: str | None) -> datetime | None:
    if not text:
        return None
    try:
        moment = datetime.fromisoformat(text)
    except ValueError:
        return None
    return moment if moment.tzinfo else moment.replace(tzinfo=timezone.utc)


def wait_until(last: dict[str, Any] | None) -> datetime | None:
    """The moment before which no run starts by itself, after the run `last` (None: there is nothing to wait for). A run that never said how it ended (the app stopped in the middle of it) counts
    as one that ended well when it started."""
    if last is None:
        return None
    finished = _when(last.get("finished")) or _when(last.get("started"))
    if finished is None:
        return None
    outcome = last.get("outcome")
    if outcome == "stopped":
        return finished + AFTER_A_STOP
    if outcome in ("no answer", "failed"):
        return finished + AFTER_NO_ANSWER
    return finished + AFTER_A_RUN


def asked_before(conn: sqlite3.Connection) -> bool:
    """Has MusicBrainz ever been asked for the mixes (an answer is kept, or a run was started)?"""
    return bool(conn.execute("SELECT EXISTS (SELECT 1 FROM artist_genres) OR EXISTS (SELECT 1 FROM song_years) OR EXISTS (SELECT 1 FROM kv WHERE key = ?)", (KEY + "started",)).fetchone()[0])


def enabled(conn: sqlite3.Connection, cfg: Any) -> bool:
    """May MusicBrainz be asked by itself? "on" and "off" say so; "after_asking" (as it came) waits for the person to have asked once."""
    setting = cfg.app.better_mixes_auto
    if setting == "on":
        return True
    if setting == "off":
        return False
    return asked_before(conn)


def status(conn: sqlite3.Connection, cfg: Any, now: datetime | None = None) -> dict[str, Any]:
    """What the page says of asking by itself: the setting as it is, whether the person has ever asked (`asked`), whether it may ask (`on`), whether it can (a contact), what the last run
    did, and when the next one may start (None: as soon as there is something to ask)."""
    last = last_run(conn)
    wait = wait_until(last)
    moment = now or _now()
    return {
        "setting": cfg.app.better_mixes_auto,
        "asked": asked_before(conn),
        "on": enabled(conn, cfg),
        "contact_set": bool(cfg.musicbrainz.contact.strip()),
        "last": last,
        "next_after": wait.isoformat(timespec="seconds") if wait is not None and wait > moment else None,
    }


class BetterMixesSchedule:
    """Asks MusicBrainz, in the background, whenever there is something to ask and it may (see the module). `clock` gives the time (UTC), for the tests."""

    def __init__(self, ctx: Any, clock: Callable[[], datetime] = _now) -> None:
        self._ctx = ctx
        self._clock = clock
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def tick(self) -> bool:
        """One look. Returns True when a run was started."""
        from musictoolkit.web.routers.bettermixes import ASKING, submit_ask  # noqa: PLC0415  (the router imports this module)

        cfg = self._ctx.config
        if not cfg.musicbrainz.contact.strip():
            return False
        if any(self._ctx.jobs.is_busy(kind) for kind in ASKING) or self._ctx.jobs.lane_busy(WRITING):
            return False
        with self._ctx.db() as conn:
            if not enabled(conn, cfg):
                return False
            wait = wait_until(last_run(conn))
            if wait is not None and self._clock() < wait:
                return False
            todo = mixfacts.plan(conn)
        if not todo.questions:
            return False
        return submit_ask(self._ctx, todo, how="auto") is not None

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._loop, name="better-mixes", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=5)
            self._thread = None

    def _loop(self) -> None:
        delay = FIRST_LOOK_AFTER
        while not self._stop.wait(delay):
            try:
                self.tick()
            except Exception:  # the thread must outlive any one bad moment
                logger.exception("Asking MusicBrainz by itself stumbled")
            delay = CHECK_EVERY

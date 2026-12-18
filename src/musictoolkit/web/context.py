from __future__ import annotations

import os
import sqlite3
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterator

from fastapi import HTTPException, Request

from musictoolkit.config import Config, save_config
from musictoolkit.web.jobs import JobManager
from musictoolkit.web.remote import Speakers
from musictoolkit.web.upstream import Upstream


@dataclass
class AppContext:
    """Everything a request handler needs; one per running app (no globals)."""

    db_path: Path
    config_path: Path
    config: Config
    token: str | None = None  # None disables auth (tests); the desktop app always sets one
    jobs: JobManager = field(default_factory=JobManager)
    previews: dict[str, Any] = field(default_factory=dict)  # the last "show me first" result per tool, kept in memory
    scrobbler: Any = None  # sends plays to ListenBrainz in the background (set up by create_app)
    radar: Any = None  # looks for new releases about once a day when the person turned that on (set up by create_app)
    radio: Any = None  # the internet radio streams that are open and what each says is playing (set up by create_app)
    podcast_slots: Any = None  # how many podcast episodes are being passed on at once (set up by create_app)
    podcasts: Any = None  # looks for new episodes every few hours when the person left that on (set up by create_app)
    rescan: Any = None  # looks for new songs every few hours on a server that was set up to (set up by create_app)
    backups: Any = None  # copies the database every day, and when the button is pressed (set up by create_app)
    transcoder: Any = None  # makes songs at a lower bitrate, for a phone on mobile data (set up by create_app)
    jam: Any = None  # starts and ends a Jam, where this is a server that can (set up by create_app)
    voice: Any = None  # makes the clips the DJ says between songs, where [voice] says how (set up by create_app)
    updates: Any = None  # looks for a newer version, and asks the server to install it where the updater is installed (set up by create_app)
    uploads: Any = None  # keeps the ZIP that a browser sends to be imported, until it has been used (set up by create_app)
    stats_cache: dict[Any, Any] = field(default_factory=dict)  # worked-out statistics, kept while the listening history is unchanged
    mixes_cache: dict[Any, Any] = field(default_factory=dict)  # the shelf of mixes, kept while the library and history are unchanged
    remote: Speakers = field(default_factory=Speakers)  # the open copies of the app and what each was asked to do (the remote)
    upstream: Upstream = field(init=False)  # the other server this one also reports to as a speaker, when Settings names one

    def __post_init__(self) -> None:
        self.upstream = Upstream(lambda: self.config.remote)

    @property
    def data_dir(self) -> Path:
        return self.config_path.parent

    @property
    def art_cache_dir(self) -> Path:
        return self.data_dir / "cache" / "art"

    @property
    def log_dir(self) -> Path:
        return Path(self.config.logging.dir)

    @contextmanager
    def db(self) -> Iterator[sqlite3.Connection]:
        # One short-lived connection per use: sqlite3 connections can't hop
        # between the worker threads FastAPI runs sync handlers on.
        conn = sqlite3.connect(self.db_path, timeout=30)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        try:
            yield conn
        finally:
            conn.close()

    def save_config(self) -> None:
        save_config(self.config_path, self.config)


def same_path(a: str, b: str) -> bool:
    """Do these name the same place, ignoring letter case on Windows and a trailing slash?"""
    return os.path.normcase(os.path.normpath(a)) == os.path.normcase(os.path.normpath(b))


def library_root(ctx: AppContext, requested: str) -> Path:
    """The library folder that the request names: a tool that writes files acts only inside one of these, and only while its drive is there."""
    match = next((r for r in ctx.config.library.roots if same_path(r, requested)), None)
    if match is None:
        raise HTTPException(status_code=404, detail="That folder is not in your library")
    root = Path(match)
    if not root.is_dir():
        raise HTTPException(status_code=409, detail="That folder is not available right now. Is its drive connected?")
    return root


def get_ctx(request: Request) -> AppContext:
    return request.app.state.ctx

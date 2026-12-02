"""The ZIP that a browser sends to be imported (Listening history, Import Spotify history).

The import reads a file *on the computer that runs the server*. A phone, or any browser that is not on that computer, cannot hand it one, so the page sends the file here:
one request whose body is the ZIP, written to a folder of its own in the app's data folder. Then the import reads it from there like any other file, and when it has been
added the file is taken away (it holds, besides the plays, an address for every one of them, which the import does not keep).

What is held to: one file at a time; no more than `limit` bytes (what the import is willing to read anyway); room for it on the disk and some more (the import unpacks the plays
beside it); a name that says it is a ZIP and a file that is one; and a file nobody used is taken away when the server starts, and when a later one comes more than a few hours after it.
The name the person's file had is only told back to them: the file is kept under a name of this program's own making, so that nothing a browser says can choose where it goes.
"""

from __future__ import annotations

import os
import re
import secrets
import shutil
import threading
import time
import zipfile
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import BinaryIO

MAX_BYTES = 2 * 1024**3  # what the import reads at most (history/spotify_import.py, MAX_EXPORT_BYTES): a real export is a fraction of this
ROOM = 256 * 1024**2  # bytes that stay free on the disk besides the file itself
STALE = 6 * 3600  # seconds after which an upload that was never used is taken away
FILE_NAME = re.compile(r"upload-[0-9a-f]{16}\.zip")  # what this program calls a file it keeps (and the only kind it will ever delete)
SHOWN_NAME = 80  # characters of the person's own file name that are told back


class UploadRefused(Exception):
    """An upload that was not taken, with the status that says why and the words for the person."""

    def __init__(self, status: int, message: str) -> None:
        super().__init__(message)
        self.status = status
        self.message = message


def leaf(name: str) -> str:
    """The file's own name, as a browser gave it: with no folder (either kind of slash) and no control characters."""
    return "".join(ch for ch in name.replace("\\", "/").rsplit("/", 1)[-1] if ch.isprintable()).strip()


def shown_name(name: str) -> str:
    return leaf(name)[:SHOWN_NAME]


def size_words(size: float) -> str:
    return f"{size / 1024**3:,.1f} GB" if size >= 1024**3 else f"{size / 1024**2:,.0f} MB"


class Incoming:
    """The file that is being received: bytes go in, and `finish` says what it was."""

    def __init__(self, handle: BinaryIO, partial: Path, final: Path, limit: int) -> None:
        self._handle = handle
        self._partial = partial
        self._final = final
        self._limit = limit
        self.size = 0

    def write(self, chunk: bytes) -> None:
        self.size += len(chunk)
        if self.size > self._limit:
            raise UploadRefused(413, f"That file is bigger than {size_words(self._limit)}, which is more than a Spotify export can be. Is it the right file?")
        self._handle.write(chunk)

    def finish(self) -> Path:
        """The file is whole: it has to be a ZIP, and then it gets its name."""
        self._handle.close()
        if self.size == 0:
            raise UploadRefused(422, "That file is empty.")
        if not zipfile.is_zipfile(self._partial):
            raise UploadRefused(422, "That is not a ZIP file. Choose the ZIP that Spotify sent you.")
        os.replace(self._partial, self._final)
        return self._final


class Uploads:
    def __init__(
        self,
        folder: Path,
        *,
        limit: int = MAX_BYTES,
        room: int = ROOM,
        now: Callable[[], float] = time.time,
        free: Callable[[Path], int] = lambda path: shutil.disk_usage(path).free,
    ) -> None:
        self.folder = folder
        self.limit = limit
        self.room = room
        self._now = now
        self._free = free
        self._busy = threading.Lock()
        self.purge(everything=True)  # (nothing is being received while this starts)

    # ---------------------------------------------------------------------------------------------------- what is kept

    def is_upload(self, path: Path) -> bool:
        """Is this a file that this program made here? Only such a file is ever deleted."""
        try:
            return FILE_NAME.fullmatch(path.name) is not None and path.resolve().parent == self.folder.resolve()
        except OSError:
            return False

    def discard(self, path: Path) -> None:
        """Takes away an upload that has been used, or that was of no use (a path that is not one of these is left alone)."""
        if self.is_upload(path):
            path.unlink(missing_ok=True)
            self._tidy()

    def purge(self, *, everything: bool = False) -> None:
        """Takes away what earlier uploads left behind: all of it, or only what is older than STALE."""
        if not self.folder.is_dir():
            return
        for entry in self.folder.iterdir():
            try:
                if entry.is_file() and (everything or self._now() - entry.stat().st_mtime > STALE):
                    entry.unlink()
            except OSError:
                continue  # (it is looked at again next time)
        self._tidy()

    def _tidy(self) -> None:
        try:
            self.folder.rmdir()  # (only when nothing is in it: the data folder keeps no empty folder that is not needed)
        except OSError:
            pass

    # ---------------------------------------------------------------------------------------------------- receiving

    @contextmanager
    def receive(self, name: str, declared: int | None) -> Iterator[Incoming]:
        """Makes room for one upload. `declared` is the size the browser said (None when it did not say). A refusal is an UploadRefused; what was written for an upload
        that did not end well is taken away again."""
        if not leaf(name).lower().endswith(".zip"):
            raise UploadRefused(422, "Choose the ZIP file that Spotify sent you (its name ends in .zip).")
        if declared is not None and declared > self.limit:
            raise UploadRefused(413, f"That file is {size_words(declared)}, which is more than a Spotify export can be (the most that is taken is {size_words(self.limit)}). Is it the right file?")
        if not self._busy.acquire(blocking=False):
            raise UploadRefused(409, "Another file is being sent. Wait for it to finish.")
        try:
            self.purge()
            self.folder.mkdir(parents=True, exist_ok=True)
            free = self._free(self.folder)
            needs = (declared or 0) + self.room
            if free < needs:
                raise UploadRefused(507, f"There is not enough room on the server for that file: it needs {size_words(needs)} free and there is {size_words(free)}.")
            final = self.folder / f"upload-{secrets.token_hex(8)}.zip"
            partial = final.with_name(final.name + ".partial")
            # (only the account that runs the server may read it: besides the plays it holds an address for every one)
            handle = os.fdopen(os.open(partial, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0), 0o600), "wb")
            try:
                yield Incoming(handle, partial, final, self.limit)
            finally:
                handle.close()
                partial.unlink(missing_ok=True)  # (a file that was whole has another name by now)
        except BaseException:
            self._tidy()
            raise
        finally:
            self._busy.release()

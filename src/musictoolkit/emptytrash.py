"""Emptying the Linux trash of a drive, for good.

A zip that Add music has unpacked is put in the trash, which on a drive of its own is `.Trash-<number>` at the top of it (`/srv/music/.Trash-999` for the account that runs the
server). It takes the room it took until somebody empties it, and a server has no desktop to do that from: it was a terminal (`sudo rm -rf ...`). This does it from the app, and
takes no more than that:

- Only a folder that is called `.Trash-<number>`, at the top of the drive that a music folder is on, and not a link. Never a folder given by a request, never anything above or beside it.
- Only what is *in* its `files` and `info` folders (and the `directorysizes` file): the folders themselves stay, with their owner and their mode, as the trash specification wants them.
- A link in it is removed, never followed: what it points at is not touched.
- What this account may not remove (another account's trash, a file of another owner) is left, and told, with the reason: nothing is done to make it possible.
"""

from __future__ import annotations

import os
import re
import shutil
import stat
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

TRASH_FOLDER = re.compile(r"\.Trash-\d+")
CONTENTS = ("files", "info")  # the trash specification's two folders; `directorysizes` is its cache of sizes
SHOWN_PROBLEMS = 100


@dataclass
class Emptied:
    removed: int = 0  # files and links that were removed
    freed: int = 0  # their size, in bytes
    problems: list[dict[str, str]] = field(default_factory=list)  # what could not be removed: {"name", "error"}, the first SHOWN_PROBLEMS
    problems_total: int = 0

    def to_dict(self) -> dict[str, Any]:
        return {"removed": self.removed, "freed": self.freed, "problems": self.problems, "problems_total": self.problems_total}


def folders(mount: str) -> list[str]:
    """The trash folders at the top of a drive: `.Trash-<number>` (one for each account that has put something there), and nothing that only looks like one."""
    try:
        return sorted(entry.path for entry in os.scandir(mount) if TRASH_FOLDER.fullmatch(entry.name) and entry.is_dir(follow_symlinks=False))
    except OSError:
        return []


def _real_folder(path: str) -> bool:
    try:
        return stat.S_ISDIR(os.lstat(path).st_mode)
    except OSError:
        return False


def _measure(path: str) -> tuple[int, int]:
    """(bytes, files) of a path as it is: a link is the link, a folder is what is in it (looked at without following a link)."""
    try:
        info = os.lstat(path)
    except OSError:
        return 0, 0
    if not stat.S_ISDIR(info.st_mode):
        return info.st_size, 1
    size = files = 0
    pending = [path]
    while pending:
        try:
            entries = list(os.scandir(pending.pop()))
        except OSError:
            continue
        for entry in entries:
            try:
                if entry.is_dir(follow_symlinks=False):
                    pending.append(entry.path)
                else:
                    size += entry.stat(follow_symlinks=False).st_size
                    files += 1
            except OSError:
                continue
    return size, files


def _remove(path: str) -> None:
    if _real_folder(path):
        shutil.rmtree(path)  # (it does not follow a link: a link inside is removed, and what it points at is left)
    else:
        os.unlink(path)


def _why(error: OSError) -> str:
    return error.strerror or str(error)


def empty(mount: str, *, progress: Callable[[int, int], None] | None = None, check: Callable[[], None] | None = None) -> Emptied:
    """Empties the trash of the drive mounted at `mount`. `progress(done, total)` is told after each thing in the trash (a zip, a folder), `check()` may raise to stop."""
    result = Emptied()

    def failed(name: str, error: OSError) -> None:
        result.problems_total += 1
        if len(result.problems) < SHOWN_PROBLEMS:
            result.problems.append({"name": name, "error": _why(error)})

    wanted: list[tuple[str, str]] = []  # (what is in the trash, what to call it when it cannot be removed)
    for folder in folders(mount):
        for part in CONTENTS:
            where = os.path.join(folder, part)
            if not _real_folder(where):
                continue
            try:
                names = sorted(os.listdir(where))
            except OSError as error:
                failed(f"{os.path.basename(folder)}/{part}", error)
                continue
            wanted.extend((os.path.join(where, name), f"{os.path.basename(folder)}/{part}/{name}") for name in names)
        sizes = os.path.join(folder, "directorysizes")
        if os.path.lexists(sizes):
            wanted.append((sizes, f"{os.path.basename(folder)}/directorysizes"))
    for done, (path, name) in enumerate(wanted):
        if progress:
            progress(done, len(wanted))
        if check:
            check()
        size, files = _measure(path)
        try:
            _remove(path)
        except OSError as error:
            failed(name, error)
            continue
        result.freed += size
        result.removed += files
    if progress:
        progress(len(wanted), len(wanted))
    return result

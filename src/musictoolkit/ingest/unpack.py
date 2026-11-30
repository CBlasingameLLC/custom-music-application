"""Add music: unpack the album zips that a store gave you, inside the library folder, so that the next Refresh finds the songs.

The program looks for music only inside the library folders, and Organize files moves only songs it already knows. A zip is neither, so something has to open
it. Everything here is written for a zip that somebody else made:

- a name that points outside the folder it is unpacked into (`../x`, `/etc/x`, `C:\\x`) is a reason to refuse the whole zip;
- links are never made, and only music, pictures, lyrics, cue sheets, booklets and text are unpacked: a store's zip holds no program, and one that does has it left out
  (nor what a Mac adds: a `__MACOSX` folder and files that begin with a dot);
- a zip that is damaged, needs a password, holds more than it says, would not fit on the drive, or shrinks far more than music does is left alone, with the reason;
- nothing is ever written over a file or into a folder that is there already (a name that is taken gets "(2)");
- a zip is unpacked whole or not at all: if anything goes wrong in the middle, what was made for it is taken away again;
- the zip itself goes to the trash only after every song in it has been written and read back whole (each file's checksum is checked as it is copied);
- whole or not at all holds when the power goes too: a folder carries a mark while its zip is being unpacked, and the next unpacking takes away any folder that still has it.
"""

from __future__ import annotations

import errno
import logging
import os
import re
import shutil
import zipfile
import zlib
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath
from typing import Any

from musictoolkit.ingest.moves import NEW_FOLDER  # (tidying never removes it, however empty it is)
from musictoolkit.ingest.scanner import AUDIO_EXTENSIONS

logger = logging.getLogger("musictoolkit")

MARK = ".unpacking"  # inside a folder while its zip is being unpacked: a folder that still has it was left by an unpacking that did not finish
KEPT_FOLDER = "_unpacked"  # inside the folder for new music: where a zip goes when it is to be kept
AFTER = ("trash", "delete", "keep")  # what becomes of a zip once all of it is unpacked
PICTURES = {".jpg", ".jpeg", ".png", ".webp"}
EXTRAS = {".lrc", ".cue", ".log", ".pdf", ".txt"}  # lyrics, cue sheets, rip logs, booklets, notes
KEEP = AUDIO_EXTENSIONS | PICTURES | EXTRAS
PARTIAL = (".part", ".crdownload", ".download", ".tmp", ".partial")  # what a download or a copy that is not finished is called
CHUNK = 1 << 20
MAX_MEMBERS = 5_000  # an album does not have more files than this
RESERVE = 512 * 1024 * 1024  # room that is left on the drive after an unpack
BOMB_MIN = 100 * 1024 * 1024  # a file this big or bigger ...
BOMB_RATIO = 200  # ... that was shrunk more than this many times is not music
MAX_NAME = 120  # characters of a zip's name that are kept for its folder
_INVALID = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
_DRIVE = re.compile(r"^[A-Za-z]:(?:/|$)")  # (`C:/x` is a place on a drive; `a:b.flac` is only a name with a colon in it, which is written as `a_b.flac`)
_RESERVED = {"con", "prn", "aux", "nul", *(f"com{n}" for n in range(1, 10)), *(f"lpt{n}" for n in range(1, 10))}


class Refused(Exception):
    """A zip that is left alone. The words are for the person."""


def size_in_words(n: float) -> str:
    for unit in ("bytes", "KB", "MB", "GB", "TB"):
        if n < 1000 or unit == "TB":
            return f"{n:,.0f} {unit}" if unit == "bytes" else f"{n:,.1f} {unit}"
        n /= 1000
    return f"{n:,.1f} TB"


@dataclass
class ZipFound:
    name: str
    size: int


@dataclass
class Look:
    folder: Path
    exists: bool
    zips: list[ZipFound] = field(default_factory=list)
    folders: list[str] = field(default_factory=list)
    files: int = 0  # loose files that are not zips
    unfinished: int = 0  # downloads or copies that are not finished: left alone
    free: int | None = None
    total: int | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "folder": str(self.folder), "exists": self.exists, "zips": [{"name": z.name, "size": z.size} for z in self.zips],
            "folders": self.folders, "files": self.files, "unfinished": self.unfinished, "free": self.free, "total": self.total,
        }


def _hidden(name: str) -> bool:
    return name.startswith(".") or name.lower() in {"thumbs.db", "desktop.ini"}


def _unfinished(name: str) -> bool:
    return name.lower().endswith(PARTIAL)


def look(folder: Path) -> Look:
    """What is in the folder for new music: zips, album folders, other files, and what is still being copied."""
    found = Look(folder=folder, exists=folder.is_dir())
    if not found.exists:
        return found
    try:
        usage = shutil.disk_usage(folder)
        found.free, found.total = usage.free, usage.total
    except OSError:
        pass
    for entry in sorted(os.scandir(folder), key=lambda e: e.name.lower()):
        if _hidden(entry.name):
            continue
        if entry.is_dir(follow_symlinks=False):
            if entry.name != KEPT_FOLDER:
                found.folders.append(entry.name)
        elif not entry.is_file(follow_symlinks=False):
            continue
        elif _unfinished(entry.name):
            found.unfinished += 1
        elif entry.name.lower().endswith(".zip"):
            try:
                size = entry.stat().st_size
            except OSError:
                size = 0
            found.zips.append(ZipFound(entry.name, size))
        else:
            found.files += 1
    return found


def new_folder(root: Path) -> Path:
    """Where new music is put: `_new`, directly inside a library folder."""
    return root / NEW_FOLDER


def make_folder(folder: Path) -> Path:
    """Make the folder for new music, open to the group that copies music over (the guide's `music`): a folder the program makes is otherwise closed to them."""
    folder.mkdir(parents=True, exist_ok=True)
    _open_up(folder, directory=True)
    return folder


def _open_up(path: Path, *, directory: bool) -> None:
    """On a server, what the program makes is writable by its group as the guide sets the library up (2775 for a folder, 664 for a file). Not on Windows.

    The guide's service has `RestrictSUIDSGID=yes`, which refuses a chmod that sets the setgid bit (EPERM). A folder then keeps the group of the folder it is made in (that one
    has the bit) and is given 775 without it: the group can write, which is what matters."""
    if os.name != "posix":
        return
    modes = (0o2775, 0o775) if directory else (0o664,)
    for mode in modes:
        try:
            os.chmod(path, mode)
            return
        except OSError:
            continue  # (the next mode, or none: a drive that does not keep modes has nothing to be done about it)


def _ensure_dir(root: Path, parts: tuple[str, ...]) -> None:
    """Make the folders of a path under `root`, each one opened to the group as it is made. A folder that is there already is left as it is."""
    here = root
    for part in parts:
        here = here / part
        if not here.is_dir():
            here.mkdir()
            _open_up(here, directory=True)


@dataclass
class Unpacked:
    zip: str
    folder: str
    files: int
    bytes: int
    skipped: int  # members that are not music, pictures, lyrics or text, and links
    zip_was: str = ""  # what became of the zip: trashed, deleted, kept (moved to _unpacked) or stuck (it is still where it was)
    note: str = ""


@dataclass
class Problem:
    zip: str
    reason: str


@dataclass
class Result:
    unpacked: list[Unpacked] = field(default_factory=list)
    problems: list[Problem] = field(default_factory=list)
    cleaned: list[str] = field(default_factory=list)  # folders that an unpacking that was cut short had left, taken away before this one began

    def to_dict(self) -> dict[str, Any]:
        return {
            "unpacked": [vars(u) for u in self.unpacked], "problems": [vars(p) for p in self.problems], "cleaned": self.cleaned,
            "files": sum(u.files for u in self.unpacked), "bytes": sum(u.bytes for u in self.unpacked),
        }


@dataclass
class Member:
    info: zipfile.ZipInfo
    parts: tuple[str, ...]


@dataclass
class Plan:
    members: list[Member]
    folders: list[tuple[str, ...]]
    skipped: int
    total: int


def _clean(part: str) -> str:
    """One name of a path, written so that it can be a name on any drive (as Organize files writes them)."""
    cleaned = _INVALID.sub("_", part).strip().rstrip(".")
    if cleaned.lower().split(".")[0] in _RESERVED:
        cleaned = f"_{cleaned}"
    return cleaned


def _safe_parts(name: str) -> tuple[str, ...]:
    """The names of a member's path, or Refused if it points anywhere but inside the folder it is unpacked into."""
    slashed = name.replace("\\", "/")
    if slashed.startswith("/") or _DRIVE.match(slashed) or "\x00" in name:
        raise Refused(f"A name in it points outside the folder it would be unpacked into ({name!r}).")
    parts = [p for p in slashed.split("/") if p not in ("", ".")]
    if any(p == ".." for p in parts):
        raise Refused(f"A name in it points outside the folder it would be unpacked into ({name!r}).")
    return tuple(_clean(p) or "_" for p in parts)


def _is_junk(parts: tuple[str, ...]) -> bool:
    """What a Mac adds to a zip: a folder called __MACOSX, and files whose names begin with a dot (`._01 Song.flac` holds only the resource fork of the song, and the
    scan would take it for a song). Anything hidden is left out."""
    return any(part == "__MACOSX" or part.startswith(".") for part in parts)


def _is_link(info: zipfile.ZipInfo) -> bool:
    mode = (info.external_attr >> 16) & 0o170000
    return mode == 0o120000


def _plan(archive: zipfile.ZipFile) -> Plan:
    infos = archive.infolist()
    if len(infos) > MAX_MEMBERS:
        raise Refused(f"It holds {len(infos):,} files, which is far more than an album.")
    members: list[Member] = []
    folders: list[tuple[str, ...]] = []
    taken: set[str] = set()
    skipped = total = 0
    for info in infos:
        parts = _safe_parts(info.filename)
        if info.is_dir():
            if parts and not _is_junk(parts):
                folders.append(parts)
            continue
        if not parts:
            continue
        if info.flag_bits & 0x1:
            raise Refused("It needs a password.")
        if _is_junk(parts) or _is_link(info) or PurePosixPath(parts[-1]).suffix.lower() not in KEEP:
            skipped += 1
            continue
        if info.file_size >= BOMB_MIN and info.file_size > BOMB_RATIO * max(info.compress_size, 1):
            raise Refused("A file in it was shrunk far more than music can be; it is not an album.")
        parts = _unique(parts, taken)
        members.append(Member(info, parts))
        total += info.file_size
    if not any(PurePosixPath(m.parts[-1]).suffix.lower() in AUDIO_EXTENSIONS for m in members):
        files = len(members) + skipped
        raise Refused(f"There is no music in it ({files:,} file{'' if files == 1 else 's'}, and not one is a song).")
    return Plan(members, folders, skipped, total)


def _unique(parts: tuple[str, ...], taken: set[str]) -> tuple[str, ...]:
    """Two names in a zip that come to one name once they are cleaned (or that differ only in capitals, on a drive that does not tell them apart) must not
    write one file over the other: the later one is given "(2)"."""
    stem, suffix = os.path.splitext(parts[-1])
    candidate, n = parts, 2
    while "/".join(candidate).lower() in taken:
        candidate = (*parts[:-1], f"{stem} ({n}){suffix}")
        n += 1
    taken.add("/".join(candidate).lower())
    return candidate


def _free_name(folder: Path, zip_name: str) -> Path:
    stem = _clean(Path(zip_name).stem)[:MAX_NAME].strip() or "Album"
    candidate, n = folder / stem, 2
    while candidate.exists():
        candidate = folder / f"{stem} ({n})"
        n += 1
    return candidate


def _damaged(name: str) -> Refused:
    return Refused(f"A file in it is damaged ({name}).")


def _copy_member(archive: zipfile.ZipFile, member: Member, target: Path, advance: Callable[[int], None]) -> None:
    dest = target.joinpath(*member.parts)
    part = dest.with_name(dest.name + ".part")
    written = 0
    try:
        _ensure_dir(target, member.parts[:-1])
        with archive.open(member.info) as source, open(part, "xb") as out:
            while chunk := source.read(CHUNK):
                written += len(chunk)
                if written > member.info.file_size:
                    raise Refused(f"A file in it is bigger than the zip says ({member.parts[-1]}).")
                out.write(chunk)
                advance(len(chunk))
        if written != member.info.file_size:
            raise _damaged(member.parts[-1])
        os.replace(part, dest)
        _open_up(dest, directory=False)
    except (zipfile.BadZipFile, zlib.error, EOFError):
        raise _damaged(member.parts[-1]) from None
    except NotImplementedError:
        raise Refused("It uses a kind of compression that this program cannot open.") from None
    except RuntimeError:
        raise Refused("It needs a password.") from None
    except OSError as error:
        if error.errno == errno.ENOSPC:
            raise Refused("There is not enough room on the drive.") from None
        raise Refused(f"The drive would not take a file ({error.strerror or error}).") from None
    finally:
        part.unlink(missing_ok=True)


def _unpack_one(path: Path, folder: Path, *, free_bytes: int, reserve: int, advance: Callable[[int], None], check: Callable[[], None]) -> tuple[Unpacked, Path]:
    try:
        archive = zipfile.ZipFile(path)
    except (zipfile.BadZipFile, EOFError):
        raise Refused("It is not a whole zip file. If it is still being copied, try again when that is done.") from None
    except OSError as error:
        raise Refused(f"It could not be read ({error.strerror or error}).") from None
    with archive:
        plan = _plan(archive)
        if plan.total + reserve > free_bytes:
            raise Refused(f"It needs {size_in_words(plan.total)} and the drive has {size_in_words(max(free_bytes - reserve, 0))} to spare.")
        target = _free_name(folder, path.name)
        try:
            target.mkdir()
        except OSError as error:
            raise Refused(f"The drive would not take a folder for it ({error.strerror or error}).") from None
        _open_up(target, directory=True)
        try:
            (target / MARK).touch()
            for parts in plan.folders:
                _ensure_dir(target, parts)
            for member in plan.members:
                check()
                _copy_member(archive, member, target, advance)
            (target / MARK).unlink()  # (whole: from here on the folder is the album, whatever becomes of the zip. If this fails the folder is taken away and the zip stays)
        except OSError as error:  # (a folder inside it that the drive would not take; a file is dealt with in _copy_member)
            shutil.rmtree(target, ignore_errors=True)
            raise Refused(f"The drive would not take a folder in it ({error.strerror or error}).") from None
        except BaseException:
            shutil.rmtree(target, ignore_errors=True)  # whole or not at all
            raise
    return Unpacked(zip=path.name, folder=target.name, files=len(plan.members), bytes=plan.total, skipped=plan.skipped), target


def remove_unfinished(folder: Path) -> list[str]:
    """Take away what an unpacking that was cut short (the power went, the server was stopped) left behind: a folder, directly in `folder`, that still has the mark.
    Its zip was never put in the trash (that comes after the mark is gone), so nothing is lost; the next unpacking makes the album again, under the same name."""
    gone = []
    for entry in sorted(os.scandir(folder), key=lambda e: e.name.lower()):
        if entry.is_dir(follow_symlinks=False) and os.path.isfile(os.path.join(entry.path, MARK)):
            shutil.rmtree(entry.path, ignore_errors=True)
            if not os.path.exists(entry.path):
                gone.append(entry.name)
                logger.warning("Add music: took away %s, left by an unpacking that did not finish", entry.name)
    return gone


def _to_trash(path: Path) -> None:
    from send2trash import send2trash  # noqa: PLC0415 - only needed here, and keeps start-up light

    send2trash(str(path))


def _keep(path: Path) -> None:
    """Move the zip into the folder of zips that are kept (made when it is first needed), under a name that is free."""
    folder = path.parent / KEPT_FOLDER
    if not folder.is_dir():
        folder.mkdir()
        _open_up(folder, directory=True)
    target, n = folder / path.name, 2
    while target.exists():
        target = folder / f"{path.stem} ({n}){path.suffix}"
        n += 1
    os.replace(path, target)


_DONE = {"trash": "trashed", "delete": "deleted", "keep": "kept"}
_DOING = {"trash": "put in the trash", "delete": "deleted", "keep": f"moved to the {KEPT_FOLDER} folder"}


def _dispose(path: Path, after: str, trash: Callable[[Path], None]) -> str:
    if after == "delete":
        path.unlink()
    elif after == "keep":
        _keep(path)
    else:
        trash(path)
    return _DONE[after]


def unpack_folder(
    folder: Path, *, after: str = "trash", reserve: int = RESERVE, free: Callable[[Path], int] | None = None,
    progress: Callable[[int, int, str], None] | None = None, check: Callable[[], None] | None = None, trash: Callable[[Path], None] | None = None,
) -> Result:
    """Unpack every zip that is in the folder (not in the folders under it) into a folder of its own. A zip that cannot be unpacked is left as it was, with
    the reason; the others are done. Once all of a zip is unpacked it is put in the trash, deleted, or kept (`after`). `check` raises to stop (a cancel):
    the zip it is in the middle of is taken away again, the ones done stay."""
    if after not in AFTER:
        raise ValueError(f"after must be one of {', '.join(AFTER)}")
    check = check or (lambda: None)
    trash = trash or _to_trash
    free_of = free or (lambda where: shutil.disk_usage(where).free)
    result = Result(cleaned=remove_unfinished(folder))
    zips = [Path(e.path) for e in sorted(os.scandir(folder), key=lambda e: e.name.lower()) if e.is_file(follow_symlinks=False) and e.name.lower().endswith(".zip") and not _hidden(e.name)]
    sizes: dict[Path, int] = {}
    for path in zips:  # (what there is to do, for the progress: the central directory is read, no more)
        try:
            with zipfile.ZipFile(path) as archive:
                sizes[path] = sum(i.file_size for i in archive.infolist() if not i.is_dir())
        except (zipfile.BadZipFile, OSError, EOFError):
            sizes[path] = 0
    total, done = sum(sizes.values()), 0

    def say(message: str) -> None:
        if progress:
            progress(done, total, message)

    def advance(n: int) -> None:
        nonlocal done
        done += n
        say(f"Unpacking {path.name}")

    for path in zips:
        check()
        say(f"Unpacking {path.name}")
        before = done
        try:
            try:
                free_bytes = free_of(folder)
            except OSError as error:
                raise Refused(f"The drive could not be asked how much room it has ({error.strerror or error}).") from None
            unpacked, _target = _unpack_one(path, folder, free_bytes=free_bytes, reserve=reserve, advance=advance, check=check)
        except Refused as reason:
            done = before + sizes.get(path, 0)  # (this one is over, as far as the bar is concerned)
            result.problems.append(Problem(path.name, str(reason)))
            logger.info("Add music: %s was left alone: %s", path.name, reason)
            continue
        done = before + sizes.get(path, 0)  # (a zip that had files left out is over too: the bar counts what the zip says it holds)
        try:
            unpacked.zip_was = _dispose(path, after, trash)
        except Exception as error:  # send2trash raises OSError subclasses, but a desktop's trash can fail in other ways
            unpacked.zip_was = "stuck"
            unpacked.note = f"Unpacked, but the zip could not be {_DOING[after]} ({error}). It is still where it was: remove it by hand."
            logger.warning("Add music: could not deal with %s after unpacking it (%s): %s", path, after, error)
        result.unpacked.append(unpacked)
    say("Done")  # (every zip, unpacked or not, has moved the bar to the end of what it holds: this is the whole)
    return result

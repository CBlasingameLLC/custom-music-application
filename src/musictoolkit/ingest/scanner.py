from __future__ import annotations

import hashlib
import logging
import os
import sqlite3
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

import mutagen
from mutagen.easyid3 import EasyID3

from musictoolkit.ingest import names

logger = logging.getLogger("musictoolkit")

COMMIT_EVERY = 250  # files; keeps write transactions short and a cancelled scan's progress intact

# How the tags are read (what is kept tidy, which artist a song with guests is filed under): the library says it in `kv` once every file has been read this way. A scan that finds
# the library read another way reads every file again, once, whatever size and time they have.
TAGS_RULES = 3  # (3: an artist before a "/" is the artist, the ones after it are guests)
TAGS_RULES_KEY = "tags.rules"

AUDIO_EXTENSIONS = {".mp3", ".flac", ".m4a", ".mp4", ".ogg", ".oga", ".opus", ".aac", ".wav", ".wma", ".aiff", ".ape"}

# Where the duplicate finder parks the copies it removes from the library. Scans never look in here, so a
# quarantined song stays out of the library until it is restored.
QUARANTINE_DIR = "_duplicates_review"

# A file that mutagen found no audio in, and that holds no more than this besides its tags, has no audio: a second of MP3 is 4000 bytes
# at the lowest bitrate and 16000 at the usual one, so this is less than a quarter of a second.
NO_AUDIO_BELOW = 4096


@dataclass
class ScanResult:
    added: int = 0
    updated: int = 0
    unchanged: int = 0
    missing: int = 0
    errors: int = 0  # files whose audio could not be read (they are in the library all the same, without tags)
    no_audio: int = 0  # files read now that are only tags, with no audio in them (counted in added or updated too)


class LibraryUnavailable(RuntimeError):
    """A library folder that cannot be scanned now: it is not there, or it is there but has nothing in it while the library knows
    songs in it, which is what a drive that is not mounted looks like. Scanning it would mark every one of those songs missing."""


def looks_unmounted(folder: Path | str) -> bool:
    """Is this not a folder, or a folder with nothing in it at all (the empty place a drive is mounted on while it is not)?"""
    try:
        with os.scandir(folder) as entries:
            return next(entries, None) is None
    except OSError:
        return True


def folder_unavailable_for(path: Path | str, folders: list[str]) -> bool:
    """Is `path` inside one of these library folders that looks unmounted? Then a song that is not found there is not gone, its drive is."""
    where = Path(path)
    return any(where.is_relative_to(Path(folder)) and looks_unmounted(folder) for folder in folders)


def unavailable_reason(conn: sqlite3.Connection, root: Path) -> str | None:
    """Why this library folder cannot be used now, in words, or None when it can: it is not there, or it is there but has nothing in
    it while the library has songs in it (what a drive that is not mounted looks like). One rule for the scan, the health check and the
    diagnostics; a song that cannot be found uses the same idea in folder_unavailable_for."""
    if not root.is_dir():
        return f"{root} is not there (is the drive connected?)"
    if looks_unmounted(root) and any(
        Path(row["file_path"]).is_relative_to(root)
        for row in conn.execute("SELECT file_path FROM tracks WHERE is_missing = 0")
    ):
        return (
            f"{root} is empty, but the library has songs in it. A drive that is not mounted looks like that, and scanning would mark "
            "every one of those songs missing."
        )
    return None


def _refuse_unavailable(conn: sqlite3.Connection, root: Path) -> None:
    if (reason := unavailable_reason(conn, root)) is not None:
        raise LibraryUnavailable(reason)


def in_quarantine(path: Path, root: Path) -> bool:
    try:
        return any(part.lower() == QUARANTINE_DIR for part in path.relative_to(root).parts[:-1])
    except ValueError:
        return False


def find_audio_files(root: Path) -> list[Path]:
    return sorted(
        p for p in root.rglob("*")
        if p.is_file() and p.suffix.lower() in AUDIO_EXTENSIONS and not in_quarantine(p, root)
    )


def _parse_leading_int(value: str) -> int | None:
    digits = ""
    for ch in value:
        if ch.isdigit():
            digits += ch
        else:
            break
    return int(digits) if digits else None


def _id3v2_length(head: bytes) -> int:
    """The bytes an ID3v2 tag takes (its header, its frames and padding, and its footer if it has one), from the first 10 bytes of the
    file; 0 when the file does not start with one."""
    if len(head) < 10 or head[:3] != b"ID3":
        return 0
    body = (head[6] << 21) | (head[7] << 14) | (head[8] << 7) | head[9]  # (four bytes of seven bits each)
    return 10 + body + (10 if head[5] & 0x10 else 0)


def _audio_bytes(path: Path, size: int) -> int:
    """How much of the file is not a tag. Only an MP3 has tags that can be all there is: ID3v2 tags at the start (some files have two)
    and an ID3v1 tag, 128 bytes, at the end. For another kind of file all of it counts. A file that cannot be looked into is not
    called empty."""
    if path.suffix.lower() != ".mp3":
        return size
    try:
        with path.open("rb") as handle:
            start = 0
            while True:  # (one tag after another: each says how long it is)
                handle.seek(start)
                length = _id3v2_length(handle.read(10))
                if not length:
                    break
                start += length
            end = 0
            if size >= start + 128:
                handle.seek(size - 128)
                end = 128 if handle.read(3) == b"TAG" else 0
    except OSError:
        return size
    return max(size - start - end, 0)


def _fields_from_tags(tags, fields: dict) -> None:
    """Fill `fields` from an Easy tag object (mutagen's names for them)."""

    def first(key: str) -> str | None:
        values = tags.get(key)
        return names.tidy(values[0]) or None if values else None  # (kept tidy: see names.py)

    fields["title"] = first("title")
    fields["artist"] = first("artist")
    fields["album_artist"] = first("albumartist")
    fields["album"] = first("album")
    fields["genre"] = first("genre")

    track_raw = first("tracknumber")
    if track_raw:
        fields["track_number"] = _parse_leading_int(track_raw)

    disc_raw = first("discnumber")
    if disc_raw:
        fields["disc_number"] = _parse_leading_int(disc_raw)

    date_raw = first("date")
    if date_raw:
        fields["year"] = _parse_leading_int(date_raw[:4])

    # A song is filed under the artist before its guests: "A feat. B" is by A, and so is the album that names it (a file that names no Album artist is given A).
    fields["album_artist"] = names.album_artist_of(fields["artist"], fields["album_artist"]) or None


def _read_basic_tags(path: Path) -> dict:
    """Best-effort tag read via mutagen's Easy interface. Never raises: a file that fails to parse yields all-None tag fields.

    `no_audio` says the file is only tags (an MP3 that is just an ID3 tag, or an empty file): its tags are read all the same.
    `unreadable` says something else kept the audio from being read (damage, no permission, a kind of file mutagen does not know).
    Neither is logged with a traceback: a library of a thousand songs can hold a few of these, and a log of tracebacks hides real trouble."""
    fields: dict = {
        "title": None, "artist": None, "album_artist": None, "album": None,
        "track_number": None, "disc_number": None, "year": None, "genre": None,
        "duration_seconds": None, "format": path.suffix.lower().lstrip("."), "bitrate": None,
        "no_audio": False, "unreadable": False,
    }
    try:
        audio = mutagen.File(path, easy=True)
    except mutagen.MutagenError as error:  # (it is the kind of file it says it is, but the audio in it could not be read)
        try:  # (its tags can be read all the same, whatever the kind of file: they say what the song is)
            _fields_from_tags(EasyID3(path), fields)
        except mutagen.MutagenError:
            pass  # (no ID3 tag: an empty file, or a kind of file whose tags are not ID3)
        try:
            size = path.stat().st_size
        except OSError:
            size = None
        if size is not None and _audio_bytes(path, size) < NO_AUDIO_BELOW:
            fields["no_audio"] = True
            logger.debug("%s has tags but no audio in it", path)
        else:
            fields["unreadable"] = True
            logger.warning("Could not read the audio in %s (%s)", path, error)
        return fields
    except Exception as error:  # (no permission, the drive went away ...)
        fields["unreadable"] = True
        logger.warning("Could not read %s (%s)", path, error)
        return fields

    if audio is None:
        fields["unreadable"] = True
        logger.warning("Could not read %s: it is not a kind of audio file this app knows", path)
        return fields

    if audio.info is not None:
        fields["duration_seconds"] = getattr(audio.info, "length", None)
        fields["bitrate"] = getattr(audio.info, "bitrate", None)
    _fields_from_tags(audio.tags or {}, fields)
    return fields


def read_basic_tags(path: Path) -> dict:
    """The tag fields the library stores, read from the file itself."""
    return _read_basic_tags(path)


def compute_content_hash(path: Path) -> str:
    """Real content hash — computed lazily, only for an explicit dedupe pass."""
    h = hashlib.blake2b()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def _store(conn: sqlite3.Connection, path: Path, stat, tags: dict, now: str, existing) -> str:
    """Insert or refresh the row for one file whose tags have been read. Returns "added" or "updated"."""
    if existing is None:
        conn.execute(
            """
            INSERT INTO tracks (
                file_path, file_size, file_mtime, duration_seconds,
                title, artist, album_artist, album, track_number,
                disc_number, year, genre, format, bitrate,
                tag_source, date_added, date_last_scanned, is_missing, no_audio
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'original', ?, ?, 0, ?)
            """,
            (
                str(path), stat.st_size, stat.st_mtime, tags["duration_seconds"],
                tags["title"], tags["artist"], tags["album_artist"], tags["album"],
                tags["track_number"], tags["disc_number"], tags["year"], tags["genre"],
                tags["format"], tags["bitrate"], now, now, int(tags["no_audio"]),
            ),
        )
        return "added"
    conn.execute(
        """
        UPDATE tracks SET
            file_hash = NULL, file_size = ?, file_mtime = ?, duration_seconds = ?,
            title = ?, artist = ?, album_artist = ?, album = ?,
            track_number = ?, disc_number = ?, year = ?, genre = ?,
            format = ?, bitrate = ?, date_last_scanned = ?, is_missing = 0, no_audio = ?
        WHERE id = ?
        """,
        (
            stat.st_size, stat.st_mtime, tags["duration_seconds"],
            tags["title"], tags["artist"], tags["album_artist"], tags["album"],
            tags["track_number"], tags["disc_number"], tags["year"], tags["genre"],
            tags["format"], tags["bitrate"], now, int(tags["no_audio"]), existing["id"],
        ),
    )
    return "updated"


def scan_library(
    conn: sqlite3.Connection,
    root: Path,
    on_progress: Callable[[int, int], None] | None = None,
    force: bool = False,
    reread: bool = False,
) -> ScanResult:
    """`on_progress(done, total)` is called before each file and once more at
    the end with done == total, so a UI can show "N of M files".

    `reread` reads the tags of every file again, also of the ones whose size and time are what they were (a scan leaves those alone): for when the library says something
    about a song that the file does not (a program that kept the file's time when it wrote its tags, or a newer way of reading them).

    Raises LibraryUnavailable for a folder that is not there, or is empty while the library has songs in it, unless `force`
    (then every song that is not found is marked missing)."""
    root = root.resolve()
    if not force:
        _refuse_unavailable(conn, root)
    result = ScanResult()
    now = datetime.now(timezone.utc).isoformat()
    seen_paths: set[str] = set()

    audio_files = find_audio_files(root)
    total = len(audio_files)
    hidden = {row["file_path"] for row in conn.execute("SELECT file_path FROM hidden_songs")}  # (songs a person took out by hand: their files stay out, see ingest/byhand.py)

    for done, path in enumerate(audio_files):
        if on_progress is not None:
            on_progress(done, total)
        if done and done % COMMIT_EVERY == 0:
            conn.commit()
        seen_paths.add(str(path))
        if str(path) in hidden:
            continue
        try:
            stat = path.stat()
        except OSError:
            logger.warning("Could not stat %s, skipping", path)
            result.errors += 1
            continue

        existing = conn.execute(
            "SELECT id, file_size, file_mtime, is_missing FROM tracks WHERE file_path = ?",
            (str(path),),
        ).fetchone()

        if (
            existing is not None
            and not reread
            and not existing["is_missing"]
            and existing["file_size"] == stat.st_size
            and existing["file_mtime"] == stat.st_mtime
        ):
            result.unchanged += 1
            conn.execute("UPDATE tracks SET date_last_scanned = ? WHERE id = ?", (now, existing["id"]))
            continue

        tags = _read_basic_tags(path)
        result.no_audio += tags["no_audio"]
        result.errors += tags["unreadable"]
        if _store(conn, path, stat, tags, now, existing) == "added":
            result.added += 1
        else:
            result.updated += 1

    if on_progress is not None:
        on_progress(total, total)

    all_tracks = conn.execute("SELECT id, file_path, is_missing FROM tracks").fetchall()
    for row in all_tracks:
        row_path = Path(row["file_path"])
        if row_path.is_relative_to(root) and row["file_path"] not in seen_paths and not row["is_missing"]:
            conn.execute("UPDATE tracks SET is_missing = 1 WHERE id = ?", (row["id"],))
            result.missing += 1

    conn.commit()
    return result


MAX_OPENED = 5000  # songs taken from the folders given to add_files, so a drive's root cannot be opened by mistake
MAX_WALKED = 200_000  # entries looked at while doing so: a huge tree with few songs in it must not keep the request busy either
CASE_INSENSITIVE_PATHS = os.name == "nt"  # file names there ignore case: C:\Music\A.mp3 and c:\music\a.mp3 are one file


def audio_files_up_to(root: Path, limit: int, max_entries: int = MAX_WALKED) -> tuple[list[Path], bool]:
    """Up to `limit` audio files under `root`, the nearest folders first, looking at no more than `max_entries` entries.
    The second value says the walk was cut short, so there may be more songs than were found. Unlike find_audio_files this
    does not read the whole tree before deciding how much of it to use."""
    found: list[Path] = []
    looked = 0
    pending = [root]
    while pending:
        folder = pending.pop(0)
        try:
            with os.scandir(folder) as entries:
                for entry in sorted(entries, key=lambda e: e.name.lower()):
                    looked += 1
                    if looked > max_entries:
                        return sorted(found), True
                    try:
                        if entry.is_dir(follow_symlinks=False):
                            if entry.name.lower() != QUARANTINE_DIR:
                                pending.append(Path(entry.path))
                        elif entry.is_file() and Path(entry.name).suffix.lower() in AUDIO_EXTENSIONS:
                            if len(found) >= limit:
                                return sorted(found), True
                            found.append(Path(entry.path))
                    except OSError:
                        continue
        except OSError:
            continue
    return sorted(found), False


def add_files(conn: sqlite3.Connection, paths: list[str]) -> list[tuple[str, int | None, str]]:
    """Put these files in the library (a song opened from outside the folders it scans, or dropped on the window) and
    say what happened to each: (path as given, track id or None, outcome). A folder stands for the songs inside it.

    Outcomes: "added", "updated" (the file changed since it was last read), "known" (already there as it is), and for
    a path that cannot be used "not_audio", "missing" or "unreadable"; a folder with more songs than MAX_OPENED (or too
    big to look through) also gets "too_many". Files outside every library folder are left alone by later scans, which
    only retire songs inside the folders they scan."""
    results: list[tuple[str, int | None, str]] = []
    now = datetime.now(timezone.utc).isoformat()
    opened = 0
    for given in paths:
        try:
            candidate = Path(given)
            if not candidate.is_absolute():
                results.append((given, None, "unreadable"))
                continue
            candidate = candidate.resolve()
            if candidate.is_dir():
                files, cut_short = audio_files_up_to(candidate, MAX_OPENED - opened)
                results.extend(add_files(conn, [str(f) for f in files]))
                opened += len(files)
                if cut_short:
                    results.append((given, None, "too_many"))
                continue
            if not candidate.is_file():
                results.append((given, None, "missing"))
                continue
            if candidate.suffix.lower() not in AUDIO_EXTENSIONS:
                results.append((given, None, "not_audio"))
                continue
            stat = candidate.stat()
        except (OSError, ValueError):
            results.append((given, None, "unreadable"))
            continue
        opened += 1
        existing = conn.execute(
            "SELECT id, file_size, file_mtime, is_missing FROM tracks WHERE file_path = ?" + (" COLLATE NOCASE" if CASE_INSENSITIVE_PATHS else ""),
            (str(candidate),),
        ).fetchone()
        if existing is not None and not existing["is_missing"] and existing["file_size"] == stat.st_size and existing["file_mtime"] == stat.st_mtime:
            results.append((given, existing["id"], "known"))
            continue
        conn.execute("DELETE FROM hidden_songs WHERE file_path = ?", (str(candidate),))  # (a song taken out by hand and opened by name again is wanted again)
        outcome = _store(conn, candidate, stat, _read_basic_tags(candidate), now, existing)
        track_id = existing["id"] if existing is not None else conn.execute("SELECT id FROM tracks WHERE file_path = ?", (str(candidate),)).fetchone()["id"]
        results.append((given, track_id, outcome))
    conn.commit()
    return results

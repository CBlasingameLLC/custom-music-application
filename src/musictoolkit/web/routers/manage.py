from __future__ import annotations

import logging
import os
from dataclasses import asdict
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from musictoolkit.db.connection import connect
from musictoolkit.ingest import scanner, tracklistcache
from musictoolkit.web.context import AppContext, get_ctx
from musictoolkit.web.jobs import Job, JobHandle
from musictoolkit.web.queries import tracks_by_ids

logger = logging.getLogger("musictoolkit")

router = APIRouter(prefix="/api")


def _read_again(db_path: Path) -> bool:
    """Is every file to be read again by the next scan (the library was read another way, see scanner.TAGS_RULES)?"""
    conn = connect(db_path)
    try:
        row = conn.execute("SELECT value FROM kv WHERE key = ?", (scanner.TAGS_RULES_KEY,)).fetchone()
    finally:
        conn.close()
    return row is None or str(row["value"]) != str(scanner.TAGS_RULES)


def submit_scan(ctx: AppContext, roots: list[str], title: str = "Scanning library", reread: bool = False) -> Job:
    """Queue a scan of the given folders. Folders that are not there (an unplugged
    drive) are skipped, not treated as 'everything was deleted'.

    `reread` reads every file's tags again (see scanner.scan_library); so does the first scan after an update that changed how tags are read."""
    for job in ctx.jobs.active():
        if job.kind == "scan":
            return job  # one scan at a time is plenty; hand back the running one
    configured = list(ctx.config.library.roots)
    again = reread or _read_again(ctx.db_path)
    if again and title in ("Scanning library", "Refreshing library"):
        title = "Reading the tags of every song again"

    def run(handle: JobHandle) -> dict[str, Any]:
        totals = scanner.ScanResult()
        offline: list[str] = []
        conn = connect(ctx.db_path)
        try:
            for root in roots:
                handle.check()
                if not os.path.isdir(root):
                    offline.append(root)
                    handle.log(f"Skipped {root}: folder not found (is the drive connected?)")
                    continue

                def progress(done: int, total: int, root: str = root) -> None:
                    handle.update(done=done, total=total, message=f"{Path(root).name or root}: {done} of {total} files")
                    handle.check()

                try:
                    result = scanner.scan_library(conn, Path(root), on_progress=progress, reread=again)
                except scanner.LibraryUnavailable as error:
                    offline.append(root)
                    handle.log(f"Skipped {root}: {error}")
                    continue
                for key, value in asdict(result).items():
                    setattr(totals, key, getattr(totals, key) + value)
                handle.log(f"{root}: {result}")
            if again and not offline and set(configured) <= set(roots):  # (every folder of the library was read this way: the next scan can leave the files that did not change alone)
                conn.execute(
                    "INSERT INTO kv (key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value", (scanner.TAGS_RULES_KEY, str(scanner.TAGS_RULES))
                )
                conn.commit()
            try:  # songs came or went: the albums that have a tracklist kept are put in its order again (no network)
                changed = tracklistcache.rearrange(conn)
                conn.commit()
                if changed:
                    handle.log(f"Put the songs of {changed:,} album{'' if changed == 1 else 's'} in the order of their tracklists again")
            except Exception as exc:  # (the order is a convenience: a scan does not fail for it)
                handle.log(f"Could not put the songs in the order of their tracklists ({type(exc).__name__})")
        finally:
            conn.close()
        return {**asdict(totals), "offline_roots": offline}

    return ctx.jobs.submit("scan", title, run)


@router.post("/library/scan")
def start_scan(ctx: AppContext = Depends(get_ctx)) -> dict:
    if not ctx.config.library.roots:
        raise HTTPException(status_code=409, detail="Add a music folder first")
    return {"job": submit_scan(ctx, list(ctx.config.library.roots)).to_dict()}


class OpenFiles(BaseModel):
    paths: list[str] = Field(min_length=1, max_length=500)


SKIPPED_BECAUSE = {
    "not_audio": "Not an audio file",
    "missing": "File not found",
    "unreadable": "Could not be read",
}


def _reason(outcome: str) -> str:
    if outcome == "too_many":
        return f"Only the first {scanner.MAX_OPENED:,} songs in it were added"
    return SKIPPED_BECAUSE.get(outcome, outcome)


@router.post("/library/open-files")
def open_files(body: OpenFiles, ctx: AppContext = Depends(get_ctx)) -> dict:
    """Songs the person opened from outside the app (Open with in Explorer, files dropped on the window): put them in
    the library if they are not there yet and answer them as tracks, in the order given, ready to play. A folder stands
    for the songs inside it."""
    with ctx.db() as conn:
        outcomes = scanner.add_files(conn, body.paths)
        ids = list(dict.fromkeys(track_id for _, track_id, _ in outcomes if track_id is not None))
        tracks = tracks_by_ids(conn, ids)
    skipped = [{"path": path, "reason": _reason(outcome)} for path, track_id, outcome in outcomes if track_id is None]
    return {"tracks": tracks, "skipped": skipped, "added": sum(1 for _, _, outcome in outcomes if outcome == "added")}

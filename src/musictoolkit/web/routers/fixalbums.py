"""Fix albums: look for albums that the library holds in pieces, show what would be written, and write what is chosen as one undoable batch of tag edits.

Nothing is written until a look at the library exists and the person has chosen from it. Writing then looks at the library again, as it is at that moment, and writes only the
fixes that are still exactly what was shown: one that has changed since (a scan, an edit, a song moved) is skipped and told, never written in another form."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from musictoolkit.ingest import albumfix, albumnames, tagedit
from musictoolkit.web.context import AppContext, get_ctx
from musictoolkit.web.jobs import JobHandle
from musictoolkit.web.queries import ALBUM_ARTIST_SQL, ALBUM_SQL

router = APIRouter(prefix="/api/tools/albums")

PAGE = 20
MAX_PAGE = 100
LEFT_SHOWN = 200  # albums that were left alone, listed (the report counts all of them)
WRITING = ("tags", "organize", "organize-undo", "dedupe", "dedupe-restore", "dedupe-purge")  # jobs that write or move the songs' files
GROUPING = (
    "SELECT COUNT(*) AS albums, COALESCE(SUM(n = 1), 0) AS one_song FROM "
    f"(SELECT COUNT(*) AS n FROM tracks t WHERE t.is_missing = 0 GROUP BY {ALBUM_ARTIST_SQL}, {ALBUM_SQL})"
)


class ApplyBody(BaseModel):
    job_id: str
    ids: list[int] | None = Field(default=None, max_length=100_000)
    everything: bool = False
    kind: str = ""  # with everything: only the fixes of this kind


def _plural(n: int, word: str) -> str:
    return f"{n:,} {word}{'' if n == 1 else 's'}"


def _held(ctx: AppContext, job_id: str) -> dict[str, Any]:
    held = ctx.previews.get("albums")
    if not held or held["job_id"] != job_id:
        raise HTTPException(status_code=409, detail="That list is out of date. Look again.")
    return held


def _kind(kind: str) -> str:
    if kind and kind not in albumfix.KINDS:
        raise HTTPException(status_code=422, detail=f"kind must be one of {', '.join(albumfix.KINDS)}")
    return kind


def _plan(conn) -> albumfix.Report:
    """The library as it is now, with the albums that the listening history gives to the songs that have none."""
    songs = albumfix.load(conn)
    return albumfix.analyze(songs, albumnames.propose(songs, albumnames.read_history(conn)))


@router.get("/info")
def info(ctx: AppContext = Depends(get_ctx)) -> dict:
    held = ctx.previews.get("albums")
    with ctx.db() as conn:
        figures = conn.execute(GROUPING).fetchone()
        history = albumnames.describe(conn)
        batches = tagedit.list_batches(conn, 5)
    return {
        "has_folders": bool(ctx.config.library.roots),
        "albums": figures["albums"], "one_song": figures["one_song"], "history": history, "batches": batches,
        # the last look, so leaving the page and coming back does not lose it
        "scan": {"job_id": held["job_id"], **held["summary"]} if held else None,
    }


@router.post("/scan")
def scan(ctx: AppContext = Depends(get_ctx)) -> dict:
    if not ctx.config.library.roots:
        raise HTTPException(status_code=409, detail="Add a music folder first")

    def run(handle: JobHandle) -> dict[str, Any]:
        handle.update(message="Reading the library…")
        with ctx.db() as conn:
            songs = albumfix.load(conn)
            handle.check()
            handle.update(message="Reading your listening history…")
            names = albumnames.propose(songs, albumnames.read_history(conn))
            history = albumnames.describe(conn)
        handle.check()
        handle.update(message=f"Looking at {_plural(len(songs), 'song')}…")
        report = albumfix.analyze(songs, names)
        summary = {**report.summary(), "history": history}
        ctx.previews["albums"] = {"job_id": handle.id, "report": report, "summary": summary}
        return summary

    return {"job": ctx.jobs.submit("albums-scan", "Looking for albums in pieces", run, lane="analyze").to_dict()}


@router.get("/fixes/{job_id}")
def fixes(job_id: str, kind: str = "", offset: int = 0, limit: int = PAGE, ctx: AppContext = Depends(get_ctx)) -> dict:
    held = _held(ctx, job_id)
    kind = _kind(kind)
    chosen = [fix for fix in held["report"].fixes if not kind or fix.kind == kind]
    offset, limit = max(0, offset), max(1, min(limit, MAX_PAGE))
    return {"total": len(chosen), "items": [fix.to_dict() for fix in chosen[offset:offset + limit]]}


@router.get("/index/{job_id}")
def index(job_id: str, ctx: AppContext = Depends(get_ctx)) -> dict:
    """Every album of the list in a few figures (its number, its kind, the songs written to and which they are), so that the page can count a choice without holding the whole list: a song that two
    albums write to (its artist and its album) is one song."""
    held = _held(ctx, job_id)
    return {"items": [{"id": fix.id, "kind": fix.kind, "changed": fix.changed, "song_ids": [song_id for song_id, _ in fix.edits]} for fix in held["report"].fixes]}


@router.get("/left/{job_id}")
def left(job_id: str, ctx: AppContext = Depends(get_ctx)) -> dict:
    held = _held(ctx, job_id)
    report: albumfix.Report = held["report"]
    return {"total": len(report.left), "items": [item.to_dict() for item in report.left[:LEFT_SHOWN]]}


@router.post("/apply")
def apply(body: ApplyBody, ctx: AppContext = Depends(get_ctx)) -> dict:
    held = _held(ctx, body.job_id)
    report: albumfix.Report = held["report"]
    if body.everything == (body.ids is not None):
        raise HTTPException(status_code=422, detail="Choose albums, or everything")
    if body.everything:
        kind = _kind(body.kind)
        chosen = [fix for fix in report.fixes if not kind or fix.kind == kind]
    else:
        by_id = {fix.id: fix for fix in report.fixes}
        wanted = list(dict.fromkeys(body.ids or []))
        if any(number not in by_id for number in wanted):
            raise HTTPException(status_code=422, detail="One of those albums is not in the list any more. Look again.")
        chosen = [by_id[number] for number in wanted]
    if not chosen:
        raise HTTPException(status_code=422, detail="Choose albums, or everything")
    if any(ctx.jobs.is_busy(kind) for kind in WRITING):
        raise HTTPException(status_code=409, detail="Songs are already being written or moved. Try again when that is done.")
    chosen.sort(key=lambda fix: fix.id)  # (in the order they were looked for: the artists first, and what an album writes after them is what a song ends with)
    songs = albumfix.written_songs(chosen)

    def run(handle: JobHandle) -> dict[str, Any]:
        def progress(done: int, total: int) -> None:
            handle.update(done=done, total=total, message=f"{done:,} of {_plural(total, 'song')}")
            handle.check()

        with ctx.db() as conn:
            handle.update(message="Looking at the library one more time…")
            fresh = {fix.key: fix for fix in _plan(conn).fixes}
            merged: dict[int, dict[str, Any]] = {}
            stale = 0
            for fix in chosen:
                current = fresh.get(fix.key)
                if current is None or current.edits != fix.edits:  # (it is not what the person was shown: it is not written)
                    stale += 1
                    continue
                for song_id, changes in fix.edits:  # (it is what was shown: the same as `current.edits`; a song that two fixes write to is written once, with both)
                    merged.setdefault(song_id, {}).update(changes)
            result = tagedit.edit_each(conn, list(merged.items()), on_progress=progress)
        ctx.previews.pop("albums", None)  # what was shown has been used up
        return {**result.to_dict(), "albums": len(chosen) - stale, "stale": stale}

    title = f"Writing album tags to {_plural(songs, 'song')}"
    return {"job": ctx.jobs.submit("tags", title, run).to_dict()}

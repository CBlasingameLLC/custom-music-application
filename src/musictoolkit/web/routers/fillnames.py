"""Fill in from file names: look at what the names of the files and folders say that the tags do not, show what would be written, and write what is chosen as one undoable batch of tag edits.

Nothing is written until a look at the library exists and the person has chosen from it. Writing then looks at the library again, as it is at that moment, and writes only the fixes that are
still exactly what was shown: one that has changed since (a scan, an edit, a song moved) is skipped and told, never written in another form. Only blanks are ever filled."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from musictoolkit.ingest import namefill, tagedit
from musictoolkit.web.context import AppContext, get_ctx
from musictoolkit.web.jobs import JobHandle
from musictoolkit.web.routers.fixalbums import WRITING

router = APIRouter(prefix="/api/tools/names")

PAGE = 20
MAX_PAGE = 100


class ApplyBody(BaseModel):
    job_id: str
    ids: list[int] | None = Field(default=None, max_length=100_000)
    everything: bool = False
    kind: str = ""  # with everything: only the fixes of this kind


def _plural(n: int, word: str) -> str:
    return f"{n:,} {word}{'' if n == 1 else 's'}"


def _held(ctx: AppContext, job_id: str) -> dict[str, Any]:
    held = ctx.previews.get("names")
    if not held or held["job_id"] != job_id:
        raise HTTPException(status_code=409, detail="That list is out of date. Look again.")
    return held


def _kind(kind: str) -> str:
    if kind and kind not in namefill.KINDS:
        raise HTTPException(status_code=422, detail=f"kind must be one of {', '.join(namefill.KINDS)}")
    return kind


def _plan(ctx: AppContext, conn) -> namefill.Report:
    """The library as it is now, with what the names of its files and folders can fill in."""
    return namefill.analyze(namefill.load(conn), [str(root) for root in ctx.config.library.roots])


@router.get("/info")
def info(ctx: AppContext = Depends(get_ctx)) -> dict:
    held = ctx.previews.get("names")
    with ctx.db() as conn:
        blanks = namefill.count_blanks(conn)
        batches = tagedit.list_batches(conn, 5)
    return {
        "has_folders": bool(ctx.config.library.roots), "blanks": blanks, "batches": batches,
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
            songs = namefill.load(conn)
        handle.check()
        handle.update(message=f"Reading the names of {_plural(len(songs), 'file')}…")
        report = namefill.analyze(songs, [str(root) for root in ctx.config.library.roots])
        summary = report.summary()
        ctx.previews["names"] = {"job_id": handle.id, "report": report, "summary": summary}
        return summary

    return {"job": ctx.jobs.submit("names-scan", "Reading file names", run, lane="analyze").to_dict()}


@router.get("/fixes/{job_id}")
def fixes(job_id: str, kind: str = "", offset: int = 0, limit: int = PAGE, ctx: AppContext = Depends(get_ctx)) -> dict:
    held = _held(ctx, job_id)
    kind = _kind(kind)
    chosen = [fix for fix in held["report"].fixes if not kind or fix.kind == kind]
    offset, limit = max(0, offset), max(1, min(limit, MAX_PAGE))
    return {"total": len(chosen), "items": [fix.to_dict() for fix in chosen[offset:offset + limit]]}


@router.get("/index/{job_id}")
def index(job_id: str, ctx: AppContext = Depends(get_ctx)) -> dict:
    """Every folder of the list in a few figures (its number, its kind, the songs written to, and for guesses the fix of the same album's certainties and how many songs they share), so that the
    page can count a choice without holding the whole list."""
    held = _held(ctx, job_id)
    return {"items": [{"id": fix.id, "kind": fix.kind, "changed": fix.changed, "with": fix.with_id, "shared": fix.shared} for fix in held["report"].fixes]}


@router.get("/left/{job_id}")
def left(job_id: str, ctx: AppContext = Depends(get_ctx)) -> dict:
    held = _held(ctx, job_id)
    report: namefill.Report = held["report"]
    return {"total": len(report.left), "items": [item.to_dict() for item in report.left[:namefill.SHOWN_LEFT]]}


@router.post("/apply")
def apply(body: ApplyBody, ctx: AppContext = Depends(get_ctx)) -> dict:
    held = _held(ctx, body.job_id)
    report: namefill.Report = held["report"]
    if body.everything and body.ids is not None:
        raise HTTPException(status_code=422, detail="Choose folders, or everything")
    if body.everything:
        kind = _kind(body.kind)
        chosen = [fix for fix in report.fixes if not kind or fix.kind == kind]
    else:
        by_id = {fix.id: fix for fix in report.fixes}
        wanted = list(dict.fromkeys(body.ids or []))
        if any(number not in by_id for number in wanted):
            raise HTTPException(status_code=422, detail="One of those folders is not in the list any more. Look again.")
        chosen = [by_id[number] for number in wanted]
    if not chosen:
        raise HTTPException(status_code=422, detail="Choose folders, or everything")
    if any(ctx.jobs.is_busy(kind) for kind in WRITING):
        raise HTTPException(status_code=409, detail="Songs are already being written or moved. Try again when that is done.")
    songs = len(namefill.merged(edit for fix in chosen for edit in fix.edits))

    def run(handle: JobHandle) -> dict[str, Any]:
        def progress(done: int, total: int) -> None:
            handle.update(done=done, total=total, message=f"{done:,} of {_plural(total, 'song')}")
            handle.check()

        with ctx.db() as conn:
            handle.update(message="Looking at the library one more time…")
            fresh = {fix.key: fix for fix in _plan(ctx, conn).fixes}
            plan: list[tuple[int, dict[str, Any]]] = []
            stale = 0
            for fix in chosen:
                current = fresh.get(fix.key)
                if current is None or current.edits != fix.edits:  # (it is not what the person was shown: it is not written)
                    stale += 1
                    continue
                plan.extend(fix.edits)  # (it is what was shown: the same as `current.edits`)
            result = tagedit.edit_each(conn, namefill.merged(plan), on_progress=progress)
        ctx.previews.pop("names", None)  # what was shown has been used up
        return {**result.to_dict(), "folders": len(chosen) - stale, "stale": stale}

    title = f"Writing names to the tags of {_plural(songs, 'song')}"
    return {"job": ctx.jobs.submit("tags", title, run).to_dict()}

"""Files that cannot be played, over HTTP: the albums that have songs whose file is only tags, and moving those files to the trash (where the way back is the trash) so that the music can be added again.

Nothing is moved without `confirm`, and each file is looked at again when its turn comes: a song that is not a file with no audio any more, or a file outside the library folders, is left alone and told."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from musictoolkit.ingest import unplayable
from musictoolkit.web.context import AppContext, get_ctx
from musictoolkit.web.jobs import JobHandle
from musictoolkit.web.routers.fixalbums import WRITING

router = APIRouter(prefix="/api/tools/unplayable")

PAGE = 20
MAX_PAGE = 100
BUSY = (*WRITING, "scan", "unplayable-trash")  # jobs that read or write the library's files: a scan that runs while files go to the trash would find them half way


class TrashBody(BaseModel):
    ids: list[int] | None = Field(default=None, max_length=200_000)
    everything: bool = False
    confirm: bool = False


def _plural(n: int, word: str) -> str:
    return f"{n:,} {word}{'' if n == 1 else 's'}"


@router.get("/info")
def info(ctx: AppContext = Depends(get_ctx)) -> dict:
    with ctx.db() as conn:
        figures = unplayable.summary(conn)
    return {"has_folders": bool(ctx.config.library.roots), **figures}


@router.get("/albums")
def albums(offset: int = 0, limit: int = PAGE, ctx: AppContext = Depends(get_ctx)) -> dict:
    offset, limit = max(0, offset), max(1, min(limit, MAX_PAGE))
    with ctx.db() as conn:
        found = unplayable.albums(conn)
    return {"total": len(found), "items": [album.to_dict() for album in found[offset:offset + limit]]}


@router.post("/trash")
def trash(body: TrashBody, ctx: AppContext = Depends(get_ctx)) -> dict:
    """Move the files of these songs (or of every song that is a file with no audio) to the trash, and forget the songs. Needs `confirm`."""
    if not body.confirm:
        raise HTTPException(status_code=422, detail="Confirm that these files should be moved to the trash")
    if body.everything == (body.ids is not None):
        raise HTTPException(status_code=422, detail="Choose songs, or everything")
    if any(ctx.jobs.is_busy(kind) for kind in BUSY):
        raise HTTPException(status_code=409, detail="The library is being read or written to. Try again when that is done.")
    with ctx.db() as conn:
        ids = [song_id for album in unplayable.albums(conn) for song_id in album.ids] if body.everything else list(dict.fromkeys(body.ids or []))
    if not ids:
        raise HTTPException(status_code=422, detail="There is nothing to move")
    roots = [Path(root) for root in ctx.config.library.roots]

    def run(handle: JobHandle) -> dict[str, Any]:
        def progress(done: int, total: int) -> None:
            handle.update(done=done, total=total, message=f"{done:,} of {_plural(total, 'file')}")

        with ctx.db() as conn:
            return unplayable.trash(conn, ids, roots, on_progress=progress, check=handle.check).to_dict()

    return {"job": ctx.jobs.submit("unplayable-trash", f"Moving {_plural(len(ids), 'file')} to the trash", run).to_dict()}

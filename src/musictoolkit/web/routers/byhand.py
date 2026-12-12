"""One song at a time, by hand, over HTTP: take songs out of the library (hidden, or their files to the trash), show hidden songs again, move songs to the album they belong to,
and let the fixes of albums change a song again (`ingest/byhand.py`).

Hiding is at once and touches no file. The trash and the move are jobs of the main lane, as the other jobs that write the songs' files are; the move is one undoable tag edit
(undoing it from the message or from Recent changes also takes the mark away: `routers/tags.py`)."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from musictoolkit.ingest import byhand, tagedit, tagwrite
from musictoolkit.web.context import AppContext, get_ctx
from musictoolkit.web.jobs import JobHandle
from musictoolkit.web.routers.fixalbums import WRITING

router = APIRouter(prefix="/api/byhand")

BUSY = (*WRITING, "scan", "unplayable-trash", "song-trash")  # jobs that read or write the songs' files
MAX_SONGS = 500
MAX_NAME = 300


class RemoveBody(BaseModel):
    ids: list[int] = Field(min_length=1, max_length=MAX_SONGS)
    how: Literal["hide", "trash"]
    confirm: bool = False


class ShowBody(BaseModel):
    path: str = Field(min_length=1, max_length=4096)


class MoveBody(BaseModel):
    ids: list[int] = Field(min_length=1, max_length=MAX_SONGS)
    album: str = Field(max_length=MAX_NAME)
    album_artist: str = Field(default="", max_length=MAX_NAME)


def _plural(n: int, word: str) -> str:
    return f"{n:,} {word}{'' if n == 1 else 's'}"


def _not_busy(ctx: AppContext) -> None:
    if any(ctx.jobs.is_busy(kind) for kind in BUSY):
        raise HTTPException(status_code=409, detail="Songs are being read or written to. Try again when that is done.")


@router.get("")
def info(ctx: AppContext = Depends(get_ctx)) -> dict:
    """The songs taken out by hand, and the songs placed in their albums by hand."""
    with ctx.db() as conn:
        return {"hidden": byhand.list_hidden(conn), "placed": byhand.list_placed(conn)}


@router.post("/remove")
def remove(body: RemoveBody, ctx: AppContext = Depends(get_ctx)) -> dict:
    """Take songs out of the library: `hide` (their files stay where they are, and scans leave them out) or `trash` (their files to the system's trash). Needs `confirm`."""
    if not body.confirm:
        raise HTTPException(status_code=422, detail="Confirm that these songs should be taken out of the library")
    ids = list(dict.fromkeys(body.ids))
    if body.how == "hide":
        with ctx.db() as conn:
            hidden = byhand.hide(conn, ids)
        if not hidden:
            raise HTTPException(status_code=404, detail="Those songs are not in the library")
        return {"hidden": hidden}
    _not_busy(ctx)
    roots = [Path(root) for root in ctx.config.library.roots]

    def run(handle: JobHandle) -> dict[str, Any]:
        with ctx.db() as conn:
            return byhand.trash(conn, ids, roots, check=handle.check).to_dict()

    return {"job": ctx.jobs.submit("song-trash", f"Moving {_plural(len(ids), 'song')} to the trash", run).to_dict()}


@router.post("/show")
def show(body: ShowBody, ctx: AppContext = Depends(get_ctx)) -> dict:
    """Show a hidden song again."""
    with ctx.db() as conn:
        if not byhand.show(conn, body.path):
            raise HTTPException(status_code=404, detail="That song is not hidden")
    return {"shown": True}


@router.post("/move")
def move(body: MoveBody, ctx: AppContext = Depends(get_ctx)) -> dict:
    """Move songs to an album: their Album (and Album artist, when given) tags are written as one undoable edit, and the fixes of albums leave them there from then on."""
    album, album_artist = body.album.strip(), body.album_artist.strip()
    if not album:
        raise HTTPException(status_code=422, detail="Name the album")
    _not_busy(ctx)
    changes: dict[str, Any] = {"album": album}
    if album_artist:
        changes["album_artist"] = album_artist
    try:
        changes = tagwrite.clean_changes(changes)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from None
    ids = list(dict.fromkeys(body.ids))

    def run(handle: JobHandle) -> dict[str, Any]:
        with ctx.db() as conn:
            result = tagedit.edit_tracks(conn, ids, changes, on_progress=lambda done, total: handle.update(done=done, total=total))
            placed = byhand.place(conn, [*result.edited_ids, *result.unchanged_ids], album, album_artist, result.batch_id if result.edited else None)
        return {**result.to_dict(), "placed": placed, "album": album, "moved": True}

    return {"job": ctx.jobs.submit("tags", f"Moving {_plural(len(ids), 'song')} to {album}", run).to_dict()}


@router.delete("/placed/{track_id}")
def unplace(track_id: int, ctx: AppContext = Depends(get_ctx)) -> dict:
    """Let the fixes of albums change this song again."""
    with ctx.db() as conn:
        if not byhand.unplace(conn, track_id):
            raise HTTPException(status_code=404, detail="That song is not placed by hand")
    return {"unplaced": True}

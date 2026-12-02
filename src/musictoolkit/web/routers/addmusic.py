"""Add music: the folder where new music is put, and the unpacking of the zips that are in it (ingest/unpack.py).

The program finds music only inside the library folders, so new music is put in `_new`, directly inside one of them. Unpacking opens the zips there, and the
scan that follows adds the songs, so that Organize files can then put them where they belong. Everything happens inside a library folder the person already
chose; nothing here takes a path from the request but the library folder's own name."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from musictoolkit import emptytrash, host
from musictoolkit.ingest import unpack
from musictoolkit.web.context import AppContext, get_ctx, library_root, same_path
from musictoolkit.web.jobs import JobHandle
from musictoolkit.web.routers.manage import submit_scan

router = APIRouter(prefix="/api/tools/add-music")


class FolderBody(BaseModel):
    root: str


class EmptyBody(FolderBody):
    confirm: str = ""


class UnpackBody(FolderBody):
    after: Literal["trash", "delete", "keep"] = "trash"  # what becomes of a zip once all of it is unpacked
    refresh: bool = True  # look for the songs when the unpacking is done


def _plural(n: int, word: str) -> str:
    return f"{n:,} {word}{'' if n == 1 else 's'}"


def _chosen(ctx: AppContext, requested: str) -> dict[str, Any] | None:
    """The library folder that was asked for; the first one that is connected when none was, or the one asked for is gone."""
    roots = [{"path": r, "available": Path(r).is_dir()} for r in ctx.config.library.roots]
    asked = next((r for r in roots if requested and same_path(r["path"], requested)), None)
    return asked or next((r for r in roots if r["available"]), None) or (roots[0] if roots else None)


@router.get("/info")
def info(root: str = "", ctx: AppContext = Depends(get_ctx)) -> dict:
    """The library folders, and what is waiting in the folder for new music inside the one that was asked for."""
    roots = [{"path": r, "available": Path(r).is_dir()} for r in ctx.config.library.roots]
    chosen = _chosen(ctx, root)
    folder = unpack.look(unpack.new_folder(Path(chosen["path"]))) if chosen and chosen["available"] else None
    return {
        "roots": roots, "root": chosen["path"] if chosen else "", "name": unpack.NEW_FOLDER, "kept": unpack.KEPT_FOLDER,
        "folder": folder.to_dict() if folder else None, "busy": ctx.jobs.is_busy("add-music"),
    }


@router.post("/folder")
def make_folder(body: FolderBody, ctx: AppContext = Depends(get_ctx)) -> dict:
    """Make the folder for new music, open to the group that copies music over (see the Linux guide), where it is not there yet."""
    root = library_root(ctx, body.root)
    try:
        folder = unpack.make_folder(unpack.new_folder(root))
    except OSError as error:
        raise HTTPException(status_code=409, detail=f"The folder could not be made ({error.strerror or error}).") from None
    return {"folder": unpack.look(folder).to_dict()}


@router.post("/unpack")
def start(body: UnpackBody, ctx: AppContext = Depends(get_ctx)) -> dict:
    root = library_root(ctx, body.root)
    folder = unpack.new_folder(root)
    if not folder.is_dir():
        raise HTTPException(status_code=409, detail="There is no folder for new music yet. Make it first.")
    if ctx.jobs.is_busy("add-music"):
        raise HTTPException(status_code=409, detail="Zips are already being unpacked")
    waiting = unpack.look(folder)
    if not waiting.zips:
        raise HTTPException(status_code=409, detail="There are no zips in the folder")

    def run(handle: JobHandle) -> dict[str, Any]:
        def progress(done: int, total: int, message: str) -> None:
            handle.update(done=done, total=total, message=message)

        result = unpack.unpack_folder(folder, after=body.after, progress=progress, check=handle.check)
        out: dict[str, Any] = {**result.to_dict(), "root": str(root), "after": body.after}
        if body.refresh and result.unpacked:
            out["scan"] = submit_scan(ctx, [str(root)], "Finding the new songs").to_dict()  # (queued behind this job: the songs are there by then)
        return out

    return {"job": ctx.jobs.submit("add-music", f"Unpacking {_plural(len(waiting.zips), 'zip')}", run).to_dict()}


def _drive_of(root: Path) -> dict[str, Any]:
    """The drive that a library folder is on: its mount point and what its trash holds."""
    return host.storage([str(root)])[0]


@router.get("/trash")
def trash_of(root: str = "", ctx: AppContext = Depends(get_ctx)) -> dict:
    """What the trash of the drive of a library folder holds (a zip that was unpacked is put there, and takes its room until the trash is emptied)."""
    chosen = _chosen(ctx, root)
    if not chosen or not chosen["available"]:
        return {"mount": "", "trash": None}
    drive = _drive_of(Path(chosen["path"]))
    return {"mount": drive.get("mount", ""), "trash": drive.get("trash")}


@router.post("/trash/empty")
def empty_trash(body: EmptyBody, ctx: AppContext = Depends(get_ctx)) -> dict:
    """Empties the trash of the drive of a library folder, for good. Only that trash: see emptytrash.py for what it never touches."""
    if body.confirm != "DELETE":
        raise HTTPException(status_code=422, detail="Type DELETE to empty the trash")
    root = library_root(ctx, body.root)
    drive = _drive_of(root)
    if not drive.get("mount") or drive.get("trash") is None:
        raise HTTPException(status_code=409, detail="There is nothing in the trash of that drive")
    if ctx.jobs.is_busy("add-music") or ctx.jobs.is_busy("trash"):
        raise HTTPException(status_code=409, detail="Zips are being unpacked, or the trash is being emptied. Try again when that is done.")
    mount = drive["mount"]

    def run(handle: JobHandle) -> dict[str, Any]:
        def progress(done: int, total: int) -> None:
            handle.update(done=done, total=total, message=f"{done:,} of {_plural(total, 'thing')} removed")

        return emptytrash.empty(mount, progress=progress, check=handle.check).to_dict()

    return {"job": ctx.jobs.submit("trash", f"Emptying the trash of {mount}", run).to_dict()}

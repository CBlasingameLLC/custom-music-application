"""Settings, Update: look for a newer version of the program, and ask the server to install it (musictoolkit/updates.py says how, and what the updater does).

The page asks for the version it was showing, and that is the only one that is installed: a release that came out since is shown first. While the app is doing
something that an update would cut off (a job that is running, a Jam), the request is refused and the page says why."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from musictoolkit.updates import Refused
from musictoolkit.web.context import AppContext, get_ctx

router = APIRouter(prefix="/api/system/update")


class UpdateBody(BaseModel):
    version: str  # the one the page showed


def _busy(ctx: AppContext) -> str | None:
    """Why the server should not be stopped right now, in words for the person; None when it may be."""
    active = ctx.jobs.active()
    if active:
        return f"“{active[0].title}” is still running, and an update would cut it off. Wait for it to finish, or stop it, and press the button again."
    if ctx.jam is not None and ctx.jam.view() is not None:
        return "A Jam is running, and an update would end it: the server is stopped for a minute. End the Jam first."
    return None


def _view(ctx: AppContext) -> dict[str, Any]:
    return ctx.updates.view(_busy(ctx))


@router.get("")
def look(ctx: AppContext = Depends(get_ctx)) -> dict[str, Any]:
    """What the card shows. GitHub is asked in the background when it is time to, so that a slow answer does not hold the page up."""
    ctx.updates.look_soon()
    return _view(ctx)


@router.post("/check")
def check(ctx: AppContext = Depends(get_ctx)) -> dict[str, Any]:
    """Ask GitHub now (the person pressed the button), and answer with what it said."""
    ctx.updates.look(force=True)
    return _view(ctx)


@router.post("")
def start(body: UpdateBody, ctx: AppContext = Depends(get_ctx)) -> dict[str, Any]:
    """Ask the updater to install the version the page showed. The updater does the rest; the page follows it by asking for the card again."""
    busy = _busy(ctx)
    if busy:
        raise HTTPException(status_code=409, detail=busy)
    try:
        ctx.updates.request(body.version)
    except Refused as refusal:
        raise HTTPException(status_code=refusal.status, detail=refusal.message) from None
    return _view(ctx)


@router.delete("")
def withdraw(ctx: AppContext = Depends(get_ctx)) -> dict[str, Any]:
    """Take back a request that the updater has not started on."""
    try:
        ctx.updates.withdraw()
    except Refused as refusal:
        raise HTTPException(status_code=refusal.status, detail=refusal.message) from None
    return _view(ctx)

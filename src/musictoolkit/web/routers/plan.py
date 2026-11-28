"""What to get next: the albums that would bring the most of what a person plays into their library (see musictoolkit.recommend.planner)."""

from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Depends, Response
from pydantic import BaseModel, Field

from musictoolkit.recommend import planner
from musictoolkit.web.context import AppContext, get_ctx

router = APIRouter(prefix="/api/plan")

Order = Literal["broad", "plays"]
Period = Literal["all", "3y", "1y"]


def _plan(ctx: AppContext, mode: str, period: str, limit: int) -> dict:
    with ctx.db() as conn:
        return planner.plan(conn, mode=mode, years=planner.PERIODS[period], limit=limit)


@router.get("")
def get_plan(mode: Order = "broad", period: Period = "all", limit: int = 100, ctx: AppContext = Depends(get_ctx)) -> dict:
    """The albums to get, in order, with what each brings in and how much of what is played the library would then hold."""
    return _plan(ctx, mode, period, limit)


@router.get("/export")
def export(format: Literal["csv", "md"] = "md", mode: Order = "broad", period: Period = "all", limit: int = 200, ctx: AppContext = Depends(get_ctx)) -> Response:
    """The list to take away: a spreadsheet, or text to paste into a message. Names and counts only."""
    answer = _plan(ctx, mode, period, limit)
    if format == "csv":
        body, media, name = "﻿" + planner.to_csv(answer), "text/csv; charset=utf-8", "what-to-get-next.csv"  # (the mark at the start is how Excel knows the accents are UTF-8)
    else:
        body, media, name = planner.to_markdown(answer), "text/markdown; charset=utf-8", "what-to-get-next.md"
    return Response(body.encode("utf-8"), media_type=media, headers={"Content-Disposition": f'attachment; filename="{name}"', "Cache-Control": "no-store"})


class AlbumBody(BaseModel):
    artist: str = Field(min_length=1, max_length=planner.MAX_NAME)
    album: str = Field(min_length=1, max_length=planner.MAX_NAME)
    reason: Literal["have", "skip"] = "skip"


@router.get("/hidden")
def hidden(ctx: AppContext = Depends(get_ctx)) -> dict:
    with ctx.db() as conn:
        return {"items": planner.hidden_list(conn)}


@router.post("/hide")
def hide(body: AlbumBody, ctx: AppContext = Depends(get_ctx)) -> dict:
    """Leave an album out of the list from now on: it is had somewhere else ("have"), or it is not wanted ("skip")."""
    with ctx.db() as conn:
        planner.hide(conn, body.artist, body.album, body.reason)
    return {"ok": True}


@router.post("/unhide")
def unhide(body: AlbumBody, ctx: AppContext = Depends(get_ctx)) -> dict:
    with ctx.db() as conn:
        return {"restored": planner.unhide(conn, body.artist, body.album)}


@router.delete("/saved")
def forget_saved(ctx: AppContext = Depends(get_ctx)) -> dict:
    """Forget the albums, songs and artists an import of Spotify's account data brought in. The plays are not touched."""
    with ctx.db() as conn:
        return {"removed": planner.forget_saved(conn)}

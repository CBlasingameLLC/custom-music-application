"""The remote: list the speakers (every open copy of the app), see what each is playing, and tell one what to do.

A speaker reports with `PUT /api/remote/speakers/{id}` and is answered with the commands waiting for it; a remote lists
the speakers with `GET /api/remote/speakers` and leaves a command with `POST /api/remote/speakers/{id}/commands`.
See musictoolkit/web/remote.py for how long things are kept.
"""

from __future__ import annotations

import re
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from musictoolkit.web.context import AppContext, get_ctx
from musictoolkit.web.remote import RemoteError

router = APIRouter(prefix="/api/remote")

SPEAKER_ID = r"[A-Za-z0-9_-]{8,64}"
MAX_QUEUE = 500  # songs of a speaker's queue that it reports, so that another device can take the music over


class Item(BaseModel):
    kind: str = Field("track", max_length=20)
    track_id: int | None = None
    title: str = Field("", max_length=200)
    artist: str = Field("", max_length=200)
    album: str = Field("", max_length=200)


class State(BaseModel):
    item: Item | None = None
    playing: bool = False
    position: float = Field(0, ge=0, le=86_400)
    duration: float = Field(0, ge=0, le=86_400)
    volume: float = Field(1, ge=0, le=1)
    muted: bool = False
    shuffle: bool = False
    repeat: Literal["off", "all", "one"] = "off"
    source: str = Field("", max_length=200)
    upcoming: list[Item] = Field(default_factory=list, max_length=6)
    queue: list[int] = Field(default_factory=list, max_length=MAX_QUEUE)  # the songs of the queue in playing order, from the one playing
    taken: list[int] = Field(default_factory=list, max_length=50)  # the commands it has done since its last report


class Report(BaseModel):
    name: str = Field(min_length=1, max_length=60)
    kind: Literal["phone", "tablet", "computer", "desktop-app", "tv", "other"] = "other"
    controllable: bool = True
    state: State = Field(default_factory=State)


class Command(BaseModel):
    action: Literal["play", "pause", "toggle", "next", "previous", "seek", "volume", "shuffle", "repeat", "play_tracks", "stop"]
    position: float | None = Field(None, ge=0, le=86_400)  # seek: where to
    volume: float | None = Field(None, ge=0, le=1)
    shuffle: bool | None = None
    repeat: Literal["off", "all", "one"] | None = None
    track_ids: list[int] | None = Field(None, min_length=1, max_length=MAX_QUEUE)  # play_tracks: what to play, in order
    start: int = Field(0, ge=0)  # play_tracks: which of them first
    at: float = Field(0, ge=0, le=86_400)  # play_tracks: from where in that song
    source: str = Field("", max_length=200)


NEEDS = {"seek": "position", "volume": "volume", "shuffle": "shuffle", "repeat": "repeat", "play_tracks": "track_ids"}


def _check(speaker_id: str) -> None:
    if not re.fullmatch(SPEAKER_ID, speaker_id):
        raise HTTPException(status_code=422, detail="not a speaker id")


@router.put("/speakers/{speaker_id}")
def report(speaker_id: str, body: Report, ctx: AppContext = Depends(get_ctx)) -> dict[str, Any]:
    _check(speaker_id)
    here = ctx.remote.report(speaker_id, body.name.strip(), body.kind, body.controllable, body.state.model_dump())
    there = ctx.upstream.report(speaker_id, body.model_dump()) if ctx.upstream.on else None
    if there is None:
        return here
    # (the other server's commands come after this one's; a speaker that does not take orders is not given them either)
    return {"commands": here["commands"] + (there["commands"] if body.controllable else []), "every": min(here["every"], there["every"])}


@router.delete("/speakers/{speaker_id}")
def leave(speaker_id: str, ctx: AppContext = Depends(get_ctx)) -> dict[str, bool]:
    _check(speaker_id)
    ctx.remote.leave(speaker_id)
    if ctx.upstream.on:
        ctx.upstream.leave(speaker_id)
    return {"ok": True}


@router.get("/upstream")
def upstream_status(ctx: AppContext = Depends(get_ctx)) -> dict[str, Any]:
    """Whether this app also reports to another server, and how that went last."""
    return {"server": ctx.config.remote.server, "on": ctx.upstream.on, **ctx.upstream.status}


@router.post("/upstream/test")
def upstream_test(ctx: AppContext = Depends(get_ctx)) -> dict[str, Any]:
    return ctx.upstream.check()


@router.get("/speakers")
def speakers(ctx: AppContext = Depends(get_ctx)) -> dict[str, Any]:
    return {"items": ctx.remote.speakers()}


@router.post("/speakers/{speaker_id}/commands", status_code=202)
def command(speaker_id: str, body: Command, ctx: AppContext = Depends(get_ctx)) -> dict[str, Any]:
    _check(speaker_id)
    needed = NEEDS.get(body.action)
    if needed and getattr(body, needed) is None:
        raise HTTPException(status_code=422, detail=f"{body.action} needs {needed}")
    if body.action == "play_tracks" and body.start >= len(body.track_ids or []):
        raise HTTPException(status_code=422, detail="start is past the end of track_ids")
    if body.action == "play_tracks":
        args = {"track_ids": body.track_ids, "start": body.start, "at": body.at, "source": body.source}
    else:
        args = {needed: getattr(body, needed)} if needed else {}
    try:
        return {"id": ctx.remote.command(speaker_id, body.action, args)}
    except RemoteError as error:
        raise HTTPException(status_code=error.status, detail=error.message) from None

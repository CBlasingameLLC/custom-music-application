"""The DJ's voice: whether it is set up, a clip asked for ahead of time (and found out about), the sound of one that is ready, and a try that says how fast this computer is."""

from __future__ import annotations

import re
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel, Field

from musictoolkit.voice.speaker import VoiceError
from musictoolkit.voice.words import Facts
from musictoolkit.web.context import AppContext, get_ctx
from musictoolkit.web.queries import tracks_by_ids

router = APIRouter(prefix="/api/voice")

CLIP_ID = re.compile(r"[0-9a-f]{24}")  # (matched whole: with `fullmatch`)
NOT_SET_UP = "The DJ has no voice yet: [voice] speak_command in config.toml says which program makes it (see the guide)"


def _speaker(ctx: AppContext):
    if ctx.voice is None:
        raise HTTPException(status_code=409, detail=NOT_SET_UP)
    return ctx.voice


class Prepare(BaseModel):
    track_id: int
    why: str = Field("", max_length=240)  # what the DJ counted for choosing it (its `why`)


@router.get("/status")
def status(ctx: AppContext = Depends(get_ctx)) -> dict[str, Any]:
    """Whether there is a voice, and what is known of it without making a sound."""
    if ctx.voice is None:
        return {"configured": False, "reason": NOT_SET_UP}
    return ctx.voice.status()


@router.post("/prepare")
def prepare(body: Prepare, ctx: AppContext = Depends(get_ctx)) -> dict[str, Any]:
    """Ask for the clip that goes before a song (it is made in the background): its id and how it stands. The song's own words (title, artist, album) are read from the library, not taken from the page."""
    speaker = _speaker(ctx)
    with ctx.db() as conn:
        found = tracks_by_ids(conn, [body.track_id])
    if not found:
        raise HTTPException(status_code=404, detail="That song is not in the library")
    song = found[0]
    return speaker.prepare(Facts.of(song["title"], song["artist"], song["album"], body.why), seed=song["id"])


@router.post("/try")
def try_it(ctx: AppContext = Depends(get_ctx)) -> Any:
    """Make a clip of a made-up song, here and now, and say how long each part took: for Settings, so that a person can hear it and see whether this computer is fast enough."""
    speaker = _speaker(ctx)
    try:
        return speaker.try_now()
    except VoiceError as error:
        return JSONResponse(status_code=200, content={"ok": False, "error": str(error)})


@router.get("/{clip_id}")
def clip_info(clip_id: str, ctx: AppContext = Depends(get_ctx)) -> dict[str, Any]:
    if not CLIP_ID.fullmatch(clip_id) and clip_id != "try":
        raise HTTPException(status_code=404, detail="There is no such clip")
    found = _speaker(ctx).info(clip_id)
    if found is None:
        raise HTTPException(status_code=404, detail="There is no such clip")
    return found


@router.get("/{clip_id}/audio")
def clip_audio(clip_id: str, ctx: AppContext = Depends(get_ctx)) -> FileResponse:
    """The sound of a clip that is ready (a WAV file: it answers Range requests, which is what a phone's player asks for)."""
    if not CLIP_ID.fullmatch(clip_id) and clip_id != "try":
        raise HTTPException(status_code=404, detail="There is no such clip")
    path = _speaker(ctx).path(clip_id)
    if path is None:
        raise HTTPException(status_code=404, detail="That clip is not ready")
    return FileResponse(path, media_type="audio/wav", headers={"Cache-Control": "private, max-age=86400"})

"""The Auto-DJ: the songs to add to the end of a queue, and the skips it learns from."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field

from musictoolkit.recommend import dj
from musictoolkit.web.context import AppContext, get_ctx
from musictoolkit.web.queries import tracks_by_ids

router = APIRouter(prefix="/api/dj")


class SetTag(BaseModel):
    """The set a song of the queue was in (what the DJ said of it when it added it)."""

    type: Literal["album", "artist", "genre", "era", "together", "rediscover", "fresh", "single"]
    key: str = Field("", max_length=300)


class NextSongs(BaseModel):
    count: int = Field(10, ge=1, le=dj.MAX_COUNT)
    mix: float = Field(0.5, ge=0, le=1)  # the slider: 0 Familiar, 0.5 Mixed, 1 New to you
    recent: list[int] = Field(default_factory=list, max_length=200)  # the songs of this sitting, the last one last
    queued: list[int] = Field(default_factory=list, max_length=500)  # the songs already waiting, in order
    kinds: list[Literal["familiar", "rediscover", "new"]] = Field(default_factory=list, max_length=100)  # of the last songs the DJ added
    seed: int = Field(0, ge=0, le=2**31)
    tz: int = Field(0, ge=-840, le=840)  # the listener's clock, in minutes east of UTC
    sets: bool = True  # play in sets (a run of an album, more of one artist ...) and not one song at a time
    tail: list[SetTag] = Field(default_factory=list, max_length=100)  # the set each of the last songs the DJ added was in, oldest first


class Skip(BaseModel):
    track_id: int
    ms_heard: int = Field(ge=0, le=24 * 3_600_000)


@router.post("/next")
def next_songs(body: NextSongs, ctx: AppContext = Depends(get_ctx)) -> dict:
    """What to add to the end of the queue, each song with its kind, the reasons it was chosen and (with sets) the set it is in: at least `count` songs, and the rest of the last set."""
    ask = dj.Ask(
        now=datetime.now(timezone.utc), count=body.count, mix=body.mix, recent=tuple(body.recent), queued=tuple(body.queued),
        kinds=tuple(body.kinds), seed=body.seed, offset_minutes=body.tz, sets=body.sets, tail=tuple((tag.type, tag.key) for tag in body.tail),
    )
    with ctx.db() as conn:
        answer = dj.next_songs(conn, ask)
        tracks = tracks_by_ids(conn, [p.track_id for p in answer.picks])
    picks = {p.track_id: p for p in answer.picks}
    for track in tracks:
        pick = picks[track["id"]]
        track["dj"] = {"kind": pick.kind, "why": pick.why, "reasons": pick.reasons, "reason": pick.own or pick.why}
        if pick.set is not None:
            track["dj"]["set"] = pick.set
    return {"tracks": tracks, "relaxed": answer.relaxed}


@router.post("/skip")
def note_skip(body: Skip, ctx: AppContext = Depends(get_ctx)) -> dict:
    """A song was left before it counted as a play. Written down only when it was left soon enough to say something."""
    with ctx.db() as conn:
        return {"noted": dj.record_skip(conn, body.track_id, body.ms_heard, datetime.now(timezone.utc))}


@router.get("/status")
def status(ctx: AppContext = Depends(get_ctx)) -> dict:
    """What the DJ has to draw on: songs of each kind, and the skips it has noted."""
    with ctx.db() as conn:
        return dj.status(conn, datetime.now(timezone.utc))


@router.delete("/skips")
def forget_skips(ctx: AppContext = Depends(get_ctx)) -> dict:
    with ctx.db() as conn:
        return {"removed": dj.forget_skips(conn)}

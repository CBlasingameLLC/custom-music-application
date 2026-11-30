"""The host's side of a Jam: start it, see who is in it, say yes to songs, take a guest out, end it. (The guests' side is a separate app: see musictoolkit/jam/gateway.py.)

The host's phone is what makes a Jam work: it plays the music, so it tells the server what is playing and what is next (`PUT /api/jam/now`, every few seconds) and is told in the same answer what
the guests have asked for, which it puts into its queue.
"""

from __future__ import annotations

import io
from typing import Any, Callable, Literal

from fastapi import APIRouter, Depends, HTTPException, Response
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from musictoolkit.jam.funnel import FunnelError
from musictoolkit.jam.store import JamError
from musictoolkit.web.context import AppContext, get_ctx
from musictoolkit.web.queries import tracks_by_ids

router = APIRouter(prefix="/api/jam")

NOT_HERE = "A Jam can be started from a server (mtk serve), where Tailscale is, and not from this app"


def _manager(ctx: AppContext):
    if ctx.jam is None:
        raise HTTPException(status_code=404, detail=NOT_HERE)
    return ctx.jam


def _run(action: Callable[[], Any]) -> Any:
    """What the manager answers, or the refusal in the words the screen shows (with what to do about it: `fix`, and where: `url`)."""
    try:
        return action()
    except FunnelError as error:
        return JSONResponse(status_code=409, content={"detail": error.message, "reason": error.reason, "fix": error.fix, "url": error.url})
    except JamError as error:
        return JSONResponse(status_code=error.status, content={"detail": error.message, "reason": error.reason})


class Start(BaseModel):
    mode: Literal["auto", "ask"] = "auto"  # add the guests' songs straight away, or ask first
    name: str = Field("", max_length=40)


class Upcoming(BaseModel):
    title: str = Field("", max_length=120)
    artist: str = Field("", max_length=120)
    by: str = Field("", max_length=40)  # the guest who asked for it, if one did


class Now(BaseModel):
    track_id: int | None = None
    title: str = Field("", max_length=120)
    artist: str = Field("", max_length=120)
    album: str = Field("", max_length=120)
    duration: float = Field(0, ge=0, le=86_400)
    position: float = Field(0, ge=0, le=86_400)
    playing: bool = False
    upcoming: list[Upcoming] = Field(default_factory=list, max_length=6)


class Queued(BaseModel):
    request_ids: list[int] = Field(max_length=50)


class Decision(BaseModel):
    approve: bool


class Mode(BaseModel):
    mode: Literal["auto", "ask"]


class Skipped(BaseModel):
    track_id: int


@router.get("/status")
def status(ctx: AppContext = Depends(get_ctx)) -> Any:
    """Whether a Jam can be offered here, and what is known beforehand about whether one can be started (for Settings)."""
    if ctx.jam is None:
        return {"available": False, "reason": NOT_HERE}
    return _run(ctx.jam.status)


@router.post("/try")
def try_it(ctx: AppContext = Depends(get_ctx)) -> Any:
    """Everything a Jam does short of making one, to see that it works before anybody is waiting."""
    return _run(_manager(ctx).try_it)


@router.get("")
def current(ctx: AppContext = Depends(get_ctx)) -> dict:
    return {"available": ctx.jam is not None, "jam": ctx.jam.view() if ctx.jam is not None else None}


@router.post("")
def start(body: Start, ctx: AppContext = Depends(get_ctx)) -> Any:
    return _run(lambda: {"jam": _manager(ctx).start(body.mode, body.name)})


@router.delete("")
def end(ctx: AppContext = Depends(get_ctx)) -> Any:
    return _run(_manager(ctx).end)


@router.put("/now")
def now(body: Now, ctx: AppContext = Depends(get_ctx)) -> Any:
    """What the host's phone is playing and what is next. The answer is the Jam as the host sees it, and the songs the guests asked for that are not in the queue yet."""
    manager = _manager(ctx)

    def work() -> dict[str, Any]:
        manager.store.set_now(body.model_dump())
        view = manager.view() or {}
        wanted = [q["track_id"] for q in view.get("queue", [])]
        with ctx.db() as conn:
            found = {t["id"]: t for t in tracks_by_ids(conn, wanted)} if wanted else {}
        return {**view, "tracks": found}

    return _run(work)


@router.post("/queued")
def queued(body: Queued, ctx: AppContext = Depends(get_ctx)) -> dict:
    _manager(ctx).store.mark_queued(body.request_ids)
    return {"ok": True}


@router.post("/requests/{request_id}")
def decide(request_id: int, body: Decision, ctx: AppContext = Depends(get_ctx)) -> dict:
    return {"done": _manager(ctx).store.decide(request_id, body.approve)}


@router.delete("/guests/{guest_id}")
def remove_guest(guest_id: str, ctx: AppContext = Depends(get_ctx)) -> dict:
    return {"removed": _manager(ctx).store.remove_guest(guest_id)}


@router.put("/mode")
def set_mode(body: Mode, ctx: AppContext = Depends(get_ctx)) -> Any:
    return _run(lambda: _manager(ctx).store.set_mode(body.mode) or {"mode": body.mode})


@router.post("/skip/ack")
def skip_done(body: Skipped, ctx: AppContext = Depends(get_ctx)) -> dict:
    _manager(ctx).store.ack_skip(body.track_id)
    return {"ok": True}


@router.get("/qr.svg")
def code(ctx: AppContext = Depends(get_ctx)) -> Response:
    """The address of the guests' page as a code to scan, drawn as a picture of squares (made here: nothing is sent anywhere to make it)."""
    view = _manager(ctx).view()
    if view is None:
        raise HTTPException(status_code=404, detail="There is no Jam running")
    import segno  # (only here: a desktop app that is not a server never gets this far)

    out = io.BytesIO()
    segno.make(view["url"], error="m").save(out, kind="svg", scale=8, border=2, dark="#111111", light="#ffffff", xmldecl=False, svgns=True, nl=False, title="Scan to join the Jam")
    return Response(out.getvalue(), media_type="image/svg+xml", headers={"Cache-Control": "no-store"})

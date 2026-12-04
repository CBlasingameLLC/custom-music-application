"""Album tracklists over HTTP: ask MusicBrainz in the background what each album holds, and list the albums that the library has only in part.

A look-up is a job (one request a second is all MusicBrainz allows, so a library of a thousand albums takes an hour or two): every album is kept as soon as it is answered, so a stop, or a failure of the
network, keeps what was done, and the next look-up goes on with the albums that are left. It needs the contact address that MusicBrainz asks every app to send (Settings)."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from musictoolkit.ingest import tracklistcache as cache
from musictoolkit.ingest import tracklists
from musictoolkit.integrations import musicbrainz_client
from musictoolkit.web import queries
from musictoolkit.web.context import AppContext, get_ctx
from musictoolkit.web.jobs import JobHandle

router = APIRouter(prefix="/api/tools/tracklists")

PAGE = 50
MAX_PAGE = 200
STOP_AFTER_FAILURES = 3  # answers in a row that failed, after which the look-up stops (the network is down, or MusicBrainz is not answering)
Say = Callable[[int, int, str | None], None]  # how a look-up says how far it is: albums done, albums to ask, and what it is asking now (None: no change)


class StartBody(BaseModel):
    album: str | None = None  # the key of one album: only that one, whether it was asked about or not
    force: bool = False  # every album, the ones that were found as well


def _plural(n: int, word: str) -> str:
    return f"{n:,} {word}{'' if n == 1 else 's'}"


@router.get("/info")
def info(ctx: AppContext = Depends(get_ctx)) -> dict:
    with ctx.db() as conn:
        figures = cache.summary(conn)
        short = cache.incomplete(conn)
    return {
        "contact_set": bool(ctx.config.musicbrainz.contact.strip()),
        **figures,
        "incomplete": {"albums": len(short), "songs": sum(one.missing for one in short)},
    }


@router.get("/albums")
def albums(offset: int = 0, limit: int = PAGE, ctx: AppContext = Depends(get_ctx)) -> dict:
    """The albums that the library has only in part, those that miss the most songs first."""
    offset, limit = max(0, offset), max(1, min(limit, MAX_PAGE))
    with ctx.db() as conn:
        short = cache.incomplete(conn)
    return {
        "total": len(short),
        "items": [
            {"key": queries.album_key(one.artist, one.album), "artist": one.artist, "album": one.album, "year": one.year, "have": one.have, "total": one.total, "missing": one.missing}
            for one in short[offset:offset + limit]
        ],
    }


@router.post("/start")
def start(body: StartBody, ctx: AppContext = Depends(get_ctx)) -> dict:
    cfg = ctx.config.musicbrainz
    if not cfg.contact.strip():
        raise HTTPException(status_code=409, detail="MusicBrainz asks every app to send a contact email with its requests. Add yours in Settings first.")
    if ctx.jobs.is_busy("tracklists") or ctx.jobs.is_busy("fixall"):
        raise HTTPException(status_code=409, detail="A look-up is already running")
    with ctx.db() as conn:
        if body.album:
            artist, album = queries.parse_album_key(body.album)
            songs = cache.songs_of(conn, artist, album)
            if not songs:
                raise HTTPException(status_code=404, detail="album not found")
            wanted = [(artist, album, len(songs))]
        else:
            wanted = cache.due(conn, cache.library_albums(conn), force=body.force)
    if not wanted:
        raise HTTPException(status_code=409, detail="Every album has been asked about already")
    one = wanted[0][1] if body.album else ""
    title = f"Looking up the tracklist of {one}" if one else f"Looking up {_plural(len(wanted), 'album')} on MusicBrainz"
    return {"job": ctx.jobs.submit("tracklists", title, lambda handle: ask_for_tracklists(ctx, handle, wanted), lane="network").to_dict()}


def ask_for_tracklists(ctx: AppContext, handle: JobHandle, wanted: list[tuple[str, str, int]], say: Say | None = None) -> dict[str, Any]:
    """Ask MusicBrainz, one album after the other, what each of `wanted` ((Album artist, Album, songs) of each) holds, and keep each answer as it comes: a stop, or three failures in a row,
    keeps what was done. What the job of `/start` does, and what *Fix everything* does as a step; `say` is where the progress goes (the job's, by default)."""
    say = say or (lambda done, total, message: handle.update(done=done, total=total, message=message))
    cfg = ctx.config.musicbrainz
    musicbrainz_client.configure(cfg.app_name, cfg.app_version, cfg.contact.strip())
    lookup = musicbrainz_client.Lookup()
    asked = found = nothing = failed = 0
    failures = 0
    stopped = ""
    total = len(wanted)
    with ctx.db() as conn:
        cache.rearrange(conn)  # (songs that came or went since: no network)
        conn.commit()
        for number, (artist, album, _count) in enumerate(wanted, start=1):
            handle.check()
            say(number - 1, total, f"{album} by {artist} ({number:,} of {total:,})")
            songs = cache.songs_of(conn, artist, album)
            try:
                result = tracklists.look_up(lookup, artist, album, songs)
            except Exception as exc:  # the network or the service: stop if it keeps happening
                failed += 1
                failures += 1
                handle.log(f"{album} by {artist}: {type(exc).__name__}")
                if failures >= STOP_AFTER_FAILURES:
                    stopped = f"MusicBrainz did not answer ({type(exc).__name__}); stopped after {_plural(asked, 'album')} of {total:,}."
                    break
                continue
            failures = 0
            asked += 1
            cache.save(conn, artist, album, result, len(songs))
            cache.arrange(conn, songs, tracklists.outline(songs, result.tracklist) if result else None)
            conn.commit()
            if result:
                found += 1
            else:
                nothing += 1
        say(asked, total, None)
    return {"asked": asked, "found": found, "none": nothing, "failed": failed, "stopped": stopped}

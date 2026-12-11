"""Fix albums: look for albums that the library holds in pieces, show what would be written, and write what is chosen as one undoable batch of tag edits.

Nothing is written until a look at the library exists and the person has chosen from it. Writing then looks at the library again, as it is at that moment, and writes only the
fixes that are still exactly what was shown: one that has changed since (a scan, an edit, a song moved) is skipped and told, never written in another form."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from musictoolkit.ingest import albumfix, albumnames, realalbum, tagedit, yearcache
from musictoolkit.ingest import years as yearsmod
from musictoolkit.integrations import musicbrainz_client
from musictoolkit.web.context import AppContext, get_ctx
from musictoolkit.web.jobs import JobHandle
from musictoolkit.web.queries import ALBUM_ARTIST_SQL, ALBUM_SQL

router = APIRouter(prefix="/api/tools/albums")

PAGE = 20
MAX_PAGE = 100
LEFT_SHOWN = 200  # albums that were left alone, listed (the report counts all of them)
STOP_AFTER_FAILURES = 3  # answers in a row that failed, after which asking MusicBrainz stops (the network is down, or it is not answering)
WRITING = ("tags", "organize", "organize-undo", "dedupe", "dedupe-restore", "dedupe-purge", "fixall")  # jobs that write or move the songs' files
Say = Callable[[int, int, str | None], None]  # how a job that asks MusicBrainz says how far it is: albums done, albums to ask, and what it is asking now (None: no change)
GROUPING = (
    "SELECT COUNT(*) AS albums, COALESCE(SUM(n = 1), 0) AS one_song FROM "
    f"(SELECT COUNT(*) AS n FROM tracks t WHERE t.is_missing = 0 GROUP BY {ALBUM_ARTIST_SQL}, {ALBUM_SQL})"
)


class ApplyBody(BaseModel):
    job_id: str
    ids: list[int] | None = Field(default=None, max_length=100_000)
    everything: bool = False
    kind: str = ""  # with everything: only the fixes of this kind


def _plural(n: int, word: str) -> str:
    return f"{n:,} {word}{'' if n == 1 else 's'}"


def _held(ctx: AppContext, job_id: str) -> dict[str, Any]:
    held = ctx.previews.get("albums")
    if not held or held["job_id"] != job_id:
        raise HTTPException(status_code=409, detail="That list is out of date. Look again.")
    return held


def _kind(kind: str) -> str:
    if kind and kind not in albumfix.KINDS:
        raise HTTPException(status_code=422, detail=f"kind must be one of {', '.join(albumfix.KINDS)}")
    return kind


def _plan(conn) -> albumfix.Report:
    """The library as it is now, with the albums that the listening history gives to the songs that have none, the albums that MusicBrainz gave to the songs that the history has nothing for,
    and the years that it gave for the albums that it was asked about."""
    songs = albumfix.load(conn)
    return albumfix.analyze(songs, albumnames.propose(songs, albumnames.read_history(conn)), yearcache.read_all(conn), found=realalbum.read_all(conn))


@router.get("/info")
def info(ctx: AppContext = Depends(get_ctx)) -> dict:
    held = ctx.previews.get("albums")
    with ctx.db() as conn:
        figures = conn.execute(GROUPING).fetchone()
        history = albumnames.describe(conn)
        found = realalbum.summary(conn)
        batches = tagedit.list_batches(conn, 5)
    return {
        "has_folders": bool(ctx.config.library.roots),
        "contact_set": bool(ctx.config.musicbrainz.contact.strip()),
        "albums": figures["albums"], "one_song": figures["one_song"], "history": history, "found": found, "batches": batches,
        # the last look, so leaving the page and coming back does not lose it
        "scan": {"job_id": held["job_id"], **held["summary"]} if held else None,
    }


@router.post("/scan")
def scan(ctx: AppContext = Depends(get_ctx)) -> dict:
    if not ctx.config.library.roots:
        raise HTTPException(status_code=409, detail="Add a music folder first")

    def run(handle: JobHandle) -> dict[str, Any]:
        handle.update(message="Reading the library…")
        with ctx.db() as conn:
            songs = albumfix.load(conn)
            handle.check()
            handle.update(message="Reading your listening history…")
            names = albumnames.propose(songs, albumnames.read_history(conn))
            history = albumnames.describe(conn)
            asked = yearcache.read_all(conn)
            found = realalbum.read_all(conn)
        handle.check()
        handle.update(message=f"Looking at {_plural(len(songs), 'song')}…")
        report = albumfix.analyze(songs, names, asked, found=found)
        summary = {**report.summary(), "history": history}
        ctx.previews["albums"] = {"job_id": handle.id, "report": report, "summary": summary}
        return summary

    return {"job": ctx.jobs.submit("albums-scan", "Looking for albums in pieces", run, lane="analyze").to_dict()}


@router.get("/fixes/{job_id}")
def fixes(job_id: str, kind: str = "", offset: int = 0, limit: int = PAGE, ctx: AppContext = Depends(get_ctx)) -> dict:
    held = _held(ctx, job_id)
    kind = _kind(kind)
    chosen = [fix for fix in held["report"].fixes if not kind or fix.kind == kind]
    offset, limit = max(0, offset), max(1, min(limit, MAX_PAGE))
    return {"total": len(chosen), "items": [fix.to_dict() for fix in chosen[offset:offset + limit]]}


@router.get("/index/{job_id}")
def index(job_id: str, ctx: AppContext = Depends(get_ctx)) -> dict:
    """Every album of the list in a few figures (its number, its kind, the songs written to and which they are), so that the page can count a choice without holding the whole list: a song that two
    albums write to (its artist and its album) is one song."""
    held = _held(ctx, job_id)
    return {"items": [{"id": fix.id, "kind": fix.kind, "suggested": fix.suggested, "changed": fix.changed, "song_ids": [song_id for song_id, _ in fix.edits]} for fix in held["report"].fixes]}


@router.get("/left/{job_id}")
def left(job_id: str, ctx: AppContext = Depends(get_ctx)) -> dict:
    held = _held(ctx, job_id)
    report: albumfix.Report = held["report"]
    return {"total": len(report.left), "items": [item.to_dict() for item in report.left[:LEFT_SHOWN]]}


@router.post("/apply")
def apply(body: ApplyBody, ctx: AppContext = Depends(get_ctx)) -> dict:
    held = _held(ctx, body.job_id)
    report: albumfix.Report = held["report"]
    if body.everything == (body.ids is not None):
        raise HTTPException(status_code=422, detail="Choose albums, or everything")
    if body.everything:
        kind = _kind(body.kind)
        chosen = [fix for fix in report.fixes if not kind or fix.kind == kind]
    else:
        by_id = {fix.id: fix for fix in report.fixes}
        wanted = list(dict.fromkeys(body.ids or []))
        if any(number not in by_id for number in wanted):
            raise HTTPException(status_code=422, detail="One of those albums is not in the list any more. Look again.")
        chosen = [by_id[number] for number in wanted]
    if not chosen:
        raise HTTPException(status_code=422, detail="Choose albums, or everything")
    if any(ctx.jobs.is_busy(kind) for kind in WRITING):
        raise HTTPException(status_code=409, detail="Songs are already being written or moved. Try again when that is done.")
    chosen.sort(key=lambda fix: fix.id)  # (in the order they were looked for: the artists first, and what an album writes after them is what a song ends with)
    songs = albumfix.written_songs(chosen)

    def run(handle: JobHandle) -> dict[str, Any]:
        def progress(done: int, total: int) -> None:
            handle.update(done=done, total=total, message=f"{done:,} of {_plural(total, 'song')}")
            handle.check()

        with ctx.db() as conn:
            handle.update(message="Looking at the library one more time…")
            fresh = {fix.key: fix for fix in _plan(conn).fixes}
            shown = [fix for fix in chosen if fix.key in fresh and fresh[fix.key].edits == fix.edits]  # (what is not what the person was shown is not written)
            stale = len(chosen) - len(shown)
            result = tagedit.edit_each(conn, albumfix.merged(shown), on_progress=progress)  # (a song that two fixes write to is written once, with both)
        ctx.previews.pop("albums", None)  # what was shown has been used up
        return {**result.to_dict(), "albums": len(chosen) - stale, "stale": stale}

    kinds = {fix.kind for fix in chosen}
    what = "titles" if kinds == {"numbered"} else "album tags and titles" if "numbered" in kinds else "album tags"  # (what the task list says: the title of a song is not an album tag)
    title = f"Writing {what} to {_plural(songs, 'song')}"
    return {"job": ctx.jobs.submit("tags", title, run).to_dict()}


class AskBody(BaseModel):
    job_id: str


@router.post("/years/ask")
def ask_years(body: AskBody, ctx: AppContext = Depends(get_ctx)) -> dict:
    """Ask MusicBrainz, in the background, the year of each album of the look whose songs say a year that cannot be right and nothing else says which it is. What it answers is kept as it comes
    (a stop, or a failure of the network, keeps what was done); the page then looks again, and the songs of the albums it knows are given the year."""
    held = _held(ctx, body.job_id)
    cfg = ctx.config.musicbrainz
    if not cfg.contact.strip():
        raise HTTPException(status_code=409, detail="MusicBrainz asks every app to send a contact email with its requests. Add yours in Settings first.")
    wanted = yearcache.unique(held["report"].ask_years)  # (an album once, however its songs spell it)
    if not wanted:
        raise HTTPException(status_code=409, detail="There is no album to ask about")
    if ctx.jobs.is_busy("years") or ctx.jobs.is_busy("fixall"):
        raise HTTPException(status_code=409, detail="MusicBrainz is already being asked")

    return {"job": ctx.jobs.submit("years", f"Asking MusicBrainz for the year of {_plural(len(wanted), 'album')}", lambda handle: ask_for_years(ctx, handle, wanted), lane="network").to_dict()}


def ask_for_years(ctx: AppContext, handle: JobHandle, wanted: list[tuple[str, str]], say: Say | None = None) -> dict[str, Any]:
    """Ask MusicBrainz, one album after the other, the year of each of `wanted` ((Album artist, Album) of each), and keep each answer as it comes: a stop, or three failures in a row (the network
    is down, or it is not answering), keeps what was done. What the job of `/years/ask` does, and what *Fix everything* does as a step; `say` is where the progress goes (the job's, by default)."""
    say = say or (lambda done, total, message: handle.update(done=done, total=total, message=message))
    cfg = ctx.config.musicbrainz
    musicbrainz_client.configure(cfg.app_name, cfg.app_version, cfg.contact.strip())
    lookup = musicbrainz_client.Lookup()
    last = yearsmod.last_year()
    asked = found = nothing = failed = failures = 0
    stopped = ""
    total = len(wanted)
    with ctx.db() as conn:
        for number, (artist, album) in enumerate(wanted, start=1):
            handle.check()
            say(number - 1, total, f"{album} by {artist} ({number:,} of {total:,})")
            try:
                year, group = yearcache.look_up(lookup, artist, album, last)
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
            yearcache.save(conn, artist, album, year, group)
            conn.commit()
            if year:
                found += 1
            else:
                nothing += 1
        say(asked, total, None)
    return {"asked": asked, "found": found, "none": nothing, "failed": failed, "stopped": stopped}


@router.post("/found/ask")
def ask_found(body: AskBody, ctx: AppContext = Depends(get_ctx)) -> dict:
    """Ask MusicBrainz, in the background, which album each song of the look that has lost its own is on (see `ingest/realalbum.py`). What it answers is kept as it comes (a stop, or a failure of
    the network, keeps what was done); the page then looks again, and the songs it knows an album for are offered that album, with the number of the song on it and the year it came out."""
    held = _held(ctx, body.job_id)
    cfg = ctx.config.musicbrainz
    if not cfg.contact.strip():
        raise HTTPException(status_code=409, detail="MusicBrainz asks every app to send a contact email with its requests. Add yours in Settings first.")
    with ctx.db() as conn:
        known = realalbum.read_all(conn)
    wanted = [pair for pair in held["report"].ask_found if realalbum.keys(*pair) not in known]  # (a song once, however its songs spell it: the look made them so; and not one that was answered since)
    if not wanted:
        raise HTTPException(status_code=409, detail="There is no song to ask about")
    if ctx.jobs.is_busy("song-albums") or ctx.jobs.is_busy("fixall"):
        raise HTTPException(status_code=409, detail="MusicBrainz is already being asked")

    title = f"Asking MusicBrainz for the album of {_plural(len(wanted), 'song')}"
    return {"job": ctx.jobs.submit("song-albums", title, lambda handle: ask_for_albums(ctx, handle, wanted), lane="network").to_dict()}


def ask_for_albums(ctx: AppContext, handle: JobHandle, wanted: list[tuple[str, str]], say: Say | None = None) -> dict[str, Any]:
    """Ask MusicBrainz, one song after the other, which albums each of `wanted` ((artist, title) of each) is on, and keep each answer as it comes: a stop, or three failures in a row (the network
    is down, or it is not answering), keeps what was done. What the job of `/found/ask` does, and what *Fix everything* does as a step; `say` is where the progress goes (the job's, by default).
    `found` counts the songs that MusicBrainz knows an album of (an album, an EP) and `none` those it has none for."""
    say = say or (lambda done, total, message: handle.update(done=done, total=total, message=message))
    cfg = ctx.config.musicbrainz
    musicbrainz_client.configure(cfg.app_name, cfg.app_version, cfg.contact.strip())
    lookup = musicbrainz_client.Lookup()
    asked = found = nothing = failed = failures = 0
    stopped = ""
    total = len(wanted)
    with ctx.db() as conn:
        for number, (artist, title) in enumerate(wanted, start=1):
            handle.check()
            say(number - 1, total, f"{title} by {artist} ({number:,} of {total:,})")
            try:
                candidates = realalbum.look_up(lookup, artist, title)
            except Exception as exc:  # the network or the service: stop if it keeps happening
                failed += 1
                failures += 1
                handle.log(f"{title} by {artist}: {type(exc).__name__}")
                if failures >= STOP_AFTER_FAILURES:
                    stopped = f"MusicBrainz did not answer ({type(exc).__name__}); stopped after {_plural(asked, 'song')} of {total:,}."
                    break
                continue
            failures = 0
            asked += 1
            realalbum.save(conn, artist, title, candidates)
            conn.commit()
            if candidates:
                found += 1
            else:
                nothing += 1
        say(asked, total, None)
    return {"asked": asked, "found": found, "none": nothing, "failed": failed, "stopped": stopped}


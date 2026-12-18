"""Fix everything over HTTP: look at the library once for what each fix would do, then run the steps that are chosen, one after another, as one job.

Nothing is written until a look at the library exists and the person has chosen from it: the look is a job of its own (`POST /plan`) and what it found (counts, no names) is what the page shows
first. Running (`POST /start`) takes the steps that were chosen from that look and does each of them as it would be done by its own tool, on the library as it is by then, writing as one undoable
batch for each step. `ingest/fixall.py` says what the steps are and what they wrote; the part that does them is here, because it needs the job."""

from __future__ import annotations

import logging
import traceback
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from musictoolkit.ingest import albumfix, fixall, namefill, realalbum, tagedit, tagger, workalbums, yearcache
from musictoolkit.ingest import tracklistcache as cache
from musictoolkit.ingest import years as yearsmod
from musictoolkit.integrations import musicbrainz_client
from musictoolkit.web.context import AppContext, get_ctx
from musictoolkit.web.jobs import JobCancelled, JobHandle
from musictoolkit.web.routers import fixalbums, tracklists
from musictoolkit.web.routers.fixalbums import WRITING

logger = logging.getLogger("musictoolkit")

router = APIRouter(prefix="/api/tools/fixall")

ASKING = ("enrich", "years", "tracklists", "song-albums", "mix-facts")  # the other jobs that ask MusicBrainz: one at a time, so that it is not asked twice as fast as it allows


class StartBody(BaseModel):
    job_id: str
    steps: list[str] = Field(max_length=20)


def _plural(n: int, word: str) -> str:
    return f"{n:,} {word}{'' if n == 1 else 's'}"


def _held(ctx: AppContext, job_id: str) -> dict[str, Any]:
    held = ctx.previews.get("fixall")
    if not held or held["job_id"] != job_id:
        raise HTTPException(status_code=409, detail="That look is out of date. Look again.")
    return held


def _roots(ctx: AppContext) -> list[str]:
    return [str(root) for root in ctx.config.library.roots]


@router.get("/info")
def info(ctx: AppContext = Depends(get_ctx)) -> dict:
    held = ctx.previews.get("fixall")
    with ctx.db() as conn:
        last = fixall.recall(conn)
    return {
        "has_folders": bool(ctx.config.library.roots), "contact_set": bool(ctx.config.musicbrainz.contact.strip()),
        "steps": [{"key": key, "title": fixall.TITLES[key], "network": key in fixall.NETWORK} for key in fixall.STEPS],
        # the last look, so leaving the page and coming back does not lose it; and the last run, with what each step wrote and what can still be undone
        "plan": {"job_id": held["job_id"], **held["summary"]} if held else None,
        "last": last,
    }


@router.post("/plan")
def look(ctx: AppContext = Depends(get_ctx)) -> dict:
    if not ctx.config.library.roots:
        raise HTTPException(status_code=409, detail="Add a music folder first")

    def run(handle: JobHandle) -> dict[str, Any]:
        handle.update(message="Reading the names of the files…")
        with ctx.db() as conn:
            songs = namefill.load(conn)
            asked = yearcache.read_all(conn)
            albums_in = albumfix.load(conn)
            found = realalbum.read_all(conn)
        handle.check()
        names = namefill.analyze(songs, _roots(ctx))
        handle.check()
        handle.update(message="Looking at the albums…")
        albums = albumfix.analyze(albums_in, {}, asked)  # (without what the history or MusicBrainz name: those are guesses, and are written by their own step or left to Fix albums)
        named, to_ask = realalbum.propose(albums_in, {}, found, yearsmod.last_year())
        handle.check()
        cut = fixall.pieces(workalbums.candidates(albums_in))  # (a suggestion only: looked at and written in Mark and fix by hand)
        handle.check()
        handle.update(message="Counting what MusicBrainz could be asked…")
        with ctx.db() as conn:
            to_look_up = tagger.summary(conn)["to_look_up"]
            waiting = tagger.list_proposals(conn, 0, 1, fixall.GOOD_MATCH, False)["total"]
            due = len(cache.due(conn, cache.library_albums(conn)))
        steps = fixall.plan(
            names=names, albums=albums, to_look_up=to_look_up, waiting=waiting, due=due, contact=bool(ctx.config.musicbrainz.contact.strip()), lost_asks=len(to_ask), lost_named=len(named)
        )
        summary = {"songs": len(albums_in), "steps": steps, "pieces": cut}
        ctx.previews["fixall"] = {"job_id": handle.id, "summary": summary}
        return summary

    return {"job": ctx.jobs.submit("fixall-plan", "Looking at the library", run, lane="analyze").to_dict()}


@router.post("/start")
def start(body: StartBody, ctx: AppContext = Depends(get_ctx)) -> dict:
    _held(ctx, body.job_id)
    unknown = [key for key in body.steps if key not in fixall.STEPS]
    if unknown:
        raise HTTPException(status_code=422, detail=f"steps must be among {', '.join(fixall.STEPS)}")
    chosen = [key for key in fixall.STEPS if key in body.steps]  # (in the order they run, whatever order they were asked in)
    if not chosen:
        raise HTTPException(status_code=422, detail="Choose the steps to run")
    if any(key in fixall.NETWORK for key in chosen) and not ctx.config.musicbrainz.contact.strip():
        raise HTTPException(status_code=409, detail=fixall.NEEDS_CONTACT)
    if any(ctx.jobs.is_busy(kind) for kind in (*WRITING, *ASKING)):
        raise HTTPException(status_code=409, detail="Songs are already being written or looked up. Try again when that is done.")
    title = f"Fixing the library ({_plural(len(chosen), 'step')})"
    return {"job": ctx.jobs.submit("fixall", title, lambda handle: _run(ctx, handle, chosen)).to_dict()}


# ------------------------------------------------------------ running


class _Where:
    """What the job says of where it is: the step it is in, of how many, and how far in that step (the job's bar counts a hundred for each step)."""

    def __init__(self, handle: JobHandle, steps: int) -> None:
        self.handle, self.steps, self.number, self.title = handle, steps, 0, ""

    def begin(self, number: int, key: str) -> None:
        self.number, self.title = number, fixall.TITLES[key]
        self.handle.update(done=number * 100, total=self.steps * 100, message=self._said())

    def _said(self, message: str = "") -> str:
        return f"Step {self.number + 1} of {self.steps}: {self.title}" + (f" · {message}" if message else "")

    def say(self, done: int, total: int, message: str | None = None) -> None:
        inside = min(99, 100 * done // total) if total else 0
        self.handle.update(done=self.number * 100 + inside, total=self.steps * 100, message=None if message is None else self._said(message))

    def songs(self, done: int, total: int) -> None:
        self.say(done, total, f"{done:,} of {_plural(total, 'song')}")
        self.handle.check()  # (a stop is noticed between two files)

    def looked_up(self, done: int, total: int) -> None:
        self.say(done, total, f"{done:,} of {_plural(total, 'song')} looked up")
        self.handle.check()


def _written(result: tagedit.EditResult) -> dict[str, Any]:
    return {"edited": result.edited, "unchanged": result.unchanged, "errors": len(result.errors)}


def _complaint(result: tagedit.EditResult) -> str:
    """What to say of the songs that could not be written to (a file that is read-only, one that is gone): how many, and the first of them."""
    if not result.errors:
        return ""
    first = result.errors[0]
    return f"{_plural(len(result.errors), 'song')} could not be written to. For example {first['title'] or 'a song'}: {first['error']}"


def _trouble(asked: dict[str, Any], noun: str = "album") -> str:
    """What to say when MusicBrainz was asked about albums (or songs) and did not answer for some: that it stopped answering, or for how many it did not."""
    if asked["stopped"]:
        return asked["stopped"]
    return f"MusicBrainz did not answer for {_plural(asked['failed'], noun)}." if asked["failed"] else ""


def _names(ctx: AppContext, handle: JobHandle, where: _Where) -> tuple[str, dict[str, Any], str]:
    with ctx.db() as conn:
        report = namefill.analyze(namefill.load(conn), _roots(ctx))
        certain = [fix for fix in report.fixes if fix.kind in fixall.NAME_KINDS]
        result = tagedit.edit_each(conn, namefill.merged(edit for fix in certain for edit in fix.edits), on_progress=where.songs)
    detail = {**_written(result), "folders": len(certain), "guesses": sum(1 for fix in report.fixes if fix.kind not in fixall.NAME_KINDS)}
    return ("partial" if result.errors else "done"), detail, _complaint(result)


def _tags(ctx: AppContext, handle: JobHandle, where: _Where) -> tuple[str, dict[str, Any], str]:
    cfg = ctx.config.musicbrainz
    musicbrainz_client.configure(cfg.app_name, cfg.app_version, cfg.contact.strip())
    with ctx.db() as conn:
        found = tagger.propose_tags(conn, None, on_progress=where.looked_up, limit=None, persist=True)
        handle.check()
        result = tagger.apply_proposals(conn, None, fixall.GOOD_MATCH, False, where.songs)
        left = tagger.summary(conn)["pending"]  # (the matches that are less sure wait in Fix missing tags for a person to look at)
    detail = {**_written(result), "matches": len(found.proposals), "no_match": found.skipped_no_match, "lookup_errors": found.errors, "left": left}
    note = _complaint(result) or (f"{_plural(found.errors, 'song')} could not be looked up (MusicBrainz did not answer)." if found.errors else "")
    return ("partial" if result.errors or found.errors else "done"), detail, note


NOT_ASKED = {"asked": 0, "found": 0, "none": 0, "failed": 0, "stopped": ""}


def _songalbums(ctx: AppContext, handle: JobHandle, where: _Where) -> tuple[str, dict[str, Any], str]:
    """Ask MusicBrainz which album each song that has lost its own is on, and give each song the album it says (and the number of the song on it, its disc and the year). Only the songs it was
    asked about are written to, and only what gives them their album: the albums that are joined and the years are the business of the steps after this one."""
    last = yearsmod.last_year()
    with ctx.db() as conn:
        wanted = realalbum.propose(albumfix.load(conn), {}, realalbum.read_all(conn), last)[1]
    asked = fixalbums.ask_for_albums(ctx, handle, wanted, say=where.say) if wanted else dict(NOT_ASKED)
    with ctx.db() as conn:  # (what MusicBrainz said is looked at again, as the library is now: the songs it knows an album for are given it)
        songs = albumfix.load(conn)
        found = realalbum.read_all(conn)
        named = realalbum.propose(songs, {}, found, last)[0]
        report = albumfix.analyze(songs, {}, yearcache.read_all(conn), found=found)
        edits = albumfix.edits_for([fix for fix in report.fixes if fix.kind in fixall.REAL_ALBUM_KINDS], named)
        result = tagedit.edit_each(conn, edits, on_progress=where.songs)
    detail = {**_written(result), **asked, "named": len(named)}
    trouble = _trouble(asked, "song")
    return ("partial" if trouble or result.errors else "done"), detail, trouble or _complaint(result)


def _albums(ctx: AppContext, handle: JobHandle, where: _Where) -> tuple[str, dict[str, Any], str]:
    with ctx.db() as conn:
        report = albumfix.analyze(albumfix.load(conn), {}, yearcache.read_all(conn))
        whole = [fix for fix in report.fixes if fix.kind in fixall.ALBUM_KINDS]
        result = tagedit.edit_each(conn, albumfix.merged(whole), on_progress=where.songs)
    detail = {**_written(result), "kinds": {kind: sum(1 for fix in whole if fix.kind == kind) for kind in fixall.ALBUM_KINDS}, "left": len(report.left)}
    return ("partial" if result.errors else "done"), detail, _complaint(result)


def _years(ctx: AppContext, handle: JobHandle, where: _Where) -> tuple[str, dict[str, Any], str]:
    with ctx.db() as conn:
        wanted = yearcache.unique(albumfix.analyze(albumfix.load(conn), {}, yearcache.read_all(conn)).ask_years)
    asked = fixalbums.ask_for_years(ctx, handle, wanted, say=where.say) if wanted else dict(NOT_ASKED)
    with ctx.db() as conn:  # (the albums that MusicBrainz gave a year for are looked at again, and the songs of them are given it)
        report = albumfix.analyze(albumfix.load(conn), {}, yearcache.read_all(conn))
        years = [fix for fix in report.fixes if fix.kind == "years"]
        result = tagedit.edit_each(conn, albumfix.merged(years), on_progress=where.songs)
    detail = {**_written(result), **asked, "albums": len(years)}
    trouble = _trouble(asked)
    return ("partial" if trouble or result.errors else "done"), detail, trouble or _complaint(result)


def _tracklists(ctx: AppContext, handle: JobHandle, where: _Where) -> tuple[str, dict[str, Any], str]:
    with ctx.db() as conn:
        wanted = cache.due(conn, cache.library_albums(conn))
    asked = tracklists.ask_for_tracklists(ctx, handle, wanted, say=where.say) if wanted else dict(NOT_ASKED)
    trouble = _trouble(asked)
    return ("partial" if trouble else "done"), asked, trouble


RUNNERS = {"names": _names, "tags": _tags, "songalbums": _songalbums, "albums": _albums, "years": _years, "tracklists": _tracklists}


def _run(ctx: AppContext, handle: JobHandle, chosen: list[str]) -> dict[str, Any]:
    """Do the chosen steps, one after another. A step that fails is told and the next one is done (each looks at the library as it is, so it does not need what the one before did); a stop
    ends the run where it is, and what was written stays written and can be undone. The run is kept after every step, so that a restart in the middle does not lose what can be undone."""
    run = fixall.started(chosen)
    where = _Where(handle, len(chosen))
    for number, key in enumerate(chosen):
        where.begin(number, key)
        with ctx.db() as conn:
            since = fixall.mark(conn)
        status, detail, note = "stopped", {}, ""
        try:
            handle.check()
            status, detail, note = RUNNERS[key](ctx, handle, where)
        except JobCancelled:
            note = "Stopped here."
        except Exception as exc:  # (what went wrong in one step is not why the others cannot be done)
            logger.error("Fix everything: the step %s failed", key, exc_info=True)
            handle.log(traceback.format_exc())
            status, note = "failed", f"{type(exc).__name__}: {exc}"
        with ctx.db() as conn:
            songs, batches = fixall.written_since(conn, since)
            run["steps"].append(fixall.step_result(key, status, songs=songs, batches=batches, detail=detail, note=note))
            run["cancelled"] = status == "stopped"
            fixall.remember(conn, run)
        if status == "stopped":
            break
    run = fixall.finished(run)
    with ctx.db() as conn:
        fixall.remember(conn, run)
    ctx.previews.pop("fixall", None)  # what was shown has been used up
    return run

"""Better mixes over HTTP: what the mixes can tell of the library, and asking MusicBrainz, in the background, for what they cannot.

A mix of a kind of music or of a decade holds only the songs that are known to be of it (`web/mixes.py`), so a song with no genre and an artist that none of the genres places, or with no year that can
be right, is in none of them. MusicBrainz knows the kind of music of an artist (the tags that people gave it) and the year a song first came out. Asking is a job, one question a second: every
answer is kept as soon as it is given, so a stop, or a failure of the network, keeps what was done, and the next time only the rest is asked. Nothing is written to a song (`ingest/mixfacts.py`).
The same job runs by itself whenever there is something to ask (`web/bettermixes_job.py`), and what the last run did is kept for the page."""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, Depends, HTTPException

from musictoolkit.ingest import artistgenres, mixfacts, originalyear
from musictoolkit.integrations import musicbrainz_client
from musictoolkit.recommend import genres
from musictoolkit.web import bettermixes_job
from musictoolkit.web.context import AppContext, get_ctx
from musictoolkit.web.jobs import Job, JobCancelled, JobHandle

router = APIRouter(prefix="/api/tools/mixes")

KIND = "mix-facts"
STOP_AFTER_FAILURES = 3  # answers in a row that failed, after which asking stops (the network is down, or MusicBrainz is not answering)
ASKING = ("enrich", "years", "tracklists", "song-albums", KIND, "fixall")  # the jobs that ask MusicBrainz: one at a time, so that it is not asked faster than it allows
Say = Callable[[int, int, str | None], None]  # how the job says how far it is: questions done, questions to ask, and what it is asking now (None: no change)


def _plural(n: int, word: str) -> str:
    return f"{n:,} {word}{'' if n == 1 else 's'}"


@router.get("/info")
def info(ctx: AppContext = Depends(get_ctx)) -> dict:
    """What the mixes know of the library (how many songs have a kind of music and a decade, and by what), what was asked of MusicBrainz, and what is left to ask."""
    with ctx.db() as conn:
        return {"contact_set": bool(ctx.config.musicbrainz.contact.strip()), **mixfacts.status(conn), "auto": bettermixes_job.status(conn, ctx.config)}


@router.post("/ask")
def ask(ctx: AppContext = Depends(get_ctx)) -> dict:
    """Ask MusicBrainz, in the background, the kind of music of each artist with a song that no genre places, and the year each song with no year that can be right first came out."""
    cfg = ctx.config.musicbrainz
    if not cfg.contact.strip():
        raise HTTPException(status_code=409, detail="MusicBrainz asks every app to send a contact email with its requests. Add yours in Settings first.")
    if any(ctx.jobs.is_busy(kind) for kind in ASKING):
        raise HTTPException(status_code=409, detail="MusicBrainz is already being asked")
    with ctx.db() as conn:
        todo = mixfacts.plan(conn)
    if not todo.questions:
        raise HTTPException(status_code=409, detail="There is nothing to ask MusicBrainz")
    return {"job": submit_ask(ctx, todo, how="manual").to_dict()}


def submit_ask(ctx: AppContext, todo: mixfacts.Plan, how: str) -> Job:
    """Queue the job that asks MusicBrainz what is left to ask (network lane), keeping when it started and how ("manual", or "auto": by itself), and how it ended. `todo` names the job; what
    is asked is worked out again when it starts, so that a job queued behind another one (the person's, and one by itself) asks only what the first did not."""
    title = f"Asking MusicBrainz{' by itself' if how == 'auto' else ''} about {_plural(len(todo.artists), 'artist')} and {_plural(len(todo.songs), 'song')}"

    def run(handle: JobHandle) -> dict[str, Any]:
        with ctx.db() as conn:
            left = mixfacts.plan(conn)
            if not left.questions:  # the job before it asked everything: nothing ran, and what the last run did is still what the page says
                return {"artists": 0, "placed": 0, "songs": 0, "dated": 0, "failed": 0, "stopped": ""}
            bettermixes_job.remember(conn, started=_stamp(), how=how, finished=None, outcome=None, result=None)
        outcome, result = "failed", None
        try:
            result = ask_for_mixes(ctx, handle, left)
            outcome = "no answer" if result["stopped"] else "done"
            return result
        except JobCancelled:
            outcome = "stopped"
            raise
        finally:
            with ctx.db() as conn:
                bettermixes_job.remember(conn, finished=_stamp(), outcome=outcome, result=result)

    return ctx.jobs.submit(KIND, title, run, lane="network")


def _stamp() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def ask_for_mixes(ctx: AppContext, handle: JobHandle, todo: mixfacts.Plan, say: Say | None = None) -> dict[str, Any]:
    """Ask MusicBrainz, one question after the other, the kind of music of each artist of `todo` and then the first year of each song of it, and keep each answer as it comes: a stop, or three
    failures in a row (the network is down, or it is not answering), keeps what was done. `say` is where the progress goes (the job's, by default).
    `artists` and `songs` are how many were answered, `placed` how many artists got a kind of music from it, `dated` how many songs got a year, and `failed` how many answers did not come."""
    say = say or (lambda done, total, message: handle.update(done=done, total=total, message=message))
    cfg = ctx.config.musicbrainz
    musicbrainz_client.configure(cfg.app_name, cfg.app_version, cfg.contact.strip())
    lookup = musicbrainz_client.Lookup()
    questions: list[tuple[str, str, str]] = [("artist", artist, "") for artist in todo.artists] + [("song", artist, title) for artist, title in todo.songs]
    total = len(questions)
    result = {"artists": 0, "placed": 0, "songs": 0, "dated": 0, "failed": 0, "stopped": ""}
    failures = 0
    with ctx.db() as conn:
        for number, (what, artist, title) in enumerate(questions, start=1):
            handle.check()
            name = artist if what == "artist" else f"{title} by {artist}"
            say(number - 1, total, f"{name} ({number:,} of {total:,})")
            try:
                if what == "artist":
                    tags = artistgenres.look_up(lookup, artist)
                else:
                    recordings = originalyear.look_up(lookup, artist, title)
            except Exception as exc:  # the network or the service: stop if it keeps happening
                result["failed"] += 1
                failures += 1
                handle.log(f"{name}: {type(exc).__name__}")
                if failures >= STOP_AFTER_FAILURES:
                    result["stopped"] = f"MusicBrainz did not answer ({type(exc).__name__}); stopped after {_plural(result['artists'] + result['songs'], 'question')} of {total:,}."
                    break
                continue
            failures = 0
            if what == "artist":
                artistgenres.save(conn, artist, tags)
                result["artists"] += 1
                result["placed"] += 1 if tags and genres.family_of_tags(tags) else 0
            else:
                originalyear.save(conn, artist, title, recordings)
                result["songs"] += 1
                result["dated"] += 1 if recordings else 0
            conn.commit()
        say(result["artists"] + result["songs"], total, None)
    return result

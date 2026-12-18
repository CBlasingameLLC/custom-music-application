"""Fix everything: the fixes of the library tools, one after another, in the order in which each helps the next.

The tools of *Library tools* each look at the library, show what they would write, and write what is chosen. This is for a person who wants the library tidy and not to go through them one by
one. It looks once (the **plan**: what each step would do, as counts), and writes what the person chooses from it, as one job. Every step is written as one batch of tag edits that can be
undone, and what each step did is kept (`fixall.last`) so that it can be undone later too. This module is the part that needs no network and no job: what the steps are, what the plan says
of each, and how what a step wrote is told. `web/routers/fixall.py` runs them.

The order is what lets each step help the next:

1. **names**: blanks (no title, no track number, no artist, no album) are filled in from the names of the files and folders: what the names say for sure, never the guesses (those are left
   to *Fill in from file names*, which lists them apart). First, so that the next step has fewer songs to look up: a song that has its title, artist and album is not looked up.
2. **tags**: the songs that still have no title, artist or album are looked up on MusicBrainz, and the matches of 90 percent or more are written (the others wait in *Fix missing tags*).
3. **songalbums**: the songs that have lost their album (the Album is empty, or only the name of the song: a single from a store, a download) are asked about on MusicBrainz, and each is
   given the first official album that MusicBrainz knows the song on, with its number on it, its disc and the year the album came out (`realalbum`). Before the albums, so that the songs
   are on their real albums when those are looked at, and before the years, so that the album is asked about and not the single. A guess of a database, however strict its rule, so this
   step is the one that starts unticked, and *Fix albums* shows the same albums song by song for a person who wants to look at them first.
4. **albums**: the artists written two ways, the albums held in pieces, the compilations and the years that the songs themselves give, as the library is now that the tags are filled in.
   What the listening history could name an album for is a guess and is left to *Fix albums*. So are the titles that start with the song's own number ("01 - Intro" on track 1): a title
   that is there is replaced, which a person sees song by song first (the plan counts them, so that it can say where they are).
5. **years**: the albums whose songs say no year that can be right are asked about on MusicBrainz, and the years it gives are written. After the albums, because an album is asked about by the
   name it has once the albums are whole.
6. **tracklists**: what each album holds, from MusicBrainz, for *Complete albums*. Nothing is written to the songs.

Not here: *Organize files*, *Find duplicates*, *Convert songs* and *Files that cannot be played* move, copy or delete files, which a person should look at first, and *Add music* brings music
in; each keeps its own screen. A step that asks MusicBrainz needs the contact address that it asks every app to send, one question takes a second or more, and a failure of the network stops
that step and not the others.
"""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Mapping
from datetime import datetime, timezone
from typing import Any

from musictoolkit.ingest import albumfix, namefill, yearcache

STEPS = ("names", "tags", "songalbums", "albums", "years", "tracklists")  # in the order they are run
NETWORK = frozenset({"tags", "songalbums", "years", "tracklists"})  # the steps that ask MusicBrainz
SUGGESTED = frozenset({"songalbums"})  # the steps that write what a database suggests: they start unticked
TITLES = {
    "names": "Names from file names",
    "tags": "Missing tags from MusicBrainz",
    "songalbums": "Albums of songs that have none, from MusicBrainz",
    "albums": "Albums and artists",
    "years": "Years from MusicBrainz",
    "tracklists": "What each album holds",
}
STATUSES = ("done", "partial", "failed", "stopped")  # partial: it did its work but something went wrong on the way; stopped: the person stopped the job in it
NAME_KINDS = tuple(kind for kind in namefill.KINDS if kind != "guesses")  # what the names of the files say for sure
LEFT_TO_FIX_ALBUMS = ("names", "titles")  # the albums that the listening history suggests (a guess), and the titles that start with a number (they replace a title that is there: see each song first)
ALBUM_KINDS = tuple(kind for kind in albumfix.KINDS if kind not in LEFT_TO_FIX_ALBUMS)  # what the albums step writes: the rest of what Fix albums finds
REAL_ALBUM_KINDS = ("names", "join", "compilation")  # the fixes that can give a song its album (the artists and the years are the business of other steps)
GOOD_MATCH = 0.9  # a match of MusicBrainz is written without asking at this confidence (the 90 percent that Fix missing tags calls good)
QUESTION_SECONDS = 1.2  # MusicBrainz answers one question a second; with the answer, a little more
LAST_KEY = "fixall.last"
NEEDS_CONTACT = "MusicBrainz asks every app to send a contact email with its requests. Add yours in Settings first."


def minutes(questions: int) -> int:
    """About how many minutes a number of questions to MusicBrainz take: none for none, and at least one for any."""
    return max(1, round(questions * QUESTION_SECONDS / 60)) if questions > 0 else 0


def _row(key: str, contact: bool, *, work: int, questions: int = 0, **more: Any) -> dict[str, Any]:
    network = key in NETWORK
    can = contact or not network
    return {
        "key": key, "title": TITLES[key], "network": network, "available": can, "why": "" if can else NEEDS_CONTACT, "work": work > 0,
        "questions": questions, "minutes": minutes(questions), "suggested": key in SUGGESTED, **more,
    }


PIECES_SHOWN = 5  # artists named by the suggestion of the albums cut into pieces (the ones that would lose most albums)


def pieces(proposals: list[Any]) -> dict[str, Any]:
    """The albums cut into a piece for every part of a work (`workalbums.candidates`), as Fix everything suggests them: it never writes them itself (a title with a colon is often only a title),
    so it says how many artists and albums it would be and names the first few, each to be looked at in Mark and fix by hand."""
    return {
        "artists": len(proposals),
        "saved": sum(proposal.saved for proposal in proposals),
        "top": [{"artist": proposal.artist, "albums_now": proposal.albums_now, "albums_after": proposal.albums_after} for proposal in proposals[:PIECES_SHOWN]],
    }


def plan(
    *, names: namefill.Report, albums: albumfix.Report, to_look_up: int, waiting: int, due: int, contact: bool, lost_asks: int = 0, lost_named: int = 0
) -> list[dict[str, Any]]:
    """What each step would do to the library as it is now, in the order they run. `names` is the look of *Fill in from file names*, `albums` the look of *Fix albums* (without the names that the
    listening history suggests, and without those that MusicBrainz gives), `to_look_up` the songs that have no title, artist or album and that MusicBrainz was not asked about, `waiting` the
    matches of it that are good enough to be written and are not, `due` the albums that were not asked the tracklist of, `lost_asks` the songs that have lost their album and that MusicBrainz
    was not asked about, `lost_named` those that it was asked about and gave an album that is not written. A step that asks MusicBrainz is not available without the contact address.
    `work` says whether there is something to do; `songs` is how many songs it would write to."""
    certain = [fix for fix in names.fixes if fix.kind in NAME_KINDS]
    whole = [fix for fix in albums.fixes if fix.kind in ALBUM_KINDS]
    asks = yearcache.unique(albums.ask_years)
    return [
        _row(
            "names", contact, work=len(certain), count=len(certain), songs=len(namefill.merged(edit for fix in certain for edit in fix.edits)),
            guesses=sum(1 for fix in names.fixes if fix.kind not in NAME_KINDS),
        ),
        _row("tags", contact, work=to_look_up + waiting, questions=to_look_up, count=to_look_up, waiting=waiting),
        _row("songalbums", contact, work=lost_asks + lost_named, questions=lost_asks, count=lost_asks, waiting=lost_named),
        _row(
            "albums", contact, work=len(whole), count=len(whole), songs=albumfix.written_songs(whole), left=len(albums.left),
            kinds={kind: sum(1 for fix in whole if fix.kind == kind) for kind in ALBUM_KINDS},
            titles=albumfix.written_songs(fix for fix in albums.fixes if fix.kind == "titles"),  # (not written here: Fix albums lists them, song by song)
        ),
        _row("years", contact, work=len(asks), questions=len(asks), count=len(asks)),
        _row("tracklists", contact, work=due, questions=due, count=due),
    ]


# ------------------------------------------------------------ what a step wrote


def mark(conn: sqlite3.Connection) -> int:
    """Where the log of tag edits is now (the number of its last entry), so that what was written after it can be told."""
    return conn.execute("SELECT COALESCE(MAX(id), 0) FROM tag_edits").fetchone()[0]


def written_since(conn: sqlite3.Connection, since: int) -> tuple[int, list[str]]:
    """The songs that were written to after the mark, and the batches (in the order they were written) that can undo it. Taken from the log itself, so that a step that was stopped
    half way, or that failed after it had written, still says what it wrote."""
    rows = conn.execute("SELECT batch_id, track_id FROM tag_edits WHERE id > ? ORDER BY id", (since,)).fetchall()
    return len({row["track_id"] for row in rows}), list(dict.fromkeys(row["batch_id"] for row in rows))


def step_result(key: str, status: str, *, songs: int = 0, batches: list[str] | None = None, detail: Mapping[str, Any] | None = None, note: str = "") -> dict[str, Any]:
    """What one step did: its `status` (one of STATUSES), the songs it wrote to and the batches that undo it, its figures (`detail`, that the page says in words) and a `note` of what went wrong."""
    assert key in STEPS and status in STATUSES, (key, status)
    return {"key": key, "title": TITLES[key], "status": status, "songs": songs, "batches": list(batches or []), "detail": dict(detail or {}), "note": note}


def started(steps: list[str]) -> dict[str, Any]:
    """A run that has begun: the steps it will do (in the order they run) and none of them done."""
    return {"started_at": _now(), "finished_at": None, "cancelled": False, "steps": [], "chosen": list(steps)}


def finished(run: dict[str, Any]) -> dict[str, Any]:
    return {**run, "finished_at": _now()}


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def remember(conn: sqlite3.Connection, run: dict[str, Any]) -> None:
    """Keep the last run (after each of its steps, so that a restart in the middle does not lose what was written, which can be undone)."""
    conn.execute("INSERT INTO kv (key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value", (LAST_KEY, json.dumps(run)))
    conn.commit()


def recall(conn: sqlite3.Connection) -> dict[str, Any] | None:
    """The last run, with, for each step, the batches that can still be undone (an undone batch, or one that is forgotten after a hundred more, is not one) and how many songs each holds."""
    row = conn.execute("SELECT value FROM kv WHERE key = ?", (LAST_KEY,)).fetchone()
    try:
        run = json.loads(row["value"]) if row else None
    except ValueError:
        return None
    if not isinstance(run, dict):
        return None
    steps = []
    for step in run.get("steps") or []:
        live = []
        for batch_id in step.get("batches") or []:
            tracks = conn.execute("SELECT COUNT(*) FROM tag_edits WHERE batch_id = ?", (batch_id,)).fetchone()[0]
            if tracks:
                live.append({"batch_id": batch_id, "tracks": tracks})
        steps.append({**step, "batches": live})
    return {**run, "steps": steps}

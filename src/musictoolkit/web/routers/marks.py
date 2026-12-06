"""Mark and fix by hand: what a person knows is wrong with an artist, an album or a song, and the albums that were cut into pieces.

Two things, both a person's own call (nothing here looks at the library and decides by itself):

- **Marks** (`ingest/marks.py`): this artist is rock, this album came out in 1998, this song is of no decade. A mark is what the mixes know (above the tags and above what MusicBrainz said): nothing is
  written to a file, and a mark can be taken back.
- **Albums cut into pieces** (`ingest/workalbums.py`): an artist whose every "Work: Part" song is an album of its own (sixty-five albums for sixty-six songs). The tool shows the albums that the
  songs of one work make, and what would be written to the files, and writes what is chosen as one undoable batch of tag edits, as Fix albums does.

Writing looks at the library again, as it is at that moment, and writes only the albums that are still exactly what was shown."""

from __future__ import annotations

from collections import Counter
from typing import Any, Literal
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from musictoolkit.ingest import albumfix, marks, mixfacts, tagedit, workalbums
from musictoolkit.recommend import genres
from musictoolkit.web.context import AppContext, get_ctx
from musictoolkit.web.jobs import JobHandle

router = APIRouter(prefix="/api/tools/marks")

WRITING = ("tags", "organize", "organize-undo", "dedupe", "dedupe-restore", "dedupe-purge", "fixall")  # jobs that write or move the songs' files
MAX_NAME = 300


class MarkBody(BaseModel):
    kind: Literal["artist", "album", "song"]
    artist: str = Field(default="", max_length=MAX_NAME)  # an artist's name; for an album, its album artist
    album: str = Field(default="", max_length=MAX_NAME)
    track_id: int | None = None
    field: Literal["family", "year"]
    value: str = Field(max_length=20)


class LookBody(BaseModel):
    artist: str = Field(max_length=MAX_NAME)
    use_names: bool = True  # take the album that the songs of a work already have, when they agree on one


class ApplyBody(BaseModel):
    token: str
    ids: list[int] | None = Field(default=None, max_length=10_000)
    everything: bool = False


def _plural(n: int, word: str) -> str:
    return f"{n:,} {word}{'' if n == 1 else 's'}"


def _held(ctx: AppContext, token: str) -> dict[str, Any]:
    held = ctx.previews.get("marks")
    if not held or held["token"] != token:
        raise HTTPException(status_code=409, detail="That list is out of date. Look again.")
    return held


@router.get("/info")
def info(ctx: AppContext = Depends(get_ctx)) -> dict:
    """The marks, how many of each kind there are, the kinds of music a mark can say, and the artists whose albums were cut into pieces."""
    with ctx.db() as conn:
        songs = albumfix.load(conn)
        listed = [mark.to_dict() for mark in marks.read_all(conn)]
        counted = marks.summary(conn)
        batches = tagedit.list_batches(conn, 5)
    return {
        "marks": listed,
        "summary": counted,
        "families": [{"key": key, "label": label} for key, label, _ in genres.FAMILIES],
        "pieces": [{key: value for key, value in proposal.to_dict().items() if key != "albums"} for proposal in workalbums.candidates(songs)],
        "batches": batches,
    }


@router.post("")
def mark(body: MarkBody, ctx: AppContext = Depends(get_ctx)) -> dict:
    """Say what is right about an artist, an album or a song (what was said before about the same thing and field is replaced)."""
    with ctx.db() as conn:
        songs = mixfacts.songs_of(conn)[0]
        if body.kind == "artist":
            key = marks.artist_subject(body.artist)[0]
            named = Counter(marks.artist_subject(song.artist or song.album_artist)[1] for song in songs if key and marks.artist_subject(song.artist or song.album_artist)[0] == key)
            known, label = bool(named), (named.most_common(1)[0][0] if named else "")
        elif body.kind == "album":
            key = marks.album_subject(body.artist, body.album)[0]
            named = Counter(marks.album_subject(song.album_artist or song.artist, song.album)[1] for song in songs if body.album.strip() and marks.album_key_of(song.album_artist or song.artist, song.album) == key)
            known, label = bool(named), (named.most_common(1)[0][0] if named else "")
        else:
            row = conn.execute("SELECT id, title, artist, album_artist FROM tracks WHERE id = ? AND is_missing = 0", (body.track_id,)).fetchone() if body.track_id else None
            known = row is not None
            key = str(row["id"]) if row else ""
            label = f"{row['title'] or 'A song'} - {row['artist'] or row['album_artist'] or ''}".strip(" -") if row else ""
        if not known:
            raise HTTPException(status_code=404, detail=f"That {body.kind} is not in the library")
        try:
            saved = marks.save(conn, body.kind, key, label, body.field, body.value)
        except ValueError as error:
            raise HTTPException(status_code=422, detail=str(error)) from error
        conn.commit()
    return saved.to_dict()


@router.delete("/{mark_id}")
def unmark(mark_id: int, ctx: AppContext = Depends(get_ctx)) -> dict:
    with ctx.db() as conn:
        if not marks.remove(conn, mark_id):
            raise HTTPException(status_code=404, detail="That mark is not there any more")
        conn.commit()
    return {"removed": mark_id}


@router.post("/pieces/look")
def look(body: LookBody, ctx: AppContext = Depends(get_ctx)) -> dict:
    """The albums that the songs of one artist would be if every work of two songs or more were one album, and what would be written to the files for it."""
    with ctx.db() as conn:
        songs = workalbums.artist_songs(albumfix.load(conn), body.artist)
    if not songs:
        raise HTTPException(status_code=404, detail="That artist is not in the library")
    proposal = workalbums.propose(songs, use_names=body.use_names)
    token = uuid4().hex[:12]
    ctx.previews["marks"] = {"token": token, "artist": body.artist, "use_names": body.use_names, "proposal": proposal}
    return {"token": token, **proposal.to_dict()}


@router.post("/pieces/apply")
def apply(body: ApplyBody, ctx: AppContext = Depends(get_ctx)) -> dict:
    held = _held(ctx, body.token)
    proposal: workalbums.Proposal = held["proposal"]
    if body.everything == (body.ids is not None):
        raise HTTPException(status_code=422, detail="Choose albums, or everything")
    if body.everything:
        chosen = list(proposal.albums)
    else:
        by_id = {album.id: album for album in proposal.albums}
        wanted = list(dict.fromkeys(body.ids or []))
        if any(number not in by_id for number in wanted):
            raise HTTPException(status_code=422, detail="One of those albums is not in the list any more. Look again.")
        chosen = [by_id[number] for number in wanted]
    if not chosen:
        raise HTTPException(status_code=422, detail="Choose albums, or everything")
    if any(ctx.jobs.is_busy(kind) for kind in WRITING):
        raise HTTPException(status_code=409, detail="Songs are already being written or moved. Try again when that is done.")
    songs = len({song_id for album in chosen for song_id, _ in album.edits})

    def run(handle: JobHandle) -> dict[str, Any]:
        def progress(done: int, total: int) -> None:
            handle.update(done=done, total=total, message=f"{done:,} of {_plural(total, 'song')}")
            handle.check()

        with ctx.db() as conn:
            handle.update(message="Looking at the library one more time…")
            fresh = {album.key: album for album in workalbums.propose(workalbums.artist_songs(albumfix.load(conn), held["artist"]), use_names=held["use_names"]).albums}
            shown = [album for album in chosen if album.key in fresh and fresh[album.key].edits == album.edits]  # (what is not what the person was shown is not written)
            stale = len(chosen) - len(shown)
            result = tagedit.edit_each(conn, [edit for album in shown for edit in album.edits], on_progress=progress)
        ctx.previews.pop("marks", None)  # what was shown has been used up
        return {**result.to_dict(), "albums": len(chosen) - stale, "stale": stale}

    title = f"Writing {_plural(len(chosen), 'album')} of {held['artist']} to {_plural(songs, 'song')}"
    return {"job": ctx.jobs.submit("tags", title, run).to_dict()}

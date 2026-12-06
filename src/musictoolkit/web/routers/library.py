from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from musictoolkit.ingest import tracklistcache, tracklists
from musictoolkit.web import discovery, mixes, queries
from musictoolkit.web.context import AppContext, get_ctx
from musictoolkit.web.queries import (
    ALBUM_ARTIST_SQL,
    ALBUM_SQL,
    HISTORY_JOIN,
    album_key,
    build_selection,
    list_tracks,
    parse_rules,
    track_dict,
    tracks_by_ids,
)

router = APIRouter(prefix="/api")

MAX_PAGE = 1000
MAX_IDS = 100_000


# --- tracks ---------------------------------------------------------------


def _effective_sort(sort: str | None, playlist: int | None) -> str:
    """A playlist lists in its own order unless a column is chosen; everything else defaults to artist."""
    return sort or ("position" if playlist is not None else "artist")


@router.get("/tracks")
def get_tracks(
    q: str = "",
    sort: str | None = None,
    dir: str = "asc",
    offset: int = 0,
    limit: int = 200,
    rules: str | None = None,
    playlist: int | None = None,
    album: str | None = None,
    artist: str | None = None,
    ctx: AppContext = Depends(get_ctx),
) -> dict:
    with ctx.db() as conn:
        sel = build_selection(
            conn, q=q, rules=parse_rules(rules), playlist_id=playlist, album=album, artist=artist,
            sort=_effective_sort(sort, playlist), direction=dir,
        )
        return list_tracks(conn, sel, max(offset, 0), max(1, min(limit, MAX_PAGE)))


@router.get("/tracks/ids")
def get_track_ids(
    q: str = "",
    sort: str | None = None,
    dir: str = "asc",
    rules: str | None = None,
    playlist: int | None = None,
    album: str | None = None,
    artist: str | None = None,
    ctx: AppContext = Depends(get_ctx),
) -> dict:
    """Every id matching the filters, in display order: what 'Play all' and 'Shuffle' queue."""
    with ctx.db() as conn:
        sel = build_selection(
            conn, q=q, rules=parse_rules(rules), playlist_id=playlist, album=album, artist=artist,
            sort=_effective_sort(sort, playlist), direction=dir,
        )
        rows = conn.execute(
            f"SELECT t.id {sel.from_sql} ORDER BY {sel.order} LIMIT ?", [*sel.params, MAX_IDS]
        ).fetchall()
    return {"ids": [r["id"] for r in rows]}


class IdsBody(BaseModel):
    ids: list[int] = Field(max_length=MAX_IDS)


@router.post("/tracks/by-ids")
def post_tracks_by_ids(body: IdsBody, ctx: AppContext = Depends(get_ctx)) -> dict:
    with ctx.db() as conn:
        return {"items": tracks_by_ids(conn, body.ids)}


class BulkUpdate(BaseModel):
    ids: list[int] = Field(min_length=1, max_length=MAX_IDS)
    rating: int | None = Field(default=None, ge=0, le=5)
    favorite: bool | None = None


@router.post("/tracks/bulk")
def bulk_update(body: BulkUpdate, ctx: AppContext = Depends(get_ctx)) -> dict:
    sets, params = [], []
    if body.rating is not None:
        sets.append("rating = ?")
        params.append(body.rating or None)  # 0 stars means "unrated"
    if body.favorite is not None:
        sets.append("favorite = ?")
        params.append(1 if body.favorite else 0)
    if not sets:
        raise HTTPException(status_code=422, detail="nothing to update")
    with ctx.db() as conn:
        for start in range(0, len(body.ids), 500):
            chunk = body.ids[start:start + 500]
            conn.execute(
                f"UPDATE tracks SET {', '.join(sets)} WHERE id IN ({', '.join('?' * len(chunk))})",
                [*params, *chunk],
            )
        conn.commit()
    return {"updated": len(body.ids)}


@router.get("/tracks/{track_id}")
def get_track(track_id: int, ctx: AppContext = Depends(get_ctx)) -> dict:
    with ctx.db() as conn:
        found = tracks_by_ids(conn, [track_id])
        if not found:
            raise HTTPException(status_code=404, detail="track not found")
        row = conn.execute(
            "SELECT file_path, file_size, musicbrainz_recording_id, tag_source FROM tracks WHERE id = ?", (track_id,)
        ).fetchone()
    path = Path(row["file_path"])
    return {
        **found[0],
        "path": str(path),
        "folder": str(path.parent),
        "file_size": row["file_size"],
        "musicbrainz_recording_id": row["musicbrainz_recording_id"],
        "tag_source": row["tag_source"],
    }


class TrackPatch(BaseModel):
    rating: int | None = Field(default=None, ge=0, le=5)
    favorite: bool | None = None


@router.patch("/tracks/{track_id}")
def patch_track(track_id: int, body: TrackPatch, ctx: AppContext = Depends(get_ctx)) -> dict:
    bulk_update(BulkUpdate(ids=[track_id], rating=body.rating, favorite=body.favorite), ctx)
    with ctx.db() as conn:
        found = tracks_by_ids(conn, [track_id])
    if not found:
        raise HTTPException(status_code=404, detail="track not found")
    return found[0]


# --- albums ---------------------------------------------------------------

ALBUM_ORDERS = {
    "name": "LOWER(al) {d}, LOWER(aa)",
    "artist": "LOWER(aa) {d}, year, LOWER(al)",
    "year": "(year IS NULL), year {d}, LOWER(aa)",
    "added": "added {d}",
    "tracks": "n {d}, LOWER(al)",
    "random": "RANDOM()",
}


def _album_dict(r: sqlite3.Row) -> dict[str, Any]:
    return {
        "key": album_key(r["aa"], r["al"]),
        "album": r["al"],
        "artist": r["aa"],
        "year": r["year"],
        "tracks": r["n"],
        "duration": r["dur"] or 0,
        "added": r["added"],
        "cover_track_id": r["first_id"],
    }


@router.get("/albums")
def get_albums(
    q: str = "",
    sort: str = "name",
    dir: str = "asc",
    offset: int = 0,
    limit: int = 120,
    rules: str | None = None,
    ctx: AppContext = Depends(get_ctx),
) -> dict:
    direction = "DESC" if dir == "desc" else "ASC"
    order = ALBUM_ORDERS.get(sort, ALBUM_ORDERS["name"]).format(d=direction)
    with ctx.db() as conn:
        sel = build_selection(conn, q=q, rules=parse_rules(rules))
        inner = (
            f"SELECT {ALBUM_ARTIST_SQL} AS aa, {ALBUM_SQL} AS al, t.year AS year, "
            f"t.duration_seconds AS dur, t.date_added AS added, t.id AS id {sel.from_sql}"
        )
        total = conn.execute(
            f"SELECT COUNT(*) AS c FROM (SELECT 1 FROM ({inner}) GROUP BY aa, al)", sel.params
        ).fetchone()["c"]
        rows = conn.execute(
            f"SELECT aa, al, MIN(year) AS year, COUNT(*) AS n, SUM(dur) AS dur, MAX(added) AS added, "
            f"MIN(id) AS first_id FROM ({inner}) GROUP BY aa, al ORDER BY {order} LIMIT ? OFFSET ?",
            [*sel.params, max(1, min(limit, MAX_PAGE)), max(offset, 0)],
        ).fetchall()
        items = [_album_dict(r) for r in rows]
        _say_how_much(conn, rows, items)
    return {"total": total, "items": items}


def _say_how_much(conn: sqlite3.Connection, rows: list[sqlite3.Row], items: list[dict[str, Any]]) -> None:
    """For the albums that have a tracklist kept that fits them: how many songs the album has on the whole (`of`), and how many of them the library has (`have`)."""
    known = tracklistcache.progress(conn, [(r["aa"], r["al"]) for r in rows])
    for row, item in zip(rows, items, strict=True):
        if (counts := known.get((row["aa"], row["al"]))) is not None:
            item["have"], item["of"] = counts


@router.get("/albums/{key}")
def get_album(key: str, ctx: AppContext = Depends(get_ctx)) -> dict:
    album_artist, album = queries.parse_album_key(key)
    with ctx.db() as conn:
        sel = build_selection(conn, album=key)
        listing = list_tracks(conn, sel, 0, MAX_PAGE)
        if not listing["items"]:
            raise HTTPException(status_code=404, detail="album not found")
        tracks = listing["items"]
        standing = tracklistcache.standing(conn, album_artist, album, [tracklists.have(t["id"], t["title"], t["disc"] or 0, t["track"] or 0) for t in tracks])
        kept = standing.cached if standing is not None else tracklistcache.read(conn, album_artist, album)
        lent = {}
        if standing is not None and standing.trusted:  # (the songs of other albums that are tracks of this one, as the songs of an album are told: every one of them has a place on it)
            lent = {song["id"]: song for song in tracks_by_ids(conn, [row.also.id for row in standing.outline.rows if row.also is not None])}
    years = [t["year"] for t in tracks if t["year"]]
    body: dict[str, Any] = {
        "key": key,
        "album": album,
        "artist": album_artist,
        "year": min(years) if years else None,
        "genres": sorted({t["genre"] for t in tracks if t["genre"]}),
        "duration": sum(t["duration"] for t in tracks),
        "cover_track_id": tracks[0]["id"],
        "tracks": tracks,
        "lookup": kept.status if kept is not None else "never",
    }
    if standing is not None and standing.trusted:
        _lay_out(body, standing, key, lent)
    elif standing is not None:
        body["tracklist"] = {"used": False, "title": standing.cached.tracklist.title if standing.cached.tracklist else "", "fetched_at": standing.cached.fetched_at}
    return body


def _lay_out(body: dict[str, Any], standing: tracklistcache.Standing, key: str, lent: dict[int, dict[str, Any]] | None = None) -> None:
    """An album that has a tracklist: its songs are in the order of the album, a track that a song of another album is has that song in its place (`borrowed`: it is on both albums), and every
    track that the library has no song for is a row of its own (`ghost`)."""
    by_id = {t["id"]: t for t in body["tracks"]}
    layout = standing.outline
    rows: list[dict[str, Any]] = []
    for row in layout.rows:
        if row.song is not None:
            song = by_id[row.song]
            song["disc"], song["track"] = row.track.disc, row.track.position  # (the number the album has it at, which the tags may not say)
            rows.append(song)
        elif row.also is not None and row.also.id in (lent or {}):
            song = dict(lent[row.also.id])  # type: ignore[index]  (a copy: the song's own place on its own album is not changed)
            song["disc"], song["track"], song["borrowed"] = row.track.disc, row.track.position, True
            rows.append(song)
        else:
            rows.append({
                "ghost": True, "id": f"g{row.track.disc}-{row.track.position}", "title": row.track.title, "artist": body["artist"], "album_artist": body["artist"], "album": body["album"],
                "track": row.track.position, "disc": row.track.disc, "duration": round(row.track.length_ms / 1000), "album_key": key,
            })
    rows += [by_id[song] for song in layout.extra]
    tracklist = standing.cached.tracklist
    body["tracks"] = [row for row in rows if not row.get("ghost")]
    body["rows"] = rows
    body["duration"] = sum(t["duration"] for t in body["tracks"])
    body["tracklist"] = {
        "used": True, "title": tracklist.title if tracklist else "", "year": tracklist.year if tracklist else None, "release": tracklist.release if tracklist else "",
        "fetched_at": standing.cached.fetched_at, "have": standing.have, "total": standing.total, "missing": standing.missing, "extra": len(layout.extra),
        "elsewhere": sum(1 for row in body["tracks"] if row.get("borrowed")), "discs": len({row.track.disc for row in layout.rows}),
    }


# --- artists --------------------------------------------------------------


@router.get("/artists")
def get_artists(
    q: str = "",
    sort: str = "name",
    offset: int = 0,
    limit: int = 200,
    ctx: AppContext = Depends(get_ctx),
) -> dict:
    order = {"name": "LOWER(name)", "tracks": "n DESC, LOWER(name)", "albums": "albums DESC, LOWER(name)"}.get(
        sort, "LOWER(name)"
    )
    with ctx.db() as conn:
        sel = build_selection(conn, q=q)
        inner = f"SELECT {ALBUM_ARTIST_SQL} AS name, {ALBUM_SQL} AS al, t.id AS id, t.duration_seconds AS dur {sel.from_sql}"
        total = conn.execute(f"SELECT COUNT(*) AS c FROM (SELECT 1 FROM ({inner}) GROUP BY name)", sel.params).fetchone()["c"]
        rows = conn.execute(
            f"SELECT name, COUNT(*) AS n, COUNT(DISTINCT al) AS albums, SUM(dur) AS dur, MIN(id) AS first_id "
            f"FROM ({inner}) GROUP BY name ORDER BY {order} LIMIT ? OFFSET ?",
            [*sel.params, max(1, min(limit, MAX_PAGE)), max(offset, 0)],
        ).fetchall()
    return {
        "total": total,
        "items": [
            {"name": r["name"], "tracks": r["n"], "albums": r["albums"], "duration": r["dur"] or 0,
             "cover_track_id": r["first_id"]}
            for r in rows
        ],
    }


@router.get("/artist")
def get_artist(name: str, ctx: AppContext = Depends(get_ctx)) -> dict:
    with ctx.db() as conn:
        sel = build_selection(conn, artist=name)
        count = conn.execute(f"SELECT COUNT(*) AS c {sel.from_sql}", sel.params).fetchone()["c"]
        if count == 0:
            raise HTTPException(status_code=404, detail="artist not found")
        inner = (
            f"SELECT {ALBUM_ARTIST_SQL} AS aa, {ALBUM_SQL} AS al, t.year AS year, t.duration_seconds AS dur, "
            f"t.date_added AS added, t.id AS id {sel.from_sql}"
        )
        albums = conn.execute(
            f"SELECT aa, al, MIN(year) AS year, COUNT(*) AS n, SUM(dur) AS dur, MAX(added) AS added, "
            f"MIN(id) AS first_id FROM ({inner}) GROUP BY aa, al ORDER BY (year IS NULL), year, LOWER(al)",
            sel.params,
        ).fetchall()
        top_sel = build_selection(conn, artist=name, sort="plays", direction="desc")
        top = list_tracks(conn, top_sel, 0, 10)
        this_is = mixes.this_is_id(name) if mixes.this_is_count(conn, name) else None
    return {
        "name": name,
        "tracks": count,
        "albums": [_album_dict(r) for r in albums],
        "top_tracks": top["items"],
        "this_is": this_is,  # the id of the mix "This Is <artist>", when there are songs enough for one
    }


@router.get("/artist/similar")
def get_similar_artists(name: str, limit: int = discovery.SIMILAR_SIZE, ctx: AppContext = Depends(get_ctx)) -> dict:
    """The artists that go with an artist, best first, each with why (see `discovery.similar_artists`)."""
    with ctx.db() as conn:
        found = discovery.similar_artists(conn, name, limit=limit)
    return {"name": name, "items": found}


# --- facets, search, home -------------------------------------------------


@router.get("/facets")
def get_facets(ctx: AppContext = Depends(get_ctx)) -> dict:
    with ctx.db() as conn:
        genres = conn.execute(
            "SELECT MIN(genre) AS name, COUNT(*) AS n FROM tracks "
            "WHERE is_missing = 0 AND genre IS NOT NULL AND genre <> '' GROUP BY LOWER(genre) ORDER BY n DESC, name"
        ).fetchall()
        years = conn.execute(
            "SELECT year, COUNT(*) AS n FROM tracks WHERE is_missing = 0 AND year IS NOT NULL "
            "GROUP BY year ORDER BY year DESC"
        ).fetchall()
        formats = conn.execute(
            "SELECT LOWER(format) AS name, COUNT(*) AS n FROM tracks WHERE is_missing = 0 AND format IS NOT NULL "
            "GROUP BY LOWER(format) ORDER BY n DESC"
        ).fetchall()
        totals = conn.execute(
            f"SELECT COUNT(*) AS tracks, COALESCE(SUM(t.duration_seconds), 0) AS duration, "
            f"COUNT(DISTINCT {ALBUM_ARTIST_SQL}) AS artists, COUNT(DISTINCT {ALBUM_ARTIST_SQL} || '|' || {ALBUM_SQL}) AS albums "
            f"FROM tracks t WHERE t.is_missing = 0"
        ).fetchone()
    return {
        "genres": [{"name": r["name"], "count": r["n"]} for r in genres],
        "years": [{"year": r["year"], "count": r["n"]} for r in years],
        "formats": [{"name": r["name"], "count": r["n"]} for r in formats],
        "totals": {k: totals[k] for k in ("tracks", "duration", "artists", "albums")},
    }


@router.get("/search")
def search(q: str, limit: int = 8, ctx: AppContext = Depends(get_ctx)) -> dict:
    limit = max(1, min(limit, 50))
    with ctx.db() as conn:
        sel = build_selection(conn, q=q, sort="plays", direction="desc")
        tracks = list_tracks(conn, sel, 0, limit)["items"]

        album_sel = build_selection(conn, q=q)
        inner = (
            f"SELECT {ALBUM_ARTIST_SQL} AS aa, {ALBUM_SQL} AS al, t.year AS year, t.duration_seconds AS dur, "
            f"t.date_added AS added, t.id AS id {album_sel.from_sql}"
        )
        albums = conn.execute(
            f"SELECT aa, al, MIN(year) AS year, COUNT(*) AS n, SUM(dur) AS dur, MAX(added) AS added, "
            f"MIN(id) AS first_id FROM ({inner}) GROUP BY aa, al ORDER BY n DESC LIMIT ?",
            [*album_sel.params, limit],
        ).fetchall()
        artists = conn.execute(
            f"SELECT name, COUNT(*) AS n, MIN(id) AS first_id FROM "
            f"(SELECT {ALBUM_ARTIST_SQL} AS name, t.id AS id {album_sel.from_sql}) GROUP BY name ORDER BY n DESC LIMIT ?",
            [*album_sel.params, limit],
        ).fetchall()
        like = "%" + q.lower().replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
        playlists = conn.execute(
            "SELECT id, name, kind FROM playlists WHERE LOWER(name) LIKE ? ESCAPE '\\' ORDER BY name LIMIT ?",
            (like, limit),
        ).fetchall()
    return {
        "tracks": tracks,
        "albums": [_album_dict(r) for r in albums],
        "artists": [{"name": r["name"], "tracks": r["n"], "cover_track_id": r["first_id"]} for r in artists],
        "playlists": [{"id": r["id"], "name": r["name"], "kind": r["kind"]} for r in playlists],
    }


@router.get("/home")
def home(ctx: AppContext = Depends(get_ctx)) -> dict:
    with ctx.db() as conn:
        totals = conn.execute(
            "SELECT COUNT(*) AS tracks, (SELECT COUNT(*) FROM play_history) AS plays FROM tracks WHERE is_missing = 0"
        ).fetchone()
        favorites = build_selection(
            conn, rules={"rules": [{"field": "favorite", "op": "is", "value": True}]}, sort="added", direction="desc"
        )
        return {
            "totals": {"tracks": totals["tracks"], "plays": totals["plays"]},
            "recent": queries.played_leaders(conn, "last_played", 12),
            "most_played": queries.played_leaders(conn, "plays", 10),
            "favorites": queries.page_tracks(conn, favorites, 0, 10),
            "recently_added": [_album_dict(r) for r in queries.newest_albums(conn, 12)],
            "random_albums": [_album_dict(r) for r in queries.random_albums(conn, 12, totals["tracks"])],
        }

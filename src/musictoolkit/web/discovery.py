"""More of what a person likes, found in the library and the listening history alone: the songs that go with a playlist, and the artists that go with an artist.

Nothing leaves the computer and nothing is asked of a service: a recommendation is a question put to what is already known (what was played in the same sittings, what kind of music a song is and
when it came out, what is starred), the question a song radio asks, put to several songs at once.
"""

from __future__ import annotations

import json
import random
import sqlite3
from collections import Counter
from typing import Any

from musictoolkit.ingest import mixfacts
from musictoolkit.recommend import facets
from musictoolkit.web import mixes
from musictoolkit.web.queries import ALBUM_ARTIST_SQL, ARTIST_SQL, HISTORY_JOIN, tracks_by_ids

RECOMMEND_SEEDS = 6  # songs of the playlist that are asked what goes with them: the ones the person cares for most
RECOMMEND_SIZE = 20
SIMILAR_SEEDS = 12  # songs of the artist whose sittings are looked at: the ones played most
SIMILAR_SIZE = 12
SMART_EVERY = 3  # Smart Shuffle: one recommended song after every this many songs of the playlist
KIND_SHARE = 0.5  # the share of an artist's songs that are of one kind of music for the artist to be of that kind


def recommend(conn: sqlite3.Connection, track_ids: list[int], size: int = RECOMMEND_SIZE, seed: int | None = None) -> list[dict[str, Any]]:
    """Songs that go with the songs of a playlist and are not in it, best first. Each of the songs of the playlist that the person cares for most (the ones starred, then the ones played most) is
    asked what goes with it, as a song radio is asked; the answers are added up, so a song that goes with several of them comes first; and no artist has more than a third of the list or two places
    in a row. `seed` is what makes another list of the same quality (the same seed gives the same list)."""
    size = max(1, min(int(size), mixes.MAX_SIZE))
    members = set(track_ids)
    rows = conn.execute(
        f"SELECT t.id AS id, t.artist AS artist, t.album_artist AS album_artist, t.genre AS genre, t.year AS year, t.favorite AS favorite, COALESCE(t.rating, 0) AS rating, COALESCE(h.plays, 0) AS plays "
        f"{mixes.FROM} WHERE t.is_missing = 0 AND t.no_audio = 0 AND t.id IN (SELECT value FROM json_each(?))",
        (json.dumps(sorted(members)),),
    ).fetchall()
    salt = mixes._salt("recommend", seed if seed is not None else 0)
    placed = mixfacts.index(conn)  # (once for the playlist: it is looked at again for each song that is asked)
    leaders = sorted(rows, key=lambda row: (-row["favorite"], -row["plays"], -row["rating"], mixes._unit(row["id"], salt)))[:RECOMMEND_SEEDS]
    totals: dict[int, float] = {}
    artists: dict[int, str] = {}
    for leader in leaders:
        for candidate, (score, artist) in mixes.goes_with(conn, leader["id"], leader, size * mixes.CANDIDATES_PER_PLACE, mixes._salt(f"recommend:{leader['id']}", seed if seed is not None else 0), placed).items():
            if candidate not in members:
                totals[candidate] = totals.get(candidate, 0.0) + score
                artists[candidate] = artist
    rng = random.Random(f"recommend:{seed}")
    scored = [(totals[candidate] + rng.random() * 0.5, candidate, artists[candidate]) for candidate in sorted(totals)]
    scored.sort(reverse=True)
    return tracks_by_ids(conn, [candidate for candidate, _ in mixes._apart(mixes.spread(scored, size, max(2, size // 3)))])


def smart_shuffle(conn: sqlite3.Connection, track_ids: list[int], seed: int) -> list[dict[str, Any]]:
    """A playlist shuffled with songs that go with it mixed in (Smart Shuffle): the playlist's songs that can be played, each once, in an order the seed makes, and after every `SMART_EVERY` of
    them one of the songs `recommend` finds for the playlist, best first (any left over at the end). A recommended song carries `"smart": True`."""
    wanted = list(dict.fromkeys(track_ids))
    playable = {
        row["id"] for row in conn.execute("SELECT id FROM tracks WHERE is_missing = 0 AND no_audio = 0 AND id IN (SELECT value FROM json_each(?))", (json.dumps(wanted),))
    }
    songs = [song for song in wanted if song in playable]
    if not songs:
        return []
    random.Random(f"smart:{seed}").shuffle(songs)
    extra = recommend(conn, songs, size=min(mixes.MAX_SIZE, -(-len(songs) // SMART_EVERY)), seed=seed)
    order: list[dict[str, Any]] = []
    picked = iter(extra)
    for at, track in enumerate(tracks_by_ids(conn, songs), start=1):
        order.append(track)
        if at % SMART_EVERY == 0:
            found = next(picked, None)
            if found is not None:
                order.append({**found, "smart": True})
    order.extend({**track, "smart": True} for track in picked)
    return order


def _of_artist(conn: sqlite3.Connection, artist: str) -> list[sqlite3.Row]:
    """The songs of an artist, as the artist's own page means it (the songs it is the artist of and the songs of its albums), most played first."""
    return conn.execute(
        f"SELECT t.id AS id, COALESCE(h.plays, 0) AS plays {mixes.FROM} "
        f"WHERE t.is_missing = 0 AND t.no_audio = 0 AND ({ARTIST_SQL} = ? OR {ALBUM_ARTIST_SQL} = ?) ORDER BY plays DESC, t.id",
        (artist, artist),
    ).fetchall()


def _names(conn: sqlite3.Connection, ids: list[int]) -> dict[int, str]:
    """The artist, as the list of artists names it, of each of the songs."""
    return {
        row["id"]: row["name"]
        for row in conn.execute(
            f"SELECT t.id AS id, {ALBUM_ARTIST_SQL} AS name FROM tracks t WHERE t.is_missing = 0 AND t.no_audio = 0 AND t.id IN (SELECT value FROM json_each(?))", (json.dumps(sorted(ids)),)
        )
    }


def _kind_of(placed: facets.Index, ids: list[int]) -> str:
    """The kind of music that most of these songs are of ("" when no kind has the share of them that makes the artist of it, or when the kinds are not known)."""
    kinds = Counter(placed.facets[song_id].family for song_id in ids if song_id in placed.facets and placed.facets[song_id].family)
    if not kinds:
        return ""
    kind, n = kinds.most_common(1)[0]
    return kind if n / len(ids) >= KIND_SHARE else ""


def similar_artists(conn: sqlite3.Connection, artist: str, limit: int = SIMILAR_SIZE) -> list[dict[str, Any]]:
    """The artists of the library that go with one, best first: those whose songs were played in the same sittings as its songs (what the person plays together), and those that are of the same
    kind of music (most of their songs are, as most of this artist's are). Each says why. Empty when the artist is not in the library, or nothing goes with it."""
    mine = _of_artist(conn, artist)
    own = {row["id"] for row in mine}
    together: Counter[int] = Counter()
    for row in mine[:SIMILAR_SEEDS]:  # (the songs played most come first: one that was not played has no sittings)
        for candidate, n in mixes._together(conn, row["id"]).items():
            if candidate not in own:
                together[candidate] += n
    played: Counter[str] = Counter()
    for song_id, name in _names(conn, list(together)).items():
        played[name] += together[song_id]
    placed = mixfacts.index(conn)
    kind = _kind_of(placed, sorted(own))
    like: set[str] = set()
    if kind:
        in_kind = placed.by_family[kind]
        of_kind = Counter(_names(conn, [song_id for song_id in in_kind if song_id not in own]).values())
        total = Counter(
            row["name"]
            for row in conn.execute(
                f"SELECT {ALBUM_ARTIST_SQL} AS name FROM tracks t WHERE t.is_missing = 0 AND t.no_audio = 0 AND {ALBUM_ARTIST_SQL} IN (SELECT value FROM json_each(?))", (json.dumps(sorted(of_kind)),)
            )
        )
        like = {name for name, n in of_kind.items() if n / total[name] >= KIND_SHARE}
    most = max(played.values(), default=0)
    scored = [((3 * played[name] / most if name in played else 0) + (2 if name in like else 0), name) for name in {*played, *like}]
    scored.sort(key=lambda found: (-found[0], found[1].lower()))
    chosen = [name for _, name in scored[: max(1, min(int(limit), 50))]]
    cards = {
        row["name"]: row
        for row in conn.execute(
            f"SELECT {ALBUM_ARTIST_SQL} AS name, COUNT(*) AS tracks, COUNT(DISTINCT COALESCE(t.album, '')) AS albums, MIN(t.id) AS first_id "
            f"FROM tracks t WHERE t.is_missing = 0 AND t.no_audio = 0 AND {ALBUM_ARTIST_SQL} IN (SELECT value FROM json_each(?)) GROUP BY name",
            (json.dumps(chosen),),
        )
    }
    return [
        {
            "name": name, "tracks": cards[name]["tracks"], "albums": cards[name]["albums"], "cover_track_id": cards[name]["first_id"],
            "why": " and ".join(text for have, text in ((name in played, "played in the same sittings"), (name in like, "of the same kind of music")) if have).capitalize(),
        }
        for name in chosen
        if name in cards
    ]

"""Count the variety of what the DJ plays, against a plain shuffle and against the DJ one song at a time.

    python scripts/dj_variety.py                       # ten days of a sitting of 100 songs at the Mixed setting
    python scripts/dj_variety.py --mix 0 --sittings 20
    python scripts/dj_variety.py --db /path/to/library.db   # a copy of a real library (nothing in it is changed)

Builds a database of invented songs with albums, a long tail of plays and some songs never played (or uses the one you give it), then plays a sitting of songs a day for ten days three ways, the way the app
does (asking for ten at a time and carrying the queue, the kinds and the sets from one ask to the next, and writing down what was played so that the next day's sitting knows): a shuffle of the whole library, the
DJ choosing one song at a time (how it was before 0.31.0), and the DJ in sets. For each it prints what `recommend.variety.measure` counts: the spread (artists, genres and decades in any twenty songs in a row),
the shape (how often a song follows one by the same artist, or the one before it on its album) and the sets (how many, of how many kinds, and how often two of one kind come one after the other), and how many
different songs and albums the ten days held. Run it with the Python that has Music Toolkit installed.
"""

from __future__ import annotations

import argparse
import random
import shutil
import sqlite3
import statistics
import sys
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

from musictoolkit.db.connection import connect
from musictoolkit.recommend import dj, variety

GENRES = ["Rock", "Pop", "Electronic", "Jazz", "Folk", "Hip-Hop", "Metal", "Indie", "Ambient", "Soul", "Country", "Punk"]
NOW = datetime(2026, 12, 3, 20, 0, tzinfo=timezone.utc)


def build(db_path: Path, artists: int = 120, seed: int = 11) -> int:
    """A library of invented albums by invented artists: their songs numbered, most albums played with a few songs played much more than the rest, a third never played, and a few just added."""
    rnd = random.Random(seed)
    conn = connect(db_path)
    songs = 0
    for number in range(artists):
        artist = f"Artist {number:03d}"
        genre = rnd.choice(GENRES)
        start = rnd.randrange(1962, 2016)
        for album_number in range(1 + int(rnd.paretovariate(1.6)) % 6):
            album = f"{artist.split()[1]} Album {album_number + 1}"
            year = min(2025, start + album_number * rnd.randrange(1, 4))
            added = NOW - timedelta(days=rnd.randrange(400, 1400) if rnd.random() > 0.08 else rnd.randrange(1, 25))
            tracks = rnd.randrange(8, 15)
            loved = rnd.random() < 0.45
            heard = loved or rnd.random() < 0.3
            for track in range(1, tracks + 1):
                cursor = conn.execute(
                    "INSERT INTO tracks (file_path, title, artist, album_artist, album, track_number, disc_number, genre, year, date_added, duration_seconds, is_missing, no_audio) "
                    "VALUES (?, ?, ?, ?, ?, ?, 1, ?, ?, ?, ?, 0, 0)",
                    (f"/music/{artist}/{album}/{track:02d}.mp3", f"{album} song {track}", artist, artist, album, track, genre, year, added.strftime("%Y-%m-%d %H:%M:%S"), rnd.randrange(150, 330)),
                )
                songs += 1
                if not heard:
                    continue
                plays = max(1, int(rnd.paretovariate(1.3) * (4 if loved else 1))) if rnd.random() < (0.9 if loved else 0.5) else 0
                last = rnd.randrange(2, 90) if rnd.random() < 0.6 else rnd.randrange(200, 900)
                for n in range(min(plays, 40)):
                    epoch = int((NOW - timedelta(days=last + n * rnd.randrange(1, 20))).timestamp())
                    conn.execute(
                        "INSERT INTO play_history (track_id, source, played_at_epoch, ms_played, raw_artist_name, raw_track_name) VALUES (?, 'future_scrobble', ?, 200000, ?, ?)",
                        (cursor.lastrowid, epoch, artist, f"song {track}"),
                    )
    conn.commit()
    conn.close()
    return songs


def entries(conn: sqlite3.Connection, picks: list[tuple[int, str, dict | None]]) -> list[variety.Entry]:
    ids = [track_id for track_id, _, _ in picks]
    rows = {r["id"]: r for r in conn.execute(f"SELECT id, artist, album, disc_number, track_number, genre, year FROM tracks WHERE id IN ({','.join('?' * len(ids))})", ids)}
    out = []
    for track_id, kind, found in picks:
        row = rows[track_id]
        out.append(variety.Entry(row["artist"] or "", row["album"] or "", row["disc_number"] or 0, row["track_number"] or 0, row["genre"] or "", row["year"], kind,
                                 found["type"] if found else "", found["key"] if found else "", track_id))
    return out


def sitting(conn: sqlite3.Connection, mode: str, songs: int, mix: float, seed: int, now: datetime = NOW) -> list[variety.Entry]:
    """What a queue holds after `songs` songs, asking for ten at a time the way the app does."""
    if mode == "shuffle":
        every = [r["id"] for r in conn.execute("SELECT id FROM tracks WHERE is_missing = 0 AND no_audio = 0")]
        random.Random(seed).shuffle(every)
        kinds = {r["id"]: ("new" if not r["plays"] else ("rediscover" if r["last_played"] < int(now.timestamp()) - dj.FORGOTTEN_DAYS * dj.DAY else "familiar"))
                 for r in conn.execute("SELECT t.id, COALESCE(h.plays, 0) AS plays, h.last_played FROM tracks t LEFT JOIN track_plays h ON h.track_id = t.id")}
        return entries(conn, [(i, kinds[i], None) for i in every[:songs]])
    picks: list[dj.Pick] = []
    step = 0
    while len(picks) < songs:
        answer = dj.next_songs(conn, dj.Ask(
            now=now, count=10, mix=mix, recent=tuple(p.track_id for p in picks[:-3])[-60:], queued=tuple(p.track_id for p in picks[-3:]), kinds=tuple(p.kind for p in picks[-20:]), seed=seed * 100 + step,
            sets=mode == "sets", tail=tuple((p.set["type"], p.set["key"]) if p.set else ("single", "") for p in picks[-40:]),
        ))
        if not answer.picks:
            break
        picks += answer.picks
        step += 1
    return entries(conn, [(p.track_id, p.kind, p.set) for p in picks[:songs]])


def listen(conn: sqlite3.Connection, played: list[variety.Entry], now: datetime) -> None:
    """Write down that these songs were played, the last one just now, a song every three and a half minutes (what the app does as it plays them)."""
    for number, entry in enumerate(played):
        conn.execute(
            "INSERT INTO play_history (track_id, source, played_at_epoch, ms_played, raw_artist_name, raw_track_name) VALUES (?, 'future_scrobble', ?, 200000, ?, ?)",
            (entry.song, int(now.timestamp()) - (len(played) - number) * 210, entry.artist, "song"),
        )
    conn.commit()


def days(path: Path, mode: str, songs: int, mix: float, count: int) -> list[list[variety.Entry]]:
    """`count` days of a sitting each, on a copy of the library that keeps what was played."""
    copy = path.with_name(f"{mode}.db")
    shutil.copy(path, copy)
    conn = connect(copy)
    runs = []
    for day in range(count):
        now = NOW + timedelta(days=day)
        runs.append(sitting(conn, mode, songs, mix, day + 1, now))
        listen(conn, runs[-1], now)
    conn.close()
    return runs


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--artists", type=int, default=120)
    parser.add_argument("--songs", type=int, default=100, help="songs in a sitting")
    parser.add_argument("--sittings", type=int, default=10, help="days, a sitting each")
    parser.add_argument("--mix", type=float, default=0.5, help="the slider: 0 Familiar, 0.5 Mixed, 1 New to you")
    parser.add_argument("--db", type=Path, help="count against this library (a copy of it is used) and not an invented one")
    args = parser.parse_args()
    folder = Path(tempfile.mkdtemp(prefix="dj-variety-"))
    try:
        path = folder / "library.db"
        if args.db:
            shutil.copy(args.db, path)
            conn = connect(path)
        else:
            built = build(path, args.artists)
            conn = connect(path)
            print(f"{built:,} invented songs, {conn.execute('SELECT COUNT(DISTINCT album) FROM tracks').fetchone()[0]:,} albums, {conn.execute('SELECT COUNT(*) FROM play_history').fetchone()[0]:,} plays")
        conn.close()
        played = {mode: days(path, mode, args.songs, args.mix, args.sittings) for mode in ("shuffle", "plain", "sets")}
        conn = connect(path)
        rows = {mode: [variety.measure(run) for run in runs] for mode, runs in played.items()}
        names = {"shuffle": "shuffle", "plain": "DJ, one song at a time", "sets": "DJ in sets"}
        fields = [
            ("artists in 20 songs", "artists_per_window", "{:.1f}"), ("genres in 20", "genres_per_window", "{:.1f}"), ("decades in 20", "decades_per_window", "{:.1f}"),
            ("longest run by one artist", "longest_artist_run", "{:.1f}"), ("song after one by the same artist", "same_artist_next", "{:.0%}"), ("song after the one before it on its album", "album_in_order", "{:.0%}"),
            ("sets", "sets", "{:.1f}"), ("kinds of set", "set_types", "{:.1f}"), ("sets of the kind before", "repeated_types", "{:.1f}"),
        ]
        print(f"\n{args.sittings} days of {args.songs} songs at {args.mix}:\n")
        print(f"{'':44}" + "".join(f"{names[mode]:>26}" for mode in rows))
        for label, attribute, shape in fields:
            print(f"{label:44}" + "".join(f"{shape.format(statistics.mean(getattr(v, attribute) for v in rows[mode])):>26}" for mode in rows))
        for kind in ("familiar", "rediscover", "new"):
            print(f"{'share of ' + kind + ' songs':44}" + "".join(f"{statistics.mean(v.shares.get(kind, 0.0) for v in rows[mode]):>26.0%}" for mode in rows))
        total = conn.execute("SELECT COUNT(*) FROM tracks WHERE is_missing = 0 AND no_audio = 0").fetchone()[0]
        albums = conn.execute("SELECT COUNT(DISTINCT artist || album) FROM tracks WHERE is_missing = 0 AND no_audio = 0").fetchone()[0]
        for label, count in (("different songs in all the days", lambda es: {e.song for e in es}), ("different albums in all the days", lambda es: {(e.artist, e.album) for e in es})):
            print(f"{label:44}" + "".join(f"{len(count([e for run in played[mode] for e in run])):>26,}" for mode in played))
        print(f"{'(the library has ' + format(total, ',') + ' songs on ' + format(albums, ',') + ' albums)':44}")
        conn.close()
    finally:
        shutil.rmtree(folder, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())

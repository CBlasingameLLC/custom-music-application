from __future__ import annotations

import musicbrainzngs
import requests

_configured = False
ARTISTS_ASKED = 5  # artists asked for a name when the kind of music of an artist is looked for (the first that is the name is the one)
RECORDINGS_ASKED = 25  # recordings asked for a song when its album is looked for (MusicBrainz allows 100; a song that was played live many times has many recordings of its name)


def configure(app_name: str, app_version: str, contact: str) -> None:
    """Must be called once before any lookup — MusicBrainz's API etiquette
    requires a real contact string in the User-Agent so they can reach the
    developer if a client misbehaves."""
    global _configured
    musicbrainzngs.set_useragent(app_name, app_version, contact)
    musicbrainzngs.set_rate_limit(limit_or_interval=1.0, new_requests=1)
    _configured = True


def search_recording(artist: str, title: str, limit: int = 5) -> list[dict]:
    if not _configured:
        raise RuntimeError("musicbrainz_client.configure() must be called first")
    result = musicbrainzngs.search_recordings(artist=artist, recording=title, limit=limit)
    return result.get("recording-list", [])


def search_artists(name: str, limit: int = 5) -> list[dict]:
    """The artists of MusicBrainz that have this name, best match first, each with its tags (the kinds of music that people gave it, with how many gave each)."""
    if not _configured:
        raise RuntimeError("musicbrainz_client.configure() must be called first")
    result = musicbrainzngs.search_artists(artist=name, limit=limit)
    return result.get("artist-list", [])


def search_release_groups(query: str, limit: int = 25) -> list[dict]:
    """Release groups (an album, EP or single, however many editions it has) matching a Lucene query."""
    if not _configured:
        raise RuntimeError("musicbrainz_client.configure() must be called first")
    result = musicbrainzngs.search_release_groups(query=query, limit=limit)
    return result.get("release-group-list", [])


def best_match(artist: str, title: str) -> dict | None:
    """Return MusicBrainz's single highest-relevance-score candidate, or None."""
    candidates = search_recording(artist, title)
    if not candidates:
        return None
    return max(candidates, key=lambda rec: int(rec.get("ext:score", 0)))


def get_recording(mbid: str) -> dict | None:
    """Resolve a bare recording MBID (e.g. from a ListenBrainz recommendation)
    to its title and artist-credit. Returns None if the MBID doesn't resolve."""
    if not _configured:
        raise RuntimeError("musicbrainz_client.configure() must be called first")
    try:
        result = musicbrainzngs.get_recording_by_id(mbid, includes=["artists"])
    except musicbrainzngs.ResponseError:
        return None
    return result.get("recording")


def releases_for_disc(disc_id: str, toc: str) -> list[dict]:
    """The releases MusicBrainz lists for a disc: those that have this disc ID, or, when there are none, the ones whose track lengths are
    close to the table of contents sent along (`toc`: 'first last leadout offset1 offset2 ...'). Each comes with its tracks, artists, labels
    and whether it has cover art. An empty list when nothing matches."""
    if not _configured:
        raise RuntimeError("musicbrainz_client.configure() must be called first")
    try:
        data = musicbrainzngs.get_releases_by_discid(
            disc_id, includes=["recordings", "artist-credits", "release-groups", "labels"], toc=toc, cdstubs=False
        )
    except musicbrainzngs.ResponseError as exc:
        if getattr(exc.cause, "code", None) == 404:
            return []
        raise
    return (data.get("disc") or {}).get("release-list") or data.get("release-list") or []


def releases_of_group(group: str) -> list[dict]:
    """The releases of a release group (the editions of an album), each with its status, its date and how many tracks each of its discs has (up to a hundred of them)."""
    if not _configured:
        raise RuntimeError("musicbrainz_client.configure() must be called first")
    try:
        data = musicbrainzngs.browse_releases(release_group=group, includes=["media"], limit=100)
    except musicbrainzngs.ResponseError as exc:
        if getattr(exc.cause, "code", None) == 404:
            return []
        raise
    return data.get("release-list") or []


def release_with_tracks(release: str) -> dict | None:
    """One release with its discs and their tracks (None when MusicBrainz does not know it)."""
    if not _configured:
        raise RuntimeError("musicbrainz_client.configure() must be called first")
    try:
        return musicbrainzngs.get_release_by_id(release, includes=["recordings", "artist-credits"]).get("release")
    except musicbrainzngs.ResponseError as exc:
        if getattr(exc.cause, "code", None) == 404:
            return None
        raise


class Lookup:
    """What `ingest.tracklists.look_up` asks of MusicBrainz, over the functions above (the library behind them keeps to one request a second)."""

    def search_groups(self, query: str) -> list[dict]:
        return search_release_groups(query, limit=10)

    def search_artists(self, name: str) -> list[dict]:
        return search_artists(name, limit=ARTISTS_ASKED)

    def search_recordings(self, artist: str, title: str) -> list[dict]:
        """The recordings of a song (with the releases each is on), as many as a song that has been recorded and played live many times needs for its studio recording to be among them."""
        return search_recording(artist, title, limit=RECORDINGS_ASKED)

    def releases_of(self, group: str) -> list[dict]:
        return releases_of_group(group)

    def release(self, release: str) -> dict | None:
        return release_with_tracks(release)


def ping(app_name: str, app_version: str, contact: str) -> tuple[bool, str]:
    """Look up one well-known artist, introducing the app the way MusicBrainz asks, to learn whether it is reachable."""
    try:
        response = requests.get(
            "https://musicbrainz.org/ws/2/artist/5b11f4ce-a62d-471e-81fc-a69a8278c7da",
            params={"fmt": "json"},
            headers={"User-Agent": f"{app_name}/{app_version} ( {contact} )"},
            timeout=15,
        )
    except requests.RequestException as exc:
        return False, f"Could not reach MusicBrainz ({type(exc).__name__})."
    if response.status_code == 200:
        return True, "MusicBrainz is reachable and accepted the request."
    if response.status_code in (429, 503):
        return False, "MusicBrainz is busy right now (it limits how fast apps may ask). Try again in a minute."
    return False, f"MusicBrainz answered with error {response.status_code}."

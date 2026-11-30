"""The guests' side of a Jam: a second small web app, on its own port, that serves the guests' page and nothing else.

It is the only part of the program that the internet can reach (through Tailscale Funnel, while a Jam runs), so it is kept small enough to read in one sitting, and what it will not do matters
more than what it does:

* It answers to the name the guests' page is published under and to the loopback names, and to no other (a request that says it is for another name is refused).
* It has no cookie, no sign-in of the main app and no way into it: a guest holds a token that belongs to one Jam, and the token opens nothing else. It is its own `FastAPI` app, with its own routes.
* A guest can see what is playing and what is next, search the library (titles, artists and albums: no files, no audio, no covers), ask for a song, vote to skip, and leave. Nothing else is here.
* A body bigger than two kilobytes is refused, and so is every method but GET and POST. Every answer says it may not be kept, and says no page may frame it.
* How often a guest may ask is limited by the guest's token (and a ceiling for all of them together), not by the address: Tailscale does not say that the visitor's address reaches the app.
  A code that is not right is counted for everybody together, so that guessing one (forty bits) is hopeless.
"""

from __future__ import annotations

import logging
import re
import threading
import time
from pathlib import Path
from typing import Any, Callable

import uvicorn
from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, Response

from musictoolkit.jam.store import CODE_ALPHABET, CODE_LENGTH, JamError, JamStore, normalize_code

logger = logging.getLogger("musictoolkit")

STATIC = Path(__file__).resolve().parents[1] / "web" / "static" / "jam"
ASSETS = {"guest.js": "text/javascript; charset=utf-8", "guest.css": "text/css; charset=utf-8", "icon.svg": "image/svg+xml"}
MAX_BODY = 2048
SEARCH_RESULTS = 20
LOOPBACK = {"127.0.0.1", "localhost", "[::1]", "::1"}
CODE_FORMAT = re.compile(rf"^[{CODE_ALPHABET}]{{{CODE_LENGTH}}}$")
HEADERS = {
    "Cache-Control": "no-store",
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
    "X-Frame-Options": "DENY",
    "Content-Security-Policy": "default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self' data:; connect-src 'self'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'",
}

# How often a guest may ask, a minute each (with a burst as big as that): what is asked of the page is a poll every few seconds and a search as somebody types.
LIMITS = {"state": 40, "search": 30, "add": 10, "skip": 6, "join": 20, "leave": 6, "page": 60}
CEILING = 600  # all guests together, a minute
GUESSES = 30  # codes that were not right, a minute, for everybody


class Limiter:
    """A bucket of asks for each (kind of ask, guest) that fills at a steady rate: an ask that finds it empty is told how long to wait. The clock is given, so that it can be tested."""

    def __init__(self, clock: Callable[[], float] = time.monotonic) -> None:
        self._clock = clock
        self._buckets: dict[tuple[str, str], tuple[float, float]] = {}
        self._lock = threading.Lock()

    def wait(self, kind: str, key: str, per_minute: float) -> float:
        """0 if the ask may go ahead (and it is counted), otherwise the seconds to wait."""
        with self._lock:
            now = self._clock()
            tokens, then = self._buckets.get((kind, key), (per_minute, now))
            tokens = min(per_minute, tokens + (now - then) * per_minute / 60)
            if tokens >= 1:
                self._buckets[(kind, key)] = (tokens - 1, now)
                return 0.0
            self._buckets[(kind, key)] = (tokens, now)
            return (1 - tokens) * 60 / per_minute


class Gateway:
    """What the guests' app needs from the rest of the program, given to it (so that a test can stand in for each)."""

    def __init__(self, store: JamStore, db: Callable[[], Any], allowed_hosts: Callable[[], set[str]], limiter: Limiter | None = None) -> None:
        self.store = store
        self.db = db
        self.allowed_hosts = allowed_hosts
        self.limiter = limiter or Limiter()


def _answer(status: int, message: str, reason: str = "", wait: float = 0.0) -> JSONResponse:
    response = JSONResponse({"detail": message, "reason": reason}, status_code=status)
    if wait:
        response.headers["Retry-After"] = str(max(1, round(wait)))
    return response


async def _json(request: Request) -> dict[str, Any]:
    """The body of a request as an object, read no further than the limit."""
    import json

    size = 0
    chunks = []
    async for chunk in request.stream():
        size += len(chunk)
        if size > MAX_BODY:
            raise JamError(413, "That is too much to send", "too_big")
        chunks.append(chunk)
    try:
        data = json.loads(b"".join(chunks) or b"{}")
    except ValueError:
        raise JamError(422, "That could not be read", "bad_body") from None
    if not isinstance(data, dict):
        raise JamError(422, "That could not be read", "bad_body")
    return data


def host_of(request: Request) -> str:
    """The name the request says it is for, without its port, in small letters."""
    raw = (request.headers.get("host") or "").strip().lower()
    if raw.startswith("["):
        return raw.split("]")[0] + "]"
    return raw.rsplit(":", 1)[0] if ":" in raw else raw


def _like(word: str) -> str:
    return "%" + word.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"


def search(conn: Any, text: str, taken: set[int]) -> list[dict[str, Any]]:
    """Songs whose title, artist or album has every word of `text` in it: the most played first. What a guest is shown of a song: its title, artist and album, and whether it is in the queue already."""
    words = [w for w in re.split(r"\s+", text.strip().lower()) if w][:6]
    if not words or sum(len(w) for w in words) < 2:
        return []
    clause = " AND ".join("LOWER(COALESCE(t.title, '') || ' ' || COALESCE(t.artist, '') || ' ' || COALESCE(t.album, '')) LIKE ? ESCAPE '\\'" for _ in words)
    rows = conn.execute(
        f"SELECT t.id, t.title, t.artist, t.album_artist, t.album FROM tracks t LEFT JOIN track_plays h ON h.track_id = t.id "
        f"WHERE t.is_missing = 0 AND t.no_audio = 0 AND {clause} ORDER BY COALESCE(h.plays, 0) DESC, t.title, t.id LIMIT ?",
        [*map(_like, words), SEARCH_RESULTS],
    ).fetchall()
    return [{"id": r["id"], "title": r["title"] or "", "artist": r["artist"] or r["album_artist"] or "", "album": r["album"] or "", "in_queue": r["id"] in taken} for r in rows]


def create_gateway(gateway: Gateway) -> FastAPI:
    """The guests' app. `gateway` is what it uses of the rest of the program."""
    app = FastAPI(title="Jam", docs_url=None, redoc_url=None, openapi_url=None)
    store, limiter = gateway.store, gateway.limiter

    def refuse(wait: float) -> JSONResponse:
        return _answer(429, "That is a lot of asking: wait a moment", "slow_down", wait)

    @app.middleware("http")
    async def guard(request: Request, call_next):
        host = host_of(request)
        if host not in LOOPBACK and host not in gateway.allowed_hosts():
            response: Response = _answer(421, "This is not the address of a Jam", "host")
        elif request.method not in ("GET", "POST", "HEAD"):
            response = _answer(405, "That is not something a Jam does", "method")
        elif (request.headers.get("content-length") or "0").isdigit() and int(request.headers.get("content-length") or 0) > MAX_BODY:
            response = _answer(413, "That is too much to send", "too_big")
        elif (wait := limiter.wait("all", "everybody", CEILING)):
            response = refuse(wait)
        else:
            try:
                response = await call_next(request)
            except Exception:  # noqa: BLE001 - nothing of what went wrong is shown to a guest
                logger.error("The guests' page failed on %s", request.url.path, exc_info=True)
                response = _answer(500, "Something went wrong here", "failed")
        for name, value in HEADERS.items():
            response.headers[name] = value
        return response

    @app.exception_handler(JamError)
    async def jam_error(request: Request, error: JamError) -> JSONResponse:
        # A code that is not right is a guess, whoever made it and wherever it was made: they are counted for everybody together, and when they are too many the answer is to wait.
        if error.reason == "unknown" and (wait := limiter.wait("guess", "everybody", GUESSES)):
            return _answer(429, "That is a lot of asking: wait a moment", "slow_down", wait)
        return _answer(error.status, error.message, error.reason, getattr(error, "wait", 0.0))

    def valid(code: str) -> str:
        """The code as it is kept, or the refusal for one that cannot be right."""
        wanted = normalize_code(code)
        if not CODE_FORMAT.match(wanted):
            raise JamError(404, "That code is not right, or the Jam has ended", "unknown")
        return wanted

    def token(request: Request) -> str:
        return request.headers.get("x-jam-token", "")

    def key(request: Request) -> str:
        return token(request)[:16] or "none"

    def limited(kind: str, request: Request) -> None:
        if (wait := limiter.wait(kind, key(request), LIMITS[kind])):
            error = JamError(429, "That is a lot of asking: wait a moment", "slow_down")
            error.wait = wait  # type: ignore[attr-defined]
            raise error

    @app.get("/", response_class=HTMLResponse)
    def landing() -> HTMLResponse:
        return HTMLResponse('<!doctype html><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><title>Jam</title>'
                            '<p style="font:16px system-ui;margin:2rem">To join a Jam, open the link or scan the code that the person with the music shows you.</p>')

    @app.get("/jam-static/{name}")
    def asset(name: str) -> Response:
        if name not in ASSETS or not (STATIC / name).is_file():
            return _answer(404, "Not here", "unknown")
        return FileResponse(STATIC / name, media_type=ASSETS[name], headers={"Cache-Control": "no-cache"})

    @app.get("/j/{code}")
    def page(code: str, request: Request) -> Response:
        limited("page", request)
        valid(code)
        return FileResponse(STATIC / "guest.html", media_type="text/html; charset=utf-8")

    @app.post("/j/{code}/join")
    async def join(code: str, request: Request) -> dict[str, Any]:
        limited("join", request)
        wanted = valid(code)
        body = await _json(request)
        session, guest, secret = store.join(wanted, str(body.get("name") or ""))
        return {"token": secret, "name": guest.name, "jam": session.name, "limit": store.max_waiting}

    @app.get("/j/{code}/state")
    def state(code: str, request: Request) -> dict[str, Any]:
        limited("state", request)
        return store.view_for_guest(valid(code), token(request))

    @app.get("/j/{code}/search")
    def find(code: str, request: Request, q: str = "") -> dict[str, Any]:
        limited("search", request)
        wanted = valid(code)
        store.guest(wanted, token(request))  # (who is asking: a guest of this Jam, or nothing is looked up)
        with gateway.db() as conn:
            return {"results": search(conn, q[:60], store.taken_ids())}

    @app.post("/j/{code}/add")
    async def add(code: str, request: Request) -> dict[str, Any]:
        limited("add", request)
        wanted = valid(code)
        body = await _json(request)
        track_id = body.get("track_id")
        if not isinstance(track_id, int) or isinstance(track_id, bool):
            raise JamError(422, "Choose a song from the list", "bad_body")
        store.guest(wanted, token(request))
        with gateway.db() as conn:
            row = conn.execute("SELECT id, title, artist, album_artist, album FROM tracks WHERE id = ? AND is_missing = 0 AND no_audio = 0", (track_id,)).fetchone()
        if row is None:
            raise JamError(404, "That song is not in the library", "no_song")
        asked = store.request(wanted, token(request), {"id": row["id"], "title": row["title"], "artist": row["artist"] or row["album_artist"], "album": row["album"]})
        return {"id": asked.id, "status": asked.status}

    @app.post("/j/{code}/skip")
    def skip(code: str, request: Request) -> dict[str, Any]:
        limited("skip", request)
        return store.vote_skip(valid(code), token(request))

    @app.post("/j/{code}/leave")
    def leave(code: str, request: Request) -> dict[str, Any]:
        limited("leave", request)
        store.leave(valid(code), token(request))
        return {"left": True}

    return app


class GatewayServer:
    """The guests' app on its own port, in a thread of this process (and only for as long as a Jam runs)."""

    def __init__(self, app: FastAPI, port: int = 0, host: str = "127.0.0.1") -> None:
        self._server = uvicorn.Server(uvicorn.Config(app, host=host, port=port, log_level="warning", access_log=False, lifespan="off"))
        self._thread = threading.Thread(target=self._run, name="jam-gateway", daemon=True)

    def _run(self) -> None:
        try:
            self._server.run()
        except SystemExit:  # (how uvicorn gives up when it cannot listen on its port: `start` sees that the thread is gone)
            pass

    def start(self) -> int:
        """Start listening, and say which port it is (a port of 0 is any that is free)."""
        self._thread.start()
        deadline = time.monotonic() + 10
        while not self._server.started:
            if not self._thread.is_alive() or time.monotonic() > deadline:
                raise OSError("the guests' page could not start (is its port in use?)")
            time.sleep(0.02)
        return self._server.servers[0].sockets[0].getsockname()[1]

    def stop(self) -> None:
        self._server.should_exit = True
        self._thread.join(timeout=5)

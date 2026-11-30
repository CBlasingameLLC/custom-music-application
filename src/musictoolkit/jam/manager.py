"""Starting and ending a Jam: the guests' app, Tailscale Funnel and the Jam itself, in the right order, and undone in the right order.

Starting: the guests' app is brought up on a port of this computer only, then Funnel is pointed at that port, and only then is the Jam made (so that a Funnel that would not turn on leaves nothing
behind). Ending: the Jam is gone first, so that no guest can do anything more, then Funnel is turned off, then the guests' app is stopped. If anything goes wrong on the way, what was done is undone.

The program remembers in a small file that it turned Funnel on, and takes the file away when it turns it off. If the server stopped in between (a power cut, an update), the next start finds the file and
turns Funnel off, so that a Jam never outlives the program that made it.
"""

from __future__ import annotations

import logging
import threading
from pathlib import Path
from typing import Any, Callable

from musictoolkit.jam.funnel import FunnelError, Tailscale
from musictoolkit.jam.gateway import Gateway, GatewayServer, Limiter, create_gateway
from musictoolkit.jam.store import JamError, JamStore

logger = logging.getLogger("musictoolkit")


class JamManager:
    def __init__(
        self,
        *,
        store: JamStore,
        tailscale: Tailscale,
        db: Callable[[], Any],
        port: int = 8765,
        funnel_port: int = 8443,
        public_name: str = "",
        marker: Path | None = None,
        watch_seconds: float = 15.0,
        limiter: Limiter | None = None,
    ) -> None:
        self.store = store
        self.tailscale = tailscale
        self.db = db
        self.port = port
        self.funnel_port = funnel_port
        self.public_name = public_name.strip().lower().rstrip(".")  # (a name that is given, for a server that is reached by another: tests use it)
        self.marker = marker
        self.watch_seconds = watch_seconds
        self.public_host = ""
        self._limiter = limiter
        self._lock = threading.RLock()
        self._gateway: GatewayServer | None = None
        self._live_port = 0
        self._funnel_on = False
        self._stop_watch = threading.Event()
        self._watcher: threading.Thread | None = None

    # ------------------------------------------------------------------------------------------- what is known

    def allowed_hosts(self) -> set[str]:
        return {self.public_host} if self.public_host else set()

    def url(self, code: str) -> str:
        port = "" if self.funnel_port == 443 else f":{self.funnel_port}"
        return f"https://{self.public_host}{port}/j/{code}"

    def view(self, resumed: bool = False) -> dict[str, Any] | None:
        """The Jam as the host sees it, or None if there is none."""
        host = self.store.view_for_host()
        if host is None:
            return None
        return {**host, "url": self.url(host["code"]), "resumed": resumed}

    def status(self) -> dict[str, Any]:
        """For Settings: whether a Jam is running, and what is known beforehand about whether one can be started."""
        running = self.view()
        return {"available": True, "running": running is not None, "port": self.port, "funnel_port": self.funnel_port,
                "checks": [c.as_dict() for c in self.tailscale.checks(self.port, self.funnel_port)]}

    # ------------------------------------------------------------------------------------------- starting and ending

    def _bring_up(self) -> int:
        """The guests' app, listening, and Funnel pointed at it. Returns the port it listens on. Undoes itself if it does not get as far as that."""
        host = self.public_name or Tailscale.dns_name(self.tailscale.status())
        if not host:
            raise FunnelError("This server has no HTTPS name on its tailnet", reason="no_https", fix="In Tailscale's admin console, DNS page, turn on MagicDNS and HTTPS certificates", url="https://login.tailscale.com/admin/dns")
        self.public_host = host.lower()
        gateway = GatewayServer(create_gateway(Gateway(self.store, self.db, self.allowed_hosts, self._limiter)), self.port)
        try:
            port = gateway.start()
        except OSError as error:
            raise FunnelError(str(error), reason="port_busy", fix=f"Another program is using port {self.port}: set [jam] port in config.toml to a free one") from None
        self._gateway, self._live_port = gateway, port
        try:
            self.tailscale.enable(port, self.funnel_port)
        except FunnelError:
            self._stop_gateway()
            raise
        self._funnel_on = True
        self._mark(True)
        return port

    def start(self, mode: str = "auto", name: str = "") -> dict[str, Any]:
        with self._lock:
            if self.store.active() is not None:
                return self.view(resumed=True) or {}
            self._bring_up()
            try:
                self.store.start(mode, name)
            except JamError:
                self._take_down()
                raise
            self._watch()
            return self.view() or {}

    def end(self) -> dict[str, Any]:
        """End the Jam. Returns a warning if Funnel could not be turned off (the guests' page is not there any more, so what is left points at nothing)."""
        with self._lock:
            self.store.end()
            self._stop_watch.set()
            return {"ended": True, "warning": self._take_down()}

    def _take_down(self) -> dict[str, str] | None:
        warning = None
        if self._funnel_on:
            try:
                self.tailscale.disable(self._live_port, self.funnel_port)
                self._funnel_on = False
                self._mark(False)
            except FunnelError as error:
                logger.warning("Funnel could not be turned off after a Jam: %s", error.message)
                warning = error.as_dict()
        self._stop_gateway()
        return warning

    def _stop_gateway(self) -> None:
        gateway, self._gateway = self._gateway, None
        if gateway is not None:
            gateway.stop()
        self.public_host = ""

    def try_it(self) -> dict[str, Any]:
        """Everything a Jam does short of making one: the guests' app is brought up, Funnel is turned on, and both are taken down again. For a person who wants to know it works before anybody is waiting."""
        with self._lock:
            if self.store.active() is not None:
                raise JamError(409, "A Jam is running: end it first", "running")
            try:
                port = self._bring_up()
            except FunnelError as error:
                return {"ok": False, "error": error.as_dict()}
            warning = self._take_down()
            return {"ok": warning is None, "port": port, "address": f"https://{self.public_name or '(this server)'}{'' if self.funnel_port == 443 else f':{self.funnel_port}'}", "warning": warning}

    def shutdown(self) -> None:
        """The program is stopping: end the Jam, if there is one, and leave nothing published."""
        with self._lock:
            self._stop_watch.set()
            if self.store.active() is not None or self._funnel_on or self._gateway is not None:
                self.end()

    def reconcile(self) -> bool:
        """At the start of the program: if it turned Funnel on and did not get to turn it off (it stopped in between), turn it off now. Returns whether there was anything to do."""
        if self.marker is None or not self.marker.exists():
            return False
        try:
            self.tailscale.disable(self.port, self.funnel_port)
        except FunnelError as error:
            logger.warning("A Jam was left published by an earlier run and could not be turned off: %s (%s)", error.message, error.fix)
            return True
        self._mark(False)
        logger.info("A Jam that an earlier run left published has been turned off")
        return True

    def _mark(self, on: bool) -> None:
        if self.marker is None:
            return
        try:
            if on:
                self.marker.parent.mkdir(parents=True, exist_ok=True)
                self.marker.write_text("Funnel was turned on for a Jam and has not been turned off yet.\n", encoding="utf-8")
            else:
                self.marker.unlink(missing_ok=True)
        except OSError:
            logger.warning("Could not write or remove %s", self.marker, exc_info=True)

    # ------------------------------------------------------------------------------------------- the end of a Jam that nobody ended

    def _watch(self) -> None:
        """Look every so often for a Jam whose twelve hours are up, and take down what it left."""
        if self._watcher is not None and self._watcher.is_alive():
            return
        self._stop_watch.clear()

        def loop() -> None:
            while not self._stop_watch.wait(self.watch_seconds):
                with self._lock:
                    if self.store.active() is None:
                        self._take_down()
                        return

        self._watcher = threading.Thread(target=loop, name="jam-watch", daemon=True)
        self._watcher.start()

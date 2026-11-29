"""Tailscale Funnel, for the guests' page only, and only while a Jam runs.

A guest's phone is not on the host's private network, so the page it opens has to be reachable from the internet. Tailscale Funnel does that for one port of the server: the app's own
address (the one `tailscale serve` gives it, on port 443) stays private to the tailnet, and this publishes the guests' page, a separate small web app, on port 8443. It is turned on
when a Jam starts and off when it ends, so that outside a Jam there is nothing on the internet at all.

What is relied on is what Tailscale documents (https://tailscale.com/docs/reference/tailscale-cli/funnel):

* `tailscale funnel --bg --https=8443 http://127.0.0.1:8765` publishes that port, in the background, until it is turned off (Funnel can listen on 443, 8443 and 10000 only);
* the same command with `off` on the end turns that one listener off again (the target may be left out; the flags may not);
* the first time, Funnel has to be approved for the server in Tailscale's admin console: the command prints an address to open for that, and this passes it on;
* a person who is not root has to be the server's "operator" to change this: `sudo tailscale set --operator=<user>`, once.

Nothing here was run against a real tailnet while it was written: it was run against a stand-in for the `tailscale` command (tests/fake_tailscale.py), that says what the documentation says
it says. What each way of failing says is written so that a person can do something about it (see `FunnelError`), and Settings has a button that tries a whole round (on, then off) and
reports what happened, so a server can be checked before there is a car full of people waiting.
"""

from __future__ import annotations

import getpass
import json
import logging
import os
import re
import shutil
import subprocess
from dataclasses import dataclass
from typing import Any, Callable
from urllib.parse import parse_qs

logger = logging.getLogger("musictoolkit")

FUNNEL_PORTS = (443, 8443, 10000)  # (Tailscale: Funnel can only listen on these)
FUNNEL_PORTS_ATTRIBUTE = "https://tailscale.com/cap/funnel-ports"  # (the attribute of a node that lists the ports it may use, as `?ports=443,8443,10000`: tailcfg/nodecap in Tailscale's source)
ADDRESS = re.compile(r"https://[^\s\"'<>]+")
TIMEOUT = 25.0  # seconds: a command that waits for somebody to approve Funnel in a browser is let go of after this


class FunnelError(Exception):
    """Funnel could not be switched, with what to do about it. `reason` is a short word for the screen to act on, `fix` is what to do, `url` is somewhere to go to do it."""

    def __init__(self, message: str, *, reason: str = "failed", fix: str = "", url: str = "") -> None:
        super().__init__(message)
        self.message = message
        self.reason = reason
        self.fix = fix
        self.url = url

    def as_dict(self) -> dict[str, str]:
        return {"message": self.message, "reason": self.reason, "fix": self.fix, "url": self.url}


@dataclass
class Check:
    id: str
    ok: bool | None  # True: fine. False: this will stop a Jam. None: cannot be known until a Jam is tried
    label: str
    detail: str
    fix: str = ""
    url: str = ""

    def as_dict(self) -> dict[str, Any]:
        return {"id": self.id, "ok": self.ok, "label": self.label, "detail": self.detail, "fix": self.fix, "url": self.url}


def operator_command() -> str:
    """What to run on the server, once, so that the app may change Funnel: the user the app runs as is made the operator."""
    try:
        user = getpass.getuser()
    except Exception:  # noqa: BLE001 - no user name to be had (a service with no home): say what to fill in
        user = "<the user the app runs as>"
    return f"sudo tailscale set --operator={user}"


class Tailscale:
    """The `tailscale` command. `command` is what to run (a list, so that a test can put a stand-in in its place); `run` is how, so that nothing here needs a real one to be tested."""

    def __init__(self, command: list[str] | None = None, run: Callable[..., Any] | None = None, timeout: float = TIMEOUT) -> None:
        self.command = list(command or ["tailscale"])
        self._run = run or subprocess.run
        self.timeout = timeout

    # ------------------------------------------------------------------------------------------- running it

    def installed(self) -> str | None:
        """Where the command is, or None if it is not there."""
        first = self.command[0]
        found = shutil.which(first)
        if found:
            return found
        return first if os.path.isfile(first) else None

    def run(self, *args: str, timeout: float | None = None) -> tuple[int | None, str]:
        """(exit code, what it printed, both streams). The code is None when it was let go of while still waiting (what it had printed so far is still returned)."""
        try:
            done = self._run([*self.command, *args], capture_output=True, text=True, timeout=timeout or self.timeout, check=False)
        except FileNotFoundError:
            raise FunnelError("Tailscale is not installed on this computer", reason="missing", fix="Install Tailscale on the server, sign in, and try again", url="https://tailscale.com/download") from None
        except subprocess.TimeoutExpired as late:
            out = late.stdout.decode("utf-8", "replace") if isinstance(late.stdout, bytes) else (late.stdout or "")
            err = late.stderr.decode("utf-8", "replace") if isinstance(late.stderr, bytes) else (late.stderr or "")
            return None, f"{out}\n{err}".strip()
        except OSError as error:
            raise FunnelError(f"Tailscale could not be started: {error}", reason="missing", fix="Check that the tailscale command can be run by the user the app runs as") from None
        return done.returncode, f"{done.stdout or ''}\n{done.stderr or ''}".strip()

    # ------------------------------------------------------------------------------------------- what it says

    def status(self) -> dict[str, Any]:
        code, text = self.run("status", "--json", timeout=10)
        if code != 0:
            raise FunnelError(_first_line(text) or "Tailscale did not answer", reason="not_running", fix="Start Tailscale on the server and sign in")
        try:
            data = json.loads(text)
        except ValueError:
            raise FunnelError("Tailscale's answer could not be read", reason="failed") from None
        return data if isinstance(data, dict) else {}

    @staticmethod
    def dns_name(status: dict[str, Any]) -> str:
        """The name of this computer on its tailnet, as the world would write it (the address of the guests' page is on it)."""
        return str((status.get("Self") or {}).get("DNSName") or "").rstrip(".")

    # ------------------------------------------------------------------------------------------- Funnel

    def enable(self, port: int, funnel_port: int) -> None:
        if funnel_port not in FUNNEL_PORTS:
            raise FunnelError(f"Funnel can only listen on {', '.join(map(str, FUNNEL_PORTS))}, not {funnel_port}", reason="port", fix="Set [jam] funnel_port to 8443 in config.toml")
        code, text = self.run("funnel", "--bg", f"--https={funnel_port}", f"http://127.0.0.1:{port}")
        if code == 0:
            return
        raise _explain(text, code)

    def disable(self, port: int, funnel_port: int) -> None:
        """Turn the listener off again: the same command with `off` on the end, and if that is refused, without the address (Tailscale says it may be left out)."""
        problems = []
        for args in (("funnel", "--bg", f"--https={funnel_port}", f"http://127.0.0.1:{port}", "off"), ("funnel", f"--https={funnel_port}", "off")):
            code, text = self.run(*args)
            if code == 0:
                return
            problems.append(text)
        error = _explain(problems[-1] if problems else "", 1)
        if error.reason not in ("operator", "missing", "not_running"):
            error = FunnelError("Funnel could not be switched off", reason="still_on", fix=f"On the server, run: tailscale funnel --https={funnel_port} off", url="")
        raise error

    # ------------------------------------------------------------------------------------------- is the server ready

    def checks(self, port: int, funnel_port: int) -> list[Check]:
        """Everything that is known, without changing anything, about whether a Jam can be published from here."""
        found: list[Check] = []
        where = self.installed()
        found.append(Check("installed", where is not None, "Tailscale is installed", where or "The tailscale command was not found",
                           "" if where else "Install Tailscale on the server and sign in", "" if where else "https://tailscale.com/download"))
        if where is None:
            return found
        try:
            status = self.status()
        except FunnelError as error:
            found.append(Check("running", False, "Tailscale is running and signed in", error.message, error.fix or "Start Tailscale on the server and sign in"))
            return found
        state = status.get("BackendState")
        found.append(Check("running", state == "Running", "Tailscale is running and signed in", f"State: {state or 'unknown'}",
                           "" if state == "Running" else "Start Tailscale on the server and sign in"))
        name = self.dns_name(status)
        domains = status.get("CertDomains")
        caps = _capabilities(status)
        named = bool(name) and (caps is None or "https" in caps) and (not isinstance(domains, list) or not domains or name in domains)
        found.append(Check("name", named, "The server has an HTTPS name on the tailnet", name or "No name: MagicDNS and HTTPS are not both on",
                           "" if named else "In Tailscale's admin console, DNS page, turn on MagicDNS and HTTPS certificates", "" if named else "https://login.tailscale.com/admin/dns"))
        found.append(_funnel_check(caps))
        allowed = _funnel_ports(caps) if caps is not None else None  # (the ports this server may use, where Tailscale says which)
        ports = sorted(allowed if allowed is not None else FUNNEL_PORTS)
        usable = funnel_port in ports
        found.append(Check("port", usable, f"Funnel port {funnel_port} is one this server can use", ", ".join(map(str, ports)) + (" are allowed for this server" if allowed is not None else " are the ports Funnel has"),
                           "" if usable else "Set [jam] funnel_port in config.toml to one of those"))
        root = hasattr(os, "geteuid") and os.geteuid() == 0
        found.append(Check("operator", True if root else None, "The app may change Funnel", "It runs as root" if root else "Known when a Jam is started: an app that is not root has to be Tailscale's operator",
                           "" if root else f"If a Jam says it is not allowed, run this once on the server: {operator_command()}"))
        return found


def _capabilities(status: dict[str, Any]) -> set[str] | None:
    """What Tailscale says this node may do (the names in `Self.CapMap`, and in the older `Self.Capabilities` that lists the same ones), in lower case. None when the status lists neither,
    which is also what a node that has been given nothing says."""
    me = status.get("Self") or {}
    if "CapMap" not in me and "Capabilities" not in me:
        return None
    return {str(k).lower() for k in (me.get("CapMap") or {})} | {str(c).lower() for c in (me.get("Capabilities") or [])}


def _funnel_ports(caps: set[str]) -> set[int] | None:
    """The ports this node may use for Funnel, from the attribute `https://tailscale.com/cap/funnel-ports?ports=443,8443,10000` (a list that may hold ranges: 8080-8090). None where Tailscale does not say."""
    ports: set[int] = set()
    for cap in caps:
        base, _, query = cap.partition("?")
        if base != FUNNEL_PORTS_ATTRIBUTE:
            continue
        for chunk in parse_qs(query).get("ports", []):
            for part in chunk.split(","):
                low, _, high = part.strip().partition("-")
                if low.isdigit() and (not high or high.isdigit()):
                    ports.update(range(int(low), int(high or low) + 1))
    return ports or None


def _funnel_check(caps: set[str] | None) -> Check:
    if caps is not None and "funnel" in caps:
        return Check("funnel", True, "Funnel is allowed for this server", "Tailscale lists it")
    if caps is not None:
        return Check("funnel", None, "Funnel is allowed for this server", "Tailscale does not list it yet: the first Jam asks you to approve it, in a browser, once",
                     "Start a Jam and open the address it shows, or add the funnel attribute to the policy in Tailscale's admin console", "https://login.tailscale.com/admin/acls/file")
    return Check("funnel", None, "Funnel is allowed for this server", "Known when a Jam is started")


def _first_line(text: str) -> str:
    return next((line.strip() for line in text.splitlines() if line.strip()), "")


def _explain(text: str, code: int | None) -> FunnelError:
    """What Tailscale said when it would not, in words that say what to do. The messages looked for are the ones in Tailscale's own source (cmd/tailscale/cli, ipn/serve.go): the refusal of
    a user that is not root or the operator ("To not require root, use 'sudo tailscale set --operator=$USER' once"), "Funnel not available; HTTPS must be enabled", "... \"funnel\" node
    attribute not set", "port N is not allowed for funnel", "Unable to turn on Funnel while shields-up is enabled", and a port that something else is publishing on; and the prompt that
    gives the address to approve Funnel at (from its documentation: "Funnel is not enabled on your tailnet. To enable, visit: <address>"). Anything else is passed on as it was said."""
    lowered = text.lower()
    plain = ADDRESS.sub(" ", lowered)  # (what was said without the addresses in it: every address has "https" in it)
    address = ADDRESS.search(text)
    if any(word in plain for word in ("access denied", "permission denied", "operator", "requires root", "sudo")):
        return FunnelError("The app is not allowed to change Tailscale's settings", reason="operator", fix=f"Run this once on the server: {operator_command()}")
    if "shields-up" in plain or "shields up" in plain:
        return FunnelError("Tailscale's shields-up is on, and it does not allow Funnel", reason="shields_up", fix="On the server, run: sudo tailscale set --shields-up=false")
    if "https must be enabled" in plain or ("https" in plain and ("not enabled" in plain or "certificate" in plain or "cert" in plain)):
        return FunnelError("HTTPS is not turned on for this tailnet", reason="no_https", fix="In Tailscale's admin console, DNS page, turn on HTTPS certificates", url="https://login.tailscale.com/admin/dns")
    if "is not allowed for funnel" in plain:
        return FunnelError(_first_line(text), reason="port", fix="Set [jam] funnel_port in config.toml to a port this server is allowed to use (Settings, Jam, lists them)")
    if "already serving" in plain or "already exists for port" in plain:
        return FunnelError("Something else is already published on that port of this server", reason="port_taken", fix="See what with `tailscale serve status`, or set [jam] funnel_port in config.toml to another port")
    if "changing the serve config" in plain:
        return FunnelError("Tailscale was busy with something else", reason="busy", fix="Try again in a moment")
    if address and ("funnel" in plain or "enable" in plain or "approve" in plain):
        return FunnelError("Funnel has not been approved for this server yet", reason="not_enabled", fix="Open the address, approve Funnel, then start the Jam again", url=address.group(0).rstrip(".,)"))
    if "not running" in plain or "logged out" in plain or "needslogin" in plain or "stopped" in plain:
        return FunnelError("Tailscale is not running or not signed in on the server", reason="not_running", fix="Start Tailscale on the server and sign in")
    if code is None:
        return FunnelError("Tailscale did not finish", reason="timeout", fix="Try again in a moment")
    return FunnelError(_first_line(text) or "Tailscale would not publish the page", reason="failed", fix="Try again, and if it keeps failing run `tailscale funnel status` on the server")

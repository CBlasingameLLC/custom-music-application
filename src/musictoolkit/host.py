"""What the computer the server runs on says about itself: how long it has been up, how busy it is, how much memory it has, how hot it is, whether a Raspberry Pi is
short of power, how much room each library drive has (and whether it has fallen back to read-only) and what its trash holds, and whether Tailscale is well.

It is what a person would otherwise ask for in a terminal (`uptime`, `free`, `vcgencmd get_throttled`, `df`, `tailscale status`). Everything is read from /proc and /sys (and
one command on a Raspberry Pi) in small pieces that can each be missing: a piece that cannot be read is left out, never guessed, so the same code answers on a Pi, on another
Linux computer and, with less, on Windows. Nothing here is secret, and nothing here is the name of the computer or of the account the server runs as."""

from __future__ import annotations

import logging
import os
import platform
import re
import shutil
import subprocess
from collections.abc import Callable
from pathlib import Path
from typing import Any

import psutil

logger = logging.getLogger("musictoolkit")

# What `vcgencmd get_throttled` says, bit by bit (the Raspberry Pi firmware's own list): what is so now, and what has been so since the Pi started.
NOW = {0: "under-voltage", 1: "the processor held at a lower speed", 2: "throttled", 3: "at its soft temperature limit"}
SINCE_BOOT = {16: "under-voltage", 17: "the processor held at a lower speed", 18: "throttled", 19: "at its soft temperature limit"}
TRASH_LOOK = 50_000  # files looked at in a trash before the answer is "at least this much"
HEALTH_SHOWN = 5  # what Tailscale warns of, as many as are told


def _read(path: Path) -> str | None:
    try:
        return path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None


def _model(root: Path) -> str | None:
    text = _read(root / "proc" / "device-tree" / "model")
    return (text or "").strip("\x00\n\r\t ") or None


def _os_name(root: Path) -> str | None:
    found = re.search(r'^PRETTY_NAME=(?:"([^"]*)"|(\S*))\s*$', _read(root / "etc" / "os-release") or "", re.MULTILINE)
    return ((found.group(1) or found.group(2)) if found else "") or None


def _uptime(root: Path) -> float | None:
    try:
        return float((_read(root / "proc" / "uptime") or "").split()[0])
    except (IndexError, ValueError):
        return None


def _load(root: Path) -> list[float] | None:
    try:
        values = [float(part) for part in (_read(root / "proc" / "loadavg") or "").split()[:3]]
    except ValueError:
        return None
    return values if len(values) == 3 else None


def _memory(root: Path) -> dict[str, int] | None:
    """Bytes of memory and of swap: what there is, and what is free to use (a Linux computer keeps what it has read in memory, and gives it up when it is wanted: that is *available*)."""
    kilobytes = {name: int(number) for name, number in re.findall(r"^(\w+):\s+(\d+)\s*kB", _read(root / "proc" / "meminfo") or "", re.MULTILINE)}
    if "MemTotal" not in kilobytes or "MemAvailable" not in kilobytes:
        return None
    return {
        "total": kilobytes["MemTotal"] * 1024, "available": kilobytes["MemAvailable"] * 1024,
        "swap_total": kilobytes.get("SwapTotal", 0) * 1024, "swap_free": kilobytes.get("SwapFree", 0) * 1024,
    }


def _temperature(root: Path) -> float | None:
    try:
        return round(int((_read(root / "sys" / "class" / "thermal" / "thermal_zone0" / "temp") or "").strip()) / 1000, 1)
    except ValueError:
        return None


def power(run: Callable[..., Any] | None = None, which: Callable[[str], str | None] = shutil.which) -> dict[str, Any] | None:
    """The Raspberry Pi's own account of its power supply and temperature (`vcgencmd get_throttled`): what is so now and what has been so since it started. None where there
    is no such program (not a Pi). If it is there and cannot be asked, `unavailable` says why, and `video` is True when the cause is that the account the server runs as may not
    open the Pi's firmware (it has to be in the group `video`)."""
    program = which("vcgencmd")
    if not program:
        return None
    try:
        done = (run or subprocess.run)([program, "get_throttled"], capture_output=True, text=True, timeout=5, check=False)
    except subprocess.TimeoutExpired:
        return {"unavailable": "vcgencmd did not answer within 5 seconds", "video": False}
    except OSError as error:
        return {"unavailable": f"vcgencmd could not be run ({error.strerror or error})", "video": False}
    said = f"{done.stdout or ''}\n{done.stderr or ''}".strip()
    found = re.search(r"throttled=0x([0-9a-fA-F]+)", done.stdout or "")
    if done.returncode != 0 or not found:
        first = next((line.strip() for line in said.splitlines() if line.strip()), "vcgencmd gave no answer")
        return {"unavailable": first, "video": bool(re.search(r"vcio|vchiq|permission denied|can't open|cannot open", said, re.IGNORECASE))}
    raw = int(found.group(1), 16)
    return {
        "raw": f"0x{raw:x}", "now": [words for bit, words in sorted(NOW.items()) if raw >> bit & 1],
        "since_boot": [words for bit, words in sorted(SINCE_BOOT.items()) if raw >> bit & 1],
    }


def read(root: Path | None = None, *, power_of: Callable[[], dict[str, Any] | None] = power) -> dict[str, Any]:
    """The computer itself. `root` is where /proc, /sys and /etc are (the file system's own root; a test puts a made-up one there), and `power_of` asks the Raspberry Pi about its
    power. Only what could be read is in it."""
    where = Path(root) if root is not None else Path(os.sep)
    out: dict[str, Any] = {"cpus": os.cpu_count(), "kernel": platform.release() or None, "system": platform.system() or None}
    for key, value in (
        ("model", _model(where)), ("os", _os_name(where)), ("uptime", _uptime(where)), ("load", _load(where)),
        ("memory", _memory(where)), ("temperature", _temperature(where)), ("power", power_of()),
    ):
        if value is not None:
            out[key] = value
    return out


# ------------------------------------------------------------------------------------------------------------------ the drives


def _inside(path: str, mount: str) -> bool:
    a, b = os.path.normcase(os.path.abspath(path)), os.path.normcase(os.path.abspath(mount))
    return a == b or a.startswith(b.rstrip(os.sep) + os.sep)


def trash(mount: str) -> dict[str, Any] | None:
    """What the Linux trash on this drive holds (`.Trash-<number>` at the top of it, one for each account that has put something there): the room it takes until somebody empties
    it. None when there is none. A very large trash is not counted to the end: `partial` says the figure is at least that."""
    try:
        folders = sorted(entry.path for entry in os.scandir(mount) if entry.name.startswith(".Trash-") and entry.is_dir(follow_symlinks=False))
    except OSError:
        return None
    if not folders:
        return None
    size = files = looked = 0
    partial = False
    pending = [os.path.join(folder, "files") for folder in folders]
    while pending and not partial:
        try:
            entries = list(os.scandir(pending.pop()))
        except OSError:
            continue
        for entry in entries:
            looked += 1
            if looked > TRASH_LOOK:
                partial = True
                break
            try:
                if entry.is_dir(follow_symlinks=False):
                    pending.append(entry.path)
                else:
                    size += entry.stat(follow_symlinks=False).st_size
                    files += 1
            except OSError:
                continue
    return {"folders": [os.path.basename(folder) for folder in folders], "bytes": size, "files": files, "partial": partial}


def storage(roots: list[str], *, partitions: Callable[..., Any] | None = None, usage: Callable[[str], Any] = shutil.disk_usage) -> list[dict[str, Any]]:
    """For each library folder: the drive it is on (its mount point, device and file system), how much room it has, whether it is mounted read-only (a drive that has hit an error
    is put back that way, and then nothing can be written to it), and what its trash holds. A folder whose drive is not there says so and no more."""
    try:
        known = sorted((partitions or psutil.disk_partitions)(all=True), key=lambda p: len(p.mountpoint), reverse=True)
    except Exception as error:  # noqa: BLE001 - psutil reads /proc/self/mounts and the like: a failure there must not spoil the rest
        logger.info("The drives could not be listed: %s", error)
        known = []
    out = []
    for path in roots:
        item: dict[str, Any] = {"path": path, "available": os.path.isdir(path)}
        out.append(item)
        if not item["available"]:
            continue
        try:
            space = usage(path)
            item["total"], item["free"] = space.total, space.free
        except OSError:
            pass
        part = next((p for p in known if _inside(path, p.mountpoint)), None)
        if part is not None:
            item.update(mount=part.mountpoint, device=part.device, fs=part.fstype, read_only="ro" in str(part.opts).split(","))
            left = trash(part.mountpoint)
            if left is not None:
                item["trash"] = left
    return out


# ------------------------------------------------------------------------------------------------------------------ Tailscale


def tailscale(client: Any | None = None) -> dict[str, Any] | None:
    """Whether Tailscale is running and online, what it warns of, and how many of the other devices on the tailnet are online. None where it is not installed. Not the name of the
    computer on the tailnet: this goes in a report that is pasted into messages."""
    from musictoolkit.jam.funnel import FunnelError, Tailscale  # noqa: PLC0415 - only needed here

    client = client or Tailscale()
    if client.installed() is None:
        return None
    try:
        status = client.status()
    except FunnelError as error:
        return {"error": error.message, "fix": error.fix}
    me = status.get("Self") if isinstance(status.get("Self"), dict) else {}
    peers = [peer for peer in (status.get("Peer") or {}).values() if isinstance(peer, dict)]
    health = [str(line) for line in (status.get("Health") or [])]
    return {
        "state": status.get("BackendState") or None, "online": bool(me.get("Online")), "health": health[:HEALTH_SHOWN], "health_total": len(health),
        "peers": len(peers), "peers_online": sum(1 for peer in peers if peer.get("Online")), "version": str(status.get("Version") or "").split("-")[0] or None,
    }

"""What the computer the server runs on says about itself (host.py): read from made-up /proc and /sys, and from stand-ins for the Pi's program and for Tailscale."""

from __future__ import annotations

import json
import os
import subprocess
from collections import namedtuple
from pathlib import Path
from types import SimpleNamespace

import pytest

from musictoolkit import emptytrash, host
from musictoolkit.jam.funnel import FunnelError

Partition = namedtuple("Partition", "device mountpoint fstype opts")


def put(root: Path, name: str, text: str | bytes) -> None:
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(text if isinstance(text, bytes) else text.encode("utf-8"))


@pytest.fixture
def pi(tmp_path: Path) -> Path:
    """The files of a Raspberry Pi 5 that has been up for a day: what /proc and /sys and /etc hold, as they are written there."""
    root = tmp_path / "root"
    put(root, "proc/device-tree/model", b"Raspberry Pi 5 Model B Rev 1.0\x00")
    put(root, "etc/os-release", 'PRETTY_NAME="Debian GNU/Linux 12 (bookworm)"\nNAME="Debian GNU/Linux"\nVERSION_ID="12"\n')
    put(root, "proc/uptime", "93784.51 358441.45\n")
    put(root, "proc/loadavg", "0.15 0.20 0.18 1/345 12345\n")
    put(root, "proc/meminfo", "MemTotal:        8049916 kB\nMemFree:          412300 kB\nMemAvailable:    6912340 kB\nBuffers:          201112 kB\nSwapTotal:       2097136 kB\nSwapFree:        2097100 kB\n")
    put(root, "sys/class/thermal/thermal_zone0/temp", "51234\n")
    return root


def nothing() -> None:
    return None


# ------------------------------------------------------------------------------------------------------------------ the computer


def test_a_raspberry_pi_is_read_from_its_files(pi: Path) -> None:
    got = host.read(pi, power_of=nothing)

    assert got["model"] == "Raspberry Pi 5 Model B Rev 1.0" and got["os"] == "Debian GNU/Linux 12 (bookworm)"
    assert got["uptime"] == 93784.51 and got["load"] == [0.15, 0.2, 0.18] and got["temperature"] == 51.2
    assert got["memory"] == {"total": 8049916 * 1024, "available": 6912340 * 1024, "swap_total": 2097136 * 1024, "swap_free": 2097100 * 1024}
    assert got["cpus"] == os.cpu_count() and "power" not in got and set(got) == {"cpus", "kernel", "system", "model", "os", "uptime", "load", "memory", "temperature"}


def test_what_cannot_be_read_is_left_out_and_not_guessed(tmp_path: Path) -> None:
    got = host.read(tmp_path, power_of=nothing)  # (nothing there: a computer that has no /proc, Windows for one)

    assert set(got) == {"cpus", "kernel", "system"}


@pytest.mark.parametrize("name", ["proc/uptime", "proc/loadavg", "sys/class/thermal/thermal_zone0/temp", "proc/meminfo"])
def test_a_file_of_numbers_with_nonsense_in_it_is_left_out_too(pi: Path, name: str) -> None:
    put(pi, name, "not what this file holds")
    whole = host.read(pi, power_of=nothing)
    put(pi, name, "")
    empty = host.read(pi, power_of=nothing)

    for got in (whole, empty):
        assert len(got) == 8 and all(key in got for key in ("cpus", "kernel", "system"))  # (one of the six pieces is missing, and the rest are there)


def test_a_model_that_is_nothing_and_a_system_that_has_no_name_are_left_out(pi: Path) -> None:
    put(pi, "proc/device-tree/model", b"\x00")
    put(pi, "etc/os-release", "NAME=Alpine\nVERSION_ID=3\n")  # (no PRETTY_NAME)

    got = host.read(pi, power_of=nothing)

    assert "model" not in got and "os" not in got and got["uptime"] == 93784.51


def test_a_load_that_is_not_three_numbers_is_left_out_and_memory_needs_what_is_available(pi: Path) -> None:
    put(pi, "proc/loadavg", "0.15 0.20\n")
    put(pi, "proc/meminfo", "MemTotal: 100 kB\nMemFree: 50 kB\n")  # (an old kernel, with no MemAvailable: not made up from MemFree)
    got = host.read(pi, power_of=nothing)
    assert "load" not in got and "memory" not in got


def test_the_name_of_the_system_may_be_written_without_quotes_and_swap_may_be_missing(pi: Path) -> None:
    put(pi, "etc/os-release", "NAME=Alpine\nPRETTY_NAME=Alpine\n")
    put(pi, "proc/meminfo", "MemTotal: 100 kB\nMemAvailable: 40 kB\n")
    got = host.read(pi, power_of=nothing)
    assert got["os"] == "Alpine" and got["memory"] == {"total": 102400, "available": 40960, "swap_total": 0, "swap_free": 0}


def test_what_the_pi_says_of_its_power_is_put_in_with_the_rest(pi: Path) -> None:
    assert host.read(pi, power_of=lambda: {"raw": "0x0", "now": [], "since_boot": []})["power"] == {"raw": "0x0", "now": [], "since_boot": []}


# ------------------------------------------------------------------------------------------------------------------ the Pi's power


def vcgencmd(out: str = "", err: str = "", code: int = 0):
    """A stand-in for the program: what it was run as, and what it says."""
    asked: list[list[str]] = []

    def run(command, **kwargs):
        asked.append(command)
        return subprocess.CompletedProcess(command, code, stdout=out, stderr=err)

    run.asked = asked  # type: ignore[attr-defined]
    return run


def found(path: str | None = "/usr/bin/vcgencmd"):
    return lambda name: path if name == "vcgencmd" else None


def test_a_pi_that_has_had_trouble_with_its_power_says_so_with_what_is_so_now_and_what_has_been(pi: Path) -> None:
    run = vcgencmd("throttled=0x50005\n")

    got = host.power(run, found())

    assert got == {"raw": "0x50005", "now": ["under-voltage", "throttled"], "since_boot": ["under-voltage", "throttled"]}
    assert run.asked == [["/usr/bin/vcgencmd", "get_throttled"]]


def test_each_bit_of_the_answer_has_its_own_words() -> None:
    bits = {0: ("now", "under-voltage"), 1: ("now", "the processor held at a lower speed"), 2: ("now", "throttled"), 3: ("now", "at its soft temperature limit"),
            16: ("since_boot", "under-voltage"), 17: ("since_boot", "the processor held at a lower speed"), 18: ("since_boot", "throttled"), 19: ("since_boot", "at its soft temperature limit")}
    for bit, (when, words) in bits.items():
        got = host.power(vcgencmd(f"throttled=0x{1 << bit:x}\n"), found())
        assert got["raw"] == f"0x{1 << bit:x}" and got[when] == [words] and got["since_boot" if when == "now" else "now"] == []
    assert host.power(vcgencmd("throttled=0x0\n"), found()) == {"raw": "0x0", "now": [], "since_boot": []}
    assert host.power(vcgencmd("throttled=0x20000\n"), found())["now"] == [] and host.power(vcgencmd("throttled=0xf000a\n"), found())["now"] == ["the processor held at a lower speed", "at its soft temperature limit"]


def test_where_there_is_no_such_program_there_is_nothing_to_say() -> None:
    assert host.power(vcgencmd("throttled=0x0\n"), found(None)) is None


def test_a_pi_that_cannot_be_asked_says_why_and_says_when_the_cause_is_the_group() -> None:
    denied = host.power(vcgencmd("", "Can't open device file '/dev/vcio': Permission denied\nFailed to open vcio\n", 1), found())
    assert denied == {"unavailable": "Can't open device file '/dev/vcio': Permission denied", "video": True}
    odd = host.power(vcgencmd("", "something else is wrong\n", 1), found())
    assert odd == {"unavailable": "something else is wrong", "video": False}
    silent = host.power(vcgencmd("", "", 0), found())
    assert silent == {"unavailable": "vcgencmd gave no answer", "video": False}

    def late(command, **kwargs):
        raise subprocess.TimeoutExpired(command, 5)

    def gone(command, **kwargs):
        raise PermissionError(13, "Permission denied")

    assert host.power(late, found()) == {"unavailable": "vcgencmd did not answer within 5 seconds", "video": False}
    assert host.power(gone, found()) == {"unavailable": "vcgencmd could not be run (Permission denied)", "video": False}


# ------------------------------------------------------------------------------------------------------------------ the drives


def test_the_trash_of_a_drive_is_counted_for_every_account_that_has_one(tmp_path: Path) -> None:
    mount = tmp_path / "music"
    put(mount, ".Trash-1001/files/Album.zip", b"z" * 100)
    put(mount, ".Trash-1001/files/Album/01.flac", b"f" * 200)
    put(mount, ".Trash-1001/info/Album.zip.trashinfo", "[Trash Info]")  # (the record of where it came from: not what takes the room)
    put(mount, ".Trash-1002/files/x", b"x" * 5)
    put(mount, ".Trashes/files/y", b"y" * 7)  # (a Mac's, and not this kind of trash)
    put(mount, "library/Artist/song.flac", b"s" * 999)  # (the music is not in it)

    got = host.trash(str(mount))

    assert got == {"folders": [".Trash-1001", ".Trash-1002"], "bytes": 305, "files": 3, "partial": False}


def test_only_a_folder_called_trash_and_a_number_is_a_trash_and_what_is_told_is_what_emptying_takes(tmp_path: Path) -> None:
    mount = tmp_path / "music"
    put(mount, ".Trash-1001/files/Album.zip", b"z" * 10)
    for name in (".Trash-abc", ".Trash-", ".Trash-1001x", "Trash-1001", ".Trash", "x.Trash-1001"):
        put(mount, f"{name}/files/x", b"x" * 7)  # (they only look like one: they are not counted, and emptying does not touch them)

    got = host.trash(str(mount))

    assert got == {"folders": [".Trash-1001"], "bytes": 10, "files": 1, "partial": False}
    assert [os.path.basename(path) for path in emptytrash.folders(str(mount))] == got["folders"]


def test_a_drive_with_no_trash_and_a_drive_that_cannot_be_read_have_none(tmp_path: Path) -> None:
    (tmp_path / "plain").mkdir()
    assert host.trash(str(tmp_path / "plain")) is None and host.trash(str(tmp_path / "not there")) is None
    (tmp_path / "file").write_text("x")
    (tmp_path / "plain" / ".Trash-1000").write_text("a file, not a folder")
    assert host.trash(str(tmp_path / "plain")) is None


def test_a_trash_that_is_too_big_to_count_is_said_to_be_at_least_what_was_counted(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    for n in range(6):
        put(tmp_path, f".Trash-1000/files/{n}.flac", b"x" * 10)
    monkeypatch.setattr(host, "TRASH_LOOK", 4)

    got = host.trash(str(tmp_path))

    assert got["partial"] is True and 0 < got["bytes"] <= 40 and got["files"] == got["bytes"] // 10


def test_a_trash_with_exactly_as_many_files_as_are_looked_at_is_counted_whole(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    for n in range(4):
        put(tmp_path, f".Trash-1000/files/{n}.flac", b"x" * 10)
    monkeypatch.setattr(host, "TRASH_LOOK", 4)

    assert host.trash(str(tmp_path)) == {"folders": [".Trash-1000"], "bytes": 40, "files": 4, "partial": False}


def drives(tmp_path: Path):
    """A Pi with its system on one drive and the music on another, and a third that is mounted read-only; where the library folders are."""
    music, system, broken = tmp_path / "srv" / "music", tmp_path / "srv", tmp_path / "srv" / "broken"
    for folder in (music / "library", broken / "library"):
        folder.mkdir(parents=True)
    put(music, ".Trash-1001/files/Old.zip", b"z" * 4000)
    parts = [
        Partition("/dev/mmcblk0p2", str(tmp_path), "ext4", "rw,noatime"), Partition("/dev/sda1", str(music), "ext4", "rw,noatime,errors=remount-ro"),
        Partition("/dev/sdb1", str(broken), "ext4", "ro,relatime"), Partition("proc", "/proc", "proc", "rw,nosuid"), Partition("/dev/mmcblk0p1", str(system), "vfat", "rw"),
    ]
    usage = lambda path: SimpleNamespace(total=1_800_000_000_000, free=1_700_000_000_000, used=100_000_000_000)  # noqa: E731
    return music, broken, parts, usage


def test_each_library_folder_says_which_drive_it_is_on_and_how_much_room_that_has(tmp_path: Path) -> None:
    music, broken, parts, usage = drives(tmp_path)

    got = host.storage([str(music / "library"), str(broken / "library")], partitions=lambda all: parts, usage=usage)

    assert got[0] == {
        "path": str(music / "library"), "available": True, "total": 1_800_000_000_000, "free": 1_700_000_000_000,
        "mount": str(music), "device": "/dev/sda1", "fs": "ext4", "read_only": False,
        "trash": {"folders": [".Trash-1001"], "bytes": 4000, "files": 1, "partial": False},
    }
    assert got[0]["read_only"] is False  # (errors=remount-ro is what the drive does if it hits an error: it is not read-only until it has)
    assert got[1]["mount"] == str(broken) and got[1]["read_only"] is True and got[1]["fs"] == "ext4" and "trash" not in got[1]  # (the nearest mount, not the one that comes first)


def test_a_folder_whose_drive_is_not_there_says_so_and_no_more(tmp_path: Path) -> None:
    music, _broken, parts, usage = drives(tmp_path)

    got = host.storage([str(tmp_path / "unplugged" / "library"), str(music / "library")], partitions=lambda all: parts, usage=usage)

    assert got[0] == {"path": str(tmp_path / "unplugged" / "library"), "available": False} and got[1]["available"] is True


def test_drives_that_cannot_be_listed_or_measured_do_not_spoil_the_rest(tmp_path: Path) -> None:
    music, _broken, _parts, _usage = drives(tmp_path)

    def cannot_list(all):
        raise PermissionError(13, "Permission denied")

    def cannot_measure(path):
        raise OSError(5, "Input/output error")

    got = host.storage([str(music / "library")], partitions=cannot_list, usage=cannot_measure)

    assert got == [{"path": str(music / "library"), "available": True}]


def test_a_folder_is_on_the_drive_whose_mount_point_it_is_inside_and_not_one_that_only_starts_the_same(tmp_path: Path) -> None:
    (tmp_path / "music2" / "library").mkdir(parents=True)  # (on the system drive: nothing is mounted at music2, but a drive is mounted at music)
    parts = [Partition("/dev/system", str(tmp_path), "ext4", "rw"), Partition("/dev/usb", str(tmp_path / "music"), "ext4", "rw")]

    got = host.storage([str(tmp_path / "music2" / "library")], partitions=lambda all: parts, usage=lambda path: SimpleNamespace(total=2, free=1))

    assert got[0]["device"] == "/dev/system" and got[0]["mount"] == str(tmp_path)  # (…/music is not …/music2)


# ------------------------------------------------------------------------------------------------------------------ Tailscale


class Tailnet:
    """A stand-in for the `tailscale` command: it is there, and says what it is given."""

    def __init__(self, status=None, error=None, installed: str | None = "/usr/bin/tailscale") -> None:
        self._status, self._error, self._installed = status, error, installed

    def installed(self):
        return self._installed

    def status(self):
        if self._error:
            raise self._error
        return self._status


STATUS = {
    "Version": "1.80.2-t5c3e2f9a4-g1b2c3d", "BackendState": "Running",
    "Self": {"Online": True, "DNSName": "musicpi.tail1234.ts.net.", "HostName": "musicpi"},
    "Health": [f"warning number {n}" for n in range(7)],
    "Peer": {"nodekey:a": {"Online": True, "HostName": "phone"}, "nodekey:b": {"Online": False}, "nodekey:c": {"Online": True}, "nodekey:d": "not a peer"},
}


def test_tailscale_is_said_to_be_running_online_with_its_warnings_and_how_many_devices_are_there() -> None:
    got = host.tailscale(Tailnet(STATUS))

    assert got == {
        "state": "Running", "online": True, "health": ["warning number 0", "warning number 1", "warning number 2", "warning number 3", "warning number 4"], "health_total": 7,
        "peers": 3, "peers_online": 2, "version": "1.80.2",
    }
    assert "tail1234" not in json.dumps(got) and "musicpi" not in json.dumps(got) and "phone" not in json.dumps(got)  # (a report is pasted into messages)


def test_a_tailscale_that_is_off_or_signed_out_says_what_it_is() -> None:
    got = host.tailscale(Tailnet({"BackendState": "NeedsLogin", "Self": {"Online": False}}))

    assert got == {"state": "NeedsLogin", "online": False, "health": [], "health_total": 0, "peers": 0, "peers_online": 0, "version": None}
    assert host.tailscale(Tailnet({}))["online"] is False


def test_where_tailscale_is_not_installed_there_is_nothing_to_say_and_where_it_does_not_answer_it_says_why() -> None:
    assert host.tailscale(Tailnet(installed=None)) is None
    error = FunnelError("Tailscale is not running", reason="not_running", fix="Start Tailscale on the server and sign in")
    assert host.tailscale(Tailnet(error=error)) == {"error": "Tailscale is not running", "fix": "Start Tailscale on the server and sign in"}

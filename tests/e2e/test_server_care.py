"""Settings, Diagnostics says what the computer the server runs on says about itself: a Raspberry Pi's model, how long it has been up, its power supply, the file system of the
music drive and what the trash on it holds, and Tailscale (the readings are stand-ins: the reader of the real files is tested in tests/test_host.py)."""

from __future__ import annotations

import pytest
from playwright.sync_api import expect

from musictoolkit import host
from tests.e2e.conftest import add_library

expect.set_options(timeout=15_000)

KB = 1024
PI = {
    "cpus": 4, "kernel": "6.6.31+rpt-rpi-2712", "system": "Linux", "model": "Raspberry Pi 5 Model B Rev 1.0", "os": "Debian GNU/Linux 12 (bookworm)", "uptime": 93784.5, "load": [0.15, 0.2, 0.18],
    "memory": {"total": 8049916 * KB, "available": 6912340 * KB, "swap_total": 2097136 * KB, "swap_free": 2097100 * KB}, "temperature": 51.2,
    "power": {"raw": "0x0", "now": [], "since_boot": []},
}
TAILSCALE = {"state": "Running", "online": True, "health": [], "health_total": 0, "peers": 3, "peers_online": 2, "version": "1.80.2"}


@pytest.fixture
def well(monkeypatch: pytest.MonkeyPatch):
    """A server on a Raspberry Pi that is well, with its music on an ext4 drive that has a trash with a zip in it."""
    monkeypatch.setattr(host, "read", lambda: PI)
    monkeypatch.setattr(host, "tailscale", lambda: TAILSCALE)
    monkeypatch.setattr(host, "storage", lambda roots: [{
        "path": roots[0], "available": True, "total": 1_800_000_000_000, "free": 1_700_000_000_000, "mount": "/srv/music", "device": "/dev/sda1", "fs": "ext4", "read_only": False,
        "trash": {"folders": [".Trash-1001"], "bytes": 3_200_000_000, "files": 40, "partial": False},
    }])


class Rows:
    """The list of what Diagnostics found: a row is found by its label, exactly (the words "This computer" are in the row of the connection too)."""

    def __init__(self, page) -> None:
        self.page = page
        self.list = page.get_by_role("list", name="Diagnostics results")

    def __call__(self, label: str, state: str = ""):
        return self.list.locator(f".diag{state}").filter(has=self.page.get_by_text(label, exact=True))


def run_diagnostics(page) -> Rows:
    page.evaluate("location.hash = '#/settings'")
    page.get_by_role("button", name="Run diagnostics").click()
    return Rows(page)


def test_diagnostics_say_what_the_pi_is_and_that_it_is_well(page, live, well) -> None:
    add_library(page, live)

    rows = run_diagnostics(page)

    this = rows("This computer")
    expect(this).to_contain_text("Raspberry Pi 5 Model B Rev 1.0 · Debian GNU/Linux 12 (bookworm) · up 1 day 2 h · 4 cores")
    expect(rows("Load and memory")).to_contain_text("load 0.15 0.20 0.18 on 4 cores · memory 1.1 GB in use of 7.7 GB")
    expect(rows("Temperature")).to_contain_text("51.2 °C")
    expect(rows("Power supply", ".ok")).to_contain_text("no under-voltage and no throttling since the Pi started")
    drive = rows("Drive of a music folder")
    expect(drive).to_contain_text("/srv/music · ext4 on /dev/sda1 · the trash holds 3.0 GB in 40 files, and it takes that room until it is emptied")
    expect(rows("Tailscale", ".ok")).to_contain_text("Running · online · 2 of 3 other devices online · version 1.80.2")
    expect(rows.list.locator(".diag.bad")).to_have_count(0)


def test_a_pi_with_a_weak_power_supply_a_read_only_drive_and_tailscale_off_is_flagged_in_each_place(page, live, well, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(host, "read", lambda: {**PI, "temperature": 83.4, "power": {"raw": "0x50005", "now": ["under-voltage", "throttled"], "since_boot": ["under-voltage", "throttled"]}})
    monkeypatch.setattr(host, "storage", lambda roots: [{"path": roots[0], "available": True, "total": 1000, "free": 400, "mount": "/srv/music", "device": "/dev/sda1", "fs": "ext4", "read_only": True}])
    monkeypatch.setattr(host, "tailscale", lambda: {**TAILSCALE, "state": "Stopped", "online": False, "peers": 1, "peers_online": 0})
    add_library(page, live)

    rows = run_diagnostics(page)

    expect(rows("Power supply", ".bad")).to_contain_text("right now: under-voltage, throttled. The Pi is not getting enough power")
    expect(rows("Temperature", ".bad")).to_contain_text("83.4 °C. A Raspberry Pi slows itself down")
    expect(rows("Drive of a music folder", ".bad")).to_contain_text("mounted read-only: nothing can be written to it")
    expect(rows("Tailscale", ".bad")).to_contain_text("Stopped · offline · 0 of 1 other device online")


def test_a_part_that_cannot_be_read_says_so_and_a_computer_without_tailscale_has_no_row_for_it(page, live, monkeypatch: pytest.MonkeyPatch) -> None:
    def broken():
        raise OSError("/proc could not be read")

    monkeypatch.setattr(host, "read", broken)
    monkeypatch.setattr(host, "tailscale", lambda: None)
    add_library(page, live)

    rows = run_diagnostics(page)

    expect(rows("This computer", ".bad")).to_contain_text("OSError: /proc could not be read")
    expect(rows("Library database")).to_be_visible()  # (the rest of the report is there)
    expect(rows("Tailscale")).to_have_count(0)

"""What Settings, Diagnostics says of the computer the server runs on (static/js/hostrows.js, run under node: it has no imports): the rows made from the report's `host`,
`storage` and `tailscale`, one case for each thing they can say."""

from __future__ import annotations

import json
import shutil
import subprocess

import pytest

from musictoolkit.web.app import STATIC_DIR

NODE = shutil.which("node")
pytestmark = pytest.mark.skipif(NODE is None, reason="node is not installed")

HARNESS = r"""
import fs from 'node:fs';
const source = fs.readFileSync(process.argv[2], 'utf8');
const { upFor, computerRows, driveRows, tailscaleRows } = await import('data:text/javascript,' + encodeURIComponent(source));
// the page's own formatters (static/js/lib.js)
const fmt = {
  plural: (n, one, many = one + 's') => `${(n ?? 0).toLocaleString()} ${n === 1 ? one : many}`,
  bytes(n) { if (!n) return '0 B'; const units = ['B', 'KB', 'MB', 'GB', 'TB']; const i = Math.min(units.length - 1, Math.floor(Math.log(n) / Math.log(1024))); return `${(n / 1024 ** i).toFixed(i ? 1 : 0)} ${units[i]}`; },
};
const KB = 1024;
const out = {};

out.up = Object.fromEntries([0, 59, 60, 3599, 3600, 86399, 86400, 93784, 172800 + 5 * 3600].map((s) => [s, upFor(s)]));

const pi = {
  model: 'Raspberry Pi 5 Model B Rev 1.0', os: 'Debian GNU/Linux 12 (bookworm)', uptime: 93784.51, cpus: 4, load: [0.15, 0.2, 0.18],
  memory: { total: 8049916 * KB, available: 6912340 * KB, swap_total: 2097136 * KB, swap_free: 2097100 * KB }, temperature: 51.2,
  power: { raw: '0x0', now: [], since_boot: [] },
};
out.pi = computerRows(pi, fmt);
out.nothing = computerRows({}, fmt);
out.only_cores = computerRows({ cpus: 4, kernel: '10.0', system: 'Windows' }, fmt);
out.busy = computerRows({ ...pi, load: [9.5, 8, 7], memory: { total: 1000, available: 50, swap_total: 0, swap_free: 0 } }, fmt)[1];
out.not_busy_exactly = computerRows({ ...pi, load: [8, 8, 8], memory: { total: 1000, available: 100, swap_total: 0, swap_free: 0 } }, fmt)[1];
out.no_load_no_cores = computerRows({ load: [9, 9, 9] }, fmt);
out.temps = Object.fromEntries([69.9, 70, 79.9, 80, 83.44].map((t) => [t, computerRows({ temperature: t }, fmt)[0]]));
const power = (p) => computerRows({ power: p }, fmt)[0];
out.power_now = power({ raw: '0x50005', now: ['under-voltage', 'throttled'], since_boot: ['under-voltage', 'throttled'] });
out.power_now_hot = power({ raw: '0x8', now: ['at its soft temperature limit'], since_boot: ['at its soft temperature limit'] });
out.power_past_weak = power({ raw: '0x10000', now: [], since_boot: ['under-voltage'] });
out.power_past_throttled = power({ raw: '0x40000', now: [], since_boot: ['throttled'] });
out.power_unavailable_video = power({ unavailable: "Can't open device file '/dev/vcio': Permission denied", video: true });
out.power_unavailable = power({ unavailable: 'vcgencmd did not answer within 5 seconds', video: false });

const drive = { path: '/srv/music/library', available: true, total: 1.8e12, free: 1.7e12, mount: '/srv/music', device: '/dev/sda1', fs: 'ext4', read_only: false };
out.drive = driveRows([drive], fmt);
out.drive_gone = driveRows([{ path: '/srv/music/library', available: false }, { path: '/x', available: true, total: 1, free: 1 }], fmt);
out.drive_ro = driveRows([{ ...drive, read_only: true }], fmt)[0];
out.drive_full = driveRows([{ ...drive, total: 1000, free: 49 }], fmt)[0];
out.drive_nearly_full = driveRows([{ ...drive, total: 1000, free: 50 }], fmt)[0];
out.drive_trash = driveRows([{ ...drive, trash: { folders: ['.Trash-1001'], bytes: 4000, files: 1, partial: false } }], fmt)[0];
out.drive_trash_partial = driveRows([{ ...drive, trash: { folders: ['.Trash-1001'], bytes: 5e9, files: 50000, partial: true } }], fmt)[0];
out.drive_trash_empty = driveRows([{ ...drive, trash: { folders: ['.Trash-1001'], bytes: 0, files: 0, partial: false } }], fmt)[0];

const ts = { state: 'Running', online: true, health: [], health_total: 0, peers: 3, peers_online: 2, version: '1.80.2' };
out.ts = tailscaleRows(ts);
out.ts_warned = tailscaleRows({ ...ts, health: ['Tailnet Lock: a'], health_total: 1 })[0];
out.ts_warned_many = tailscaleRows({ ...ts, health: ['a', 'b'], health_total: 7 })[0];
out.ts_stopped = tailscaleRows({ state: 'Stopped', online: false, health: [], health_total: 0, peers: 1, peers_online: 0, version: null })[0];
out.ts_running_offline = tailscaleRows({ ...ts, online: false })[0];
out.ts_no_state = tailscaleRows({ state: null, online: false, health: [], health_total: 0, peers: 0, peers_online: 0, version: null })[0];
out.ts_error = tailscaleRows({ error: 'Tailscale is not running', fix: 'Start Tailscale on the server and sign in' });
out.ts_error_plain = tailscaleRows({ error: 'OSError: boom' });
console.log(JSON.stringify(out));
"""


@pytest.fixture(scope="module")
def got(tmp_path_factory: pytest.TempPathFactory) -> dict:
    harness = tmp_path_factory.mktemp("hostrows") / "harness.mjs"
    harness.write_text(HARNESS, encoding="utf-8")
    done = subprocess.run([NODE, str(harness), str(STATIC_DIR / "js" / "hostrows.js")], capture_output=True, encoding="utf-8", timeout=60, check=False)
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout)


def test_how_long_a_computer_has_been_up_is_said_in_the_largest_two_units(got: dict) -> None:
    assert got["up"] == {"0": "0 s", "59": "59 s", "60": "1 min", "3599": "59 min", "3600": "1 h 0 min", "86399": "23 h 59 min", "86400": "1 day 0 h", "93784": "1 day 2 h", "190800": "2 days 5 h"}


def test_a_pi_that_is_well_is_said_to_be_in_four_rows(got: dict) -> None:
    assert got["pi"] == [
        {"ok": None, "label": "This computer", "detail": "Raspberry Pi 5 Model B Rev 1.0 · Debian GNU/Linux 12 (bookworm) · up 1 day 2 h · 4 cores"},
        {"ok": True, "label": "Load and memory", "detail": "load 0.15 0.20 0.18 on 4 cores · memory 1.1 GB in use of 7.7 GB · swap 36.0 KB in use of 2.0 GB"},
        {"ok": True, "label": "Temperature", "detail": "51.2 °C"},
        {"ok": True, "label": "Power supply", "detail": "no under-voltage and no throttling since the Pi started"},
    ]


def test_a_computer_that_says_nothing_has_no_rows_and_one_that_says_little_has_the_little(got: dict) -> None:
    assert got["nothing"] == []
    assert got["only_cores"] == [{"ok": None, "label": "This computer", "detail": "4 cores"}]
    assert got["no_load_no_cores"] == [{"ok": True, "label": "Load and memory", "detail": "load 9.00 9.00 9.00"}]  # (more than twice the cores is a thing to say only when the cores are known)


def test_a_computer_that_is_busier_than_it_can_be_or_has_almost_no_memory_left_is_not_well(got: dict) -> None:
    assert got["busy"] == {"ok": False, "label": "Load and memory", "detail": "load 9.50 8.00 7.00 on 4 cores (more than it can do at once) · memory 950 B in use of 1000 B (almost all of it)"}
    assert got["not_busy_exactly"]["ok"] is True and "more than it can do" not in got["not_busy_exactly"]["detail"] and "almost all" not in got["not_busy_exactly"]["detail"]  # (twice the cores and a tenth of the memory are the limits)


def test_a_temperature_is_fine_below_seventy_warm_from_seventy_and_too_hot_from_eighty(got: dict) -> None:
    assert got["temps"] == {
        "69.9": {"ok": True, "label": "Temperature", "detail": "69.9 °C"},
        "70": {"ok": None, "label": "Temperature", "detail": "70.0 °C (warm)"},
        "79.9": {"ok": None, "label": "Temperature", "detail": "79.9 °C (warm)"},
        "80": {"ok": False, "label": "Temperature", "detail": "80.0 °C. A Raspberry Pi slows itself down from about 80 °C: give it air, a heat sink or a fan"},
        "83.44": {"ok": False, "label": "Temperature", "detail": "83.4 °C. A Raspberry Pi slows itself down from about 80 °C: give it air, a heat sink or a fan"},
    }


def test_the_power_supply_is_said_to_be_weak_when_it_is_now_and_when_it_has_been(got: dict) -> None:
    assert got["power_now"] == {"ok": False, "label": "Power supply", "detail": "right now: under-voltage, throttled. The Pi is not getting enough power: use the official power supply and a short cable"}
    assert got["power_now_hot"] == {"ok": False, "label": "Power supply", "detail": "right now: at its soft temperature limit"}  # (nothing is said of the supply when the supply is not the matter)
    assert got["power_past_weak"] == {"ok": False, "label": "Power supply", "detail": "fine now, but since it started: under-voltage. A weak power supply can make a drive disconnect"}
    assert got["power_past_throttled"] == {"ok": None, "label": "Power supply", "detail": "fine now, but since it started: throttled"}


def test_a_pi_that_cannot_be_asked_about_its_power_says_why_and_what_to_do_when_it_is_the_group(got: dict) -> None:
    assert got["power_unavailable_video"] == {
        "ok": None, "label": "Power supply",
        "detail": "could not be asked: Can't open device file '/dev/vcio': Permission denied. The account the server runs as has to be in the group “video” (see the Linux guide)",
    }
    assert got["power_unavailable"] == {"ok": None, "label": "Power supply", "detail": "could not be asked: vcgencmd did not answer within 5 seconds"}


def test_the_drive_of_a_music_folder_says_its_file_system_and_where_it_is_mounted(got: dict) -> None:
    assert got["drive"] == [{"ok": True, "label": "Drive of a music folder", "detail": "/srv/music · ext4 on /dev/sda1"}]
    assert got["drive_gone"] == []  # (a folder whose drive is not there is already said to be missing by the row of the music folder; one with no mount is not known)


def test_a_drive_that_has_fallen_back_to_read_only_or_is_nearly_full_is_not_well(got: dict) -> None:
    assert got["drive_ro"]["ok"] is False and "mounted read-only: nothing can be written to it" in got["drive_ro"]["detail"] and "restart the server" in got["drive_ro"]["detail"]
    assert got["drive_full"] == {"ok": False, "label": "Drive of a music folder", "detail": "/srv/music · ext4 on /dev/sda1 · almost full"}
    assert got["drive_nearly_full"]["ok"] is True  # (five in a hundred is the limit)


def test_the_trash_of_a_drive_is_said_to_take_room_until_it_is_emptied_and_only_when_it_holds_something(got: dict) -> None:
    assert got["drive_trash"]["detail"] == "/srv/music · ext4 on /dev/sda1 · the trash holds 3.9 KB in 1 file, and it takes that room until it is emptied" and got["drive_trash"]["ok"] is True
    assert got["drive_trash_partial"]["detail"].endswith("the trash holds 4.7 GB or more in 50,000 files, and it takes that room until it is emptied")
    assert "trash" not in got["drive_trash_empty"]["detail"]


def test_tailscale_is_well_when_it_runs_and_is_online_and_has_no_warning(got: dict) -> None:
    assert got["ts"] == [{"ok": True, "label": "Tailscale", "detail": "Running · online · 2 of 3 other devices online · version 1.80.2"}]
    assert got["ts_warned"] == {"ok": None, "label": "Tailscale", "detail": "Running · online · 2 of 3 other devices online · 1 warning: Tailnet Lock: a · version 1.80.2"}
    assert got["ts_warned_many"]["detail"] == "Running · online · 2 of 3 other devices online · 7 warnings: a; b; … · version 1.80.2"


def test_tailscale_that_is_stopped_or_offline_is_not_well_and_one_that_cannot_be_asked_says_why(got: dict) -> None:
    assert got["ts_stopped"] == {"ok": False, "label": "Tailscale", "detail": "Stopped · offline · 0 of 1 other device online"}
    assert got["ts_running_offline"]["ok"] is False and got["ts_running_offline"]["detail"].startswith("Running · offline")
    assert got["ts_no_state"] == {"ok": False, "label": "Tailscale", "detail": "no state · offline · 0 of 0 other devices online"}
    assert got["ts_error"] == [{"ok": False, "label": "Tailscale", "detail": "Tailscale is not running. Start Tailscale on the server and sign in"}]
    assert got["ts_error_plain"] == [{"ok": False, "label": "Tailscale", "detail": "OSError: boom"}]

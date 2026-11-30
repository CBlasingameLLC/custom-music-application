"""What a device knows about reaching the server (static/js/connection.js, run under node: it has no imports): the time of the last contact that
the page shown when the server cannot be reached reads, how the page reached the server, and the Diagnostics row that says so."""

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
const { noteContact, wayIn, connectionRow } = await import('data:text/javascript,' + encodeURIComponent(source));
const out = {};

// where the page was opened
out.way = Object.fromEntries(['musicpi.tail1234.ts.net', 'MUSICPI.TAIL1234.TS.NET', 'localhost', '127.0.0.1', '[::1]', '192.168.1.20', '[fd7a:115c:a1e0::1]', 'musicpi.local', 'music.example.com', 'musicpi.ts.net.example.com']
  .map((host) => [host, wayIn({ hostname: host })]));

// the time of the last contact
const store = {};
let writes = 0;
let blocked = false;
globalThis.localStorage = { setItem: (key, value) => { if (blocked) throw new Error('blocked'); writes += 1; store[key] = value; } };
const realNow = Date.now;
let clock = 1_000_000;
Date.now = () => clock;
const stored = () => JSON.parse(store['mtk.lastContact']);
noteContact('');                       out.first = { writes, stored: stored() };
clock += 5_000; noteContact('');       out.soon_again = { writes };
clock += 1_000; noteContact('0.20.2'); out.version_learned = { writes, stored: stored() };
clock += 1_000; noteContact('0.20.2'); out.same_version_soon = { writes };
clock += 1_000; noteContact('');       out.no_version_soon = { writes };
clock += 31_000; noteContact('');      out.later = { writes, stored: stored() };
clock += 31_000; blocked = true;
try { noteContact('0.20.2'); out.blocked = 'no error'; } catch (error) { out.blocked = `threw ${error.message}`; }
Date.now = realNow;
out.keys = Object.keys(store);

// the Diagnostics row
const https = { protocol: 'https:', hostname: 'musicpi.tail1234.ts.net' };
const plain = { protocol: 'http:', hostname: '192.168.1.20' };
const here = { protocol: 'http:', hostname: '127.0.0.1' };
const answering = (version = '0.20.2') => async () => ({ ok: true, json: async () => ({ status: 'ok', version }) });
const clockOf = (...steps) => { let t = 0; return () => { const at = t; t += steps.shift() ?? 0; return at; }; };  // (a start, then an end: the answer took `step` ms)
out.row_fast = await connectionRow(https, answering(), clockOf(34));
out.row_slow = await connectionRow(https, answering(), clockOf(2600));
out.row_none = await connectionRow(https, async () => { throw new TypeError('Failed to fetch'); }, clockOf(0));
out.row_refused = await connectionRow(https, async () => ({ ok: false, json: async () => ({}) }), clockOf(0));
out.row_ip = await connectionRow(plain, answering(), clockOf(12));
out.row_here = await connectionRow(here, answering(), clockOf(3));
out.row_no_version = await connectionRow(https, async () => ({ ok: true, json: async () => ({}) }), clockOf(20));

console.log(JSON.stringify(out));
"""


@pytest.fixture(scope="module")
def results(tmp_path_factory: pytest.TempPathFactory) -> dict:
    harness = tmp_path_factory.mktemp("connection") / "harness.mjs"
    harness.write_text(HARNESS, encoding="utf-8")
    done = subprocess.run([NODE, str(harness), str(STATIC_DIR / "js" / "connection.js")], capture_output=True, encoding="utf-8", timeout=60, check=False)  # (utf-8, not the code page: on Windows node's "·" came back as "Â·")
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout)


def test_the_way_in_is_said_in_words_from_the_address(results: dict) -> None:
    assert results["way"] == {
        "musicpi.tail1234.ts.net": "a Tailscale name",
        "MUSICPI.TAIL1234.TS.NET": "a Tailscale name",
        "localhost": "this computer itself",
        "127.0.0.1": "this computer itself",
        "[::1]": "this computer itself",
        "192.168.1.20": "an IP address",
        "[fd7a:115c:a1e0::1]": "an IP address",
        "musicpi.local": "a name on the local network or the internet",
        "music.example.com": "a name on the local network or the internet",
        "musicpi.ts.net.example.com": "a name on the local network or the internet",  # (a look-alike is not a Tailscale name)
    }


def test_the_time_of_the_last_contact_is_written_at_most_every_half_minute(results: dict) -> None:
    assert results["first"] == {"writes": 1, "stored": {"at": 1_000_000, "version": ""}}
    assert results["soon_again"] == {"writes": 1}
    assert results["later"]["writes"] == 3 and results["later"]["stored"]["at"] == 1_000_000 + 5_000 + 1_000 + 1_000 + 1_000 + 31_000


def test_a_version_that_becomes_known_is_written_at_once_and_kept_when_a_later_call_does_not_know_it(results: dict) -> None:
    assert results["version_learned"] == {"writes": 2, "stored": {"at": 1_006_000, "version": "0.20.2"}}
    assert results["same_version_soon"] == {"writes": 2}
    assert results["no_version_soon"] == {"writes": 2}
    assert results["later"]["stored"]["version"] == "0.20.2"


def test_blocked_storage_is_not_an_error_and_only_a_time_and_a_version_are_kept(results: dict) -> None:
    assert results["blocked"] == "no error"
    assert results["keys"] == ["mtk.lastContact"]
    assert set(results["later"]["stored"]) == {"at", "version"}


def test_the_diagnostics_row_says_how_the_page_got_there_and_how_fast_the_server_answered(results: dict) -> None:
    fast = results["row_fast"]
    assert fast["ok"] is True and fast["label"] == "This device and the server"
    assert fast["detail"] == "by a Tailscale name, over https · answered in 34 ms · server 0.20.2"
    assert results["row_here"]["detail"] == "by this computer itself, over http · answered in 3 ms · server 0.20.2"


def test_a_slow_answer_is_not_called_good_and_no_answer_is_called_bad(results: dict) -> None:
    assert results["row_slow"]["ok"] is None and "answered in 2600 ms" in results["row_slow"]["detail"]
    for key in ("row_none", "row_refused"):
        assert results[key]["ok"] is False and "the server did not answer just now" in results[key]["detail"]


def test_a_plain_http_address_that_is_not_this_computer_is_told_an_installed_app_needs_https(results: dict) -> None:
    assert results["row_ip"]["detail"] == "by an IP address, over http · answered in 12 ms · server 0.20.2 · an app on the Home Screen or in the Dock needs the https address"
    assert "needs the https" not in results["row_fast"]["detail"] and "needs the https" not in results["row_here"]["detail"]


def test_the_row_never_holds_the_name_of_the_server_so_a_report_can_be_pasted(results: dict) -> None:
    text = json.dumps([results[k] for k in results if k.startswith("row_")])
    assert "tail1234" not in text and "musicpi" not in text and "192.168" not in text
    assert results["row_no_version"]["detail"] == "by a Tailscale name, over https · answered in 20 ms"

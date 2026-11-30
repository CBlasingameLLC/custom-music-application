"""The page that the service worker shows when the server cannot be reached, and the script in it, run under node against a stand-in for a page
with timers that the test moves by hand.

It looks at the server every few seconds (never while the page is hidden), loads the app as soon as the server answers at all (a refusal and a
sign-in page are the app; a server error is not), never loads it in a loop, and says when this device last reached the server.
"""

from __future__ import annotations

import json
import shutil
import subprocess

import pytest

from musictoolkit.web.app import STATIC_DIR

NODE = shutil.which("node")
pytestmark = pytest.mark.skipif(NODE is None, reason="node is not installed")

HARNESS = r"""
import vm from 'node:vm';
import fs from 'node:fs';

const worker = fs.readFileSync(process.argv[2], 'utf8').replace('__VERSION__', '9.9.9');

/** The page the worker answers with when a page load fails, asked for the way the browser asks. */
async function offlinePage(kind) {
  const handlers = {};
  const scope = { addEventListener: (type, fn) => { handlers[type] = fn; }, skipWaiting() {}, clients: { claim: async () => {} } };
  const waits = kind === 'timeout';
  const sandbox = {
    self: scope, Response, Promise, Error, Headers, URL,
    fetch: waits ? () => new Promise(() => {}) : async () => { throw new TypeError('Failed to fetch'); },
    setTimeout: waits ? (fn) => queueMicrotask(fn) : () => 0,
  };
  vm.createContext(sandbox);
  vm.runInContext(worker, sandbox);
  let given;
  handlers.fetch({ request: { mode: 'navigate', method: 'GET', url: 'https://music.example/' }, respondWith: (value) => { given = value; } });
  return (await given).text();
}

const html = await offlinePage('failed');
const script = html.match(/<script>([\s\S]*?)<\/script>/)[1];
const NOW = 1_700_000_000_000;

/** Start the page's script in a stand-in page. `answers` is what each look at /healthz gets: a status, an Error (the connection failed) or 'hang'. */
function startPage({ answers = [], stored = {}, session = {}, hidden = false, broken = false } = {}) {
  const elements = { auto: { textContent: 'It also tries again by itself every few seconds.' }, last: { textContent: '' } };
  const listeners = {}, timers = [], requests = [], reloads = [];
  const state = { now: NOW, hidden };
  const memory = (initial) => { const data = { ...initial }; return { data, getItem: (key) => (key in data ? data[key] : null), setItem: (key, value) => { data[key] = String(value); } }; };
  const local = memory(stored), kept = memory(session);
  const blocked = { getItem() { throw new Error('blocked'); }, setItem() { throw new Error('blocked'); } };
  const sandbox = {
    document: { get hidden() { return state.hidden; }, getElementById: (id) => elements[id], addEventListener: (type, fn) => { listeners[type] = fn; } },
    location: { reload: () => reloads.push(state.now) },
    localStorage: broken ? blocked : local, sessionStorage: broken ? blocked : kept,
    Date: { now: () => state.now }, JSON, Math, AbortController,
    setTimeout: (fn, ms) => { timers.push({ fn, ms, at: state.now + ms }); return timers.length; },
    clearTimeout: (id) => { if (timers[id - 1]) timers[id - 1].cleared = true; },
    fetch: (url, options) => {
      requests.push({ url, options });
      const next = answers.shift();
      if (next === 'hang') return new Promise((_, reject) => options.signal.addEventListener('abort', () => reject(new Error('aborted'))));
      return next instanceof Error ? Promise.reject(next) : Promise.resolve({ status: next });
    },
  };
  vm.createContext(sandbox);
  vm.runInContext(script, sandbox);
  /** Let the next timer go off (the one that is due first): the wait it was set for, or null when none is left. */
  const step = async () => {
    const due = timers.filter((t) => !t.done && !t.cleared).sort((a, b) => a.at - b.at)[0];
    if (!due) return null;
    due.done = true;
    state.now = Math.max(state.now, due.at);
    due.fn();
    for (let i = 0; i < 5; i += 1) await new Promise((resolve) => setImmediate(resolve));
    return due.ms;
  };
  const pending = () => timers.filter((t) => !t.done && !t.cleared).map((t) => t.ms);
  return { elements, listeners, timers, requests, reloads, local, kept, state, step, pending };
}

const out = { has_script: Boolean(script) };

// the server comes back after two failures: looks at 4, 6 and 8 seconds, then loads the app
{
  const page = startPage({ answers: [new TypeError('Failed to fetch'), new TypeError('Failed to fetch'), 200] });
  const waited = [], reloaded = [];
  for (let i = 0; i < 3; i += 1) { waited.push(await page.step()); reloaded.push(page.reloads.length); }
  out.back = { waited, reloaded, first: page.requests[0].url, cache: page.requests[0].options.cache, credentials: page.requests[0].options.credentials, signal: Boolean(page.requests[0].options.signal), looks: page.requests.length };
}

// a server error is not the server being back; a refusal, a sign-in page and a page that is not found are
{
  const errors = startPage({ answers: [502, 503, 200] });
  const seen = [];
  for (let i = 0; i < 3; i += 1) { await errors.step(); seen.push(errors.reloads.length); }
  out.server_errors = seen;
  out.counts = {};
  for (const status of [200, 204, 401, 403, 404, 499, 500, 502]) {
    const page = startPage({ answers: [status] });
    await page.step();
    out.counts[status] = page.reloads.length;
  }
}

// the waits grow by two seconds each time, up to twenty
{
  const page = startPage({ answers: Array.from({ length: 14 }, () => new TypeError('Failed to fetch')) });
  const waited = [];
  for (let i = 0; i < 14; i += 1) waited.push(await page.step());
  out.waits = waited;
}

// nothing is asked while the page is hidden; back in view, it asks again
{
  const page = startPage({ answers: [200], hidden: true });
  await page.step();
  const hiddenLooks = page.requests.length, hiddenReloads = page.reloads.length, rescheduled = page.pending();
  page.state.hidden = false;
  page.listeners.visibilitychange();
  await page.step();
  out.hidden = { hiddenLooks, hiddenReloads, rescheduled, afterLooks: page.requests.length, afterReloads: page.reloads.length };
}

// a look that gets no answer is given up on after six seconds
{
  const page = startPage({ answers: ['hang', 200] });
  await page.step();
  const asking = { pending: page.pending(), aborted: page.requests[0].options.signal.aborted };
  const gaveUp = await page.step();
  out.hang = { asking, gaveUp, aborted: page.requests[0].options.signal.aborted, reloads: page.reloads.length, next: page.pending() };
}

// the app is not loaded in a loop: three times in a minute, and then it says so
{
  const recent = [NOW - 1000, NOW - 2000, NOW - 3000];
  const looped = startPage({ answers: [200], session: { 'mtk.autoReload': JSON.stringify(recent) } });
  await looped.step();
  const two = startPage({ answers: [200], session: { 'mtk.autoReload': JSON.stringify(recent.slice(0, 2)) } });
  await two.step();
  const old = startPage({ answers: [200], session: { 'mtk.autoReload': JSON.stringify([NOW - 61_000, NOW - 62_000, NOW - 63_000]) } });
  await old.step();
  out.loop = {
    three: { reloads: looped.reloads.length, said: looped.elements.auto.textContent, kept: JSON.parse(looped.kept.data['mtk.autoReload']).length },
    two: { reloads: two.reloads.length, kept: JSON.parse(two.kept.data['mtk.autoReload']).length },
    old: { reloads: old.reloads.length, kept: JSON.parse(old.kept.data['mtk.autoReload']).length },
  };
}

// when this device last reached the server
{
  const said = (at, version) => {
    const stored = at === undefined ? {} : { 'mtk.lastContact': typeof at === 'string' ? at : JSON.stringify({ at, ...(version ? { version } : {}) }) };
    return startPage({ stored }).elements.last.textContent;
  };
  out.last = {
    moment: said(NOW - 30_000, '0.20.1'), minutes: said(NOW - 5 * 60_000, '0.20.1'), one_hour: said(NOW - 90 * 60_000, '0.20.1'), hours: said(NOW - 150 * 60_000, '0.20.1'), days: said(NOW - 3 * 86_400_000, '0.20.1'),
    no_version: said(NOW - 5 * 60_000), future: said(NOW + 3_600_000, '0.20.1'), nothing: said(undefined), garbage: said('{not json'), no_time: said('{"version":"0.20.1"}'),
  };
}

// storage that is blocked costs nothing: it still looks, and still loads the app
{
  const page = startPage({ answers: [200], broken: true });
  const pending = page.pending();
  await page.step();
  out.blocked = { pending, reloads: page.reloads.length, last: page.elements.last.textContent };
}

out.kinds = { failed: html.includes('data-kind="failed"'), timeout: (await offlinePage('timeout')).includes('data-kind="timeout"') };
console.log(JSON.stringify(out));
"""


@pytest.fixture(scope="module")
def results(tmp_path_factory: pytest.TempPathFactory) -> dict:
    harness = tmp_path_factory.mktemp("offline") / "harness.mjs"
    harness.write_text(HARNESS, encoding="utf-8")
    done = subprocess.run([NODE, str(harness), str(STATIC_DIR / "sw.js")], capture_output=True, encoding="utf-8", timeout=60, check=False)  # (utf-8, not the code page: on Windows node's "·" came back as "Â·")
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout)


def test_the_page_has_a_script_and_says_how_it_failed(results: dict) -> None:
    assert results["has_script"] is True
    assert results["kinds"] == {"failed": True, "timeout": True}


def test_it_looks_at_the_server_after_four_seconds_and_a_little_longer_each_time_and_loads_the_app_when_it_answers(results: dict) -> None:
    got = results["back"]
    assert got["waited"] == [4000, 6000, 8000] and got["reloaded"] == [0, 0, 1] and got["looks"] == 3
    assert got["first"] == "/healthz" and got["cache"] == "no-store" and got["credentials"] == "omit" and got["signal"] is True


def test_a_server_error_is_not_the_server_being_back_but_any_other_answer_is(results: dict) -> None:
    assert results["server_errors"] == [0, 0, 1]
    assert results["counts"] == {"200": 1, "204": 1, "401": 1, "403": 1, "404": 1, "499": 1, "500": 0, "502": 0}


def test_the_waits_grow_by_two_seconds_up_to_twenty(results: dict) -> None:
    assert results["waits"] == [4000, 6000, 8000, 10000, 12000, 14000, 16000, 18000, 20000, 20000, 20000, 20000, 20000, 20000]


def test_nothing_is_asked_while_the_page_is_hidden(results: dict) -> None:
    got = results["hidden"]
    assert got["hiddenLooks"] == 0 and got["hiddenReloads"] == 0 and got["rescheduled"] == [6000]
    assert got["afterLooks"] == 1 and got["afterReloads"] == 1


def test_a_look_that_gets_no_answer_is_given_up_on_after_six_seconds_and_the_next_one_is_made(results: dict) -> None:
    got = results["hang"]
    assert got["asking"] == {"pending": [6000], "aborted": False}  # (one look at a time: the next is set only when this one is over)
    assert got["gaveUp"] == 6000 and got["aborted"] is True and got["reloads"] == 0 and got["next"] == [6000]


def test_the_app_is_loaded_this_way_at_most_three_times_in_a_minute(results: dict) -> None:
    got = results["loop"]
    assert got["three"]["reloads"] == 0 and "still cannot load" in got["three"]["said"] and "Try again" in got["three"]["said"] and got["three"]["kept"] == 3
    assert got["two"] == {"reloads": 1, "kept": 3}
    assert got["old"] == {"reloads": 1, "kept": 1}  # (tries from more than a minute ago are forgotten)


def test_it_says_when_this_device_last_reached_the_server(results: dict) -> None:
    got = results["last"]
    assert got["moment"] == "This device last reached the server a moment ago (version 0.20.1)."
    assert got["minutes"] == "This device last reached the server 5 min ago (version 0.20.1)."
    assert got["one_hour"] == "This device last reached the server 1 h ago (version 0.20.1)."  # (rounded down: an hour and a half is not two hours)
    assert got["hours"] == "This device last reached the server 2 h ago (version 0.20.1)."
    assert got["days"] == "This device last reached the server 3 days ago (version 0.20.1)."
    assert got["no_version"] == "This device last reached the server 5 min ago."
    assert got["future"] == "This device last reached the server a moment ago (version 0.20.1)."  # (a clock that was set back: never "-60 min ago")
    assert got["nothing"] == "" and got["garbage"] == "" and got["no_time"] == ""


def test_storage_that_is_blocked_changes_nothing(results: dict) -> None:
    assert results["blocked"] == {"pending": [4000], "reloads": 1, "last": ""}

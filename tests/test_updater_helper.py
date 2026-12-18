"""The updater (packaging/linux/musictoolkit-update): what it accepts, the order it works in, and what it puts back when the new version does not work.

It runs as root, on a request that an account without any power wrote, so what these tests are about is first what it refuses, then that a failed update leaves the server
as it was. The programs it calls (git, pip, systemctl, runuser, the server's own command) and the server it waits for are a stand-in computer here: `Machine`, which keeps
the state that matters (which version is installed, whether the server runs, what the database holds) in real files, so that a test can look at the result and not only at
the calls. The real programs, with a real git repository, a real virtual environment and real pip, were run once by hand (see the pull request) and are not run by the tests.
"""

from __future__ import annotations

import importlib.machinery
import importlib.util
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import threading
import time
from collections.abc import Sequence
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parent.parent / "packaging" / "linux" / "musictoolkit-update"
pytestmark = pytest.mark.skipif(os.name == "nt", reason="the updater is for a Linux server (it is root, systemd, process groups)")


def _load():
    loader = importlib.machinery.SourceFileLoader("musictoolkit_update", str(SCRIPT))
    spec = importlib.util.spec_from_loader(loader.name, loader)
    assert spec is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[loader.name] = module
    loader.exec_module(module)
    return module


upd = _load()
START = 1_700_000_000.0  # the stand-in clock's time at the start


class Machine:
    """The computer that the updater runs on, as far as it asks it anything."""

    def __init__(self, tmp: Path, *, installed: str = "0.22.0", releases: dict[str, str] | None = None) -> None:
        self.tmp = tmp
        self.places = upd.Places(
            data=tmp / "var" / "lib" / "musictoolkit", venv=tmp / "opt" / "musictoolkit" / "venv", status_dir=tmp / "run" / "musictoolkit-update",
            work=tmp / "var" / "cache" / "musictoolkit-update",
            refresh=tuple((name, tmp / "target" / Path(name).name, mode) for name, _, mode in upd.Places().refresh),
        )
        self.releases = releases if releases is not None else {"v0.23.0": "0.23.0", "v0.24.0": "0.24.0"}  # the tags that exist, and the version each says it is
        self.new_files: dict[str, bytes] = {  # what the new release ships of the updater's own files
            "packaging/linux/musictoolkit-update": b"#!/usr/bin/python3\nprint('new')\n", "packaging/linux/musictoolkit-update.service": b"[Service]\n# new\n",
            "packaging/linux/musictoolkit-update.path": b"[Path]\n# new\n",
        }
        self.calls: list[list[str]] = []
        self.at: list[tuple[str, str]] = []  # for each call, the step the status said it was in (what the app would have shown)
        self.said: list[str] = []
        self.fail: set[str] = set()  # the steps that fail: clone, wheel, copy, stop, backup, install, smoke, start, restore, version
        self.output: dict[str, str] = {}  # what a failing step says
        self.health = "normal"  # normal, slow, dead, wrong, flap
        self.slow_for = 3  # the polls that go unanswered when the server is slow
        self.polls = 0
        self.healthz_url = "http://127.0.0.1:4533/healthz"  # where the stand-in server answers
        self.stops = 0  # the stops asked for so far
        self.version_reads = 0  # the times the installed version was asked for
        self.noise = ""  # what a program says before its answer
        self.running = True
        self.time = 0.0
        self.backup_says = True  # `backup now` names the copy it made
        self.free = 50 * 2**30
        for folder in (self.places.data / "backups", self.places.venv / "bin", self.places.venv / "lib", self.tmp / "target"):
            folder.mkdir(parents=True)
        (self.places.venv / "bin" / "python").write_text("python", encoding="utf-8")
        (self.places.venv / "bin" / "mtk").write_text("mtk", encoding="utf-8")
        (self.places.venv / "bin" / "python3").symlink_to("python")
        self.installed(installed)
        (self.places.data / "config.toml").write_text("[server]\nport = 4533\n", encoding="utf-8")
        (self.places.data / "library.db").write_text(f"database of {installed}", encoding="utf-8")
        for name, target, _mode in self.places.refresh:
            target.write_bytes(b"old " + name.encode())

    # --------------------------------------------------------------------------------------------------------------------------- the clock

    def clock(self) -> float:
        return self.time

    def sleep(self, seconds: float) -> None:
        self.time += seconds

    def now(self) -> float:
        return START + self.time

    # --------------------------------------------------------------------------------------------------------------------------- state

    def installed(self, version: str | None = None) -> str:
        marker = self.places.venv / "lib" / "VERSION"
        if version is not None:
            marker.write_text(version, encoding="utf-8")
        return marker.read_text(encoding="utf-8")

    def database(self) -> str:
        return (self.places.data / "library.db").read_text(encoding="utf-8")

    def ask(self, text: bytes | str = "v0.23.0\n", *, age: float = 1.0) -> Path:
        """A request, as the app writes it (and `age` seconds old)."""
        path = self.places.request
        path.write_bytes(text.encode() if isinstance(text, str) else text)
        os.utime(path, (START - age, START - age))
        return path

    def update(self, **more):
        free = more.pop("free", lambda _folder: self.free)
        return upd.Update(self.places, run=self.run, get=self.get, sleep=self.sleep, clock=self.clock, now=self.now, say=self.said.append, free=free, **more)

    def status(self) -> dict:
        return json.loads(self.places.status.read_text(encoding="utf-8"))

    def kinds(self) -> list[str]:
        """The calls, each as a short name (what the call was for)."""
        return [self.kind(call) for call in self.calls]

    def kind(self, argv: Sequence[str]) -> str:
        venv = str(self.places.venv)
        if argv[0] == "git":
            return "clone"
        if argv[0] in ("cp", "journalctl", "systemctl"):
            return argv[0] if argv[0] != "systemctl" else f"systemctl {argv[1]}"
        if argv[0] == "runuser":
            inner = argv[4:]
            return "backup now" if inner[-2:] == ["backup", "now"] else "backup restore" if "restore" in inner else "smoke" if inner[1:2] == ["-c"] else "?"
        if argv[0] == f"{venv}/bin/python":
            return "wheel" if argv[1:4] == ["-m", "pip", "wheel"] else "install" if argv[1:4] == ["-m", "pip", "install"] else "version"
        return "?"

    # --------------------------------------------------------------------------------------------------------------------------- the programs

    def run(self, argv: Sequence[str], timeout: float, env) -> object:  # noqa: ANN001 - what the updater passes
        argv = list(argv)
        self.calls.append(argv)
        try:
            self.at.append((self.kind(argv), self.status().get("step", "")))
        except (OSError, ValueError):
            self.at.append((self.kind(argv), ""))
        kind = self.kind(argv)
        assert kind != "?", f"a program the updater was not expected to run: {argv}"
        return getattr(self, "do_" + kind.replace(" ", "_").replace("-", "_"))(argv)

    def done(self, kind: str, output: str = "") -> object:
        if kind in self.fail:
            return upd.Done(1, self.output.get(kind, f"{kind} failed"))
        return upd.Done(0, output)

    def do_clone(self, argv: list[str]) -> object:
        tag, destination = argv[argv.index("--branch") + 1], Path(argv[-1])
        assert argv[-3:-1] == ["--", upd.REPO] or argv[-2] == self.places.repo, argv
        if "clone" in self.fail or tag not in self.releases:
            return upd.Done(128, f"fatal: Remote branch {tag} not found in upstream origin")
        if destination.exists() and any(destination.iterdir()):  # (what git says of a folder that has something in it)
            return upd.Done(128, f"fatal: destination path '{destination}' already exists and is not an empty directory.")
        (destination / "src" / "musictoolkit").mkdir(parents=True)
        (destination / "src" / "musictoolkit" / "__init__.py").write_text(f'"""x"""\n__version__ = "{self.releases[tag]}"\n', encoding="utf-8")
        (destination / "pyproject.toml").write_text("[project]\n", encoding="utf-8")
        for name, content in self.new_files.items():
            (destination / name).parent.mkdir(parents=True, exist_ok=True)
            (destination / name).write_bytes(content)
        return upd.Done(0, "")

    def do_wheel(self, argv: list[str]) -> object:
        wheels = Path(argv[argv.index("--wheel-dir") + 1])
        source = Path(argv[-1])
        if "wheel" in self.fail:
            return upd.Done(1, self.output.get("wheel", "ERROR: no matching distribution found for soxr"))
        wheels.mkdir(parents=True, exist_ok=True)
        if "wheel-late" in self.fail:  # (pip made what it was asked for, and then a package it did not need failed)
            (wheels / "musictoolkit-0.23.0-py3-none-any.whl").write_bytes(b"wheel")
            return upd.Done(1, "ERROR: a package that is not needed could not be built")
        version = re.search(r'__version__ = "([^"]+)"', (source / "src" / "musictoolkit" / "__init__.py").read_text(encoding="utf-8")).group(1)  # type: ignore[union-attr]
        (wheels / f"musictoolkit-{version}-py3-none-any.whl").write_bytes(b"wheel")
        (wheels / "fastapi-0.1-py3-none-any.whl").write_bytes(b"wheel")
        return upd.Done(0, "Saved wheels")

    def do_version(self, argv: list[str]) -> object:
        self.version_reads += 1
        if "version" in self.fail:
            return upd.Done(1, self.output.get("version", "ModuleNotFoundError"))
        if "version-after" in self.fail and self.version_reads >= 2:  # (the program says what it is, and then fails)
            return upd.Done(1, self.installed() + "\n")
        return upd.Done(0, self.noise + self.installed() + "\n")

    def do_cp(self, argv: list[str]) -> object:
        assert argv[:3] == ["cp", "-a", "--"], argv
        if "copy" in self.fail:
            Path(argv[4]).mkdir(parents=True)  # (a half-made copy)
            return upd.Done(1, "cp: error writing: No space left on device")
        shutil.copytree(argv[3], argv[4], symlinks=True)
        return upd.Done(0, "")

    def do_systemctl_stop(self, argv: list[str]) -> object:
        assert argv[2] == "musictoolkit"
        self.stops += 1
        if "stop" in self.fail or ("stop-again" in self.fail and self.stops > 1):
            return upd.Done(1, "Failed to stop musictoolkit.service")
        self.running = False
        return upd.Done(0, "")

    def do_systemctl_start(self, argv: list[str]) -> object:
        assert argv[2] == "musictoolkit"
        if "start" in self.fail and self.installed() == "0.23.0":  # (only the new version: the old one is started in the rollback)
            return upd.Done(1, "Job for musictoolkit.service failed")
        if "start-old" in self.fail and self.installed() == "0.22.0":
            return upd.Done(1, "Job for musictoolkit.service failed")
        self.running = True
        if self.installed() != "0.22.0":  # (a new version migrates the database when it starts, and an old one does not know the new layout)
            (self.places.data / "library.db").write_text(f"database of {self.installed()}, migrated", encoding="utf-8")
        self.polls = 0
        return upd.Done(0, "")

    def do_systemctl_daemon_reload(self, argv: list[str]) -> object:
        return upd.Done(0, "")

    def do_backup_now(self, argv: list[str]) -> object:
        assert argv[:5] == ["runuser", "-u", "mtk", "--", f"{self.places.venv}/bin/mtk"] and argv[5:7] == ["--config", str(self.places.config)], argv
        if "backup" in self.fail:
            return upd.Done(1, "  /srv/music/backups: the folder is not there (is the drive connected?)")
        copy = self.places.data / "backups" / "library-20261130-183000.db"
        copy.write_text(self.database(), encoding="utf-8")
        os.utime(copy, (START + self.time, START + self.time))
        named = f"  {copy}  (0.0 MB; 0 older taken away)\n  /srv/music/backups/library-20261130-183000.db  (0.0 MB; 0 older taken away)\n"
        return upd.Done(0, named if self.backup_says else "")

    def do_backup_restore(self, argv: list[str]) -> object:
        copy = Path(argv[argv.index("restore") + 1])
        assert argv[-1] == "--yes", argv
        if "restore" in self.fail:
            return upd.Done(1, "library-20261130-183000.db cannot be restored")
        (self.places.data / "library.db").write_text(copy.read_text(encoding="utf-8"), encoding="utf-8")
        return upd.Done(0, "Done.")

    def do_install(self, argv: list[str]) -> object:
        wheels = Path(argv[argv.index("--find-links") + 1])
        assert "--no-index" in argv and argv[-1].startswith("musictoolkit==") and wheels.is_dir(), argv
        if "install" in self.fail:
            (self.places.venv / "lib" / "VERSION").write_text("half", encoding="utf-8")  # (an install that fails can leave the program in pieces)
            return upd.Done(1, self.output.get("install", "ERROR: Could not install packages"))
        self.installed("0.22.0" if "same" in self.fail else argv[-1].split("==")[1])
        return upd.Done(0, "Successfully installed")

    def do_smoke(self, argv: list[str]) -> object:
        assert argv[:4] == ["runuser", "-u", "mtk", "--"] and argv[-1] == "import musictoolkit.web.app", argv
        return self.done("smoke", "")

    def do_journalctl(self, argv: list[str]) -> object:
        return upd.Done(0, "Nov 30 musictoolkit[1]: Cannot start the server: [server] port must be a whole number\n")

    def get(self, url: str, timeout: float) -> tuple[int, bytes]:
        assert url == self.healthz_url, url
        self.polls += 1
        if not self.running or self.health == "dead" or (self.health == "slow" and self.polls <= self.slow_for):
            return 0, b""
        version = self.installed()
        if self.health == "wrong":
            version = "0.22.0"
        if self.health == "flap" and self.polls > 1:
            self.running = False
            return 0, b""
        if self.health == "blink" and self.polls == 2:  # (answers, is silent once, and answers again)
            return 0, b""
        return 200, json.dumps({"status": "ok", "version": version}).encode()


@pytest.fixture
def machine(tmp_path: Path) -> Machine:
    return Machine(tmp_path)


def go(machine: Machine, text: bytes | str = "v0.23.0\n", **more) -> tuple[int, dict]:
    machine.ask(text)
    code = machine.update(**more).go()
    return code, machine.status()


GOOD = ["version", "clone", "wheel", "cp", "systemctl stop", "backup now", "install", "version", "smoke", "systemctl start", "systemctl daemon-reload"]


def nothing_changed(machine: Machine, *, version: str = "0.22.0") -> None:
    """Whatever happened, the server runs the version it did, on the database it had, and the updater left nothing of its own about."""
    assert machine.installed() == version and machine.running is True
    assert machine.database() == f"database of {version}"
    assert not machine.places.stash.exists() and not machine.places.failed.exists() and not machine.places.build.exists()
    assert not machine.places.request.exists()


# ============================================================================================================================== a request that works


def test_an_update_that_works_goes_through_each_step_in_order_and_ends_with_the_new_version_running_and_what_it_made_taken_away(machine: Machine) -> None:
    code, status = go(machine)

    assert code == 0
    assert machine.kinds() == GOOD  # (the last: the updater's own units are new, and systemd is told to read them again)
    assert machine.installed() == "0.23.0" and machine.running is True
    assert machine.database() == "database of 0.23.0, migrated"  # (the new version's own migration is not undone by an update that worked)
    assert not machine.places.stash.exists() and not machine.places.failed.exists() and not machine.places.build.exists() and not machine.places.request.exists()
    assert (status["state"], status["tag"], status["from"], status["to"], status["message"]) == ("done", "v0.23.0", "0.22.0", "0.23.0", "Updated from 0.22.0 to 0.23.0.")
    assert status["format"] == 1 and status["detail"] == [] and status["notes"] == [] and status["finished"] >= status["started"] > 0


def test_the_status_says_what_each_step_is_while_it_runs_and_the_server_is_only_stopped_for_the_copy_the_install_and_the_start(machine: Machine) -> None:
    go(machine)

    steps = dict.fromkeys(kind for kind, _ in machine.at)
    shown = {kind: step for kind, step in reversed(machine.at)}  # (the step that was shown when the program of that kind was first run... the last of each)
    assert shown["clone"].startswith("Downloading version 0.23.0")
    assert shown["wheel"] == "Getting everything that version needs"
    assert shown["cp"] == "Keeping a copy of the version that runs now"
    assert shown["systemctl stop"].startswith("Stopping the server")
    assert shown["backup now"] == "Copying the database"
    assert shown["install"] == "Installing version 0.23.0"
    assert shown["systemctl start"].startswith("Starting version 0.23.0")
    assert list(steps)[:2] == ["version", "clone"]
    stopped = machine.kinds().index("systemctl stop")
    assert machine.kinds()[:stopped] == ["version", "clone", "wheel", "cp"]  # (everything that needs the network is done while the music still plays)


def test_the_database_is_copied_after_the_server_has_stopped_and_before_anything_is_installed(machine: Machine) -> None:
    go(machine)

    kinds = machine.kinds()
    assert kinds.index("systemctl stop") < kinds.index("backup now") < kinds.index("install")
    backup = machine.calls[kinds.index("backup now")]
    assert backup == ["runuser", "-u", "mtk", "--", f"{machine.places.venv}/bin/mtk", "--config", str(machine.places.config), "backup", "now"]  # (as the server's own account)


def test_the_program_is_installed_from_what_was_got_without_asking_the_network_again_and_in_the_one_version_that_was_asked_for(machine: Machine) -> None:
    go(machine)

    install = machine.calls[machine.kinds().index("install")]
    assert install[:4] == [f"{machine.places.venv}/bin/python", "-m", "pip", "install"]
    assert "--no-index" in install and install[install.index("--find-links") + 1] == str(machine.places.build / "wheels") and "--upgrade" in install
    assert install[-1] == "musictoolkit==0.23.0"


def test_the_release_is_fetched_from_the_one_address_in_the_program_and_nothing_the_request_says_is_in_a_command_but_its_tag(machine: Machine) -> None:
    go(machine)

    clone = machine.calls[machine.kinds().index("clone")]
    assert clone[:10] == ["git", "-c", "advice.detachedHead=false", "clone", "--quiet", "--depth", "1", "--branch", "v0.23.0", "--"] and clone[10] == upd.REPO
    assert upd.REPO == "https://github.com/CBlasingameLLC/custom-music-application.git"
    assert clone[11] == str(machine.places.build / "source") and len(clone) == 12
    assert [word for call in machine.calls for word in call if "0.23.0" in word and word != "v0.23.0"] == ["musictoolkit==0.23.0"]


def test_the_updater_calls_its_programs_with_the_environment_it_made_and_nothing_of_the_one_it_was_started_in(machine: Machine, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PIP_INDEX_URL", "https://elsewhere.invalid/simple")
    monkeypatch.setenv("GIT_SSH_COMMAND", "evil")
    seen: list[dict] = []
    run = machine.run

    def spy(argv, timeout, env):
        seen.append(dict(env))
        return run(argv, timeout, env)

    machine.run = spy  # type: ignore[method-assign]
    go(machine)

    assert seen and all(env == seen[0] for env in seen)
    assert set(seen[0]) == {"PATH", "LANG", "HOME", "TMPDIR", "PIP_DISABLE_PIP_VERSION_CHECK", "PIP_NO_INPUT", "PIP_NO_CACHE_DIR", "PYTHONDONTWRITEBYTECODE", "GIT_TERMINAL_PROMPT"}
    assert seen[0]["HOME"] == str(machine.places.work) and seen[0]["TMPDIR"] == str(machine.places.build / "tmp") and seen[0]["GIT_TERMINAL_PROMPT"] == "0"


def test_a_copy_of_the_program_is_made_before_anything_is_changed_and_taken_away_when_the_update_worked(machine: Machine) -> None:
    seen: list[str] = []
    run = machine.run

    def spy(argv, timeout, env):
        if machine.kind(argv) == "install":
            seen.append((machine.places.stash / "lib" / "VERSION").read_text(encoding="utf-8"))
            assert (machine.places.stash / "bin" / "python3").is_symlink()  # (links are kept as links)
        return run(argv, timeout, env)

    machine.run = spy  # type: ignore[method-assign]
    go(machine)

    assert seen == ["0.22.0"] and not machine.places.stash.exists()


# ============================================================================================================================== what it refuses


@pytest.mark.parametrize(
    "text",
    [
        "", "\n", "0.23.0", "v0.23", "v0.23.0.1", "v0.23.0 ", " v0.23.0", "V0.23.0", "v0.23.0\n\n", "v0.23.0\nv0.24.0", "v01.2.3", "v1.02.3", "v1.2.03", "v1.2.3-rc1", "v1.2.3+x",
        "v1.2.3; reboot", "v1.2.3 && id", "$(id)", "`id`", "v1.2.3/../../x", "../v1.2.3", "-v1.2.3", "--upload-pack=x", "v١.٢.٣", "v10000.0.0", "v0.0.10000", "main", "HEAD", "refs/tags/v1.2.3",
        "v1.2.3\x00", "v1.2.3\r\n", "x" * 65, "v" + "9" * 70,
    ],
)
def test_a_request_that_is_not_a_release_name_is_thrown_away_and_nothing_is_run(machine: Machine, text: str) -> None:
    code, status = go(machine, text)

    assert code == 1 and status["state"] == "refused" and "so it was not acted on" in status["message"]
    assert machine.calls == [] and not machine.places.request.exists()
    nothing_changed(machine)


def test_a_request_of_non_ascii_bytes_is_thrown_away(machine: Machine) -> None:
    code, status = go(machine, b"v1.2.3\xff")

    assert code == 1 and status["state"] == "refused" and machine.calls == [] and not machine.places.request.exists()


def test_a_request_with_one_newline_at_the_end_is_what_the_app_writes_and_is_accepted(machine: Machine) -> None:
    assert go(machine, "v0.23.0\n")[0] == 0
    machine.installed("0.22.0")
    assert go(machine, "v0.23.0")[0] == 0  # (and one without it, from a hand)


def test_a_request_that_is_a_link_is_not_followed_and_is_taken_away_and_the_file_it_pointed_at_is_left_alone(machine: Machine) -> None:
    target = machine.tmp / "elsewhere.txt"
    target.write_text("v0.23.0\n", encoding="utf-8")
    machine.places.request.symlink_to(target)

    code = machine.update().go()

    assert code == 1 and machine.status()["state"] == "refused" and machine.calls == []
    assert not machine.places.request.is_symlink() and not machine.places.request.exists() and target.read_text(encoding="utf-8") == "v0.23.0\n"


def test_a_request_that_is_a_folder_is_taken_away_with_what_is_in_it(machine: Machine) -> None:
    (machine.places.request / "inside").mkdir(parents=True)
    (machine.places.request / "inside" / "file").write_text("x", encoding="utf-8")

    code = machine.update().go()

    assert code == 1 and machine.status()["state"] == "refused" and machine.calls == [] and not os.path.lexists(machine.places.request)
    assert machine.status()["message"] == "The request was not a release name, so it was not acted on."  # (not "... (vNN.NN.NN) ...": that is for a file that has a name in it that is not one)


@pytest.mark.skipif(not hasattr(os, "mkfifo"), reason="a pipe is a Unix thing")
def test_a_request_that_is_a_pipe_is_not_waited_for(machine: Machine) -> None:
    os.mkfifo(machine.places.request)
    result: list[int] = []
    thread = threading.Thread(target=lambda: result.append(machine.update().go()), daemon=True)
    thread.start()
    thread.join(10)

    assert not thread.is_alive() and result == [1] and machine.status()["state"] == "refused" and not os.path.lexists(machine.places.request)
    assert machine.status()["message"] == "The request was not a release name, so it was not acted on."


def test_a_request_that_is_too_old_is_thrown_away_and_the_message_says_how_old(machine: Machine) -> None:
    machine.ask("v0.23.0\n", age=601)

    code = machine.update().go()
    status = machine.status()

    assert code == 1 and status["state"] == "refused" and "10 minutes ago" in status["message"] and "Ask again" in status["message"]
    assert machine.calls == [] and not machine.places.request.exists()


def test_a_request_of_ten_minutes_is_still_acted_on(machine: Machine) -> None:
    machine.ask("v0.23.0\n", age=600)

    assert machine.update().go() == 0 and machine.installed() == "0.23.0"


def test_a_request_that_is_empty_is_looked_at_again_while_it_is_new_because_the_writer_may_not_have_written_yet(machine: Machine) -> None:
    path = machine.ask("", age=0)
    reads: list[float] = []

    def late_sleep(seconds: float) -> None:
        reads.append(seconds)
        path.write_text("v0.23.0\n", encoding="utf-8")
        os.utime(path, (START, START))
        machine.sleep(seconds)

    update = machine.update()
    update._sleep = late_sleep
    code = update.go()

    assert code == 0 and machine.installed() == "0.23.0"
    assert reads[0] == 1.0 and set(reads[1:]) == {upd.HEALTH_EVERY}  # (one second for the writer, and then only the waits of the health check)


def test_an_empty_request_that_stays_empty_is_refused_after_three_looks(machine: Machine) -> None:
    machine.ask("", age=0)
    slept: list[float] = []
    update = machine.update()
    update._sleep = slept.append

    assert update.go() == 1 and slept == [1.0, 1.0] and machine.status()["state"] == "refused" and machine.calls == []


def test_there_being_no_request_is_not_an_error_and_changes_nothing_not_even_the_last_status(machine: Machine) -> None:
    machine.places.status_dir.mkdir(parents=True)
    machine.places.status.write_text('{"state": "done"}', encoding="utf-8")

    assert machine.update().go() == 0

    assert machine.calls == [] and machine.status() == {"state": "done"} and machine.said == ["There is no request."]


def test_the_version_that_is_installed_is_refused_and_so_is_an_older_one_and_neither_is_downloaded(machine: Machine) -> None:
    code, status = go(machine, "v0.22.0\n")
    assert code == 1 and status["state"] == "refused" and status["message"] == "Version 0.22.0 is already installed."
    code, status = go(machine, "v0.21.9\n")
    assert code == 1 and "newer than 0.21.9" in status["message"] and "not done from the app" in status["message"]
    assert machine.kinds() == ["version", "version"]
    nothing_changed(machine)


def test_versions_are_compared_as_numbers_and_not_as_text(machine: Machine) -> None:
    machine.installed("0.9.0")
    machine.releases["v0.10.0"] = "0.10.0"

    assert go(machine, "v0.10.0\n")[0] == 0 and machine.installed() == "0.10.0"


def test_the_pattern_of_a_release_name_takes_the_digits_of_ascii_only() -> None:
    assert upd.TAG.fullmatch("v1.2.3") and upd.TAG.fullmatch("v0.0.0") and upd.TAG.fullmatch("v9999.9999.9999")
    assert not upd.TAG.fullmatch("v١.٢.٣") and not upd.TAG.fullmatch("v1.2.3\n") and not upd.TAG.fullmatch("v01.2.3")


def test_the_server_is_asked_at_the_address_the_configuration_gives(machine: Machine) -> None:
    (machine.places.data / "config.toml").write_text("[server]\nhost = '192.168.1.5'\nport = 8099\n", encoding="utf-8")
    machine.healthz_url = "http://192.168.1.5:8099/healthz"

    code, status = go(machine)

    assert code == 0 and status["state"] == "done" and machine.polls == 4


def test_a_version_that_was_printed_before_the_program_failed_is_not_believed(machine: Machine) -> None:
    machine.fail.add("version")
    machine.output["version"] = "0.22.0"

    code, status = go(machine)

    assert code == 1 and status["state"] == "refused" and "Which version is installed could not be found out" in status["message"] and machine.kinds() == ["version"]


def test_a_version_among_other_words_is_not_the_version(machine: Machine) -> None:
    machine.noise = "DEPRECATION: Python 3.11.2 is old\n"

    code, status = go(machine)

    assert code == 1 and status["state"] == "refused" and "Which version is installed could not be found out" in status["message"] and machine.kinds() == ["version"]


def test_a_program_that_fails_after_the_install_though_it_printed_the_new_version_is_put_back(machine: Machine) -> None:
    machine.fail.add("version-after")

    code, status = go(machine)

    assert code == 1
    rolled_back(machine, status, "After the install the program says it is version unknown, not 0.23.0.")


def test_a_failed_program_that_an_earlier_run_left_does_not_stop_a_rollback(machine: Machine) -> None:
    machine.fail.add("install")
    machine.places.failed.mkdir()
    (machine.places.failed / "old").write_text("x", encoding="utf-8")

    code, status = go(machine)

    assert code == 1
    rolled_back(machine, status, "Version 0.23.0 could not be installed.")


def test_an_installed_version_that_cannot_be_read_is_a_refusal_and_nothing_is_changed(machine: Machine) -> None:
    machine.fail.add("version")

    code, status = go(machine)

    assert code == 1 and status["state"] == "refused" and "Which version is installed could not be found out" in status["message"] and status["detail"] == ["ModuleNotFoundError"]
    assert machine.kinds() == ["version"]


def test_the_status_of_a_refused_request_carries_no_tag_it_could_not_vouch_for(machine: Machine) -> None:
    code, status = go(machine, "v1.2.3; reboot")

    assert code == 1 and "tag" not in status and "to" not in status and status["format"] == 1


# ============================================================================================================================== a failure while the server runs


def test_a_release_that_cannot_be_downloaded_is_a_refusal_before_the_server_is_touched(machine: Machine) -> None:
    code, status = go(machine, "v9.9.9\n")

    assert code == 1 and status["state"] == "refused" and "could not be downloaded from GitHub" in status["message"] and status["message"].endswith("Nothing was changed.")
    assert "Remote branch v9.9.9 not found" in status["detail"][0]
    assert machine.kinds() == ["version", "clone"]
    nothing_changed(machine)


def test_a_release_that_says_it_is_another_version_than_its_tag_is_not_installed(machine: Machine) -> None:
    machine.releases["v0.23.0"] = "0.99.0"

    code, status = go(machine)

    assert code == 1 and status["state"] == "refused" and "says it is version 0.99.0" in status["message"] and machine.kinds() == ["version", "clone"]
    nothing_changed(machine)


def test_a_release_with_no_program_in_it_is_not_installed(machine: Machine) -> None:
    run = machine.run

    def empty(argv, timeout, env):
        done = run(argv, timeout, env)
        if machine.kind(argv) == "clone":
            (Path(argv[-1]) / "src" / "musictoolkit" / "__init__.py").unlink()
        return done

    machine.run = empty  # type: ignore[method-assign]
    code, status = go(machine)

    assert code == 1 and "says it is version no version at all" in status["message"]
    nothing_changed(machine)


def test_packages_that_cannot_be_got_are_a_refusal_before_the_server_is_touched_and_the_last_lines_of_what_pip_said_are_kept(machine: Machine) -> None:
    machine.fail.add("wheel")
    machine.output["wheel"] = "\n".join(f"line {n}" for n in range(30)) + "\n" + "x" * 500

    code, status = go(machine)

    assert code == 1 and status["state"] == "refused" and "could not be got (is there a connection?)" in status["message"]
    assert len(status["detail"]) == 12 and status["detail"][-1] == "x" * 239 + "…" and status["detail"][0] == "line 19"
    assert machine.kinds() == ["version", "clone", "wheel"]
    nothing_changed(machine)


def test_a_wheel_that_pip_did_not_make_is_a_refusal_even_when_pip_says_all_is_well(machine: Machine) -> None:
    run = machine.run

    def none(argv, timeout, env):
        done = run(argv, timeout, env)
        if machine.kind(argv) == "wheel":
            for wheel in (machine.places.build / "wheels").glob("musictoolkit-*"):
                wheel.unlink()
        return done

    machine.run = none  # type: ignore[method-assign]
    code, status = go(machine)

    assert code == 1 and status["state"] == "refused" and machine.kinds() == ["version", "clone", "wheel"]
    nothing_changed(machine)


def test_a_copy_of_the_program_that_cannot_be_made_is_a_refusal_and_the_half_of_it_that_was_made_is_taken_away(machine: Machine) -> None:
    machine.fail.add("copy")

    code, status = go(machine)

    assert code == 1 and status["state"] == "refused" and "A copy of the version that runs now could not be made" in status["message"]
    assert "No space left on device" in status["detail"][0]
    assert machine.kinds() == ["version", "clone", "wheel", "cp"]
    nothing_changed(machine)


def test_not_enough_room_is_a_refusal_that_says_how_much_is_needed_and_how_much_there_is_before_anything_is_downloaded(machine: Machine) -> None:
    size = upd.tree_size(machine.places.venv)
    machine.free = 2 * size + upd.EXTRA_ROOM + upd.WORK_ROOM - 1  # (one byte short: the work and the program are on the same disk, here)

    code, status = go(machine)

    assert code == 1 and status["state"] == "refused" and "not enough room" in status["message"] and "are free" in status["message"] and machine.kinds() == ["version"]
    nothing_changed(machine)


def test_room_for_exactly_what_is_needed_is_enough(machine: Machine) -> None:
    size = upd.tree_size(machine.places.venv)
    machine.free = 2 * size + upd.EXTRA_ROOM + upd.WORK_ROOM

    assert go(machine)[0] == 0


def test_a_work_folder_on_another_disk_is_asked_for_its_own_room(machine: Machine, monkeypatch: pytest.MonkeyPatch) -> None:
    asked: list[Path] = []
    size = upd.tree_size(machine.places.venv)
    room = {machine.places.venv.parent: 2 * size + upd.EXTRA_ROOM, machine.places.work: upd.WORK_ROOM - 1}  # (the program's disk has what it needs; the other is a byte short)
    monkeypatch.setattr(upd.Update, "disk_of", lambda self, folder: 2 if folder == self.places.work else 1)
    machine.ask()

    code = machine.update(free=lambda folder: asked.append(folder) or room[folder]).go()

    assert code == 1 and asked == [machine.places.venv.parent, machine.places.work]
    assert f"not enough room on the disk of {machine.places.work}: {upd.megabytes(upd.WORK_ROOM)} are needed" in machine.status()["message"]
    room[machine.places.work] = upd.WORK_ROOM
    machine.ask()
    assert machine.update(free=lambda folder: room[folder]).go() == 0  # (and exactly what is needed is enough)


def test_an_unexpected_error_in_the_first_steps_is_a_refusal_and_not_a_crash_and_what_was_made_is_taken_away(machine: Machine) -> None:
    run = machine.run

    def crash(argv, timeout, env):
        if machine.kind(argv) == "wheel":
            raise RuntimeError("something nobody thought of")
        return run(argv, timeout, env)

    machine.run = crash  # type: ignore[method-assign]
    code, status = go(machine)

    assert code == 1 and status["state"] == "refused" and "RuntimeError: something nobody thought of" in status["message"] and status["message"].endswith("Nothing was changed.")
    nothing_changed(machine)


# ============================================================================================================================== a failure while the server is stopped


def test_a_server_that_will_not_stop_is_a_refusal_and_it_is_started_again_and_nothing_was_installed(machine: Machine) -> None:
    machine.fail.add("stop")

    code, status = go(machine)

    assert code == 1 and status["state"] == "refused" and "would not stop" in status["message"]
    assert machine.kinds() == ["version", "clone", "wheel", "cp", "systemctl stop", "systemctl start"]
    nothing_changed(machine)


def test_a_database_that_cannot_be_copied_is_a_refusal_with_the_server_started_again_and_nothing_installed(machine: Machine) -> None:
    machine.fail.add("backup")

    code, status = go(machine)

    assert code == 1 and status["state"] == "refused" and status["message"] == "The database could not be copied, so nothing was changed."
    assert status["detail"] == ["/srv/music/backups: the folder is not there (is the drive connected?)"]
    assert machine.kinds() == ["version", "clone", "wheel", "cp", "systemctl stop", "backup now", "systemctl start"]
    nothing_changed(machine)


def test_a_copy_that_cannot_be_found_after_the_command_said_all_was_well_is_a_refusal_and_not_an_install_that_cannot_be_undone(machine: Machine) -> None:
    run = machine.run

    def no_copy(argv, timeout, env):
        done = run(argv, timeout, env)
        if machine.kind(argv) == "backup now":
            for copy in (machine.places.data / "backups").glob("*.db"):
                copy.unlink()
        return done

    machine.run = no_copy  # type: ignore[method-assign]
    code, status = go(machine)

    assert code == 1 and status["state"] == "refused" and "could not be found" in status["message"] and "install" not in machine.kinds()
    nothing_changed(machine)


def test_a_server_that_cannot_be_started_again_after_a_refusal_is_said_to_be_broken_in_words_that_send_the_person_to_the_guide(machine: Machine) -> None:
    machine.fail.update({"backup", "start-old"})

    code, status = go(machine)

    assert code == 1 and status["state"] == "broken" and "could not be started again" in status["message"] and "When something is wrong" in status["message"]
    assert machine.places.stash.exists()  # (what the person may need to put things back by hand is not taken away)


def test_an_unexpected_error_with_the_server_stopped_starts_it_again(machine: Machine) -> None:
    run = machine.run

    def crash(argv, timeout, env):
        if machine.kind(argv) == "backup now":
            raise RuntimeError("something nobody thought of")
        return run(argv, timeout, env)

    machine.run = crash  # type: ignore[method-assign]
    code, status = go(machine)

    assert code == 1 and status["state"] == "refused" and "RuntimeError" in status["message"] and machine.running is True
    nothing_changed(machine)


# ============================================================================================================================== a new version that does not work


def rolled_back(machine: Machine, status: dict, reason: str) -> None:
    """What every failure from the install on ends as: the old program, the old database, the server running, and the words."""
    assert status["state"] == "rolled-back" and reason in status["message"]
    assert status["message"].startswith("Version 0.23.0 did not work, so version 0.22.0 was put back with the database as it was.")
    assert machine.installed() == "0.22.0" and machine.running is True and machine.database() == "database of 0.22.0"
    assert not machine.places.stash.exists() and not machine.places.failed.exists() and not machine.places.build.exists()
    kinds = machine.kinds()
    restore = machine.calls[kinds.index("backup restore")]
    assert restore[:5] == ["runuser", "-u", "mtk", "--", f"{machine.places.venv}/bin/mtk"] and restore[-2:] == [str(machine.places.data / "backups" / "library-20261130-183000.db"), "--yes"]
    assert kinds[-3:] == ["systemctl stop", "backup restore", "systemctl start"]  # (the server is stopped, the database put back, the old version started)


def test_an_install_that_fails_puts_the_old_program_and_the_old_database_back_and_starts_the_old_version(machine: Machine) -> None:
    machine.fail.add("install")

    code, status = go(machine)

    assert code == 1
    rolled_back(machine, status, "Version 0.23.0 could not be installed.")
    assert status["detail"] == ["ERROR: Could not install packages"] and status["notes"] == []


def test_a_program_that_says_after_the_install_that_it_is_another_version_is_put_back(machine: Machine) -> None:
    machine.fail.add("same")

    code, status = go(machine)

    assert code == 1
    rolled_back(machine, status, "After the install the program says it is version 0.22.0, not 0.23.0.")


def test_a_program_that_the_servers_account_cannot_load_is_put_back_before_the_server_is_started_with_it(machine: Machine) -> None:
    machine.fail.add("smoke")

    code, status = go(machine)

    assert code == 1
    rolled_back(machine, status, "could not be loaded by the account the server runs as")
    assert machine.kinds().count("systemctl start") == 1  # (started once: with the old version)


def test_a_server_that_will_not_start_with_the_new_version_is_put_back(machine: Machine) -> None:
    machine.fail.add("start")

    code, status = go(machine)

    assert code == 1
    rolled_back(machine, status, "The server would not start.")
    assert status["detail"] == ["Job for musictoolkit.service failed"]


def test_a_server_that_never_answers_is_waited_for_two_minutes_and_then_the_old_version_is_put_back_with_what_the_server_wrote(machine: Machine) -> None:
    machine.health = "dead"
    run = machine.run

    def alive_again(argv, timeout, env):  # (the old version answers: the stand-in answers only once the program is the old one)
        done = run(argv, timeout, env)
        if machine.kind(argv) == "systemctl start" and machine.installed() == "0.22.0":
            machine.health = "normal"
        return done

    machine.run = alive_again  # type: ignore[method-assign]
    code, status = go(machine)

    assert code == 1
    rolled_back(machine, status, "The server did not answer as version 0.23.0 within 120 seconds (no answer).")
    assert status["detail"] == ["Nov 30 musictoolkit[1]: Cannot start the server: [server] port must be a whole number"]
    assert machine.polls > 0
    assert 120 <= machine.time <= 135  # (two minutes for the new version, and the few seconds that the old one needs to be believed)


def test_a_server_that_answers_with_the_old_version_is_not_the_new_one(machine: Machine) -> None:
    machine.health = "wrong"
    run = machine.run

    def right_after(argv, timeout, env):
        done = run(argv, timeout, env)
        if machine.kind(argv) == "systemctl start" and machine.installed() == "0.22.0":
            machine.health = "normal"
        return done

    machine.run = right_after  # type: ignore[method-assign]
    code, status = go(machine)

    assert code == 1
    rolled_back(machine, status, "it said it was version 0.22.0")


def test_a_server_that_answers_once_and_then_falls_over_is_not_an_update_that_worked(machine: Machine) -> None:
    machine.health = "flap"
    run = machine.run

    def right_after(argv, timeout, env):
        done = run(argv, timeout, env)
        if machine.kind(argv) == "systemctl start" and machine.installed() == "0.22.0":
            machine.health = "normal"
        return done

    machine.run = right_after  # type: ignore[method-assign]
    code, status = go(machine)

    assert code == 1
    rolled_back(machine, status, "The server did not answer as version 0.23.0")


def test_a_server_that_is_slow_to_start_is_waited_for_and_is_not_put_back(machine: Machine) -> None:
    machine.health = "slow"
    machine.slow_for = 30  # (a minute of nothing)

    code, status = go(machine)

    assert code == 0 and status["state"] == "done" and machine.installed() == "0.23.0"
    assert machine.polls > 30


def test_the_new_version_has_to_go_on_answering_for_five_seconds_before_it_counts(machine: Machine) -> None:
    go(machine)

    assert machine.polls == 4 and machine.time >= upd.SETTLE  # (the first answer, and three more two seconds apart)


def test_a_database_that_cannot_be_put_back_is_told_with_where_the_copy_is_and_the_old_version_still_runs(machine: Machine) -> None:
    machine.fail.update({"install", "restore"})

    code, status = go(machine)

    assert code == 1 and status["state"] == "rolled-back" and "with the database as it was" not in status["message"]
    assert status["message"].startswith("Version 0.23.0 did not work, so version 0.22.0 was put back.")
    assert status["notes"] == [f"The database could not be put back as it was; the copy made just before the update is {machine.places.data / 'backups' / 'library-20261130-183000.db'}."]
    assert machine.installed() == "0.22.0" and machine.running is True


def test_a_rollback_that_ends_with_a_server_that_does_not_answer_is_said_to_be_broken_and_keeps_what_the_person_needs(machine: Machine) -> None:
    machine.fail.update({"install", "start-old"})

    code, status = go(machine)

    assert code == 1 and status["state"] == "broken" and "The previous version was put back, and it does not answer" in status["message"]
    assert "When something is wrong" in status["message"] and machine.installed() == "0.22.0"
    assert machine.places.failed.exists()  # (the new program, as it was left, is kept for whoever looks)


def test_a_copy_of_the_program_that_has_gone_is_said_to_be_broken_and_nothing_is_taken_away(machine: Machine) -> None:
    run = machine.run

    def lose(argv, timeout, env):
        if machine.kind(argv) == "install":
            shutil.rmtree(machine.places.stash)
        return run(argv, timeout, env)

    machine.run = lose  # type: ignore[method-assign]
    machine.fail.add("install")
    code, status = go(machine)

    assert code == 1 and status["state"] == "broken" and "The previous version could not be put back" in status["message"] and "When something is wrong" in status["message"]
    assert machine.places.venv.exists()  # (what was there is put back where it was: the program is in its place, even if it is the new one)


def test_an_unexpected_error_after_the_install_has_begun_puts_the_old_version_back(machine: Machine) -> None:
    run = machine.run

    def crash(argv, timeout, env):
        if machine.kind(argv) == "smoke":
            raise RuntimeError("something nobody thought of")
        return run(argv, timeout, env)

    machine.run = crash  # type: ignore[method-assign]
    code, status = go(machine)

    assert code == 1
    rolled_back(machine, status, "Something unexpected went wrong (RuntimeError: something nobody thought of).")


def test_a_stop_that_does_not_work_in_a_rollback_does_not_end_it(machine: Machine) -> None:
    machine.fail.update({"install", "stop-again"})  # (the first stop works; the one of the rollback says it did not, and the server was down anyway)

    code, status = go(machine)

    assert code == 1
    rolled_back(machine, status, "Version 0.23.0 could not be installed.")


def test_the_status_is_running_with_the_reason_while_the_old_version_is_being_put_back(machine: Machine) -> None:
    machine.fail.add("install")
    seen: list[dict] = []
    run = machine.run

    def look(argv, timeout, env):
        if machine.kind(argv) == "backup restore":
            seen.append(machine.status())
        return run(argv, timeout, env)

    machine.run = look  # type: ignore[method-assign]
    go(machine)

    assert len(seen) == 1 and seen[0]["state"] == "running" and seen[0]["step"] == "Putting the previous version back" and seen[0]["reason"] == "Version 0.23.0 could not be installed."


# ============================================================================================================================== after an update that worked


def test_the_updaters_own_files_are_made_the_releases_and_the_units_are_loaded_again(machine: Machine) -> None:
    go(machine)

    for name, target, mode in machine.places.refresh:
        assert target.read_bytes() == machine.new_files[name]
        assert stat.S_IMODE(target.stat().st_mode) == mode
    assert machine.kinds()[-1] == "systemctl daemon-reload" and machine.kinds().count("systemctl daemon-reload") == 1
    assert not list(machine.tmp.glob("target/.*.new"))


def test_a_file_is_written_whole_beside_the_one_it_replaces_under_a_hidden_name_that_no_unit_could_have(machine: Machine, monkeypatch: pytest.MonkeyPatch) -> None:
    moved: list[tuple[Path, Path]] = []
    real = os.replace

    def replace(source, target, *args, **kwargs):  # noqa: ANN001, ANN202
        moved.append((Path(source), Path(target)))
        return real(source, target, *args, **kwargs)

    monkeypatch.setattr(os, "replace", replace)

    go(machine)

    targets = {target for _name, target, _mode in machine.places.refresh}
    refreshed = [(source, target) for source, target in moved if target in targets]
    assert sorted(target.name for _source, target in refreshed) == sorted(target.name for target in targets)
    for source, target in refreshed:
        assert source.parent == target.parent  # (one folder, so that the rename is one step and never crosses to another disk)
        assert source.name.startswith(".") and source.suffix not in (".service", ".path")  # (a listing of the folder never shows half a program, and systemd never reads it)
        assert not source.exists()


def test_a_file_that_is_the_same_is_not_written_again_and_no_reload_is_asked_for_when_no_unit_changed(machine: Machine) -> None:
    for name, target, _mode in machine.places.refresh:
        target.write_bytes(machine.new_files[name])
    before = {target: target.stat().st_ino for _, target, _ in machine.places.refresh}

    go(machine)

    assert {target: target.stat().st_ino for _, target, _ in machine.places.refresh} == before
    assert "systemctl daemon-reload" not in machine.kinds()


def test_a_changed_script_alone_is_refreshed_without_a_reload(machine: Machine) -> None:
    for name, target, _mode in machine.places.refresh:
        if name.endswith(".service") or name.endswith(".path"):
            target.write_bytes(machine.new_files[name])

    go(machine)

    assert "systemctl daemon-reload" not in machine.kinds() and b"print('new')" in machine.places.refresh[0][1].read_bytes()


def test_a_new_script_that_is_not_python_is_not_put_where_it_would_be_run_as_root_and_the_update_still_counts(machine: Machine) -> None:
    machine.new_files["packaging/linux/musictoolkit-update"] = b"def broken(:\n"

    code, status = go(machine)

    assert code == 0 and status["state"] == "done"
    assert machine.places.refresh[0][1].read_bytes() == b"old packaging/linux/musictoolkit-update"
    assert len(status["notes"]) == 1 and status["notes"][0].startswith("musictoolkit-update could not be refreshed")
    assert not list(machine.tmp.glob("target/.*.new"))


def test_a_file_the_release_does_not_have_is_left_alone_and_not_complained_of(machine: Machine) -> None:
    del machine.new_files["packaging/linux/musictoolkit-update.path"]

    code, status = go(machine)

    assert code == 0 and status["notes"] == [] and machine.places.refresh[2][1].read_bytes() == b"old packaging/linux/musictoolkit-update.path"


def test_a_file_that_cannot_be_refreshed_is_told_and_does_not_undo_the_update(machine: Machine) -> None:
    shutil.rmtree(machine.tmp / "target")

    code, status = go(machine)

    assert code == 0 and status["state"] == "done" and machine.installed() == "0.23.0"
    assert len(status["notes"]) == 3 and all("could not be refreshed" in note for note in status["notes"])


def test_a_build_folder_that_an_earlier_run_left_is_taken_away_before_a_new_one_is_made(machine: Machine) -> None:
    leftover = machine.places.build / "source" / "left"
    leftover.mkdir(parents=True)
    (leftover / "file").write_text("x", encoding="utf-8")

    code, _ = go(machine)

    assert code == 0 and not leftover.exists() and not machine.places.build.exists()


def test_a_copy_of_the_program_and_a_failed_one_that_an_earlier_run_left_are_taken_away_before_the_copy_is_made(machine: Machine) -> None:
    for place in (machine.places.stash, machine.places.failed):
        place.mkdir()
        (place / "old").write_text("x", encoding="utf-8")

    code, _ = go(machine)

    assert code == 0 and machine.installed() == "0.23.0" and not machine.places.stash.exists() and not machine.places.failed.exists()


def test_what_pip_builds_in_is_private_to_root(machine: Machine) -> None:
    seen: list[int] = []
    run = machine.run

    def look(argv, timeout, env):
        if machine.kind(argv) == "clone":
            seen.append(stat.S_IMODE((machine.places.build / "tmp").stat().st_mode))
        return run(argv, timeout, env)

    machine.run = look  # type: ignore[method-assign]
    old = os.umask(0)
    try:
        go(machine)
    finally:
        os.umask(old)

    assert seen == [0o700]


def test_a_pip_that_fails_after_it_made_the_wheel_is_still_a_refusal(machine: Machine) -> None:
    machine.fail.add("wheel-late")

    code, status = go(machine)

    assert code == 1 and status["state"] == "refused" and "could not be got" in status["message"] and status["detail"] == ["ERROR: a package that is not needed could not be built"]
    nothing_changed(machine)


def test_an_empty_request_that_is_not_new_is_refused_without_waiting_for_anyone_to_write_it(machine: Machine) -> None:
    machine.ask("", age=100)
    slept: list[float] = []
    update = machine.update()
    update._sleep = slept.append

    assert update.go() == 1 and slept == [] and machine.status()["state"] == "refused" and machine.calls == []


def test_a_server_that_answers_goes_quiet_and_answers_again_has_to_be_steady_for_five_seconds_from_the_second_time(machine: Machine) -> None:
    machine.health = "blink"

    code, status = go(machine)

    assert code == 0 and status["state"] == "done"
    assert machine.time == 10.0  # (the first answer, a silence, and then the answers from the third look to the sixth: six seconds on)


def test_a_rollback_that_ends_with_an_old_server_that_does_not_answer_is_broken_and_says_so(machine: Machine) -> None:
    machine.fail.add("install")
    machine.health = "dead"

    code, status = go(machine)

    assert code == 1 and status["state"] == "broken"
    assert status["message"].startswith("Version 0.23.0 could not be installed. The previous version was put back, and it does not answer")  # (what went wrong first)
    assert "(The server did not answer as version 0.22.0 within 120 seconds (no answer)). Use a terminal" in status["message"]
    assert machine.installed() == "0.22.0" and machine.places.failed.exists()


# ============================================================================================================================== the status file


def test_the_status_is_written_whole_and_nothing_is_left_beside_it(machine: Machine) -> None:
    go(machine)

    assert sorted(path.name for path in machine.places.status_dir.iterdir()) == ["status.json"]
    assert stat.S_IMODE(machine.places.status.stat().st_mode) == 0o644


def test_the_status_is_readable_by_everyone_whatever_the_umask_of_the_updater(machine: Machine) -> None:
    old = os.umask(0o077)
    try:
        go(machine)
    finally:
        os.umask(old)

    assert stat.S_IMODE(machine.places.status.stat().st_mode) == 0o644


def test_a_status_that_cannot_be_written_does_not_stop_the_update_and_is_said_in_the_journal(machine: Machine) -> None:
    machine.places.status_dir.parent.mkdir(parents=True, exist_ok=True)
    machine.places.status_dir.write_text("a file where the folder should be", encoding="utf-8")

    machine.ask()
    code = machine.update().go()

    assert code == 0 and machine.installed() == "0.23.0"
    assert any(line.startswith("The status could not be written") for line in machine.said)


def test_every_report_carries_when_it_was_made_so_that_the_app_can_tell_a_run_that_has_gone_quiet(machine: Machine) -> None:
    seen: list[float] = []
    run = machine.run

    def look(argv, timeout, env):
        seen.append(machine.status()["updated"])
        machine.sleep(10)
        return run(argv, timeout, env)

    machine.run = look  # type: ignore[method-assign]
    go(machine)

    assert seen == sorted(seen) and seen[0] >= START and len(set(seen)) > 3


def test_what_a_failed_step_said_is_cut_to_what_fits_in_a_status() -> None:
    long = "\n".join(["", "  first  ", *(f"line {n}   with   spaces" for n in range(40)), "x" * 1000])

    lines = upd.tail(long)

    assert len(lines) == 12 and lines[0] == "line 29 with spaces" and lines[-1] == "x" * 239 + "…" and all(len(line) <= 240 for line in lines)
    assert upd.tail("") == [] and upd.tail("\n\n  \n") == []


# ============================================================================================================================== the pieces


@pytest.mark.parametrize(
    ("config", "address"),
    [
        (None, "http://127.0.0.1:4533"), ("", "http://127.0.0.1:4533"), ("[server]\nport = 8080\n", "http://127.0.0.1:8080"), ("[server]\nhost = '0.0.0.0'\n", "http://127.0.0.1:4533"),
        ("[server]\nhost = '::'\nport = 9000\n", "http://127.0.0.1:9000"), ("[server]\nhost = '127.0.0.1'\n", "http://127.0.0.1:4533"), ("[server]\nhost = '192.168.1.5'\nport = 7\n", "http://192.168.1.5:7"),
        ("[server]\nhost = '::1'\n", "http://[::1]:4533"), ("[server]\nhost = 'musicpi.local'\n", "http://127.0.0.1:4533"), ("[server]\nhost = 'evil.example/x?'\n", "http://127.0.0.1:4533"),
        ("[server]\nport = true\n", "http://127.0.0.1:4533"), ("[server]\nport = 0\n", "http://127.0.0.1:4533"), ("[server]\nport = 70000\n", "http://127.0.0.1:4533"),
        ("[server]\nport = '8080'\n", "http://127.0.0.1:4533"), ("server = 3\n", "http://127.0.0.1:4533"), ("not toml [[[", "http://127.0.0.1:4533"),
    ],
)
def test_the_address_the_server_is_asked_at_is_on_this_computer_whatever_the_configuration_says(tmp_path: Path, config: str | None, address: str) -> None:
    path = tmp_path / "config.toml"
    if config is not None:
        path.write_text(config, encoding="utf-8")

    assert upd.address_of(path) == address


def test_the_size_of_a_folder_is_the_size_of_its_files_and_links_are_not_followed(tmp_path: Path) -> None:
    (tmp_path / "a").mkdir()
    (tmp_path / "a" / "one").write_bytes(b"x" * 100)
    (tmp_path / "two").write_bytes(b"y" * 50)
    (tmp_path / "link").symlink_to(tmp_path / "a")
    (tmp_path / "filelink").symlink_to(tmp_path / "two")

    size = upd.tree_size(tmp_path)

    assert size == 150 + (tmp_path / "filelink").lstat().st_size  # (a link counts for the few bytes of its own, not for what it points at, and a link to a folder is not entered)
    assert upd.tree_size(tmp_path / "missing") == 0


def test_a_version_is_read_as_numbers() -> None:
    assert upd.version_of("v0.23.0") == (0, 23, 0) and upd.version_of("v0.9.10") > upd.version_of("v0.9.9") and upd.version_of("v0.10.0") > upd.version_of("v0.9.99")
    assert upd.megabytes(3 * 2**20) == "3 MB" and upd.megabytes(1536 * 2**20) == "1,536 MB"


def test_the_copy_is_found_by_the_name_the_command_printed_in_the_apps_own_folder_and_else_by_the_newest_made_since(machine: Machine) -> None:
    folder = machine.places.data / "backups"
    old = folder / "library-20200101-000000.db"
    new = folder / "library-20261130-183000.db"
    other = folder / "library-before-restore-20261130-183001.db"
    for path, when in ((old, START - 1000), (new, START + 5), (other, START + 9)):
        path.write_text(path.name, encoding="utf-8")
        os.utime(path, (when, when))
    update = machine.update()

    assert update.find_copy(f"  {new}  (1.0 MB; 0 older taken away)\n", START) == new
    assert update.find_copy(f"  /srv/music/backups/{new.name}  (1.0 MB)\n", START) == new  # (named on another drive: the newest in the app's own folder)
    assert update.find_copy("", START) == new and update.find_copy("nothing useful", START) == new
    assert update.find_copy("", START + 100) is None  # (nothing made since)
    assert update.find_copy(f"  {old}  (1.0 MB)\n", START + 100) == old  # (a copy that the command names, and that is there, is the copy: the time is only for finding one it did not name)
    assert machine.update().find_copy(f"  {folder / 'library-29990101-000000.db'}  (1.0 MB)\n", START + 100) is None  # (a name of a file that is not there)
    newest = folder / "library-20261130-190000.db"
    newest.write_text("newest", encoding="utf-8")
    os.utime(newest, (START + 20, START + 20))
    assert update.find_copy("", START) == newest  # (of the copies made since, the newest)


# ============================================================================================================================== the real programs


def test_a_program_that_is_run_has_its_output_kept_in_order_its_exit_code_told_and_no_input_to_wait_for() -> None:
    script = (
        "import os, sys; print('one'); sys.stdout.flush(); print('two', file=sys.stderr); sys.stderr.flush(); print('three'); "
        "print(os.path.samestat(os.fstat(0), os.stat(os.devnull))); sys.exit(3)"
    )

    reader, writer = os.pipe()  # (this process reads from a pipe that somebody could write to: what the program is given must not be that)
    saved = os.dup(0)
    os.dup2(reader, 0)
    try:
        done = upd.run_command([sys.executable, "-c", script], 30, {"PATH": os.environ["PATH"]})
    finally:
        os.dup2(saved, 0)
        for fd in (saved, reader, writer):
            os.close(fd)

    assert done.code == 3 and done.output.split() == ["one", "two", "three", "True"]  # (what it wrote, in order; and what it reads from is nothing)


def test_a_program_that_runs_out_of_time_is_killed_with_what_it_started(tmp_path: Path) -> None:
    import psutil

    pidfile = tmp_path / "child.pid"
    script = (
        "import subprocess, sys, time, pathlib, psutil\n"
        "child = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)'])\n"
        f"pathlib.Path({str(pidfile)!r}).write_text(f'{{child.pid}} {{psutil.Process(child.pid).create_time()}}')\n"
        "print('started', flush=True)\n"
        "time.sleep(60)\n"
    )

    began = time.monotonic()
    done = upd.run_command([sys.executable, "-c", script], 2, {"PATH": os.environ["PATH"]})
    took = time.monotonic() - began

    assert done.code == 124 and "did not finish within 2 seconds" in done.output and "started" in done.output
    assert took < 20, took  # (what it started held its output open: if that were not killed too, this would wait for it to finish, a minute from now)
    pid_text, born_text = pidfile.read_text(encoding="utf-8").split()
    pid, born = int(pid_text), float(born_text)

    def running() -> bool:  # (killed, and not yet taken away by whoever adopted it: a corpse does not run)
        try:
            found = psutil.Process(pid)
            if abs(found.create_time() - born) > 0.01:
                return False  # (its number was given to another program once it was gone: on a busy computer that can be soon)
            return found.status() != psutil.STATUS_ZOMBIE
        except psutil.NoSuchProcess:
            return False

    for _ in range(100):
        if not running():
            break
        threading.Event().wait(0.1)
    assert not running()


def test_a_program_that_is_not_there_is_told_in_words_and_does_not_raise() -> None:
    done = upd.run_command(["/nonexistent/program", "x"], 5, {})

    assert done.code == 127 and done.output.startswith("/nonexistent/program could not be run")


def test_a_program_is_given_exactly_the_environment_that_was_made_for_it() -> None:
    done = upd.run_command([sys.executable, "-c", "import os; print(sorted(os.environ))"], 30, {"ONLY": "this"})

    assert "ONLY" in done.output and "PATH" not in done.output and "HOME" not in done.output


class _Health(BaseHTTPRequestHandler):
    def do_GET(self) -> None:  # noqa: N802
        if self.path == "/healthz":
            body = b'{"status": "ok", "version": "1.2.3"}'
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        else:
            self.send_response(503)
            self.send_header("Content-Length", "0")
            self.end_headers()

    def log_message(self, *args) -> None:  # noqa: ANN002
        pass


def test_the_server_is_asked_over_http_on_this_computer_and_an_answer_that_is_not_one_is_a_zero(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("HTTP_PROXY", "http://127.0.0.1:9")  # (a proxy of the environment would be asked, and nobody is there)
    monkeypatch.setenv("http_proxy", "http://127.0.0.1:9")
    monkeypatch.delenv("no_proxy", raising=False)  # (a list of hosts that need no proxy would let the request through, and show nothing)
    monkeypatch.delenv("NO_PROXY", raising=False)
    server = HTTPServer(("127.0.0.1", 0), _Health)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        port = server.server_address[1]
        assert upd.http_get(f"http://127.0.0.1:{port}/healthz", 5) == (200, b'{"status": "ok", "version": "1.2.3"}')
        assert upd.http_get(f"http://127.0.0.1:{port}/other", 5) == (503, b"")
    finally:
        server.shutdown()
        server.server_close()
    assert upd.http_get(f"http://127.0.0.1:{port}/healthz", 2) == (0, b"")  # (nobody is listening now)


# ============================================================================================================================== the program itself


def test_the_program_takes_no_arguments_and_only_root_may_run_it(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    assert upd.main(["--force"]) == 2 and "takes no arguments" in capsys.readouterr().err
    monkeypatch.setattr(upd.os, "geteuid", lambda: 1000)
    assert upd.main([]) == 2 and "has to be run as root" in capsys.readouterr().err


def test_run_by_root_the_program_does_one_update_and_ends_with_its_code(monkeypatch: pytest.MonkeyPatch) -> None:
    class Stand:
        def go(self) -> int:
            return 7

    monkeypatch.setattr(upd.os, "geteuid", lambda: 0)
    monkeypatch.setattr(upd, "Update", Stand)

    assert upd.main([]) == 7


def test_the_program_is_python_that_runs_where_the_unit_says_and_uses_no_shell_and_no_other_address() -> None:
    text = SCRIPT.read_text(encoding="utf-8")

    assert text.startswith("#!/usr/bin/python3\n") and os.access(SCRIPT, os.X_OK)
    for forbidden in ("shell=True", "os.system", "os.popen", "eval(", "exec(", "pickle", "yaml"):
        assert forbidden not in text, forbidden
    assert text.count("https://") == 1  # (the one address a release is fetched from; the program asks the server it updates at its own address and nothing else)
    assert subprocess.run([sys.executable, "-m", "py_compile", str(SCRIPT)], check=False, capture_output=True).returncode == 0


def test_the_updater_is_stdlib_only() -> None:
    import ast

    tree = ast.parse(SCRIPT.read_text(encoding="utf-8"))
    imported = {alias.name.split(".")[0] for node in ast.walk(tree) if isinstance(node, ast.Import) for alias in node.names}
    imported |= {node.module.split(".")[0] for node in ast.walk(tree) if isinstance(node, ast.ImportFrom) and node.module}

    assert imported <= set(sys.stdlib_module_names), imported - set(sys.stdlib_module_names)

"""The files that set a server up (the service, the example config, the install guide) must agree with each other and with the program."""

from __future__ import annotations

import configparser
import os
import shutil
import subprocess
import tomllib
from pathlib import Path, PurePosixPath

import pytest

from musictoolkit import __version__, backup, transcode, updates
from musictoolkit import server as server_ops
from musictoolkit.config import load_config

PACKAGING = Path(__file__).resolve().parent.parent / "packaging" / "linux"


def _unit() -> configparser.ConfigParser:
    parser = configparser.ConfigParser(interpolation=None, strict=False)
    parser.optionxform = str  # (the keys of a unit are case-sensitive)
    parser.read(PACKAGING / "musictoolkit.service", encoding="utf-8")
    return parser


def test_the_example_config_is_one_a_server_can_start_from() -> None:
    config = load_config(PACKAGING / "config.example.toml")
    assert config.library.roots == ["/srv/music/library"]
    assert (config.server.host, config.server.port) == ("127.0.0.1", 4533)
    assert server_ops.allowed_names(config.server.host, config.server.allowed_hosts) == ["musicpi.local"]
    assert (config.server.rescan_hours, config.server.login_days) == (6, 90)
    assert config.app.auto_update is False and config.app.rescan_on_launch is True
    assert Path(config.database.path) == PACKAGING / "data" / "library.db"  # (relative to the config file's own folder, as ever)
    assert Path(config.logging.dir) == PACKAGING / "logs"


def test_the_service_runs_the_server_as_its_own_account_on_the_data_folder_after_the_drive_is_there() -> None:
    unit = _unit()
    service = unit["Service"]
    assert service["ExecStart"] == "/opt/musictoolkit/venv/bin/mtk --config /var/lib/musictoolkit/config.toml serve"
    assert unit["Unit"]["RequiresMountsFor"] == "/srv/music"
    assert (service["User"], service["Group"], service["SupplementaryGroups"], service["UMask"]) == ("mtk", "mtk", "music", "0002")
    assert service["EnvironmentFile"] == "-/etc/musictoolkit.env"  # (the dash: the file is optional, the server then makes its own token)
    assert service["Restart"] == "on-failure"
    assert unit["Install"]["WantedBy"] == "multi-user.target"


def test_the_service_may_write_only_the_music_and_its_own_data() -> None:
    service = _unit()["Service"]
    assert (service["ProtectSystem"], service["NoNewPrivileges"], service["PrivateTmp"], service["ProtectHome"]) == ("strict", "yes", "yes", "yes")
    writable = service["ReadWritePaths"].split()
    assert writable == ["/srv/music", "/var/lib/musictoolkit"]
    config = load_config(PACKAGING / "config.example.toml")
    assert all(any(root == place or root.startswith(place + "/") for place in writable) for root in config.library.roots)  # (the library is inside what it may write)
    assert service["ExecStart"].split()[2] == "/var/lib/musictoolkit/config.toml"  # (so the data folder, which holds the config, the database and the token, is the second)


def test_the_example_config_puts_copies_of_the_database_on_the_music_drive_where_the_service_may_write_and_the_guide_says_how_to_make_the_folder() -> None:
    raw = tomllib.loads((PACKAGING / "config.example.toml").read_text(encoding="utf-8"))["database"]  # (as written: a load would make a path of the platform's kind)
    assert (raw["backup_hours"], raw["backup_keep"], raw["backup_folders"]) == (24, 7, ["/srv/music/backups"])
    backup.settings_of(load_config(PACKAGING / "config.example.toml").database)  # (and is a setting the server starts with)
    writable = _unit()["Service"]["ReadWritePaths"].split()
    assert all(any(folder == place or folder.startswith(place + "/") for place in writable) for folder in raw["backup_folders"])  # (the music drive: inside what it may write)
    make = "sudo install -d -o mtk -g music -m 2775 /srv/music/backups"
    assert make in (PACKAGING / "config.example.toml").read_text(encoding="utf-8") and make in (PACKAGING / "README.md").read_text(encoding="utf-8")
    assert _unit()["Service"]["SupplementaryGroups"] == "music"  # (the group the folder is made for)


def test_the_example_config_has_the_settings_for_converting_songs_as_the_program_has_them_and_the_guide_names_them_and_the_folder_they_are_kept_in() -> None:
    raw = tomllib.loads((PACKAGING / "config.example.toml").read_text(encoding="utf-8"))["server"]
    assert (raw["ffmpeg"], raw["transcode_cache_mb"], raw["transcode_jobs"]) == ("", transcode.DEFAULT_CACHE_MB, transcode.DEFAULT_JOBS) == ("", 2048, 2)
    assert transcode.settings_of(load_config(PACKAGING / "config.example.toml").server) == transcode.Settings()  # (and is a setting the server starts with)
    guide = (PACKAGING / "README.md").read_text(encoding="utf-8")
    for word in ("sudo apt install ffmpeg", "transcode_cache_mb", "transcode_jobs", "/var/lib/musictoolkit/cache/transcode", "*Streaming quality*"):
        assert word in guide, word


def test_the_example_environment_file_has_an_empty_token_and_says_how_to_make_one() -> None:
    lines = (PACKAGING / "musictoolkit.env.example").read_text(encoding="utf-8").splitlines()
    assert [line for line in lines if not line.startswith("#")] == ["MTK_TOKEN="]
    assert any("openssl rand -hex 32" in line for line in lines)


def test_the_install_guide_names_the_same_places_as_the_service_and_the_version_it_installs() -> None:
    guide = (PACKAGING / "README.md").read_text(encoding="utf-8")
    for place in ("/opt/musictoolkit/venv", "/var/lib/musictoolkit", "/srv/music/library", "/srv/music/library/_new", "/srv/music/exports", "musictoolkit.service"):
        assert place in guide, place
    # The program has no inbox: it looks for music only in the library folders, and Organize files moves only songs it already knows, inside one. A guide that
    # sent new music to a folder of its own would send it where nothing happens.
    assert "/srv/music/inbox" not in guide
    # The new music is opened by the app (Add music), and the guide says what that does with a zip, and where the trash of a server is: a zip put there takes its room
    # until the trash is emptied, which is the one thing about it that cannot be seen from the page.
    for word in ("*Library tools, Add music, Unpack*", "`_new` itself stays", "/srv/music/.Trash-", "*Delete it*", "*Keep it in _unpacked*", "whole or not at all", "points outside the folder"):
        assert word in guide, word
    assert "unzip" not in guide  # (no zip is opened by hand any more)
    # The share that goes straight to the folder Add music looks at (a download saved anywhere else is not found), in the Samba settings and in every way of copying
    assert r"[incoming]\n   path = /srv/music/library/_new" in guide and r"sudo install -d -o mtk -g music -m 2775 /srv/music/library/_new" in guide
    assert r"robocopy" in guide and "\\\\musicpi\\incoming" in guide and "smb://musicpi/incoming" in guide
    # What Settings, Diagnostics says of the computer, and what to do about each thing it says that needs a command
    for word in ("sudo usermod -aG video mtk", "Power supply", "mounted read-only", "sudo -H -u mtk trash-empty", "the trash holds"):
        assert word in guide, word
    assert f"--branch v{__version__} " in guide  # (the guide installs the release it came with)
    assert "mtk --config /var/lib/musictoolkit/config.toml token --url" in guide
    assert _unit()["Service"]["ExecStart"].split()[0] in guide


# --- The guide's Update block, run for real with stand-ins for the programs it calls -------------------------------------------------------------
# A person pastes the block into a terminal on the server. What it must never do is stop the service for an update that cannot be made (a step
# before it failed), or leave the service stopped (the install failed): this runs the block as the guide has it, and writes down what was asked.

_STUBS = {
    # `sudo` is every privileged command of the block; the stand-in says which one it was asked for
    "sudo": """case "$*" in
  *"backup now"*) kind=backup ;;
  *"systemctl stop"*) kind=stop ;;
  *"systemctl start"*) kind=start ;;
  *"pip install"*) kind=pip ;;
  *) kind=other ;;
esac""",
    "git": """kind=$1
case " $FAIL " in *" clone "*) ;; *) if [ "$kind" = clone ]; then mkdir -p custom-music-application; fi ;; esac""",
    "curl": "kind=curl",
    "sleep": "kind=sleep",
}
NO_BASH = os.name == "nt" or shutil.which("bash") is None
ALL_WELL = ["backup", "fetch", "checkout", "stop", "pip", "start", "curl"]
CLONE_OF = "clone --depth 1 --branch v9.9.9 https://github.com/CBlasingameLLC/custom-music-application.git"


def _update_block() -> str:
    """The commands under *Update* in the guide, with the version a person would put in."""
    section = (PACKAGING / "README.md").read_text(encoding="utf-8").split("\n## Update\n", 1)[1]
    return section.split("```bash\n", 1)[1].split("\n```", 1)[0].replace("vX.Y.Z", "v9.9.9")


def _run_update(tmp_path: Path, *, folder: bool, fail: str = "") -> tuple[list[tuple[str, str, str]], str]:
    """Run the block in a home folder with or without the clone in it; `fail` names the steps (backup, clone, fetch, checkout, stop, pip, start, curl)
    that are to fail. Returns, in order, each program's step, the folder it was run in and what it was asked, and what the block printed as errors."""
    home, bin_dir, log = tmp_path / "home", tmp_path / "bin", tmp_path / "log"
    for place in (home, bin_dir, tmp_path / "elsewhere"):
        place.mkdir()
    if folder:
        (home / "custom-music-application").mkdir()
    for name, find_kind in _STUBS.items():
        stub = bin_dir / name
        stub.write_text(
            f'#!/bin/bash\n{find_kind}\necho "$kind|$PWD|$*" >> "$LOG"\ncase " $FAIL " in *" $kind "*) exit 1 ;; esac\nexit 0\n', encoding="utf-8"
        )
        stub.chmod(0o755)
    env = {"HOME": str(home), "PATH": f"{bin_dir}:/usr/bin:/bin", "LOG": str(log), "FAIL": fail}
    done = subprocess.run([shutil.which("bash") or "bash", "-c", _update_block()], check=False, env=env, cwd=tmp_path / "elsewhere", capture_output=True, timeout=60)
    assert done.returncode in (0, 1), done.stderr.decode()
    lines = log.read_text(encoding="utf-8").splitlines() if log.exists() else []
    return [tuple(line.split("|", 2)) for line in lines], done.stderr.decode()  # type: ignore[misc]


@pytest.mark.skipif(NO_BASH, reason="the guide is for a Linux server and its block is bash")
@pytest.mark.parametrize(
    ("folder", "fail", "steps"),
    [
        pytest.param(True, "", ALL_WELL, id="the folder is there: updated in place"),
        pytest.param(False, "", ["backup", "clone", *ALL_WELL[1:]], id="the folder is not there: the release is cloned again"),
        # a step before the service is stopped fails: the service is never stopped, and starting what is running changes nothing
        pytest.param(True, "backup", ["backup", "start", "curl"], id="no copy of the database: nothing is stopped"),
        pytest.param(False, "clone", ["backup", "clone", "start", "curl"], id="the clone fails: nothing is stopped"),
        pytest.param(True, "fetch", ["backup", "fetch", "start", "curl"], id="no network: nothing is stopped"),
        pytest.param(True, "checkout", ["backup", "fetch", "checkout", "start", "curl"], id="a version that does not exist: nothing is stopped"),
        pytest.param(True, "stop", ["backup", "fetch", "checkout", "stop", "start", "curl"], id="the service does not stop: nothing is installed"),
        # the install fails with the service stopped: it is started again
        pytest.param(True, "pip", ["backup", "fetch", "checkout", "stop", "pip", "start", "curl"], id="the install fails: the service is started again"),
        # the service that does not answer: ten tries, two seconds apart, and then the block ends
        pytest.param(True, "curl", [*ALL_WELL[:-1], *["curl", "sleep"] * 10], id="no answer: ten tries"),
    ],
)
def test_the_guides_update_block_never_stops_the_service_for_an_update_it_cannot_make_and_never_leaves_it_stopped(
    tmp_path: Path, folder: bool, fail: str, steps: list[str]
) -> None:
    asked, _ = _run_update(tmp_path, folder=folder, fail=fail)
    assert [kind for kind, _, _ in asked] == steps


@pytest.mark.skipif(NO_BASH, reason="the guide is for a Linux server and its block is bash")
@pytest.mark.parametrize("folder", [True, False])
def test_the_guides_update_block_installs_the_version_asked_for_from_the_folder_of_the_program_and_clones_into_the_home_folder(
    tmp_path: Path, folder: bool
) -> None:
    done, errors = _run_update(tmp_path, folder=folder)
    asked = {kind: (Path(where).resolve(), args) for kind, where, args in done}
    home = (tmp_path / "home").resolve()
    assert errors == ""  # ("No such file or directory" for the folder that is cloned again would look like a failure to the person)
    # `pip install --upgrade .` is run in the clone (the "." is that folder), wherever the person started the block from
    assert asked["pip"] == (home / "custom-music-application", "/opt/musictoolkit/venv/bin/pip install --upgrade .")
    assert asked["checkout"][1] == "checkout v9.9.9" and asked["fetch"][1] == "fetch --tags"
    assert asked["backup"][1] == "-u mtk /opt/musictoolkit/venv/bin/mtk --config /var/lib/musictoolkit/config.toml backup now"  # (as the service's own account)
    assert asked["curl"][1] == "-sf http://127.0.0.1:4533/healthz"  # (-f: an error page is not an answer)
    assert asked["stop"][1] == "systemctl stop musictoolkit" and asked["start"][1] == "systemctl start musictoolkit"
    if folder:
        assert "clone" not in asked
    else:
        assert asked["clone"] == (home, CLONE_OF)  # (in the home folder, not in the folder the person happened to be in)


@pytest.mark.skipif(NO_BASH, reason="the guide is for a Linux server and its block is bash")
def test_the_guides_update_block_waits_two_seconds_between_the_ten_tries_of_the_health_check(tmp_path: Path) -> None:
    done, _ = _run_update(tmp_path, folder=True, fail="curl")
    assert [args for kind, _, args in done if kind == "sleep"] == ["2"] * 10


# --- The updater (0.23.0): the app asks, systemd starts a program that runs as root. The two units, the program and the app's half name the same files ----------------------------


def _updater_unit(name: str) -> configparser.ConfigParser:
    parser = configparser.ConfigParser(interpolation=None, strict=False)
    parser.optionxform = str
    parser.read(PACKAGING / name, encoding="utf-8")
    return parser


def _updater():
    from tests.test_updater_helper import upd  # noqa: PLC0415

    return upd


def test_the_path_unit_watches_the_file_the_app_writes_in_the_data_folder_and_starts_the_service_of_the_updater() -> None:
    unit = _updater_unit("musictoolkit-update.path")
    watched = PurePosixPath(unit["Path"]["PathExists"])

    assert unit["Path"]["Unit"] == "musictoolkit-update.service" and unit["Install"]["WantedBy"] == "multi-user.target"
    assert watched.name == updates.REQUEST_NAME  # (what the app writes)
    data_folder = PurePosixPath(_unit()["Service"]["ExecStart"].split()[2]).parent  # (the config's folder: the one the server may write in)
    assert watched.parent == data_folder
    assert any(str(data_folder) == place for place in _unit()["Service"]["ReadWritePaths"].split())
    assert _updater().Places().request.as_posix() == str(watched)


def test_the_service_of_the_updater_runs_once_as_root_and_gives_the_app_a_folder_to_read_what_it_says_in() -> None:
    unit = _updater_unit("musictoolkit-update.service")
    service = unit["Service"]

    assert service["Type"] == "oneshot" and service["ExecStart"] == "/usr/local/sbin/musictoolkit-update"
    assert "User" not in service and "Group" not in service and "Install" not in unit  # (root; and never started at boot, only by the path unit)
    assert (service["RuntimeDirectory"], service["RuntimeDirectoryMode"], service["RuntimeDirectoryPreserve"]) == ("musictoolkit-update", "0755", "yes")
    assert (PurePosixPath("/run") / service["RuntimeDirectory"] / "status.json").as_posix() == updates.STATUS.as_posix()  # (the app reads where the updater writes)
    assert (service["CacheDirectory"], service["CacheDirectoryMode"]) == ("musictoolkit-update", "0700")
    assert (PurePosixPath("/var/cache") / service["CacheDirectory"]).as_posix() == _updater().Places().work.as_posix()
    assert service["UMask"] == "0022"  # (what pip writes is to be read by the account the server runs as)
    assert (service["PrivateTmp"], service["ProtectHome"], service["NoNewPrivileges"]) == ("yes", "yes", "yes")
    assert service["TimeoutStartSec"] == "45min" and updates.SILENT_FOR < 45 * 60 + 600  # (the app calls a run that has been quiet for longer than that stopped)


def test_the_updater_updates_the_program_the_service_runs_and_the_app_looks_where_the_updater_installs() -> None:
    upd = _updater()
    places = upd.Places()
    service = _unit()["Service"]

    assert PurePosixPath(service["ExecStart"].split()[0]) == PurePosixPath(places.venv.as_posix()) / "bin" / "mtk"
    assert places.data.as_posix() == str(PurePosixPath(service["ExecStart"].split()[2]).parent) and places.config.as_posix() == service["ExecStart"].split()[2]
    assert places.service == "musictoolkit" and places.account == service["User"]
    assert places.status.as_posix() == updates.STATUS.as_posix()
    assert {destination.as_posix() for _, destination, _ in places.refresh} == {updates.HELPER.as_posix(), *(unit.as_posix() for unit in updates.UNITS)}
    for source, destination, mode in places.refresh:
        assert (PACKAGING.parent.parent / source).is_file() and PurePosixPath(source).name == destination.name
        assert (mode & 0o111 != 0) == (destination.name == "musictoolkit-update")  # (only the program runs)


def test_the_updater_and_the_app_agree_on_what_a_release_is_called_where_it_is_fetched_from_and_what_the_status_file_is() -> None:
    upd = _updater()

    assert (upd.TAG.pattern, upd.TAG.flags) == (updates.TAG.pattern, updates.TAG.flags)
    assert upd.REPO == f"https://github.com/{updates.REPO}.git" and upd.FORMAT == updates.FORMAT == 1
    assert set(updates.STATES) == {"running", "done", "refused", "rolled-back", "broken"}
    for state in updates.STATES:  # (every state the app understands is one the updater says, and the updater says no other)
        assert f'"{state}"' in (PACKAGING / "musictoolkit-update").read_text(encoding="utf-8")
    assert upd.REQUEST_BYTES >= len("v9999.9999.9999\n")  # (the longest name a release can have fits in a request)


def test_the_install_block_of_the_guide_puts_each_file_of_the_updater_where_the_program_and_the_app_expect_it() -> None:
    guide = (PACKAGING / "README.md").read_text(encoding="utf-8")
    block = guide.split("## Update from the app (0.23.0)\n", 1)[1].split("```bash\n", 1)[1].split("\n```", 1)[0]

    assert f"sudo install -m 0755 packaging/linux/musictoolkit-update {updates.HELPER.as_posix()}" in block  # (a path of the server, on whatever system this is run)
    for unit in updates.UNITS:
        assert f"packaging/linux/{unit.name}" in block and unit.parent.as_posix() + "/" in block
    assert "sudo systemctl daemon-reload && sudo systemctl enable --now musictoolkit-update.path" in block
    for words in ("venv.previous", "journalctl -u musictoolkit-update", "/var/lib/musictoolkit/update-request", "/run/musictoolkit-update/status.json", "does not change the service's own unit"):
        assert words in guide, words


def complaints_about_the_units(output: str) -> list[str]:
    """What `systemd-analyze verify` says about these two units. It also says things about the system's own units that the unit files it was given pull in (a runner's
    xfs_scrub_all.service that still has CPUAccounting=, for one), which are not ours; and that the program is not there, which it is not on a computer that is not a server."""
    return [line for line in output.splitlines() if "musictoolkit-update" in line and "is not executable" not in line]


def test_only_what_systemd_says_about_our_own_units_is_a_complaint() -> None:
    said = "\n".join([
        "/usr/lib/systemd/system/xfs_scrub_all.service:26: Support for option CPUAccounting= has been removed and it is ignored",  # (what a CI runner said, and it is not ours)
        "/usr/lib/systemd/system/system-xfs_scrub.slice:15: Support for option CPUAccounting= has been removed and it is ignored",
        "/tmp/x/musictoolkit-update.service: Command /usr/local/sbin/musictoolkit-update is not executable: No such file or directory",
        "/tmp/x/musictoolkit-update.service:12: Unknown key name 'Foo' in section 'Service', ignoring.",
        "/tmp/x/musictoolkit-update.path:7: Failed to parse boolean value, ignoring: maybe",
        "",
    ])

    assert complaints_about_the_units(said) == [
        "/tmp/x/musictoolkit-update.service:12: Unknown key name 'Foo' in section 'Service', ignoring.",
        "/tmp/x/musictoolkit-update.path:7: Failed to parse boolean value, ignoring: maybe",
    ]
    assert complaints_about_the_units("") == []


@pytest.mark.skipif(shutil.which("systemd-analyze") is None, reason="systemd is not installed")
def test_systemd_finds_nothing_wrong_with_the_two_units_but_a_program_that_is_not_installed_here(tmp_path: Path) -> None:
    for name in ("musictoolkit-update.service", "musictoolkit-update.path"):
        shutil.copy(PACKAGING / name, tmp_path / name)

    done = subprocess.run(["systemd-analyze", "verify", "--man=no", str(tmp_path / "musictoolkit-update.service"), str(tmp_path / "musictoolkit-update.path")], capture_output=True, encoding="utf-8", check=False, timeout=60)

    complaints = complaints_about_the_units(done.stdout + done.stderr)
    assert complaints == [], complaints  # (a directive it does not know, or a value it cannot read, would be here)

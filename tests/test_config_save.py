"""Saving the config when several saves arrive together: the Settings page sends one request per field, and the server answers them on separate threads."""

from __future__ import annotations

import os
import threading
import tomllib
from dataclasses import asdict

from musictoolkit import config as config_module
from musictoolkit.config import Config, load_config, save_config


def _save_together(path, config, monkeypatch, saves: int = 2) -> list[BaseException]:
    """Run `saves` saves at the same moment, and make each one's rename wait until every save has written its file (when they can: a save that is
    made to wait its turn cannot arrive, and the wait is given up). Returns what went wrong in any of them."""
    real_replace = os.replace
    meeting = threading.Barrier(saves, timeout=0.4)

    def replace_together(source, target):
        try:
            meeting.wait()
        except threading.BrokenBarrierError:
            pass  # (saves that take turns never meet: this is how they are meant to run)
        real_replace(source, target)

    monkeypatch.setattr(config_module.os, "replace", replace_together)
    problems: list[BaseException] = []

    def one(n: int) -> None:
        try:
            save_config(path, config)
        except BaseException as error:  # noqa: BLE001 - whatever it was is what the test reports
            problems.append(error)

    threads = [threading.Thread(target=one, args=(n,)) for n in range(saves)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(10)
    return problems


def test_saves_that_arrive_together_all_succeed(tmp_path, monkeypatch) -> None:
    # Before: every save wrote one file, `config.toml.tmp`, and renamed it; the second rename found nothing there (FileNotFoundError, a 500).
    path = tmp_path / "config.toml"
    config = Config()
    config.app.rescan_on_launch = False

    problems = _save_together(path, config, monkeypatch, saves=3)

    assert problems == []
    assert tomllib.loads(path.read_text(encoding="utf-8")) == asdict(config)


def test_the_file_left_is_whole_and_no_temp_file_is_left_beside_it(tmp_path, monkeypatch) -> None:
    path = tmp_path / "config.toml"
    config = Config()

    _save_together(path, config, monkeypatch)

    assert load_config(path) == config
    assert sorted(p.name for p in tmp_path.iterdir()) == ["config.toml"]


def test_a_save_that_fails_leaves_the_old_file_and_no_temp_file(tmp_path, monkeypatch) -> None:
    path = tmp_path / "config.toml"
    first = Config()
    save_config(path, first)
    before = path.read_bytes()

    def refused(source, target):
        raise PermissionError("the file is in use")

    monkeypatch.setattr(config_module.os, "replace", refused)
    second = Config()
    second.app.rescan_on_launch = not first.app.rescan_on_launch
    try:
        save_config(path, second)
    except PermissionError:
        pass
    else:
        raise AssertionError("the failure was swallowed")

    assert path.read_bytes() == before
    assert sorted(p.name for p in tmp_path.iterdir()) == ["config.toml"]

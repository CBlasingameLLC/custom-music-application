"""The `[jam]` settings of config.toml: what they are by default, how a wrong one is said, that the server will not start with it, and that nothing over HTTP can change them
(`tailscale` names a command that is run: it is a thing for the person who owns the server, not for whoever is signed in)."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest
from typer.testing import CliRunner

from musictoolkit import server as server_ops
from musictoolkit.cli import app as cli_app
from musictoolkit.config import Config, JamConfig, load_config, save_config
from musictoolkit.jam.settings import JamSettingsError, settings_of
from tests.conftest import build_web


def jam(**fields) -> SimpleNamespace:
    return SimpleNamespace(**{"enabled": True, "port": 8765, "funnel_port": 8443, "tailscale": "tailscale", "hours": 12, "max_guests": 12, "max_waiting": 3, **fields})


# ------------------------------------------------------------------------------------------------------------------------- what they are


def test_the_jam_section_has_these_settings_when_nothing_is_said(tmp_path: Path) -> None:
    section = Config().jam
    assert (section.enabled, section.port, section.funnel_port, section.tailscale, section.hours, section.max_guests, section.max_waiting) == (True, 8765, 8443, "tailscale", 12, 12, 3)
    assert load_config(tmp_path / "missing.toml").jam == JamConfig()


def test_the_jam_section_is_read_saved_and_unknown_keys_are_ignored(tmp_path: Path) -> None:
    path = tmp_path / "config.toml"
    path.write_text('[jam]\nenabled = false\nport = 9000\nfunnel_port = 10000\ntailscale = "/usr/bin/tailscale"\nhours = 3.5\nmax_guests = 5\nmax_waiting = 2\nfuture = true\n', encoding="utf-8")
    read = load_config(path)
    assert read.jam == JamConfig(False, 9000, 10000, "/usr/bin/tailscale", 3.5, 5, 2)
    save_config(path, read)
    assert load_config(path).jam == read.jam


def test_a_config_written_before_the_jam_section_still_loads(tmp_path: Path) -> None:
    path = tmp_path / "config.toml"
    path.write_text('[library]\nroots = ["/music"]\n', encoding="utf-8")
    loaded = load_config(path)
    assert loaded.library.roots == ["/music"] and loaded.jam == JamConfig()


def test_the_jam_settings_cannot_be_seen_or_changed_over_http(tmp_path: Path) -> None:
    web = build_web(tmp_path, None)
    assert "jam" not in web.client.get("/api/settings").json()
    refused = web.client.put("/api/settings", json={"jam": {"tailscale": "/tmp/anything"}})
    assert refused.status_code == 422 and "jam" in refused.json()["detail"]
    assert web.config.jam.tailscale == "tailscale"


def test_the_example_config_of_a_server_is_a_jam_that_can_start(tmp_path: Path) -> None:
    example = Path(__file__).resolve().parents[1] / "packaging" / "linux" / "config.example.toml"
    jam_section = load_config(example).jam
    assert jam_section == JamConfig()
    assert server_ops.jam_settings(jam_section, load_config(example).server.port).enabled is True


# ------------------------------------------------------------------------------------------------------------------------- what a wrong one says


@pytest.mark.parametrize("fields,said", [
    ({"enabled": "yes"}, "[jam] enabled must be true or false."),
    ({"enabled": 1}, "[jam] enabled must be true or false."),
    ({"funnel_port": 9000}, "[jam] funnel_port must be one of 443, 8443, 10000: those are the only ports Tailscale Funnel can listen on."),
    ({"funnel_port": True}, "[jam] funnel_port must be one of 443, 8443, 10000: those are the only ports Tailscale Funnel can listen on."),
    ({"funnel_port": 443.0}, "[jam] funnel_port must be one of 443, 8443, 10000: those are the only ports Tailscale Funnel can listen on."),
    ({"funnel_port": "8443"}, "[jam] funnel_port must be one of 443, 8443, 10000: those are the only ports Tailscale Funnel can listen on."),
    ({"tailscale": ""}, '[jam] tailscale must be the name or path of the tailscale command, in quotes, for example tailscale = "tailscale".'),
    ({"tailscale": "  "}, '[jam] tailscale must be the name or path of the tailscale command, in quotes, for example tailscale = "tailscale".'),
    ({"tailscale": 5}, '[jam] tailscale must be the name or path of the tailscale command, in quotes, for example tailscale = "tailscale".'),
    ({"hours": 0.5}, "[jam] hours must be a number from 1 to 72."),
    ({"hours": 73}, "[jam] hours must be a number from 1 to 72."),
    ({"hours": "long"}, "[jam] hours must be a number from 1 to 72."),
    ({"hours": True}, "[jam] hours must be a number from 1 to 72."),
    ({"port": 0}, "[jam] port must be a whole number from 1 to 65535."),
    ({"port": 65536}, "[jam] port must be a whole number from 1 to 65535."),
    ({"port": 87.5}, "[jam] port must be a whole number from 1 to 65535."),
    ({"port": True}, "[jam] port must be a whole number from 1 to 65535."),
    ({"max_guests": 0}, "[jam] max_guests must be a whole number from 1 to 50."),
    ({"max_guests": 51}, "[jam] max_guests must be a whole number from 1 to 50."),
    ({"max_waiting": 0}, "[jam] max_waiting must be a whole number from 1 to 10."),
    ({"max_waiting": 11}, "[jam] max_waiting must be a whole number from 1 to 10."),
])
def test_a_setting_that_is_wrong_is_said_in_words_with_what_would_do(fields: dict, said: str) -> None:
    with pytest.raises(JamSettingsError) as error:
        settings_of(jam(**fields))
    assert str(error.value) == said


@pytest.mark.parametrize("fields", [{"funnel_port": 443}, {"funnel_port": 10000}, {"hours": 1}, {"hours": 72}, {"hours": 0.0 + 1.5}, {"port": 1}, {"port": 65535}, {"max_guests": 1}, {"max_guests": 50},
                                    {"max_waiting": 1}, {"max_waiting": 10}, {"tailscale": " /opt/ts/bin/tailscale "}, {"enabled": False}])
def test_a_setting_at_the_edge_of_what_is_allowed_is_taken(fields: dict) -> None:
    found = settings_of(jam(**fields))
    assert all(getattr(found, name) == (value.strip() if isinstance(value, str) else float(value) if name == "hours" else value) for name, value in fields.items())


def test_a_server_with_no_jam_section_at_all_gets_the_usual_settings() -> None:
    found = settings_of(object())
    assert (found.enabled, found.port, found.funnel_port, found.tailscale, found.hours, found.max_guests, found.max_waiting) == (True, 8765, 8443, "tailscale", 12.0, 12, 3)


def test_the_guests_page_cannot_share_the_port_of_the_app_itself() -> None:
    with pytest.raises(server_ops.ServeError, match=r"^\[jam\] port is 4533, which is the port of the app itself \(\[server\] port\): the guests' page needs a port of its own\.$"):
        server_ops.jam_settings(jam(port=4533), 4533)
    assert server_ops.jam_settings(jam(port=4534), 4533).port == 4534
    assert server_ops.jam_settings(jam(port=4533, enabled=False), 4533).enabled is False, "a Jam that is switched off takes no port"


def test_a_wrong_setting_stops_the_server_with_the_words_of_the_setting() -> None:
    with pytest.raises(server_ops.ServeError, match=r"^\[jam\] hours must be a number from 1 to 72\.$"):
        server_ops.jam_settings(jam(hours=100), 4533)


# ------------------------------------------------------------------------------------------------------------------------- `mtk serve`


def config_with(tmp_path: Path, section: str = "", server: str = "") -> Path:
    path = tmp_path / "config.toml"
    path.write_text(f'[server]\n{server}\n[jam]\n{section}\n[database]\npath = "./data/library.db"\n[logging]\ndir = "./logs"\n', encoding="utf-8")
    return path


@pytest.fixture
def not_listening(monkeypatch: pytest.MonkeyPatch) -> dict:
    """`mtk serve` without really listening: whether it got as far as asking uvicorn to run, and the app it would run."""
    import uvicorn

    seen: dict = {"run": None, "app": None}
    monkeypatch.setattr(uvicorn, "run", lambda app, **options: seen.update(run=options, app=app))
    monkeypatch.delenv("MTK_TOKEN", raising=False)
    return seen


@pytest.mark.parametrize("line,said", [
    ("funnel_port = 9000", "[jam] funnel_port must be one of 443, 8443, 10000: those are the only ports Tailscale Funnel can listen on."),
    ('tailscale = ""', '[jam] tailscale must be the name or path of the tailscale command, in quotes, for example tailscale = "tailscale".'),
    ("hours = 0", "[jam] hours must be a number from 1 to 72."),
    ("max_guests = 100", "[jam] max_guests must be a whole number from 1 to 50."),
    ("port = 4533", "[jam] port is 4533, which is the port of the app itself ([server] port): the guests' page needs a port of its own."),
])
def test_serve_refuses_to_start_with_a_setting_for_a_jam_that_is_wrong_and_says_which(tmp_path: Path, not_listening: dict, line: str, said: str) -> None:
    result = CliRunner().invoke(cli_app, ["--config", str(config_with(tmp_path, line)), "serve", "--host", "127.0.0.1"])
    assert result.exit_code == 2 and f"Cannot start the server: {said}" in result.output
    assert not_listening["run"] is None and not (tmp_path / "server.token").exists()


def test_serve_starts_with_settings_for_a_jam_that_are_right_and_with_none_and_offers_a_jam(tmp_path: Path, not_listening: dict) -> None:
    for section in ("", 'port = 9100\nfunnel_port = 443\nhours = 6\nmax_guests = 20\nmax_waiting = 5\ntailscale = "/usr/bin/tailscale"'):
        result = CliRunner().invoke(cli_app, ["--config", str(config_with(tmp_path, section)), "serve", "--host", "127.0.0.1"])
        assert result.exit_code == 0, result.output
        assert not_listening["run"] is not None
        jam_manager = not_listening["app"].state.ctx.jam
        assert jam_manager is not None, "a server is where a Jam can be run"
        not_listening.update(run=None, app=None)


def test_serve_with_the_jam_switched_off_offers_none_and_does_not_mind_its_port(tmp_path: Path, not_listening: dict) -> None:
    result = CliRunner().invoke(cli_app, ["--config", str(config_with(tmp_path, "enabled = false\nport = 4533")), "serve", "--host", "127.0.0.1"])
    assert result.exit_code == 0, result.output
    assert not_listening["app"].state.ctx.jam is None


def test_the_desktop_app_offers_no_jam(tmp_path: Path) -> None:
    web = build_web(tmp_path, None)
    assert web.ctx.jam is None, "create_app makes a Jam only for a server that says so"

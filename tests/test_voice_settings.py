"""The `[voice]` settings of config.toml: what they are by default, how a wrong one is said, that the server will not start with it, and that nothing over HTTP can change them
(`speak_command` names a program that is run: it is a thing for the person who owns the server, not for whoever is signed in)."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest
from typer.testing import CliRunner

from musictoolkit import server as server_ops
from musictoolkit.cli import app as cli_app
from musictoolkit.config import Config, VoiceConfig, load_config, save_config
from musictoolkit.voice import settings as voice_settings
from musictoolkit.voice.settings import OFF, VoiceSettingsError, settings_of, split_command
from tests.conftest import build_web
from tests.fake_speak import command_line

FAKE = Path(__file__).parent / "fake_speak.py"


def voice(**fields) -> SimpleNamespace:
    return SimpleNamespace(**{"speak_command": "speak --out {out}", "model_url": "", "model_name": "", "model_timeout": 20, "speak_timeout": 60, "every": 4, "cache_mb": 64, **fields})


# ------------------------------------------------------------------------------------------------------------------------- what they are


def test_the_voice_section_has_these_settings_when_nothing_is_said(tmp_path: Path) -> None:
    section = Config().voice
    assert (section.speak_command, section.model_url, section.model_name, section.model_timeout, section.speak_timeout, section.every, section.cache_mb) == ("", "", "", 20, 60, 4, 64)
    assert load_config(tmp_path / "missing.toml").voice == VoiceConfig()


def test_the_voice_section_is_read_saved_and_unknown_keys_are_ignored(tmp_path: Path) -> None:
    path = tmp_path / "config.toml"
    path.write_text('[voice]\nspeak_command = "piper --output_file {out}"\nmodel_url = "http://127.0.0.1:8081/v1/chat/completions"\nmodel_name = "qwen"\nmodel_timeout = 7.5\nspeak_timeout = 30\nevery = 2\ncache_mb = 128\nfuture = true\n', encoding="utf-8")
    read = load_config(path)
    assert read.voice == VoiceConfig("piper --output_file {out}", "http://127.0.0.1:8081/v1/chat/completions", "qwen", 7.5, 30, 2, 128)
    save_config(path, read)
    assert load_config(path).voice == read.voice


def test_a_config_written_before_the_voice_section_still_loads(tmp_path: Path) -> None:
    path = tmp_path / "config.toml"
    path.write_text('[library]\nroots = ["/music"]\n', encoding="utf-8")
    loaded = load_config(path)
    assert loaded.library.roots == ["/music"] and loaded.voice == VoiceConfig()


def test_the_voice_settings_cannot_be_seen_or_changed_over_http(tmp_path: Path) -> None:
    web = build_web(tmp_path, None)
    assert "voice" not in web.client.get("/api/settings").json()
    refused = web.client.put("/api/settings", json={"voice": {"speak_command": "/tmp/anything {out}"}})
    assert refused.status_code == 422 and "voice" in refused.json()["detail"]
    assert web.config.voice.speak_command == ""


def test_the_example_config_of_a_server_has_no_voice_until_somebody_says_how(tmp_path: Path) -> None:
    example = Path(__file__).resolve().parents[1] / "packaging" / "linux" / "config.example.toml"
    section = load_config(example).voice
    assert section == VoiceConfig()
    assert settings_of(section).enabled is False
    assert "[voice]" in example.read_text(encoding="utf-8"), "the example shows where the voice is set up"


# ------------------------------------------------------------------------------------------------------------------------- what is made of them


def test_no_command_is_no_voice_and_the_numbers_are_the_usual_ones() -> None:
    found = settings_of(voice(speak_command=""))
    assert found.enabled is False and found.speak == ()
    assert found == OFF
    assert settings_of(object()) == OFF, "a server with no voice section at all has none"


def test_on_a_system_where_a_backslash_is_part_of_a_path_a_command_keeps_its_backslashes(monkeypatch: pytest.MonkeyPatch) -> None:
    command = r'C:\Program Files\Piper\piper.exe -m "C:\My Voices\en us.onnx" --output_file {out} --length-scale 1.1'
    assert split_command(command, windows=True) == (r"C:\Program", r"Files\Piper\piper.exe", "-m", r"C:\My Voices\en us.onnx", "--output_file", "{out}", "--length-scale", "1.1")
    quoted = r'"C:\Program Files\Piper\piper.exe" -m "C:\My Voices\en us.onnx" -f {out}'
    assert split_command(quoted, windows=True) == (r"C:\Program Files\Piper\piper.exe", "-m", r"C:\My Voices\en us.onnx", "-f", "{out}")
    assert split_command(r"C:/Piper/piper.exe --out={out} 'a b'", windows=True) == ("C:/Piper/piper.exe", "--out={out}", "a b")
    monkeypatch.setattr(voice_settings, "WINDOWS", True)
    assert settings_of(voice(speak_command=quoted)).speak == (r"C:\Program Files\Piper\piper.exe", "-m", r"C:\My Voices\en us.onnx", "-f", "{out}")
    with pytest.raises(VoiceSettingsError, match=r"^\[voice\] speak_command has a quote that is not closed\.$"):
        settings_of(voice(speak_command='"C:\\Piper\\piper.exe -f {out}'))


def test_on_a_system_where_a_backslash_escapes_it_does(monkeypatch: pytest.MonkeyPatch) -> None:
    assert split_command(r"piper -m a\ b.onnx -f {out}", windows=False) == ("piper", "-m", "a b.onnx", "-f", "{out}")
    monkeypatch.setattr(voice_settings, "WINDOWS", False)
    assert settings_of(voice(speak_command=r"piper -m a\ b.onnx -f {out}")).speak == ("piper", "-m", "a b.onnx", "-f", "{out}")
    assert split_command("piper -m 'a b.onnx' -f {out}") == ("piper", "-m", "a b.onnx", "-f", "{out}")


@pytest.mark.parametrize("blank", ["", " ", "   ", "\t", "\n", " \t\n "])
def test_a_command_of_nothing_but_blanks_is_no_voice(blank: str) -> None:
    found = settings_of(voice(speak_command=blank))
    assert found.enabled is False and found.speak == ()


def test_a_command_is_split_the_way_a_shell_would_and_keeps_a_path_with_spaces_in_one_piece() -> None:
    found = settings_of(voice(speak_command='piper --model "/opt/my voices/en us.onnx" --output_file {out} --length_scale 1.1'))
    assert found.enabled is True
    assert found.speak == ("piper", "--model", "/opt/my voices/en us.onnx", "--output_file", "{out}", "--length_scale", "1.1")


def test_the_file_to_write_may_be_part_of_an_argument() -> None:
    assert settings_of(voice(speak_command="speak --out={out}")).speak == ("speak", "--out={out}")


@pytest.mark.parametrize("url", ["http://127.0.0.1:8081/v1/chat/completions", "https://models.example.com/v1/chat/completions", "http://pi.local/x"])
def test_the_model_may_be_at_an_http_or_an_https_address(url: str) -> None:
    assert settings_of(voice(model_url=url)).model_url == url


def test_the_model_is_read_trimmed_and_may_be_at_https() -> None:
    found = settings_of(voice(model_url="  https://models.example.com/v1/chat/completions  ", model_name=" qwen2.5 "))
    assert (found.model_url, found.model_name) == ("https://models.example.com/v1/chat/completions", "qwen2.5")
    assert settings_of(voice(model_url="")).model_url == ""


# ------------------------------------------------------------------------------------------------------------------------- what a wrong one says


@pytest.mark.parametrize("fields,said", [
    ({"speak_command": 5}, '[voice] speak_command must be the command in quotes, for example speak_command = "piper --model /opt/piper/voice.onnx --output_file {out}".'),
    ({"speak_command": "speak 'unclosed {out}"}, "[voice] speak_command has a quote that is not closed."),
    ({"speak_command": "speak --out file.wav"}, "[voice] speak_command must have {out} in it: the WAV file that the program writes the sound to."),
    ({"model_url": 5}, '[voice] model_url must be an address in quotes, for example model_url = "http://127.0.0.1:8081/v1/chat/completions", or "" for no model.'),
    ({"model_url": "127.0.0.1:8081"}, '[voice] model_url must be an address that starts with http:// or https://, for example model_url = "http://127.0.0.1:8081/v1/chat/completions".'),
    ({"model_url": "ftp://example.com/x"}, '[voice] model_url must be an address that starts with http:// or https://, for example model_url = "http://127.0.0.1:8081/v1/chat/completions".'),
    ({"model_url": "http://"}, '[voice] model_url must be an address that starts with http:// or https://, for example model_url = "http://127.0.0.1:8081/v1/chat/completions".'),
    ({"model_name": 5}, '[voice] model_name must be text in quotes (the name the model server expects, or "" if it takes any).'),
    ({"model_timeout": 0.5}, "[voice] model_timeout must be a number from 1 to 120."),
    ({"model_timeout": 121}, "[voice] model_timeout must be a number from 1 to 120."),
    ({"model_timeout": "slow"}, "[voice] model_timeout must be a number from 1 to 120."),
    ({"model_timeout": True}, "[voice] model_timeout must be a number from 1 to 120."),
    ({"speak_timeout": 4}, "[voice] speak_timeout must be a number from 5 to 300."),
    ({"speak_timeout": 301}, "[voice] speak_timeout must be a number from 5 to 300."),
    ({"speak_timeout": True}, "[voice] speak_timeout must be a number from 5 to 300."),
    ({"every": 0}, "[voice] every must be a whole number from 1 to 50."),
    ({"every": 51}, "[voice] every must be a whole number from 1 to 50."),
    ({"every": 2.5}, "[voice] every must be a whole number from 1 to 50."),
    ({"every": True}, "[voice] every must be a whole number from 1 to 50."),
    ({"cache_mb": 0}, "[voice] cache_mb must be a whole number from 1 to 2048."),
    ({"cache_mb": 2049}, "[voice] cache_mb must be a whole number from 1 to 2048."),
    ({"cache_mb": 64.0}, "[voice] cache_mb must be a whole number from 1 to 2048."),
])
def test_a_setting_that_is_wrong_is_said_in_words_with_what_would_do(fields: dict, said: str) -> None:
    with pytest.raises(VoiceSettingsError) as error:
        settings_of(voice(**fields))
    assert str(error.value) == said


@pytest.mark.parametrize("fields", [{"model_timeout": 1}, {"model_timeout": 120}, {"model_timeout": 1.5}, {"speak_timeout": 5}, {"speak_timeout": 300}, {"every": 1}, {"every": 50}, {"cache_mb": 1}, {"cache_mb": 2048}])
def test_a_setting_at_the_edge_of_what_is_allowed_is_taken(fields: dict) -> None:
    found = settings_of(voice(**fields))
    assert all(getattr(found, name) == value for name, value in fields.items())
    assert all(isinstance(getattr(found, name), float) for name in fields if name.endswith("timeout")), "a time is a number of seconds, with a fraction if it has one"
    assert all(isinstance(getattr(found, name), int) for name in fields if name in ("every", "cache_mb"))


def test_a_wrong_setting_stops_the_server_with_the_words_of_the_setting() -> None:
    with pytest.raises(server_ops.ServeError, match=r"^\[voice\] every must be a whole number from 1 to 50\.$"):
        server_ops.voice_settings(voice(every=100))
    assert server_ops.voice_settings(voice(every=3)).every == 3


# ------------------------------------------------------------------------------------------------------------------------- `mtk serve` and the app


def config_with(tmp_path: Path, section: str = "") -> Path:
    path = tmp_path / "config.toml"
    path.write_text(f'[server]\n[voice]\n{section}\n[database]\npath = "./data/library.db"\n[logging]\ndir = "./logs"\n', encoding="utf-8")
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
    ('speak_command = "speak --out file.wav"', "[voice] speak_command must have {out} in it: the WAV file that the program writes the sound to."),
    ('model_url = "localhost:8081"', '[voice] model_url must be an address that starts with http:// or https://, for example model_url = "http://127.0.0.1:8081/v1/chat/completions".'),
    ("every = 0", "[voice] every must be a whole number from 1 to 50."),
    ("cache_mb = 5000", "[voice] cache_mb must be a whole number from 1 to 2048."),
])
def test_serve_refuses_to_start_with_a_setting_for_the_voice_that_is_wrong_and_says_which(tmp_path: Path, not_listening: dict, line: str, said: str) -> None:
    result = CliRunner().invoke(cli_app, ["--config", str(config_with(tmp_path, line)), "serve", "--host", "127.0.0.1"])
    assert result.exit_code == 2 and f"Cannot start the server: {said}" in result.output
    assert not_listening["run"] is None and not (tmp_path / "server.token").exists()


def test_serve_starts_with_no_voice_and_with_one_and_makes_a_voice_only_for_the_one(tmp_path: Path, not_listening: dict) -> None:
    result = CliRunner().invoke(cli_app, ["--config", str(config_with(tmp_path)), "serve", "--host", "127.0.0.1"])
    assert result.exit_code == 0, result.output
    assert not_listening["app"].state.ctx.voice is None, "no command, no voice"
    not_listening.update(run=None, app=None)
    command = f"speak_command = {json.dumps(command_line(sys.executable, str(FAKE), '{out}'))}\nevery = 2"
    result = CliRunner().invoke(cli_app, ["--config", str(config_with(tmp_path, command)), "serve", "--host", "127.0.0.1"])
    assert result.exit_code == 0, result.output
    speaker = not_listening["app"].state.ctx.voice
    assert speaker is not None and speaker.settings.every == 2
    assert speaker.dir == not_listening["app"].state.ctx.data_dir / "cache" / "voice"


def test_the_desktop_app_with_a_wrong_voice_setting_starts_without_a_voice_and_says_so(tmp_path: Path, caplog: pytest.LogCaptureFixture) -> None:
    from musictoolkit.web.app import create_app

    config = Config()
    config.database.path = str(tmp_path / "data" / "library.db")
    config.logging.dir = str(tmp_path / "logs")
    config.voice.speak_command = "speak --out file.wav"
    with caplog.at_level("WARNING", logger="musictoolkit"):
        app = create_app(db_path=Path(config.database.path), config_path=tmp_path / "config.toml", config=config)
    assert app.state.ctx.voice is None
    assert "The DJ has no voice: [voice] speak_command must have {out} in it" in caplog.text


def test_the_app_makes_a_voice_when_the_settings_name_a_program(tmp_path: Path) -> None:
    from musictoolkit.web.app import create_app

    config = Config()
    config.database.path = str(tmp_path / "data" / "library.db")
    config.logging.dir = str(tmp_path / "logs")
    config.voice.speak_command = f"{sys.executable} {FAKE} {{out}}"
    app = create_app(db_path=Path(config.database.path), config_path=tmp_path / "config.toml", config=config)
    assert app.state.ctx.voice is not None and app.state.ctx.voice.settings.enabled

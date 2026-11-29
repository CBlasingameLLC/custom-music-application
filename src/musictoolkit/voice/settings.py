"""The `[voice]` settings of config.toml, checked: a wrong one is said in words, and the server does not start with it."""

from __future__ import annotations

import os
import shlex
from dataclasses import dataclass
from urllib.parse import urlsplit

WINDOWS = os.name == "nt"


class VoiceSettingsError(ValueError):
    pass


@dataclass(frozen=True)
class Settings:
    speak: tuple[str, ...]  # the program that makes the sound and its arguments ("{out}" in one of them is the file it has to write); empty: no voice
    model_url: str  # where a small local model answers (an OpenAI-style chat address); empty: none
    model_name: str
    model_timeout: float
    speak_timeout: float
    every: int
    cache_mb: int

    @property
    def enabled(self) -> bool:
        return bool(self.speak)


OFF = Settings((), "", "", 20.0, 60.0, 4, 64)


def split_command(command: str, windows: bool | None = None) -> tuple[str, ...]:
    """The words of a command, as the system it is written for takes them. Where a backslash is a part of a path (Windows), it is not an escape: `C:\\Piper\\piper.exe` is that path, and a word with
    spaces in it goes in double quotes. Raises ValueError for a quote that is not closed."""
    if not (WINDOWS if windows is None else windows):
        return tuple(shlex.split(command))
    words = shlex.split(command, posix=False)  # (the quotes stay on the words: they are taken off below)
    return tuple(word[1:-1] if len(word) >= 2 and word[0] == word[-1] and word[0] in "\"'" else word for word in words)


def _number(value: object, name: str, low: float, high: float, whole: bool) -> float:
    ok = not isinstance(value, bool) and isinstance(value, int if whole else (int, float)) and low <= value <= high
    if not ok:
        raise VoiceSettingsError(f"[voice] {name} must be a {'whole number' if whole else 'number'} from {low:g} to {high:g}.")
    return value  # type: ignore[return-value]


def settings_of(voice: object) -> Settings:
    command = getattr(voice, "speak_command", "")
    if not isinstance(command, str):
        raise VoiceSettingsError('[voice] speak_command must be the command in quotes, for example speak_command = "piper --model /opt/piper/voice.onnx --output_file {out}".')
    speak: tuple[str, ...] = ()
    if command.strip():
        try:
            speak = split_command(command)
        except ValueError:
            raise VoiceSettingsError("[voice] speak_command has a quote that is not closed.") from None
        if not any("{out}" in part for part in speak):
            raise VoiceSettingsError("[voice] speak_command must have {out} in it: the WAV file that the program writes the sound to.")
    url = getattr(voice, "model_url", "")
    if not isinstance(url, str):
        raise VoiceSettingsError('[voice] model_url must be an address in quotes, for example model_url = "http://127.0.0.1:8081/v1/chat/completions", or "" for no model.')
    url = url.strip()
    if url:
        parts = urlsplit(url)
        if parts.scheme not in ("http", "https") or not parts.netloc:
            raise VoiceSettingsError('[voice] model_url must be an address that starts with http:// or https://, for example model_url = "http://127.0.0.1:8081/v1/chat/completions".')
    name = getattr(voice, "model_name", "")
    if not isinstance(name, str):
        raise VoiceSettingsError('[voice] model_name must be text in quotes (the name the model server expects, or "" if it takes any).')
    return Settings(
        speak=speak,
        model_url=url,
        model_name=name.strip(),
        model_timeout=float(_number(getattr(voice, "model_timeout", 20), "model_timeout", 1, 120, False)),
        speak_timeout=float(_number(getattr(voice, "speak_timeout", 60), "speak_timeout", 5, 300, False)),
        every=int(_number(getattr(voice, "every", 4), "every", 1, 50, True)),
        cache_mb=int(_number(getattr(voice, "cache_mb", 64), "cache_mb", 1, 2048, True)),
    )

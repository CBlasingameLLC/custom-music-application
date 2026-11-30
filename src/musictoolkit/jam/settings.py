"""The `[jam]` settings of config.toml, checked: a wrong one is said in words, and the server does not start with it."""

from __future__ import annotations

from dataclasses import dataclass

from musictoolkit.jam.funnel import FUNNEL_PORTS


class JamSettingsError(ValueError):
    pass


@dataclass(frozen=True)
class Settings:
    enabled: bool
    port: int
    funnel_port: int
    tailscale: str
    hours: float
    max_guests: int
    max_waiting: int


def _whole(value: object, name: str, low: int, high: int) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or not low <= value <= high:
        raise JamSettingsError(f"[jam] {name} must be a whole number from {low} to {high}.")
    return value


def settings_of(jam: object) -> Settings:
    enabled = getattr(jam, "enabled", True)
    if not isinstance(enabled, bool):
        raise JamSettingsError("[jam] enabled must be true or false.")
    funnel_port = getattr(jam, "funnel_port", 8443)
    if not isinstance(funnel_port, int) or funnel_port not in FUNNEL_PORTS:  # (a whole number: 443.0 equals 443 and would be written as "--https=443.0"; True is not one of the ports)
        raise JamSettingsError(f"[jam] funnel_port must be one of {', '.join(map(str, FUNNEL_PORTS))}: those are the only ports Tailscale Funnel can listen on.")
    command = getattr(jam, "tailscale", "tailscale")
    if not isinstance(command, str) or not command.strip():
        raise JamSettingsError('[jam] tailscale must be the name or path of the tailscale command, in quotes, for example tailscale = "tailscale".')
    hours = getattr(jam, "hours", 12)
    if isinstance(hours, bool) or not isinstance(hours, (int, float)) or not 1 <= hours <= 72:
        raise JamSettingsError("[jam] hours must be a number from 1 to 72.")
    return Settings(
        enabled=enabled,
        port=_whole(getattr(jam, "port", 8765), "port", 1, 65535),
        funnel_port=funnel_port,
        tailscale=command.strip(),
        hours=float(hours),
        max_guests=_whole(getattr(jam, "max_guests", 12), "max_guests", 1, 50),
        max_waiting=_whole(getattr(jam, "max_waiting", 3), "max_waiting", 1, 10),
    )

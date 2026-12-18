from __future__ import annotations

import os
import shutil
import threading
import tomllib
from dataclasses import asdict, dataclass, field, fields
from pathlib import Path
from typing import Any, TypeVar

import tomli_w

from musictoolkit import __version__


def default_data_dir() -> Path:
    """Per-user location for config/db/logs when nothing else is specified —
    mirrors the ~/.dial/ convention from the sibling Dial project (avoids
    Documents/'s OneDrive sync-corruption risk and %APPDATA%'s MSIX-container
    snapshot problem)."""
    return Path.home() / ".musictoolkit"


@dataclass
class LibraryConfig:
    roots: list[str] = field(default_factory=list)
    canonical_scheme: str = "{album_artist}/{album}/{track:02d} - {title}.{ext}"


@dataclass
class MusicBrainzConfig:
    contact: str = ""
    app_name: str = "custom-music-application"
    app_version: str = __version__


@dataclass
class ListenBrainzConfig:
    enabled: bool = True
    username: str = ""
    user_token: str = ""
    scrobble: bool = True  # submit plays from the in-app player as they happen
    now_playing: bool = False  # also tell ListenBrainz what is playing right now (shown for a few minutes, never kept)


@dataclass
class LastFmConfig:
    enabled: bool = False
    api_key: str = ""
    api_secret: str = ""


@dataclass
class SyncConfig:
    device_scheme: str = "{album_artist}/{album}/{track:02d} - {title}.{ext}"


@dataclass
class DatabaseConfig:
    path: str = field(default_factory=lambda: str(default_data_dir() / "data" / "library.db"))
    # Copies of the database (ratings, favorites, plays, playlists live only in it): see backup.py. The app's own folder for them is `backups`, beside config.toml.
    backup_hours: float = 24  # a copy by itself this often (0: none by itself; the button and `mtk backup now` still make one)
    backup_keep: int = 7  # how many of the newest copies each folder keeps
    backup_folders: list[str] = field(default_factory=list)  # more folders to put each copy in: the music drive is another device than the one the database is on


@dataclass
class LoggingConfig:
    level: str = "INFO"
    dir: str = field(default_factory=lambda: str(default_data_dir() / "logs"))


@dataclass
class AppConfig:
    rescan_on_launch: bool = True
    lyrics_lrclib: bool = False  # look up lyrics on lrclib.net when a file has none
    release_radar: bool = False  # look for new releases by artists you play (ListenBrainz, MusicBrainz) about once a day
    better_mixes_auto: str = "after_asking"  # ask MusicBrainz by itself about the new artists and songs that the mixes cannot place: on | off | after_asking (from the first time you ask it yourself)
    auto_update: bool = True  # the desktop app checks GitHub Releases for new versions and installs them
    close_action: str = "tray_if_playing"  # what the desktop window's close button does: quit | tray_if_playing | tray
    podcast_refresh: bool = True  # look for new episodes of the podcasts you follow every few hours (only while there are any)


@dataclass
class DiscConfig:
    """What ripping a CD starts with (each rip can change it)."""

    rip_format: str = "flac"  # flac | mp3
    rip_mp3_quality: str = "256"  # kbps, constant: 320 | 256 | 192 | 128
    rip_accuracy: str = "verified"  # verified (read twice, compare, read again what differs) | fast (read once)
    rip_root: str = ""  # the library folder rips go into ("" is the first one)
    rip_scheme: str = ""  # the folder layout of ripped songs ("" is the library's layout)
    rip_cover: bool = True  # fetch the album's front cover (Cover Art Archive) and keep it in the songs and beside them
    eject_after_rip: bool = True  # take the disc out when a rip finished without trouble
    eject_after_burn: bool = True  # take the disc out when a burn finished well
    burn_verify: bool = True  # after a data disc is written, read every file back and compare it
    burn_gapless: bool = True  # write music CDs without gaps between the songs where the recorder can (otherwise the recorder leaves two seconds)


@dataclass
class ServerConfig:
    """How `mtk serve` listens. The desktop app never reads this: it always listens on 127.0.0.1 and answers to the loopback names."""

    host: str = "127.0.0.1"  # the address to listen on ("0.0.0.0" for every network interface)
    port: int = 4533
    allowed_hosts: list[str] = field(default_factory=list)  # the names this server is reached by besides the loopback ones, e.g. "musicpi.local"
    rescan_hours: int = 0  # look for new songs by itself every this many hours (0: only at the start, and when asked)
    login_days: int = 90  # how long a device that opened the link with the token stays signed in
    tailscale_logins: list[str] = field(default_factory=list)  # Tailscale accounts signed in without the token (needs `tailscale serve`, and host = "127.0.0.1")
    # Songs at a lower bitrate for a phone on mobile data (see transcode.py): they are converted by ffmpeg, which has to be installed (sudo apt install ffmpeg).
    ffmpeg: str = ""  # the path of ffmpeg (empty: the one on the path)
    transcode_cache_mb: int = 2048  # how much room the converted songs may take, in megabytes
    transcode_jobs: int = 2  # how many songs are converted at once


@dataclass
class JamConfig:
    """Jam: passengers add songs to the music from their own phones (see musictoolkit/jam). Only `mtk serve` offers it, and only on a computer that has Tailscale; the desktop app never reads this."""

    enabled: bool = True  # false: no Jam can be started from this server
    port: int = 8765  # the guests' page listens here, on this computer only, while a Jam runs; Tailscale Funnel publishes it
    funnel_port: int = 8443  # the port it is published on (Funnel can listen on 443, 8443 and 10000; 443 is where `tailscale serve` has the app itself)
    tailscale: str = "tailscale"  # the tailscale command: its name, or its path
    hours: float = 12  # how long a Jam lasts when nobody ends it
    max_guests: int = 12  # how many guests a Jam holds
    max_waiting: int = 3  # how many songs each guest may have waiting at once


@dataclass
class RemoteConfig:
    """The remote: this copy of the app also joins another server (a Raspberry Pi) as a speaker, so that a phone using that server can control it.
    Meant for the desktop app, whose own server is on this computer only. Empty: it joins nothing."""

    server: str = ""  # the other server's address, e.g. https://pi.example.ts.net (no path)
    token: str = ""  # that server's token (what its sign-in link carries); kept here like the other tokens, never shown back


@dataclass
class VoiceConfig:
    """The DJ's voice (see musictoolkit/voice): off until `speak_command` says how to make a sound from text. Settings, DJ says what is missing."""

    speak_command: str = ""  # a program that reads the sentence on its standard input and writes a WAV file to {out}: Piper, for example. "" is no voice
    model_url: str = ""  # a small model on this computer or another (llama.cpp's server): its chat address. "" is none: the DJ then says the sentences it makes itself
    model_name: str = ""  # the name the model's server expects ("" if it takes any)
    model_timeout: float = 20  # seconds the model has to answer before the DJ says its own sentence
    speak_timeout: float = 60  # seconds the voice program has to make a clip
    every: int = 4  # a word before every this many songs
    cache_mb: int = 64  # how much room the clips may take


@dataclass
class Config:
    library: LibraryConfig = field(default_factory=LibraryConfig)
    musicbrainz: MusicBrainzConfig = field(default_factory=MusicBrainzConfig)
    listenbrainz: ListenBrainzConfig = field(default_factory=ListenBrainzConfig)
    lastfm: LastFmConfig = field(default_factory=LastFmConfig)
    sync: SyncConfig = field(default_factory=SyncConfig)
    database: DatabaseConfig = field(default_factory=DatabaseConfig)
    logging: LoggingConfig = field(default_factory=LoggingConfig)
    app: AppConfig = field(default_factory=AppConfig)
    disc: DiscConfig = field(default_factory=DiscConfig)
    server: ServerConfig = field(default_factory=ServerConfig)
    jam: JamConfig = field(default_factory=JamConfig)
    voice: VoiceConfig = field(default_factory=VoiceConfig)
    remote: RemoteConfig = field(default_factory=RemoteConfig)


def resolve_config_path(explicit: str | Path | None) -> Path:
    """Precedence: an explicit path always wins; otherwise prefer a
    config.toml in the current directory (keeps running `mtk` from a repo
    checkout working exactly as before); otherwise fall back to the
    per-user default location, for a packaged app launched from a shortcut
    with an unpredictable working directory."""
    if explicit is not None:
        return Path(explicit)
    cwd_config = Path("config.toml")
    if cwd_config.exists():
        return cwd_config
    return default_data_dir() / "config.toml"


def bootstrap_if_missing(path: Path, example_path: Path | None = None) -> None:
    """First-run convenience: if the resolved config location has nothing
    there yet, seed it from config.example.toml so there's a real, findable,
    editable file rather than silence. Never touches a path that already
    exists, and never runs for a path the caller passed in explicitly to
    load_config() directly — only cli.py's default-resolution path calls
    this."""
    if path.exists():
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    if example_path and example_path.exists():
        shutil.copy(example_path, path)


# The example config used to ship this fake folder; configs bootstrapped from it still contain it.
PLACEHOLDER_ROOTS = {"/path/to/your/mp3s"}

T = TypeVar("T")


def _section(cls: type[T], raw: dict[str, Any]) -> T:
    """Build a config section, ignoring keys this version doesn't know about
    (a config written by a newer or older release must still load)."""
    known = {f.name for f in fields(cls)}  # type: ignore[arg-type]
    return cls(**{key: value for key, value in raw.items() if key in known})  # type: ignore[call-arg]


def _anchor_to(base_dir: Path, value: str) -> str:
    """Relative paths in a config file mean "relative to this file", not "to
    whatever the process's working directory happens to be" — a packaged app
    launched from a shortcut has an unpredictable one, and the bootstrapped
    config ships with relative defaults."""
    path = Path(value).expanduser()
    return str(path if path.is_absolute() else base_dir / path)


def load_config(path: Path | str | None = None) -> Config:
    """Load config.toml, falling back to all-defaults if it doesn't exist.

    Pass an explicit path to load exactly that file — every test does this,
    and is completely unaffected by resolve_config_path()/bootstrap_if_missing()
    above, which only run when the caller (cli.py's main callback) resolves
    the path itself and passes None here to mean "use the default resolution."

    A relative `database.path` or `logging.dir` is resolved against the
    config file's own directory.
    """
    resolved = Path(path) if path is not None else resolve_config_path(None)
    if not resolved.exists():
        return Config()

    with resolved.open("rb") as f:
        raw = tomllib.load(f)

    base_dir = resolved.absolute().parent
    database = _section(DatabaseConfig, raw.get("database", {}))
    database.path = _anchor_to(base_dir, database.path)
    if isinstance(database.backup_folders, list):  # (a setting that is not a list is said so when the copies are made)
        database.backup_folders = [_anchor_to(base_dir, folder) if isinstance(folder, str) and folder.strip() else folder for folder in database.backup_folders]
    logging_cfg = _section(LoggingConfig, raw.get("logging", {}))
    logging_cfg.dir = _anchor_to(base_dir, logging_cfg.dir)

    library = _section(LibraryConfig, raw.get("library", {}))
    library.roots = [root for root in library.roots if root not in PLACEHOLDER_ROOTS]

    return Config(
        library=library,
        musicbrainz=_section(MusicBrainzConfig, raw.get("musicbrainz", {})),
        listenbrainz=_section(ListenBrainzConfig, raw.get("listenbrainz", {})),
        lastfm=_section(LastFmConfig, raw.get("lastfm", {})),
        sync=_section(SyncConfig, raw.get("sync", {})),
        database=database,
        logging=logging_cfg,
        app=_section(AppConfig, raw.get("app", {})),
        disc=_section(DiscConfig, raw.get("disc", {})),
        server=_section(ServerConfig, raw.get("server", {})),
        jam=_section(JamConfig, raw.get("jam", {})),
        voice=_section(VoiceConfig, raw.get("voice", {})),
        remote=_section(RemoteConfig, raw.get("remote", {})),
    )


_SAVE_LOCK = threading.Lock()  # one save at a time in this program: the file written is always the newest state of the config


def save_config(path: Path | str, config: Config) -> None:
    """Write the config as TOML, atomically (a crash mid-write must not leave the user without a config), and safely when saves arrive together:
    the Settings page sends one request per field, and the server answers them on separate threads. Comments in a hand-edited file are not kept."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    # A temp file of its own (the program and the thread are in its name). Saves that shared one name wrote into each other's file, and the second
    # to rename it found it gone: `FileNotFoundError`, a 500 for the page. Under the lock the config is read when the file is written, so the
    # last save to run leaves the newest state, whatever order the requests came in.
    temp = path.with_name(f"{path.name}.{os.getpid()}.{threading.get_ident()}.tmp")
    with _SAVE_LOCK:
        try:
            temp.write_bytes(tomli_w.dumps(asdict(config)).encode("utf-8"))
            os.replace(temp, path)
        except BaseException:
            temp.unlink(missing_ok=True)
            raise

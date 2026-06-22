"""Persistent settings and scrcpy command construction."""

from __future__ import annotations

import json
import shlex
from dataclasses import asdict, dataclass, field, fields
from pathlib import Path

CONFIG_DIR = Path.home() / ".config" / "scrcpy-connect"
CONFIG_PATH = CONFIG_DIR / "config.json"


def _same(entry: dict, host: str, port: int) -> bool:
    return entry.get("host") == host and int(entry.get("port", 0)) == int(port)


@dataclass
class Config:
    """User-tunable settings. Defaults replicate a sane single-process HID setup."""

    scrcpy_path: str = "scrcpy"
    adb_path: str = "adb"
    serial: str = ""  # empty => let scrcpy pick the only connected device

    # Input mode:
    #   "uhid" -> single scrcpy process with HID keyboard/mouse + video (recommended)
    #   "otg"  -> two processes: plain video + a separate `scrcpy --otg` HID process
    input_mode: str = "uhid"
    keyboard: str = "uhid"  # disabled | sdk | uhid | aoa (used in uhid mode)
    mouse: str = "uhid"

    # Video / audio
    video_bit_rate: str = "8M"  # empty => scrcpy default
    max_size: int = 0  # 0 => no limit
    audio: bool = True

    # Anything else, passed through verbatim (shell-split).
    extra_args: str = ""

    # UI behaviour
    minimize_to_tray: bool = True
    poll_interval_ms: int = 1500

    # Wireless (adb over TCP/IP)
    tcpip_port: int = 5555  # port used by the USB → Wi-Fi bootstrap
    auto_reconnect_wireless: bool = False  # try remembered devices on startup
    # Remembered wireless targets, most-recent first: {"host", "port", "name"}.
    known_wireless: list[dict] = field(default_factory=list)

    def remember_wireless(self, host: str, port: int, name: str = "") -> None:
        """Add (or move to front) a wireless target in the remembered list."""
        port = int(port)
        self.known_wireless = [e for e in self.known_wireless if not _same(e, host, port)]
        self.known_wireless.insert(0, {"host": host, "port": port, "name": name})

    def forget_wireless(self, host: str, port: int) -> None:
        port = int(port)
        self.known_wireless = [e for e in self.known_wireless if not _same(e, host, port)]

    def _serial_args(self, serial: str | None) -> list[str]:
        chosen = serial if serial is not None else self.serial
        return ["-s", chosen] if chosen else []

    def _video_opts(self) -> list[str]:
        opts: list[str] = []
        if self.video_bit_rate:
            opts.append(f"--video-bit-rate={self.video_bit_rate}")
        if self.max_size and self.max_size > 0:
            opts.append(f"--max-size={self.max_size}")
        if not self.audio:
            opts.append("--no-audio")
        return opts

    @property
    def _extra(self) -> list[str]:
        return shlex.split(self.extra_args) if self.extra_args.strip() else []

    def build_specs(self, serial: str | None = None) -> list[tuple[str, list[str]]]:
        """Return the scrcpy launch units as (label, args) tuples.

        One unit in uhid mode, two units (video + otg) in otg mode.
        """
        sa = self._serial_args(serial)
        if self.input_mode == "otg":
            video = sa + self._video_opts() + self._extra
            hid = sa + ["--otg"]
            return [("video", video), ("otg", hid)]
        single = (
            sa
            + [f"--keyboard={self.keyboard}", f"--mouse={self.mouse}"]
            + self._video_opts()
            + self._extra
        )
        return [("scrcpy", single)]

    # --- persistence -----------------------------------------------------
    @classmethod
    def load(cls) -> "Config":
        if CONFIG_PATH.exists():
            try:
                data = json.loads(CONFIG_PATH.read_text())
                known = {f.name for f in fields(cls)}
                return cls(**{k: v for k, v in data.items() if k in known})
            except (json.JSONDecodeError, TypeError, ValueError):
                pass  # fall back to defaults on a corrupt file
        return cls()

    def save(self) -> None:
        CONFIG_DIR.mkdir(parents=True, exist_ok=True)
        CONFIG_PATH.write_text(json.dumps(asdict(self), indent=2))

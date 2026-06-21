"""Install/uninstall a freedesktop .desktop launcher for the current install.

Paths are resolved at runtime (XDG dirs, the executable on PATH), so nothing is
hardcoded to a particular user or checkout location.
"""

from __future__ import annotations

import os
import shutil
import sys
from pathlib import Path

from .resources import icon_bytes

APP_ID = "scrcpy-connect"


def _data_home() -> Path:
    return Path(os.environ.get("XDG_DATA_HOME") or (Path.home() / ".local" / "share"))


def _resolve_exec() -> str:
    """Best command to launch the app: the installed console script, else this interpreter."""
    exe = shutil.which(APP_ID)
    if exe:
        return exe
    # Console script present but its dir isn't on PATH (e.g. a non-activated venv).
    arg0 = Path(sys.argv[0])
    if arg0.name == APP_ID and arg0.exists():
        return str(arg0.resolve())
    # Fall back to re-running this exact interpreter as a module.
    return f"{sys.executable} -m scrcpy_gui"


def _entry_path() -> Path:
    return _data_home() / "applications" / f"{APP_ID}.desktop"


def _icon_path() -> Path:
    return _data_home() / "icons" / "hicolor" / "256x256" / "apps" / f"{APP_ID}.png"


def desktop_contents(exec_cmd: str | None = None) -> str:
    return (
        "[Desktop Entry]\n"
        "Type=Application\n"
        "Name=scrcpy-connect\n"
        "GenericName=Android screen mirror\n"
        "Comment=Connect/disconnect an Android device via scrcpy\n"
        f"Exec={exec_cmd or _resolve_exec()}\n"
        f"Icon={APP_ID}\n"
        "Terminal=false\n"
        "Categories=Utility;\n"
        "Keywords=android;scrcpy;adb;mirror;phone;\n"
        "StartupNotify=true\n"
        f"StartupWMClass={APP_ID}\n"
    )


def install_desktop_entry() -> Path:
    """Write the .desktop file and icon into the user's XDG data dir. Returns the entry path."""
    entry = _entry_path()
    icon = _icon_path()
    entry.parent.mkdir(parents=True, exist_ok=True)
    icon.parent.mkdir(parents=True, exist_ok=True)
    icon.write_bytes(icon_bytes())
    entry.write_text(desktop_contents())
    entry.chmod(0o644)
    return entry


def uninstall_desktop_entry() -> list[Path]:
    removed: list[Path] = []
    for path in (_entry_path(), _icon_path()):
        if path.exists():
            path.unlink()
            removed.append(path)
    return removed

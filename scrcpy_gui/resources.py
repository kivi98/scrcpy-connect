"""Access to packaged data files (works whether installed, zipped, or from source)."""

from __future__ import annotations

from importlib.resources import files


def icon_bytes() -> bytes:
    """Raw PNG bytes of the application icon."""
    return (files(__package__) / "icon.png").read_bytes()

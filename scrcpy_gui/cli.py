"""Command-line entry point and GUI bootstrap."""

from __future__ import annotations

import argparse
import signal
import sys

from . import APP_NAME, __version__


def _run_gui() -> int:
    # Imported lazily so `--version`/`--install-desktop` work without a display.
    from PySide6.QtGui import QIcon, QPixmap
    from PySide6.QtWidgets import QApplication

    from .config import Config
    from .main_window import MainWindow
    from .resources import icon_bytes

    app = QApplication(sys.argv)
    app.setApplicationName(APP_NAME)
    app.setApplicationDisplayName(APP_NAME)
    app.setDesktopFileName(APP_NAME)  # lets Wayland match the window to its .desktop icon
    pixmap = QPixmap()
    pixmap.loadFromData(icon_bytes())
    app.setWindowIcon(QIcon(pixmap))
    # Keep running when the window is closed so the tray icon stays alive.
    app.setQuitOnLastWindowClosed(False)
    # Let Ctrl+C in a terminal terminate the app.
    signal.signal(signal.SIGINT, signal.SIG_DFL)

    config = Config.load()
    window = MainWindow(config)
    window.show()

    def _shutdown() -> None:
        window.monitor.stop()
        window.controller.shutdown()

    app.aboutToQuit.connect(_shutdown)
    return app.exec()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog=APP_NAME,
        description="A small GUI to connect/disconnect an Android device via scrcpy.",
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    parser.add_argument(
        "--install-desktop",
        action="store_true",
        help="Install a desktop launcher (and icon) for the current user, then exit.",
    )
    parser.add_argument(
        "--uninstall-desktop",
        action="store_true",
        help="Remove the desktop launcher installed by --install-desktop, then exit.",
    )
    args = parser.parse_args(argv)

    if args.install_desktop:
        from .desktop import install_desktop_entry

        entry = install_desktop_entry()
        print(f"Installed desktop launcher: {entry}")
        return 0

    if args.uninstall_desktop:
        from .desktop import uninstall_desktop_entry

        removed = uninstall_desktop_entry()
        if removed:
            for path in removed:
                print(f"Removed: {path}")
        else:
            print("Nothing to remove.")
        return 0

    return _run_gui()

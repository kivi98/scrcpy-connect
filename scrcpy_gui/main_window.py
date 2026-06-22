"""The main window, tray icon, and wiring between UI, device monitor and scrcpy."""

from __future__ import annotations

import shutil

from PySide6.QtCore import Qt
from PySide6.QtGui import QAction, QColor, QIcon, QPainter, QPixmap
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMenu,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QSpinBox,
    QSystemTrayIcon,
    QVBoxLayout,
    QWidget,
)

from .config import Config
from .device_monitor import Device, DeviceMonitor
from .process_manager import ScrcpyController
from .wireless import AdbWireless
from .wireless_dialog import WirelessDialog

# Status colours
GREY = "#9aa0a6"
AMBER = "#f9ab00"
GREEN = "#1e8e3e"
RED = "#d93025"


def _dot(color: str, size: int = 14) -> QIcon:
    """A filled circle icon, used for both the status indicator and the tray."""
    pm = QPixmap(size, size)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    p.setBrush(QColor(color))
    p.setPen(Qt.NoPen)
    p.drawEllipse(1, 1, size - 2, size - 2)
    p.end()
    return QIcon(pm)


class MainWindow(QMainWindow):
    def __init__(self, config: Config):
        super().__init__()
        self.config = config
        self._devices: list[Device] = []

        self.controller = ScrcpyController(config.scrcpy_path, self)
        self.monitor = DeviceMonitor(config.adb_path, config.poll_interval_ms, self)
        self.wireless = AdbWireless(config.adb_path, self)

        self.setWindowTitle("scrcpy-connect")
        self.setMinimumWidth(440)
        self._build_ui()
        self._build_tray()
        self._connect_signals()

        self.monitor.start()
        self._refresh_state()
        self._check_dependencies()
        self._auto_reconnect_wireless()

    # --- UI construction -------------------------------------------------
    def _build_ui(self) -> None:
        central = QWidget()
        root = QVBoxLayout(central)
        root.setContentsMargins(16, 16, 16, 16)
        root.setSpacing(12)

        # Status row
        status_row = QHBoxLayout()
        self.status_dot = QLabel()
        self.status_dot.setPixmap(_dot(GREY).pixmap(16, 16))
        self.status_text = QLabel("Looking for devices…")
        self.status_text.setStyleSheet("font-size: 14px;")
        status_row.addWidget(self.status_dot)
        status_row.addWidget(self.status_text, 1)
        root.addLayout(status_row)

        # Device picker + wireless entry point
        picker_row = QHBoxLayout()
        self.device_combo = QComboBox()
        picker_row.addWidget(self.device_combo, 1)
        self.wireless_btn = QPushButton("Wireless…")
        self.wireless_btn.setToolTip("Connect a device over Wi-Fi (adb TCP/IP)")
        picker_row.addWidget(self.wireless_btn)
        root.addLayout(picker_row)

        # Connect / Disconnect toggle
        self.toggle_btn = QPushButton("Connect")
        self.toggle_btn.setMinimumHeight(44)
        self.toggle_btn.setStyleSheet("font-size: 15px; font-weight: 600;")
        root.addWidget(self.toggle_btn)

        # Settings
        root.addWidget(self._build_settings())

        # Log
        root.addWidget(self._build_log(), 1)

        self.setCentralWidget(central)

    def _build_settings(self) -> QGroupBox:
        box = QGroupBox("Settings")
        box.setCheckable(True)
        box.setChecked(False)  # collapsed by default
        form = QFormLayout(box)

        self.mode_combo = QComboBox()
        self.mode_combo.addItem("Single process — uhid (recommended)", userData="uhid")
        self.mode_combo.addItem("Two processes — video + otg", userData="otg")
        self.mode_combo.setCurrentIndex(0 if self.config.input_mode != "otg" else 1)
        form.addRow("Input mode", self.mode_combo)

        self.bitrate_edit = QLineEdit(self.config.video_bit_rate)
        self.bitrate_edit.setPlaceholderText("e.g. 8M (blank = scrcpy default)")
        form.addRow("Video bitrate", self.bitrate_edit)

        self.maxsize_spin = QSpinBox()
        self.maxsize_spin.setRange(0, 4096)
        self.maxsize_spin.setSingleStep(64)
        self.maxsize_spin.setSuffix(" px")
        self.maxsize_spin.setSpecialValueText("No limit")
        self.maxsize_spin.setValue(self.config.max_size)
        form.addRow("Max size", self.maxsize_spin)

        self.audio_check = QCheckBox("Forward audio")
        self.audio_check.setChecked(self.config.audio)
        form.addRow("", self.audio_check)

        self.extra_edit = QLineEdit(self.config.extra_args)
        self.extra_edit.setPlaceholderText("extra scrcpy flags, e.g. --turn-screen-off")
        form.addRow("Extra args", self.extra_edit)

        self.tray_check = QCheckBox("Minimize to tray on close")
        self.tray_check.setChecked(self.config.minimize_to_tray)
        form.addRow("", self.tray_check)

        self.autoreconnect_check = QCheckBox("Reconnect remembered Wi-Fi devices on startup")
        self.autoreconnect_check.setChecked(self.config.auto_reconnect_wireless)
        form.addRow("", self.autoreconnect_check)

        self.save_btn = QPushButton("Save settings")
        form.addRow("", self.save_btn)

        # Collapse the body when the group is unchecked.
        def _toggle(checked: bool) -> None:
            for w in (
                self.mode_combo,
                self.bitrate_edit,
                self.maxsize_spin,
                self.audio_check,
                self.extra_edit,
                self.tray_check,
                self.autoreconnect_check,
                self.save_btn,
            ):
                w.setVisible(checked)

        box.toggled.connect(_toggle)
        _toggle(False)
        return box

    def _build_log(self) -> QGroupBox:
        box = QGroupBox("Log")
        box.setCheckable(True)
        box.setChecked(False)
        layout = QVBoxLayout(box)
        self.log_view = QPlainTextEdit()
        self.log_view.setReadOnly(True)
        self.log_view.setMaximumBlockCount(2000)
        self.log_view.setStyleSheet("font-family: monospace; font-size: 12px;")
        self.clear_btn = QPushButton("Clear")
        layout.addWidget(self.log_view)
        layout.addWidget(self.clear_btn, 0, Qt.AlignRight)

        def _toggle(checked: bool) -> None:
            self.log_view.setVisible(checked)
            self.clear_btn.setVisible(checked)

        box.toggled.connect(_toggle)
        _toggle(False)
        return box

    def _build_tray(self) -> None:
        self.tray = QSystemTrayIcon(_dot(GREY), self)
        self.tray.setToolTip("scrcpy-connect")
        menu = QMenu()
        self.tray_toggle = QAction("Connect", self)
        self.act_show = QAction("Show window", self)
        act_quit = QAction("Quit", self)
        menu.addAction(self.tray_toggle)
        menu.addSeparator()
        menu.addAction(self.act_show)
        menu.addAction(act_quit)
        self.tray.setContextMenu(menu)

        self.tray_toggle.triggered.connect(self._on_toggle)
        self.act_show.triggered.connect(self._show_window)
        act_quit.triggered.connect(self._quit)
        self.tray.activated.connect(self._on_tray_activated)
        self.tray.show()

    # --- signal wiring ---------------------------------------------------
    def _connect_signals(self) -> None:
        self.toggle_btn.clicked.connect(self._on_toggle)
        self.wireless_btn.clicked.connect(self._open_wireless)
        self.save_btn.clicked.connect(self._on_save)
        self.clear_btn.clicked.connect(self.log_view.clear)

        self.monitor.devicesChanged.connect(self._on_devices_changed)
        self.monitor.error.connect(self._append_log)

        self.wireless.log.connect(self._append_log)
        self.wireless.result.connect(self._on_wireless_result)

        self.controller.logLine.connect(self._append_log)
        self.controller.runningChanged.connect(self._on_running_changed)
        self.controller.failed.connect(self._on_failed)

    # --- behaviour -------------------------------------------------------
    def _on_devices_changed(self, devices: list[Device]) -> None:
        self._devices = devices
        prev = self.device_combo.currentData()
        self.device_combo.blockSignals(True)
        self.device_combo.clear()
        self.device_combo.addItem("Auto-detect", userData="")
        for d in devices:
            self.device_combo.addItem(d.label, userData=d.serial)
        # restore previous selection if it still exists
        idx = self.device_combo.findData(prev) if prev else 0
        self.device_combo.setCurrentIndex(idx if idx >= 0 else 0)
        self.device_combo.blockSignals(False)
        self._refresh_state()

    def _ready_devices(self) -> list[Device]:
        return [d for d in self._devices if d.ready]

    def _target_serial(self) -> str | None:
        """Resolve which device to connect to, or None if none is usable."""
        chosen = self.device_combo.currentData()
        if chosen:  # explicit pick
            dev = next((d for d in self._devices if d.serial == chosen), None)
            return chosen if dev and dev.ready else None
        ready = self._ready_devices()
        if len(ready) == 1:
            return ready[0].serial
        return None  # zero, or ambiguous (force an explicit choice)

    def _on_toggle(self) -> None:
        if self.controller.is_running():
            self.controller.stop()
            return
        serial = self._target_serial()
        if serial is None:
            if len(self._ready_devices()) > 1:
                QMessageBox.information(
                    self, "Pick a device",
                    "More than one device is connected. Select one from the list first.",
                )
            else:
                QMessageBox.warning(
                    self, "No device",
                    "No ready device detected. Plug in the phone and accept the USB-debugging "
                    "prompt if shown.",
                )
            return
        self.controller.start(self.config.build_specs(serial))

    def _open_wireless(self) -> None:
        dialog = WirelessDialog(self.config, self.wireless, lambda: self._devices, self)
        dialog.exec()

    def _on_wireless_result(self, action: str, ok: bool, message: str) -> None:
        self._append_log(f"[wireless:{action}] {message}")

    def _auto_reconnect_wireless(self) -> None:
        if not self.config.auto_reconnect_wireless:
            return
        for entry in self.config.known_wireless:
            self.wireless.connect(entry["host"], int(entry["port"]))

    def _on_running_changed(self, running: bool) -> None:
        self._refresh_state()
        if running:
            self.tray.showMessage("scrcpy-connect", "Connected", _dot(GREEN), 2000)

    def _on_failed(self, message: str) -> None:
        self._refresh_state()
        QMessageBox.critical(self, "scrcpy error", message)

    def _refresh_state(self) -> None:
        running = self.controller.is_running()
        ready = self._ready_devices()

        if running:
            color, text = GREEN, "Connected — mirroring active"
        elif ready:
            color = AMBER
            text = f"{ready[0].label} ready" if len(ready) == 1 else f"{len(ready)} devices ready"
        elif any(not d.ready for d in self._devices):
            color, text = RED, self._devices[0].label
        else:
            color, text = GREY, "No device connected"

        self.status_dot.setPixmap(_dot(color).pixmap(16, 16))
        self.status_text.setText(text)
        self.tray.setIcon(_dot(color))
        self.tray.setToolTip(f"scrcpy-connect — {text}")

        label = "Disconnect" if running else "Connect"
        self.toggle_btn.setText(label)
        self.tray_toggle.setText(label)
        self.toggle_btn.setEnabled(running or bool(ready))
        self.device_combo.setEnabled(not running)

    def _on_save(self) -> None:
        self.config.input_mode = self.mode_combo.currentData()
        self.config.video_bit_rate = self.bitrate_edit.text().strip()
        self.config.max_size = self.maxsize_spin.value()
        self.config.audio = self.audio_check.isChecked()
        self.config.extra_args = self.extra_edit.text().strip()
        self.config.minimize_to_tray = self.tray_check.isChecked()
        self.config.auto_reconnect_wireless = self.autoreconnect_check.isChecked()
        self.config.save()
        self._append_log("Settings saved.")

    def _append_log(self, line: str) -> None:
        self.log_view.appendPlainText(line)

    def _check_dependencies(self) -> None:
        missing = [
            name
            for name, path in (("scrcpy", self.config.scrcpy_path), ("adb", self.config.adb_path))
            if shutil.which(path) is None
        ]
        if not missing:
            return
        names = " and ".join(missing)
        self._append_log(f"⚠ Required tool(s) not found on PATH: {names}")
        QMessageBox.warning(
            self,
            "Missing dependencies",
            f"Could not find {names} on your PATH.\n\n"
            "Install with your package manager, for example:\n"
            "  • Fedora:        sudo dnf install scrcpy android-tools\n"
            "  • Debian/Ubuntu: sudo apt install scrcpy adb\n"
            "  • Arch:          sudo pacman -S scrcpy android-tools\n\n"
            "Then reopen scrcpy-connect.",
        )

    # --- tray / window lifecycle ----------------------------------------
    def _on_tray_activated(self, reason) -> None:
        if reason == QSystemTrayIcon.Trigger:  # left click
            self._show_window()

    def _show_window(self) -> None:
        self.showNormal()
        self.raise_()
        self.activateWindow()

    def _quit(self) -> None:
        from PySide6.QtWidgets import QApplication

        QApplication.instance().quit()

    def closeEvent(self, event) -> None:
        if self.config.minimize_to_tray and self.tray.isVisible():
            event.ignore()
            self.hide()
            self.tray.showMessage(
                "scrcpy-connect",
                "Still running in the tray. Right-click the icon to quit.",
                _dot(GREY),
                2000,
            )
        else:
            event.accept()

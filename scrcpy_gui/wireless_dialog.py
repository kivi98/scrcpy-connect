"""The wireless-connection dialog: discover, pair, connect and USB → Wi-Fi.

The dialog is a thin view over `AdbWireless`; it never runs adb itself. It owns
no device state beyond the remembered list in `Config`, which it updates (and
persists) whenever a wireless target connects successfully.
"""

from __future__ import annotations

from typing import Callable

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QSpinBox,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from .config import Config
from .device_monitor import Device
from .wireless import AdbWireless, MdnsService

UsbProvider = Callable[[], list[Device]]


class WirelessDialog(QDialog):
    def __init__(
        self,
        config: Config,
        wireless: AdbWireless,
        usb_provider: UsbProvider,
        parent=None,
    ):
        super().__init__(parent)
        self.config = config
        self.wireless = wireless
        self._usb_provider = usb_provider

        self.setWindowTitle("Wireless connection")
        self.setMinimumWidth(460)

        root = QVBoxLayout(self)
        tabs = QTabWidget()
        tabs.addTab(self._build_discover_tab(), "Discover")
        tabs.addTab(self._build_connect_tab(), "Connect")
        tabs.addTab(self._build_pair_tab(), "Pair")
        tabs.addTab(self._build_bootstrap_tab(), "USB → Wi-Fi")
        root.addWidget(tabs)

        self.status = QLabel("")
        self.status.setWordWrap(True)
        self.status.setStyleSheet("color: #5f6368;")
        root.addWidget(self.status)

        buttons = QDialogButtonBox(QDialogButtonBox.Close)
        buttons.rejected.connect(self.reject)
        root.addWidget(buttons)

        self.wireless.result.connect(self._on_result)
        self.wireless.mdnsServices.connect(self._on_mdns)
        self.wireless.connected.connect(self._on_connected)

        self._reload_remembered()
        self._refresh_usb_devices()
        self.wireless.mdns_check(self._on_mdns_capability)

    # --- Discover (mDNS) -------------------------------------------------
    def _build_discover_tab(self) -> QWidget:
        w = QWidget()
        layout = QVBoxLayout(w)
        layout.addWidget(
            QLabel(
                "Devices advertising Wireless debugging over mDNS (Android 11+). "
                "Enable <i>Wireless debugging</i> on the phone, then Refresh."
            )
        )
        self.discover_note = QLabel()
        self.discover_note.setWordWrap(True)
        self.discover_note.setStyleSheet("color: #c5221f;")
        self.discover_note.setVisible(False)
        layout.addWidget(self.discover_note)

        self.mdns_list = QListWidget()
        self.mdns_list.itemDoubleClicked.connect(lambda _: self._use_mdns_selection())
        layout.addWidget(self.mdns_list)

        row = QHBoxLayout()
        self.refresh_btn = QPushButton("Refresh")
        self.refresh_btn.clicked.connect(self._discover)
        self.use_mdns_btn = QPushButton("Pair / Connect selected")
        self.use_mdns_btn.clicked.connect(self._use_mdns_selection)
        row.addWidget(self.refresh_btn)
        row.addStretch(1)
        row.addWidget(self.use_mdns_btn)
        layout.addLayout(row)
        return w

    def _on_mdns_capability(self, supported: bool) -> None:
        if supported:
            return
        self.mdns_list.clear()
        self.mdns_list.addItem("mDNS discovery is unavailable with this adb.")
        self.discover_note.setText(
            "Your adb build has no mDNS support. Use the Pair or USB → Wi-Fi tab, "
            "or install Google's platform-tools adb to enable Discover."
        )
        self.discover_note.setVisible(True)
        self.refresh_btn.setEnabled(False)
        self.use_mdns_btn.setEnabled(False)

    def _discover(self) -> None:
        self.mdns_list.clear()
        self.mdns_list.addItem("Searching…")
        self.wireless.discover()

    def _on_mdns(self, services: list[MdnsService]) -> None:
        self.mdns_list.clear()
        if not services:
            self.mdns_list.addItem("No devices found.")
            return
        for svc in services:
            label = f"[{svc.kind}] {svc.name} — {svc.host}:{svc.port}"
            item = QListWidgetItem(label)
            item.setData(Qt.UserRole, svc)
            self.mdns_list.addItem(item)

    def _use_mdns_selection(self) -> None:
        item = self.mdns_list.currentItem()
        svc = item.data(Qt.UserRole) if item else None
        if not isinstance(svc, MdnsService):
            return
        if svc.kind == "pairing":
            code, ok = QInputDialog.getText(
                self, "Pairing code", f"Enter the 6-digit code shown on {svc.host}:"
            )
            if ok and code.strip():
                self._status(f"Pairing with {svc.host}:{svc.port}…")
                self.wireless.pair(svc.host, svc.port, code.strip())
        else:
            self._status(f"Connecting to {svc.host}:{svc.port}…")
            self.wireless.connect(svc.host, svc.port)

    # --- Connect (manual + remembered) -----------------------------------
    def _build_connect_tab(self) -> QWidget:
        w = QWidget()
        layout = QVBoxLayout(w)

        form = QFormLayout()
        self.connect_host = QLineEdit()
        self.connect_host.setPlaceholderText("192.168.1.50")
        self.connect_port = _port_spin(self.config.tcpip_port)
        form.addRow("IP address", self.connect_host)
        form.addRow("Port", self.connect_port)
        layout.addLayout(form)

        connect_btn = QPushButton("Connect")
        connect_btn.clicked.connect(self._connect_manual)
        layout.addWidget(connect_btn)

        layout.addWidget(QLabel("Remembered devices"))
        self.remembered_list = QListWidget()
        layout.addWidget(self.remembered_list)

        row = QHBoxLayout()
        reconnect = QPushButton("Reconnect")
        reconnect.clicked.connect(self._reconnect_remembered)
        disconnect = QPushButton("Disconnect")
        disconnect.clicked.connect(self._disconnect_remembered)
        forget = QPushButton("Forget")
        forget.clicked.connect(self._forget_remembered)
        row.addWidget(reconnect)
        row.addWidget(disconnect)
        row.addStretch(1)
        row.addWidget(forget)
        layout.addLayout(row)
        return w

    def _connect_manual(self) -> None:
        host = self.connect_host.text().strip()
        if not host:
            self._status("Enter an IP address first.")
            return
        port = self.connect_port.value()
        self._status(f"Connecting to {host}:{port}…")
        self.wireless.connect(host, port)

    def _selected_remembered(self) -> dict | None:
        item = self.remembered_list.currentItem()
        return item.data(Qt.UserRole) if item else None

    def _reconnect_remembered(self) -> None:
        entry = self._selected_remembered()
        if entry:
            self._status(f"Connecting to {entry['host']}:{entry['port']}…")
            self.wireless.connect(entry["host"], entry["port"])

    def _disconnect_remembered(self) -> None:
        entry = self._selected_remembered()
        if entry:
            self.wireless.disconnect(entry["host"], entry["port"])

    def _forget_remembered(self) -> None:
        entry = self._selected_remembered()
        if entry:
            self.config.forget_wireless(entry["host"], entry["port"])
            self.config.save()
            self._reload_remembered()

    def _reload_remembered(self) -> None:
        self.remembered_list.clear()
        for entry in self.config.known_wireless:
            name = entry.get("name") or ""
            text = f"{entry['host']}:{entry['port']}"
            if name:
                text = f"{name} — {text}"
            item = QListWidgetItem(text)
            item.setData(Qt.UserRole, entry)
            self.remembered_list.addItem(item)

    # --- Pair (Android 11+) ----------------------------------------------
    def _build_pair_tab(self) -> QWidget:
        w = QWidget()
        layout = QVBoxLayout(w)
        layout.addWidget(
            QLabel(
                "On the phone: <b>Developer options → Wireless debugging → "
                "Pair device with pairing code</b>. Enter the IP, port and code it "
                "shows. After pairing, connect from the Discover or Connect tab."
            )
        )
        form = QFormLayout()
        self.pair_host = QLineEdit()
        self.pair_host.setPlaceholderText("192.168.1.50")
        self.pair_port = _port_spin(37000)
        self.pair_code = QLineEdit()
        self.pair_code.setPlaceholderText("6-digit code")
        form.addRow("IP address", self.pair_host)
        form.addRow("Pairing port", self.pair_port)
        form.addRow("Pairing code", self.pair_code)
        layout.addLayout(form)

        pair_btn = QPushButton("Pair")
        pair_btn.clicked.connect(self._pair_manual)
        layout.addWidget(pair_btn)
        layout.addStretch(1)
        return w

    def _pair_manual(self) -> None:
        host = self.pair_host.text().strip()
        code = self.pair_code.text().strip()
        if not host or not code:
            self._status("Enter the IP address and pairing code.")
            return
        self._status(f"Pairing with {host}:{self.pair_port.value()}…")
        self.wireless.pair(host, self.pair_port.value(), code)

    # --- USB → Wi-Fi bootstrap -------------------------------------------
    def _build_bootstrap_tab(self) -> QWidget:
        w = QWidget()
        layout = QVBoxLayout(w)
        layout.addWidget(
            QLabel(
                "With the phone plugged in over USB, switch it to wireless in one "
                "step: enable TCP/IP mode, read its Wi-Fi IP and connect. Then you "
                "can unplug the cable."
            )
        )
        form = QFormLayout()
        self.usb_combo = QComboBox()
        self.bootstrap_port = _port_spin(self.config.tcpip_port)
        form.addRow("USB device", self.usb_combo)
        form.addRow("Port", self.bootstrap_port)
        layout.addLayout(form)

        self.bootstrap_btn = QPushButton("Enable & Connect")
        self.bootstrap_btn.clicked.connect(self._bootstrap)
        layout.addWidget(self.bootstrap_btn)
        layout.addStretch(1)
        return w

    def _refresh_usb_devices(self) -> None:
        self.usb_combo.clear()
        devices = [d for d in self._usb_provider() if d.ready and not d.is_wireless]
        for d in devices:
            self.usb_combo.addItem(d.label, userData=d.serial)
        has_usb = bool(devices)
        self.usb_combo.setEnabled(has_usb)
        self.bootstrap_btn.setEnabled(has_usb)
        if not has_usb:
            self.usb_combo.addItem("No USB device connected")

    def _bootstrap(self) -> None:
        serial = self.usb_combo.currentData()
        if not serial:
            self._status("Plug in a device over USB first.")
            return
        port = self.bootstrap_port.value()
        self.config.tcpip_port = port
        self._status("Enabling TCP/IP and connecting…")
        self.wireless.bootstrap(serial, port)

    # --- shared result handling ------------------------------------------
    def _on_connected(self, host: str, port: int) -> None:
        self.config.remember_wireless(host, port)
        self.config.save()
        self._reload_remembered()

    def _on_result(self, action: str, ok: bool, message: str) -> None:
        prefix = "✓" if ok else "✗"
        self._status(f"{prefix} {message}")

    def _status(self, text: str) -> None:
        self.status.setText(text)


def _port_spin(value: int) -> QSpinBox:
    spin = QSpinBox()
    spin.setRange(1, 65535)
    spin.setValue(value)
    return spin

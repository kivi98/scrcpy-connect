"""Non-blocking detection of connected adb devices.

Polls `adb devices -l` with a QProcess on a timer so the UI thread never stalls,
and emits `devicesChanged` only when the set of devices actually changes.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from PySide6.QtCore import QObject, QProcess, QTimer, Signal

# An adb serial of the form ip:port denotes a wireless (TCP/IP) connection.
_WIRELESS_RE = re.compile(r"^\d{1,3}(?:\.\d{1,3}){3}:\d{1,5}$")


@dataclass(frozen=True)
class Device:
    serial: str
    state: str  # "device", "unauthorized", "offline", ...
    model: str = ""

    @property
    def ready(self) -> bool:
        return self.state == "device"

    @property
    def is_wireless(self) -> bool:
        return bool(_WIRELESS_RE.match(self.serial))

    @property
    def label(self) -> str:
        name = self.model.replace("_", " ") if self.model else self.serial
        tag = "📶 " if self.is_wireless else ""
        if self.state != "device":
            return f"{tag}{name} [{self.state}]"
        return f"{tag}{name} ({self.serial})"


class DeviceMonitor(QObject):
    devicesChanged = Signal(list)  # list[Device]
    error = Signal(str)

    def __init__(self, adb_path: str = "adb", interval_ms: int = 1500, parent=None):
        super().__init__(parent)
        self._adb_path = adb_path
        self._devices: list[Device] = []
        self._proc: QProcess | None = None

        self._timer = QTimer(self)
        self._timer.setInterval(interval_ms)
        self._timer.timeout.connect(self._poll)

    @property
    def devices(self) -> list[Device]:
        return list(self._devices)

    def start(self) -> None:
        self._poll()  # immediate first reading
        self._timer.start()

    def stop(self) -> None:
        self._timer.stop()
        if self._proc is not None:
            self._proc.kill()
            self._proc = None

    # --- internals -------------------------------------------------------
    def _poll(self) -> None:
        if self._proc is not None and self._proc.state() != QProcess.NotRunning:
            return  # previous poll still in flight; skip this tick
        proc = QProcess(self)
        proc.setProcessChannelMode(QProcess.MergedChannels)
        proc.finished.connect(lambda *_: self._on_finished(proc))
        proc.errorOccurred.connect(lambda err, p=proc: self._on_error(p, err))
        self._proc = proc
        proc.start(self._adb_path, ["devices", "-l"])

    def _on_error(self, proc: QProcess, err: QProcess.ProcessError) -> None:
        # Killing an in-flight poll (e.g. on stop) reports Crashed — ignore it.
        if err != QProcess.FailedToStart:
            return
        if proc is self._proc:
            self._proc = None
        self.error.emit(f"Cannot run '{self._adb_path}'. Is adb installed and on PATH?")

    def _on_finished(self, proc: QProcess) -> None:
        if proc is not self._proc:
            return
        output = bytes(proc.readAllStandardOutput()).decode("utf-8", "replace")
        self._proc = None
        devices = self._parse(output)
        if devices != self._devices:
            self._devices = devices
            self.devicesChanged.emit(list(devices))

    @staticmethod
    def _parse(output: str) -> list[Device]:
        devices: list[Device] = []
        for line in output.splitlines():
            line = line.strip()
            if not line or line.startswith("List of devices"):
                continue
            if line.startswith("*"):  # adb daemon notices
                continue
            parts = line.split()
            if len(parts) < 2:
                continue
            serial, state = parts[0], parts[1]
            model = ""
            for token in parts[2:]:
                if token.startswith("model:"):
                    model = token.split(":", 1)[1]
                    break
            devices.append(Device(serial=serial, state=state, model=model))
        return devices

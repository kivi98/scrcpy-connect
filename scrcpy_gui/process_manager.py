"""Lifecycle management for one or more scrcpy child processes.

In single-process (uhid) mode this owns one scrcpy. In two-process (otg) mode it
owns a video process and an `--otg` HID process and treats them as one unit:
they start together, stop together, and if one exits unexpectedly the other is
torn down and the failure is surfaced.
"""

from __future__ import annotations

from PySide6.QtCore import QObject, QProcess, QTimer, Signal

# A launch unit: (label, scrcpy-args).
Spec = tuple[str, list[str]]


class ScrcpyController(QObject):
    logLine = Signal(str)
    runningChanged = Signal(bool)
    failed = Signal(str)

    _KILL_GRACE_MS = 3000

    def __init__(self, scrcpy_path: str = "scrcpy", parent=None):
        super().__init__(parent)
        self._scrcpy_path = scrcpy_path
        self._procs: dict[str, QProcess] = {}
        self._stopping = False
        self._running_emitted = False

    def set_scrcpy_path(self, path: str) -> None:
        self._scrcpy_path = path

    def is_running(self) -> bool:
        return any(p.state() != QProcess.NotRunning for p in self._procs.values())

    def start(self, specs: list[Spec]) -> None:
        if self.is_running():
            return
        self._stopping = False
        self._running_emitted = False
        self._procs.clear()
        for name, args in specs:
            self._start_one(name, args)

    def stop(self) -> None:
        if not self.is_running():
            return
        self._stopping = True
        self.logLine.emit("… stopping scrcpy")
        for proc in list(self._procs.values()):
            self._terminate(proc)

    def shutdown(self) -> None:
        """Synchronous teardown for application exit."""
        self._stopping = True
        for proc in list(self._procs.values()):
            if proc.state() != QProcess.NotRunning:
                proc.terminate()
                if not proc.waitForFinished(self._KILL_GRACE_MS):
                    proc.kill()
                    proc.waitForFinished(1000)
        self._procs.clear()

    # --- internals -------------------------------------------------------
    def _start_one(self, name: str, args: list[str]) -> None:
        proc = QProcess(self)
        proc.setProcessChannelMode(QProcess.MergedChannels)
        proc.readyReadStandardOutput.connect(lambda p=proc, n=name: self._on_output(p, n))
        proc.started.connect(self._on_started)
        proc.finished.connect(
            lambda code, status, n=name: self._on_finished(n, code, status)
        )
        proc.errorOccurred.connect(lambda err, n=name: self._on_error(n, err))
        self._procs[name] = proc
        self.logLine.emit(f"$ [{name}] {self._scrcpy_path} {' '.join(args)}")
        proc.start(self._scrcpy_path, args)

    def _terminate(self, proc: QProcess) -> None:
        if proc.state() == QProcess.NotRunning:
            return
        proc.terminate()  # SIGTERM; scrcpy exits cleanly and releases the device
        QTimer.singleShot(
            self._KILL_GRACE_MS,
            lambda: proc.kill() if proc.state() != QProcess.NotRunning else None,
        )

    def _on_started(self) -> None:
        if not self._running_emitted:
            self._running_emitted = True
            self.runningChanged.emit(True)

    def _on_output(self, proc: QProcess, name: str) -> None:
        text = bytes(proc.readAllStandardOutput()).decode("utf-8", "replace")
        for line in text.splitlines():
            self.logLine.emit(f"[{name}] {line}")

    def _on_error(self, name: str, err: QProcess.ProcessError) -> None:
        if err == QProcess.FailedToStart:
            self.failed.emit(
                f"Could not start '{self._scrcpy_path}' [{name}]. "
                "Is scrcpy installed and on PATH?"
            )

    def _on_finished(self, name: str, exit_code: int, status: QProcess.ExitStatus) -> None:
        crashed = status == QProcess.CrashExit
        if self._stopping:
            self.logLine.emit(f"[{name}] stopped")
        else:
            self.logLine.emit(f"[{name}] exited (code {exit_code})")
            if exit_code != 0 or crashed:
                self.failed.emit(
                    f"scrcpy [{name}] exited with code {exit_code}. See the log for details."
                )
            # An unexpected exit of one unit tears down the rest.
            self._stopping = True
            for other_name, other in self._procs.items():
                if other_name != name:
                    self._terminate(other)

        self._procs.pop(name, None)
        if not self.is_running():
            self._stopping = False
            self._running_emitted = False
            self.runningChanged.emit(False)

"""Driving adb's wireless-connection workflows without blocking the UI thread.

Every adb subcommand is run in a short-lived QProcess; outcomes are reported
through the `result(action, ok, message)` signal. Nothing here ever calls
`waitFor*` on the UI thread, and every command is bounded by a timeout so a hung
adb can't wedge the application.

Supported flows:
  * bootstrap()  -- USB → Wi-Fi: `tcpip` then read the device IP then `connect`.
  * pair()       -- Android 11+ pairing with an ip:port and 6-digit code.
  * connect()    -- plain `adb connect ip:port`.
  * disconnect() -- `adb disconnect ip:port`.
  * discover()   -- `adb mdns services` auto-discovery (Android 11+).
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from PySide6.QtCore import QObject, QProcess, QTimer, Signal

# host:port where host is an IPv4 address — what an adb wireless serial looks like.
HOSTPORT_RE = re.compile(r"^(\d{1,3}(?:\.\d{1,3}){3}):(\d{1,5})$")
# An IPv4 address embedded in `ip route` output, captured after `src`.
_SRC_RE = re.compile(r"\bsrc\s+(\d{1,3}(?:\.\d{1,3}){3})\b")
# Words in adb output that mean a command failed despite a zero exit code.
_FAIL_RE = re.compile(r"(?i)\b(failed|cannot|unable|error|refused)\b")
# adb's reply when its server was built without mDNS support.
_NO_MDNS_RE = re.compile(r"unknown host service")
# An IPv4 address on an `inet` line of `ip addr` output.
_INET_RE = re.compile(r"\binet (\d{1,3}(?:\.\d{1,3}){3})")
# An interface header line in `ip addr`, e.g. "24: wlan0: <BROADCAST,...>".
_IFACE_RE = re.compile(r"^\d+:\s+(\S+?):")


@dataclass(frozen=True)
class MdnsService:
    name: str  # adb's mDNS instance name
    host: str
    port: int
    kind: str  # "pairing" or "connect"


class AdbWireless(QObject):
    # action ∈ {bootstrap, pair, connect, disconnect, mdns}
    result = Signal(str, bool, str)  # action, ok, message
    connected = Signal(str, int)  # host, port — on a successful connect/bootstrap
    log = Signal(str)
    mdnsServices = Signal(list)  # list[MdnsService]

    _TIMEOUT_MS = 20000

    def __init__(self, adb_path: str = "adb", parent=None):
        super().__init__(parent)
        self._adb_path = adb_path
        self._procs: set[QProcess] = set()  # keep refs alive until finished

    def set_adb_path(self, path: str) -> None:
        self._adb_path = path

    # --- public workflows ------------------------------------------------
    def bootstrap(self, serial: str, port: int) -> None:
        """USB → Wi-Fi: enable tcpip, discover the device IP, then connect."""

        def after_connect(host: str, ok: bool, output: str) -> None:
            text = output.strip()
            good = ok and not _FAIL_RE.search(text)
            msg = (
                f"Connected to {host}:{port} — you can unplug the cable now."
                if good
                else text or "connect failed"
            )
            if good:
                self.connected.emit(host, port)
            self.result.emit("bootstrap", good, msg)

        def after_ip(host: str | None) -> None:
            if not host:
                self.result.emit(
                    "bootstrap",
                    False,
                    "Could not determine the device's Wi-Fi IP. Make sure the phone "
                    "is connected to Wi-Fi (not just mobile data), then try again.",
                )
                return
            self._exec(["connect", f"{host}:{port}"], lambda o, t: after_connect(host, o, t))

        def after_tcpip(ok: bool, output: str) -> None:
            if not ok:
                self.result.emit("bootstrap", False, output.strip() or "tcpip mode failed")
                return
            self._resolve_ip(serial, after_ip)

        self._exec(self._with_serial(serial, ["tcpip", str(port)]), after_tcpip)

    def _resolve_ip(self, serial: str, on_ip) -> None:
        """Find the device's Wi-Fi IP, trying `ip addr` first then `ip route`."""

        def after_route(ok: bool, output: str) -> None:
            on_ip(self._parse_ip(output) if ok else None)

        def after_addr(ok: bool, output: str) -> None:
            ip = self._parse_addr(output) if ok else None
            if ip:
                on_ip(ip)
                return
            self._exec(self._with_serial(serial, ["shell", "ip", "route"]), after_route)

        self._exec(self._with_serial(serial, ["shell", "ip", "addr"]), after_addr)

    def pair(self, host: str, port: int, code: str) -> None:
        def cb(ok: bool, output: str) -> None:
            text = output.strip()
            good = ok and "successfully" in text.lower()
            self.result.emit("pair", good, text or ("paired" if good else "pairing failed"))

        self._exec(["pair", f"{host}:{port}", code], cb)

    def connect(self, host: str, port: int) -> None:
        def cb(ok: bool, output: str) -> None:
            text = output.strip()
            good = ok and not _FAIL_RE.search(text)
            if good:
                self.connected.emit(host, port)
            self.result.emit("connect", good, text or f"connect {host}:{port}")

        self._exec(["connect", f"{host}:{port}"], cb)

    def disconnect(self, host: str, port: int) -> None:
        target = f"{host}:{port}"
        self._exec(
            ["disconnect", target],
            lambda ok, out: self.result.emit("disconnect", ok, out.strip() or f"disconnected {target}"),
        )

    def discover(self) -> None:
        def cb(ok: bool, output: str) -> None:
            if ok:
                self.mdnsServices.emit(self._parse_mdns(output))
                return
            self.result.emit("mdns", False, self._mdns_error_message(output))

        self._exec(["mdns", "services"], cb)

    def mdns_check(self, callback) -> None:
        """Report whether this adb build supports mDNS, via `adb mdns check`."""
        self._exec(
            ["mdns", "check"],
            lambda ok, out: callback(ok and not _NO_MDNS_RE.search(out)),
        )

    @staticmethod
    def _mdns_error_message(output: str) -> str:
        text = output.strip()
        if _NO_MDNS_RE.search(text):
            return (
                "This adb build has no mDNS support, so discovery is unavailable. "
                "Use the Pair or USB → Wi-Fi tab instead, or install Google's "
                "platform-tools adb to enable Discover."
            )
        return text or "mDNS discovery is unavailable."

    # --- parsing helpers (pure, unit-testable) ---------------------------
    @staticmethod
    def _parse_ip(route_output: str) -> str | None:
        """Pick the device's LAN IP from `ip route`, preferring a wlan route."""
        fallback = None
        for line in route_output.splitlines():
            m = _SRC_RE.search(line)
            if not m:
                continue
            if "wlan" in line:
                return m.group(1)
            fallback = fallback or m.group(1)
        return fallback

    @staticmethod
    def _parse_addr(output: str) -> str | None:
        """Pick the device's Wi-Fi IPv4 from `ip addr`, preferring a wlan* iface."""
        fallback = None
        iface = ""
        for line in output.splitlines():
            head = _IFACE_RE.match(line.strip())
            if head:
                iface = head.group(1)
                continue
            m = _INET_RE.search(line)
            if not m:
                continue
            ip = m.group(1)
            if ip.startswith("127."):
                continue
            if "wlan" in iface:
                return ip
            fallback = fallback or ip
        return fallback

    @staticmethod
    def _parse_mdns(output: str) -> list[MdnsService]:
        services: list[MdnsService] = []
        for line in output.splitlines():
            parts = line.split()
            if len(parts) < 3:
                continue
            name, service_type, addr = parts[0], parts[1], parts[-1]
            m = HOSTPORT_RE.match(addr)
            if not m:
                continue
            if "pairing" in service_type:
                kind = "pairing"
            elif "connect" in service_type:
                kind = "connect"
            else:
                continue
            services.append(
                MdnsService(name=name, host=m.group(1), port=int(m.group(2)), kind=kind)
            )
        return services

    # --- internals -------------------------------------------------------
    @staticmethod
    def _with_serial(serial: str, args: list[str]) -> list[str]:
        return (["-s", serial] if serial else []) + args

    def _exec(self, args, callback) -> None:
        """Run `adb <args>` and invoke callback(ok: bool, output: str) exactly once."""
        proc = QProcess(self)
        proc.setProcessChannelMode(QProcess.MergedChannels)
        self._procs.add(proc)

        timer = QTimer(self)
        timer.setSingleShot(True)
        timer.setInterval(self._TIMEOUT_MS)

        state = {"done": False}

        def finalize(ok: bool, output: str) -> None:
            if state["done"]:
                return
            state["done"] = True
            timer.stop()
            self._procs.discard(proc)
            proc.deleteLater()
            callback(ok, output)

        def on_finished(code, status) -> None:
            output = bytes(proc.readAllStandardOutput()).decode("utf-8", "replace")
            finalize(code == 0 and status == QProcess.NormalExit, output)

        def on_error(err) -> None:
            if err == QProcess.FailedToStart:
                finalize(False, f"Cannot run '{self._adb_path}'. Is adb installed and on PATH?")

        def on_timeout() -> None:
            proc.kill()  # on_finished fires next with CrashExit, but finalize is idempotent
            finalize(False, "adb timed out.")

        proc.finished.connect(on_finished)
        proc.errorOccurred.connect(on_error)
        timer.timeout.connect(on_timeout)

        self.log.emit(f"$ {self._adb_path} {' '.join(args)}")
        proc.start(self._adb_path, args)
        timer.start()

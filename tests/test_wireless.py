"""Unit tests for the pure parsing helpers in the wireless layer."""

from scrcpy_gui.config import Config
from scrcpy_gui.device_monitor import Device
from scrcpy_gui.wireless import AdbWireless


def test_parse_ip_prefers_wlan_route():
    output = (
        "10.0.0.0/24 dev rmnet0 proto kernel scope link src 10.0.0.9\n"
        "192.168.1.0/24 dev wlan0 proto kernel scope link src 192.168.1.42\n"
    )
    assert AdbWireless._parse_ip(output) == "192.168.1.42"


def test_parse_ip_falls_back_to_any_src():
    output = "10.0.0.0/24 dev rmnet0 proto kernel scope link src 10.0.0.9\n"
    assert AdbWireless._parse_ip(output) == "10.0.0.9"


def test_parse_ip_none_when_no_src():
    assert AdbWireless._parse_ip("unreachable\n") is None


def test_parse_addr_prefers_wlan():
    output = (
        "1: lo: <LOOPBACK,UP> mtu 65536\n"
        "    inet 127.0.0.1/8 scope host lo\n"
        "22: rmnet0: <UP> mtu 1500\n"
        "    inet 10.20.30.40/30 scope global rmnet0\n"
        "24: wlan0: <BROADCAST,MULTICAST,UP> mtu 1500\n"
        "    inet 192.168.1.42/24 brd 192.168.1.255 scope global wlan0\n"
    )
    assert AdbWireless._parse_addr(output) == "192.168.1.42"


def test_parse_addr_skips_loopback_falls_back():
    output = (
        "1: lo: <LOOPBACK,UP> mtu 65536\n"
        "    inet 127.0.0.1/8 scope host lo\n"
        "22: rmnet0: <UP> mtu 1500\n"
        "    inet 10.20.30.40/30 scope global rmnet0\n"
    )
    assert AdbWireless._parse_addr(output) == "10.20.30.40"


def test_parse_addr_none_when_no_inet():
    assert AdbWireless._parse_addr("1: lo: <LOOPBACK>\n") is None


def test_mdns_error_message_detects_no_support():
    msg = AdbWireless._mdns_error_message("error: unknown host service 'mdns:services'")
    assert "no mDNS support" in msg


def test_mdns_error_message_passes_through_other_errors():
    assert AdbWireless._mdns_error_message("error: device offline") == "error: device offline"


def test_parse_mdns_pairing_and_connect():
    output = (
        "List of discovered mdns services\n"
        "adb-abc-Xy\t_adb-tls-connect._tcp\t192.168.1.42:37755\n"
        "adb-abc-Xy\t_adb-tls-pairing._tcp\t192.168.1.42:42801\n"
        "garbage line without enough fields\n"
    )
    services = AdbWireless._parse_mdns(output)
    assert {(s.kind, s.port) for s in services} == {("connect", 37755), ("pairing", 42801)}
    assert all(s.host == "192.168.1.42" for s in services)


def test_parse_mdns_ignores_non_hostport():
    output = "name\t_adb-tls-connect._tcp\tnot-an-address\n"
    assert AdbWireless._parse_mdns(output) == []


def test_device_is_wireless():
    assert Device("192.168.1.42:5555", "device").is_wireless is True
    assert Device("ABCD1234", "device").is_wireless is False


def test_device_label_wifi_badge():
    label = Device("192.168.1.42:5555", "device", "Pixel_5").label
    assert label.startswith("📶")
    assert "Pixel 5" in label


def test_config_remember_dedupes_and_orders():
    c = Config()
    c.remember_wireless("192.168.1.42", 5555, "Pixel")
    c.remember_wireless("10.0.0.9", 5555)
    c.remember_wireless("192.168.1.42", 5555, "Pixel")  # moves to front, no dupe
    assert [e["host"] for e in c.known_wireless] == ["192.168.1.42", "10.0.0.9"]


def test_config_forget():
    c = Config()
    c.remember_wireless("192.168.1.42", 5555)
    c.forget_wireless("192.168.1.42", 5555)
    assert c.known_wireless == []

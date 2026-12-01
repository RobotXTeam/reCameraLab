"""Discovery tests: interface selection and reCamera identification."""
from __future__ import annotations

import unittest
from unittest import mock

import requests

from recameralab import devices
from recameralab.devices import Device, LocalInterface


class FakeResponse:
    def __init__(self, ok: bool = True, payload=None, text: str = "") -> None:
        self.ok = ok
        self._payload = payload
        self.text = text

    def json(self):
        return self._payload


class FakeSession:
    def __init__(self, routes: dict) -> None:
        self.routes = routes

    def get(self, url: str, timeout: float = 0):
        for suffix, response in self.routes.items():
            if url.endswith(suffix):
                return response
        return FakeResponse(ok=False)


class InterfaceSelectionTests(unittest.TestCase):
    def test_labels_describe_kind_and_address(self):
        from recameralab.i18n import set_language

        wifi = LocalInterface("wlp2s0", "192.168.4.20", 24, "wifi", "up")
        usb = LocalInterface("enx001122334455", "192.168.42.2", 24, "usb", "up")
        virtual = LocalInterface("vpn0", "172.16.3.2", 24, "virtual", "up")
        try:
            set_language("zh")
            self.assertIn("Wi-Fi", wifi.label)
            self.assertIn("192.168.4.20/24", wifi.label)
            self.assertIn("USB 网口", usb.label)
            set_language("en")
            self.assertIn("USB Ethernet", usb.label)
            self.assertIn("Virtual adapter", virtual.label)
        finally:
            set_language("en")
        self.assertTrue(wifi.is_physical)
        self.assertFalse(virtual.is_physical)

    def test_scan_targets_only_include_selected_networks(self):
        wifi = LocalInterface("wlp2s0", "192.168.4.20", 24, "wifi", "up")
        usb = LocalInterface("enx001122334455", "192.168.2.10", 24, "usb", "up")
        targets = set(devices.scan_targets([wifi]))
        self.assertIn("192.168.4.1", targets)
        self.assertIn("192.168.4.20", targets)
        self.assertFalse(any(ip.startswith("192.168.2.") for ip in targets))
        both = set(devices.scan_targets([wifi, usb]))
        self.assertIn("192.168.2.1", both)
        self.assertIn("192.168.4.1", both)

    def test_discover_honours_explicit_interfaces(self):
        wifi = LocalInterface("wlp2s0", "192.168.4.20", 24, "wifi", "up")
        probed: list[str] = []

        def fake_tcp_open(ip, port, timeout=0.35):
            probed.append(ip)
            return False

        with mock.patch.object(devices, "tcp_open", side_effect=fake_tcp_open):
            devices.discover(ifaces=[wifi], workers=16, timeout=0.01)
        self.assertIn("192.168.4.1", probed)
        self.assertIn("192.168.4.20", probed)
        self.assertFalse(any(ip.startswith("192.168.2.") for ip in probed))
        # An explicit selection is strict: the USB gadget is not added when
        # no selected interface covers 192.168.42.0/24.
        self.assertNotIn("192.168.42.1", probed)

    def test_full_discover_still_probes_usb_gadget(self):
        wifi = LocalInterface("wlp2s0", "192.168.4.20", 24, "wifi", "up")
        probed: list[str] = []

        def fake_tcp_open(ip, port, timeout=0.35):
            probed.append(ip)
            return False

        with mock.patch.object(devices, "local_interfaces", return_value=[wifi]), \
                mock.patch.object(devices, "tcp_open", side_effect=fake_tcp_open):
            devices.discover(workers=16, timeout=0.01)
        self.assertIn("192.168.42.1", probed)

    def test_discovered_devices_use_configured_credentials(self):
        wifi = LocalInterface("wlp2s0", "192.168.4.20", 24, "wifi", "up")

        def fake_tcp_open(ip, port, timeout=0.35):
            return ip == "192.168.4.20"

        def fake_info(ip, timeout=2.5):
            return {
                "osName": "reCamera OS",
                "osVersion": "1.2.3",
                "_detect": "supervisor-api",
            }

        with mock.patch.object(devices, "tcp_open", side_effect=fake_tcp_open), \
                mock.patch.object(devices, "http_device_info", side_effect=fake_info):
            found = devices.discover(
                ifaces=[wifi], workers=8, timeout=0.01,
                default_user="recamera", default_password="demo-pass")
        self.assertEqual(len(found), 1)
        self.assertEqual(found[0].user, "recamera")
        self.assertEqual(found[0].password, "demo-pass")


class CrossPlatformInterfaceTests(unittest.TestCase):
    def test_psutil_enumeration_maps_kinds_and_prefixes(self):
        import socket as _socket
        from types import SimpleNamespace

        class FakePsutil:
            AF_LINK = 99

            @staticmethod
            def net_if_addrs():
                return {
                    "Wi-Fi": [
                        SimpleNamespace(family=_socket.AF_INET,
                                        address="192.168.1.23",
                                        netmask="255.255.255.0"),
                        SimpleNamespace(family=99, address="aa-bb-cc-dd-ee-ff",
                                        netmask=""),
                    ],
                    "Ethernet": [
                        SimpleNamespace(family=_socket.AF_INET,
                                        address="10.0.0.5",
                                        netmask="255.0.0.0"),
                    ],
                    "Loopback": [
                        SimpleNamespace(family=_socket.AF_INET,
                                        address="127.0.0.1",
                                        netmask="255.0.0.0"),
                    ],
                    "vEthernet (WSL)": [
                        SimpleNamespace(family=_socket.AF_INET,
                                        address="172.20.0.1",
                                        netmask="255.255.240.0"),
                    ],
                }

            @staticmethod
            def net_if_stats():
                return {
                    "Wi-Fi": SimpleNamespace(isup=True),
                    "Ethernet": SimpleNamespace(isup=False),
                    "Loopback": SimpleNamespace(isup=True),
                    "vEthernet (WSL)": SimpleNamespace(isup=True),
                }

        ifaces = devices._local_interfaces_psutil(FakePsutil)
        by_name = {i.name: i for i in ifaces}
        self.assertEqual(by_name["Wi-Fi"].kind, "wifi")
        self.assertEqual(by_name["Wi-Fi"].ip, "192.168.1.23")
        self.assertEqual(by_name["Wi-Fi"].prefix, 24)
        self.assertEqual(by_name["Wi-Fi"].mac, "aa:bb:cc:dd:ee:ff")
        self.assertEqual(by_name["Ethernet"].prefix, 8)
        self.assertEqual(by_name["Ethernet"].state, "down")
        self.assertEqual(by_name["vEthernet (WSL)"].kind, "virtual")
        self.assertNotIn("Loopback", by_name)


class StatusRefreshTests(unittest.TestCase):
    def test_refresh_statuses_reports_present_and_missing(self):
        devs = [Device(ip="192.168.4.10"), Device(ip="192.168.4.11")]

        def fake_info(ip, timeout=3.0):
            return {"osVersion": "1.2.3"} if ip.endswith(".10") else None

        def fake_tcp(ip, port, timeout=0.35):
            return port == 80 and ip.endswith(".10")

        with mock.patch.object(devices, "tcp_open", side_effect=fake_tcp), \
                mock.patch.object(devices, "http_device_info", side_effect=fake_info):
            out = devices.refresh_statuses(devs, workers=2, timeout=0.1)
        self.assertEqual(out["192.168.4.10"]["osVersion"], "1.2.3")
        self.assertIsNone(out["192.168.4.11"])

    def test_ssh_only_device_is_still_online(self):
        def fake_tcp(ip, port, timeout=0.35):
            return port == 22

        with mock.patch.object(devices, "tcp_open", side_effect=fake_tcp), \
                mock.patch.object(devices, "http_device_info", return_value=None):
            out = devices.refresh_statuses([Device(ip="192.168.4.12")])
        self.assertEqual(out["192.168.4.12"], {"_online": "ssh"})


class IdentificationTests(unittest.TestCase):
    def _info(self, routes: dict):
        with mock.patch.object(devices, "_session", return_value=FakeSession(routes)):
            return devices.http_device_info("192.168.2.50")

    def test_supervisor_api_is_preferred(self):
        info = self._info({
            "/api/deviceMgr/queryDeviceInfo": FakeResponse(
                payload={"code": 0, "data": {
                    "osName": "reCamera OS", "osVersion": "0.4.13",
                    "type": "Basic WiFi 8G", "sn": "123"}}),
        })
        self.assertIsNotNone(info)
        self.assertEqual(info["_detect"], "supervisor-api")
        self.assertEqual(info["osName"], "reCamera OS")

    def test_version_api_is_a_fallback(self):
        info = self._info({
            "/api/version": FakeResponse(
                payload={"code": 0, "data": "0.2.6", "uptime": 1000}),
        })
        self.assertIsNotNone(info)
        self.assertEqual(info["osVersion"], "0.2.6")
        self.assertEqual(info["_detect"], "version-api")

    def test_web_page_keyword_is_the_last_resort(self):
        info = self._info({
            "/": FakeResponse(text="<html><title>reCamera Basic</title></html>"),
        })
        self.assertIsNotNone(info)
        self.assertEqual(info["_detect"], "web-page")

    def test_unrelated_http_server_is_rejected(self):
        info = self._info({
            "/": FakeResponse(text="<html>hello world</html>"),
        })
        self.assertIsNone(info)

    def test_network_error_is_rejected(self):
        class BrokenSession:
            def get(self, url, timeout=0):
                raise requests.ConnectionError("unreachable")

        with mock.patch.object(devices, "_session", return_value=BrokenSession()):
            self.assertIsNone(devices.http_device_info("192.168.2.50"))


if __name__ == "__main__":
    unittest.main()
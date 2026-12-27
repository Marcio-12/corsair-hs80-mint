from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from corsair_hs80.device_finder import HIDDevice
from corsair_hs80.telemetry import (
    Telemetry,
    collect_telemetry,
    compute_battery_label,
    load_telemetry,
    save_telemetry,
)


class TelemetryCacheTests(unittest.TestCase):
    def test_round_trips_state_with_unknown_battery(self) -> None:
        state = Telemetry(
            status="wireless",
            updated_at="2026-01-01T00:00:00+00:00",
            receiver="/dev/hidraw2",
            headset=None,
            battery_pct=62,
            charging=True,
            battery_state="charging",
        )
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "telemetry.json"
            self.assertTrue(save_telemetry(state, path))
            self.assertEqual(load_telemetry(path), state)

    def test_missing_cache_is_absent_not_an_error(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            self.assertIsNone(load_telemetry(Path(directory) / "missing.json"))

    def test_battery_labels_cover_unknown_discharging_charging_and_full(self) -> None:
        self.assertEqual(
            compute_battery_label(None, None),
            "N/D (aguardando protocolo HID)",
        )
        self.assertEqual(compute_battery_label(75, False), "75%")
        self.assertEqual(compute_battery_label(62, True), "62% • Carregando")
        self.assertEqual(compute_battery_label(100, True), "100% • Carregado")

    def test_hid_failures_leave_battery_unknown(self) -> None:
        failures = (
            PermissionError("access denied"),
            TimeoutError("no response"),
            OSError("descriptor unavailable"),
        )
        for index, failure in enumerate(failures):
            with self.subTest(failure=type(failure).__name__):
                device = HIDDevice(
                    kind="receiver",
                    vendor_id="1b1c",
                    product_id="0a6b",
                    node=Path(f"/dev/hidraw-bragi-failure-{index}"),
                    sysfs_path=Path(f"/sys/devices/bragi-failure-{index}"),
                )
                with (
                    patch(
                        "corsair_hs80.telemetry.find_devices",
                        return_value=[device],
                    ),
                    patch(
                        "corsair_hs80.telemetry.read_battery",
                        side_effect=failure,
                    ),
                ):
                    state = collect_telemetry()

                self.assertIsNone(state.battery_pct)
                self.assertFalse(state.charging)
                self.assertEqual(state.battery_state, "discharging")

    def test_vendor_collection_without_passive_battery_report_stays_unknown(self) -> None:
        device = HIDDevice(
            kind="receiver",
            vendor_id="1b1c",
            product_id="0a6b",
            node=Path("/dev/hidraw-bragi-reading-test"),
            sysfs_path=Path("/sys/devices/bragi-reading-test"),
        )
        with (
            patch("corsair_hs80.telemetry.find_devices", return_value=[device]),
            patch("corsair_hs80.telemetry.read_battery", return_value=None),
        ):
            state = collect_telemetry()

        self.assertIsNone(state.battery_pct)
        self.assertFalse(state.charging)
        self.assertEqual(state.battery_state, "discharging")

    def test_real_receiver_response_feeds_battery_and_connection_state(self) -> None:
        receiver = HIDDevice(
            kind="receiver",
            vendor_id="1b1c",
            product_id="0a6b",
            node=Path("/dev/hidraw-telemetry-real-response"),
            sysfs_path=Path("/sys/devices/telemetry-real-response"),
        )
        headset = HIDDevice(
            kind="headset",
            vendor_id="1b1c",
            product_id="0a6a",
            node=Path("/dev/hidraw-telemetry-usb"),
            sysfs_path=Path("/sys/devices/telemetry-usb"),
        )
        response = bytes.fromhex("01 f1 00 0f 00 c2 01") + bytes(58)
        with (
            patch(
                "corsair_hs80.telemetry.find_devices",
                side_effect=[[receiver], [receiver, headset]],
            ),
            patch(
                "corsair_hs80.bragi.detect_vendor_collections",
                return_value={receiver.node: frozenset({0xFF42})},
            ),
            patch("corsair_hs80.bragi.os.open", return_value=43),
            patch("corsair_hs80.bragi.os.write", return_value=65) as write_report,
            patch(
                "corsair_hs80.bragi.select.select",
                return_value=([43], [], []),
            ),
            patch("corsair_hs80.bragi.os.read", return_value=response),
            patch("corsair_hs80.bragi.os.close"),
        ):
            wireless_state = collect_telemetry()
            usb_state = collect_telemetry()

        self.assertEqual(wireless_state.battery_pct, 45)
        self.assertFalse(wireless_state.charging)
        self.assertEqual(wireless_state.battery_state, "discharging")
        self.assertEqual(
            compute_battery_label(
                wireless_state.battery_pct, wireless_state.charging
            ),
            "45%",
        )
        self.assertEqual(usb_state.battery_pct, 45)
        self.assertTrue(usb_state.charging)
        self.assertEqual(usb_state.battery_state, "charging")
        self.assertEqual(
            compute_battery_label(usb_state.battery_pct, usb_state.charging),
            "45% • Carregando",
        )
        write_report.assert_called_once()


if __name__ == "__main__":
    unittest.main()

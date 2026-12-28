from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from corsair_hs80 import telemetry
from corsair_hs80.device_finder import HIDDevice
from corsair_hs80.telemetry import (
    Telemetry,
    _read_battery_with_throttle,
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

    def test_failed_battery_save_preserves_last_value_and_timestamp(self) -> None:
        previous = Telemetry(
            status="wireless",
            updated_at="2026-01-01T00:00:00+00:00",
            receiver="/dev/hidraw2",
            headset=None,
            battery_pct=62,
            charging=False,
            battery_state="discharging",
        )
        failed_read = Telemetry(
            status="wireless",
            updated_at="2026-01-01T00:00:30+00:00",
            receiver="/dev/hidraw2",
            headset=None,
            battery_pct=None,
            charging=False,
            battery_state="discharging",
        )
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "telemetry.json"
            self.assertTrue(save_telemetry(previous, path))
            self.assertTrue(save_telemetry(failed_read, path))

            cached = load_telemetry(path)

        self.assertIsNotNone(cached)
        assert cached is not None
        self.assertEqual(cached.battery_pct, 62)
        self.assertEqual(cached.updated_at, previous.updated_at)
        self.assertEqual(cached.status, failed_read.status)

    def test_99_percent_promotes_only_after_300_charging_seconds(self) -> None:
        state = Telemetry(
            status="usb",
            updated_at="2026-12-27T00:00:00+00:00",
            receiver=None,
            headset="/dev/hidraw-usb-99",
            battery_pct=99,
            charging=True,
            battery_state="charging",
        )
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "telemetry.json"
            with (
                patch.multiple(
                    "corsair_hs80.telemetry",
                    _BATTERY_99_SINCE=None,
                    _BATTERY_99_PROMOTED=False,
                ),
                patch(
                    "corsair_hs80.telemetry.time.monotonic",
                    side_effect=[0.0, 299.9, 300.0],
                ),
            ):
                self.assertTrue(save_telemetry(state, path))
                before_five_minutes = load_telemetry(path)
                self.assertTrue(save_telemetry(state, path))
                before_promotion = load_telemetry(path)
                assert before_promotion is not None
                self.assertEqual(before_promotion.battery_pct, 99)
                self.assertTrue(save_telemetry(state, path))
                at_five_minutes = load_telemetry(path)

        assert before_five_minutes is not None
        self.assertEqual(before_five_minutes.battery_pct, 99)
        self.assertEqual(before_five_minutes.battery_state, "charging")
        assert at_five_minutes is not None
        self.assertEqual(at_five_minutes.battery_pct, 100)
        self.assertEqual(at_five_minutes.battery_state, "charged")

    def test_99_percent_timer_restarts_after_unplugging(self) -> None:
        charging = Telemetry(
            status="usb",
            updated_at="2026-12-27T00:00:00+00:00",
            receiver=None,
            headset="/dev/hidraw-usb-99",
            battery_pct=99,
            charging=True,
            battery_state="charging",
        )
        disconnected = Telemetry(
            status="wireless",
            updated_at="2026-12-27T00:03:20+00:00",
            receiver="/dev/hidraw-receiver",
            headset=None,
            battery_pct=99,
            charging=False,
            battery_state="discharging",
        )
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "telemetry.json"
            with (
                patch.multiple(
                    "corsair_hs80.telemetry",
                    _BATTERY_99_SINCE=None,
                    _BATTERY_99_PROMOTED=False,
                ),
                patch(
                    "corsair_hs80.telemetry.time.monotonic",
                    side_effect=[0.0, 200.0, 200.0, 499.9, 500.0],
                ),
            ):
                self.assertTrue(save_telemetry(charging, path))
                self.assertTrue(save_telemetry(disconnected, path))
                self.assertTrue(save_telemetry(charging, path))
                self.assertTrue(save_telemetry(charging, path))
                before_five_minutes = load_telemetry(path)
                self.assertTrue(save_telemetry(charging, path))
                at_five_minutes = load_telemetry(path)

        assert before_five_minutes is not None
        assert at_five_minutes is not None
        self.assertEqual(before_five_minutes.battery_pct, 99)
        self.assertEqual(at_five_minutes.battery_pct, 100)

    def test_lower_valid_reading_restarts_99_percent_timer(self) -> None:
        charging_99 = Telemetry(
            status="usb",
            updated_at="2026-12-27T00:00:00+00:00",
            receiver=None,
            headset="/dev/hidraw-usb-99",
            battery_pct=99,
            charging=True,
            battery_state="charging",
        )
        charging_98 = Telemetry(
            status="usb",
            updated_at="2026-12-27T00:03:20+00:00",
            receiver=None,
            headset="/dev/hidraw-usb-99",
            battery_pct=98,
            charging=True,
            battery_state="charging",
        )
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "telemetry.json"
            with (
                patch.multiple(
                    "corsair_hs80.telemetry",
                    _BATTERY_99_SINCE=None,
                    _BATTERY_99_PROMOTED=False,
                ),
                patch(
                    "corsair_hs80.telemetry.time.monotonic",
                    side_effect=[0.0, 200.0, 210.0, 509.9, 510.0],
                ),
            ):
                self.assertTrue(save_telemetry(charging_99, path))
                self.assertTrue(save_telemetry(charging_98, path))
                self.assertTrue(save_telemetry(charging_99, path))
                self.assertTrue(save_telemetry(charging_99, path))
                before_five_minutes = load_telemetry(path)
                self.assertTrue(save_telemetry(charging_99, path))
                at_five_minutes = load_telemetry(path)

        assert before_five_minutes is not None
        assert at_five_minutes is not None
        self.assertEqual(before_five_minutes.battery_pct, 99)
        self.assertEqual(at_five_minutes.battery_pct, 100)

    def test_throttle_retains_same_device_reading_after_bragi_none(self) -> None:
        device = HIDDevice(
            kind="receiver",
            vendor_id="1b1c",
            product_id="0a6b",
            node=Path("/dev/hidraw-throttle-cache"),
            sysfs_path=Path("/sys/devices/throttle-cache"),
        )
        with (
            patch.multiple(
                "corsair_hs80.telemetry",
                _LAST_BATTERY_KEY=None,
                _LAST_BATTERY_TIME=0.0,
                _LAST_BATTERY_READING=None,
                _LAST_BATTERY_READ_FAILED=False,
            ),
            patch(
                "corsair_hs80.telemetry.time.monotonic",
                side_effect=[0.0, 0.0, 31.0, 31.0, 32.0, 62.0, 62.0],
            ),
            patch(
                "corsair_hs80.telemetry.read_battery",
                side_effect=[62, None, None],
            ) as read_battery,
        ):
            self.assertEqual(_read_battery_with_throttle([device]), 62)
            self.assertIsNone(_read_battery_with_throttle([device]))
            self.assertEqual(telemetry._LAST_BATTERY_READING, 62)
            self.assertIsNone(_read_battery_with_throttle([device]))
            other_device = HIDDevice(
                kind="receiver",
                vendor_id="1b1c",
                product_id="0a6b",
                node=Path("/dev/hidraw-throttle-cache-other"),
                sysfs_path=Path("/sys/devices/throttle-cache-other"),
            )
            self.assertIsNone(_read_battery_with_throttle([other_device]))

        self.assertEqual(read_battery.call_count, 3)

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

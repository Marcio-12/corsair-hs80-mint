from __future__ import annotations

import unittest
from unittest.mock import mock_open, patch

from corsair_hs80.telemetry import Telemetry
from corsair_hs80 import tray
from corsair_hs80.tray import _status_text


class TrayBatteryStatusTests(unittest.TestCase):
    def test_status_menu_includes_charging_and_charged_labels(self) -> None:
        charging = Telemetry(
            status="wireless",
            updated_at="2026-12-27T00:00:00+00:00",
            receiver="/dev/hidraw1",
            headset=None,
            battery_pct=62,
            charging=True,
            battery_state="charging",
        )
        charged = Telemetry(
            status="usb",
            updated_at="2026-12-27T00:00:00+00:00",
            receiver=None,
            headset="/dev/hidraw2",
            battery_pct=100,
            charging=True,
            battery_state="charged",
        )
        self.assertIn("62% • Carregando", _status_text(charging))
        self.assertIn("100% • Carregado", _status_text(charged))

    def test_critical_battery_is_indicated_in_tray_status(self) -> None:
        critical = Telemetry(
            status="wireless",
            updated_at="2026-12-27T00:00:00+00:00",
            receiver="/dev/hidraw1",
            headset=None,
            battery_pct=10,
            charging=False,
            battery_state="discharging",
        )
        self.assertIn("10% • CRÍTICA", _status_text(critical))

    def test_main_exits_silently_when_another_instance_holds_lock(self) -> None:
        with (
            patch("builtins.open", mock_open()) as open_file,
            patch.object(tray.fcntl, "flock", side_effect=BlockingIOError),
            patch.object(tray, "run") as run,
        ):
            with self.assertRaises(SystemExit) as exit_error:
                tray.main()

        self.assertEqual(exit_error.exception.code, 0)
        open_file.assert_called_once_with("/tmp/corsair-hs80-tray.lock", "a")
        run.assert_not_called()


if __name__ == "__main__":
    unittest.main()

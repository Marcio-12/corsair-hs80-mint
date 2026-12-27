from __future__ import annotations

import unittest

from corsair_hs80.telemetry import Telemetry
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


if __name__ == "__main__":
    unittest.main()

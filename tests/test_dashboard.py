from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from corsair_hs80.audio_ctl import AudioState
from corsair_hs80.dashboard import (
    _audio_text,
    _badge_class,
    _battery_class,
    _battery_text,
    _cache_text,
    _preset_names,
    _status_label,
)
from corsair_hs80.telemetry import Telemetry


class DashboardPresentationTests(unittest.TestCase):
    def test_status_badges_cover_wireless_usb_and_offline(self) -> None:
        self.assertEqual(_status_label("wireless"), "WIRELESS")
        self.assertEqual(_badge_class("wireless"), "badge-wireless")
        self.assertEqual(_status_label("usb"), "USB")
        self.assertEqual(_badge_class("usb"), "badge-usb")
        self.assertEqual(_status_label("offline"), "OFFLINE")
        self.assertEqual(_badge_class("offline"), "badge-offline")

    def test_unknown_battery_uses_protocol_waiting_message(self) -> None:
        state = Telemetry(
            status="wireless",
            updated_at="2026-12-27T00:00:00+00:00",
            receiver="/dev/hidraw1",
            headset=None,
        )
        self.assertEqual(
            _battery_text(state), "Bateria: N/D (aguardando protocolo HID)"
        )
        self.assertEqual(_battery_text(None), "Bateria: N/D (aguardando protocolo HID)")

    def test_battery_labels_and_highlights_for_all_reported_states(self) -> None:
        discharging = Telemetry(
            status="wireless",
            updated_at="2026-12-27T00:00:00+00:00",
            receiver="/dev/hidraw1",
            headset=None,
            battery_pct=75,
            charging=False,
            battery_state="discharging",
        )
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
            status="wireless",
            updated_at="2026-12-27T00:00:00+00:00",
            receiver="/dev/hidraw1",
            headset=None,
            battery_pct=100,
            charging=True,
            battery_state="charged",
        )
        self.assertEqual(_battery_text(discharging), "Bateria: 75%")
        self.assertEqual(_battery_class(discharging), "dashboard-muted")
        self.assertEqual(_battery_text(charging), "Bateria: 62% • Carregando")
        self.assertEqual(_battery_class(charging), "dashboard-battery-charging")
        self.assertEqual(_battery_text(charged), "Bateria: 100% • Carregado")
        self.assertEqual(_battery_class(charged), "dashboard-battery-charged")

    def test_critical_battery_uses_red_dashboard_class(self) -> None:
        critical = Telemetry(
            status="wireless",
            updated_at="2026-12-27T00:00:00+00:00",
            receiver="/dev/hidraw1",
            headset=None,
            battery_pct=10,
            charging=False,
            battery_state="discharging",
        )
        self.assertEqual(_battery_class(critical), "dashboard-battery-critical")

    def test_full_label_uses_green_highlight_even_if_charge_report_says_charging(self) -> None:
        state = Telemetry(
            status="wireless",
            updated_at="2026-12-27T00:00:00+00:00",
            receiver="/dev/hidraw1",
            headset=None,
            battery_pct=100,
            charging=True,
            battery_state="charging",
        )
        self.assertEqual(_battery_text(state), "Bateria: 100% • Carregado")
        self.assertEqual(_battery_class(state), "dashboard-battery-charged")

    def test_cache_and_audio_fallback_text_are_visible(self) -> None:
        state = Telemetry(
            status="usb",
            updated_at="2026-12-27T00:00:00+00:00",
            receiver=None,
            headset="/dev/hidraw2",
        )
        self.assertIn("telemetry.json", _cache_text(state))
        self.assertIn("USB", _cache_text(state))
        self.assertIn("2026-12-27", _cache_text(state))
        self.assertIn(
            "indisponível: No such entity",
            _audio_text(AudioState(available=False, error="No such entity")),
        )

    def test_preset_list_is_optional_and_sorted(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            preset_dir = Path(directory)
            (preset_dir / "zeta.json").touch()
            (preset_dir / "alpha.json").touch()
            (preset_dir / "not-a-preset.txt").touch()
            with patch("corsair_hs80.dashboard.EASYEFFECTS_PRESETS", preset_dir):
                self.assertEqual(_preset_names(), ["alpha", "zeta"])


if __name__ == "__main__":
    unittest.main()

from __future__ import annotations

import unittest
from typing import Literal
from unittest.mock import MagicMock, patch

from corsair_hs80.telemetry import BatteryState, Telemetry
from corsair_hs80.voice_alert import BatteryAlertMonitor, play_voice_alert


DeviceStatus = Literal["wireless", "usb", "offline"]


def _telemetry(
    battery_pct: int | None,
    *,
    status: DeviceStatus = "wireless",
    charging: bool | None = False,
    battery_state: BatteryState = "unknown",
) -> Telemetry:
    return Telemetry(
        status=status,
        updated_at="2026-12-27T00:00:00+00:00",
        receiver="/dev/hidraw1" if status == "wireless" else None,
        headset="/dev/hidraw2" if status == "usb" else None,
        battery_pct=battery_pct,
        charging=charging,
        battery_state=battery_state,
    )


class RecordingPlayer:
    def __init__(self) -> None:
        self.calls: list[str] = []

    def __call__(self, text: str) -> bool:
        self.calls.append(text)
        return True


class PlayVoiceAlertTests(unittest.TestCase):
    @patch("corsair_hs80.voice_alert.subprocess.Popen")
    @patch("corsair_hs80.voice_alert.shutil.which")
    def test_prefers_spd_say(self, which: MagicMock, popen: MagicMock) -> None:
        which.side_effect = lambda name: "/usr/bin/spd-say" if name == "spd-say" else None
        self.assertTrue(play_voice_alert("Battery low"))
        popen.assert_called_once()
        self.assertEqual(popen.call_args.args[0], ["/usr/bin/spd-say", "Battery low"])

    @patch("corsair_hs80.voice_alert.subprocess.Popen")
    @patch("corsair_hs80.voice_alert.shutil.which")
    def test_falls_back_to_espeak_ng(
        self, which: MagicMock, popen: MagicMock
    ) -> None:
        which.side_effect = lambda name: "/usr/bin/espeak-ng" if name == "espeak-ng" else None
        self.assertTrue(play_voice_alert("Battery complete"))
        self.assertEqual(
            popen.call_args.args[0], ["/usr/bin/espeak-ng", "Battery complete"]
        )

    @patch("corsair_hs80.voice_alert.subprocess.Popen")
    @patch("corsair_hs80.voice_alert.shutil.which")
    def test_falls_back_after_spd_say_oserror(
        self, which: MagicMock, popen: MagicMock
    ) -> None:
        which.side_effect = lambda name: {
            "spd-say": "/usr/bin/spd-say",
            "espeak-ng": "/usr/bin/espeak-ng",
        }.get(name)
        popen.side_effect = [OSError("cannot launch"), None]
        self.assertTrue(play_voice_alert("Battery low"))
        self.assertEqual(popen.call_count, 2)

    def test_returns_false_when_program_is_missing(self) -> None:
        with (
            patch("corsair_hs80.voice_alert.shutil.which", return_value=None),
            patch("corsair_hs80.voice_alert.subprocess.Popen") as popen,
        ):
            self.assertFalse(play_voice_alert("Battery low"))
            popen.assert_not_called()

    def test_returns_false_when_both_launch_attempts_raise_oserror(self) -> None:
        with (
            patch(
                "corsair_hs80.voice_alert.shutil.which",
                return_value="/usr/bin/speech",
            ),
            patch(
                "corsair_hs80.voice_alert.subprocess.Popen",
                side_effect=OSError("failed"),
            ) as popen,
        ):
            self.assertFalse(play_voice_alert("Battery low"))
            self.assertEqual(popen.call_count, 2)

    def test_rejects_empty_or_nul_text(self) -> None:
        with patch("corsair_hs80.voice_alert.shutil.which") as which:
            self.assertFalse(play_voice_alert(""))
            self.assertFalse(play_voice_alert("bad\0text"))
            which.assert_not_called()


class BatteryAlertMonitorTests(unittest.TestCase):
    def test_low_battery_alert_is_once_and_resets_above_ten(self) -> None:
        player = RecordingPlayer()
        monitor = BatteryAlertMonitor(player)
        low = _telemetry(10)

        monitor.update(low)
        monitor.update(low)
        self.assertEqual(player.calls, ["Battery low"])
        self.assertTrue(monitor.low_alerted)

        monitor.update(_telemetry(11))
        self.assertFalse(monitor.low_alerted)
        monitor.update(low)
        self.assertEqual(player.calls, ["Battery low", "Battery low"])

    def test_low_alert_rearms_on_charger_transition(self) -> None:
        player = RecordingPlayer()
        monitor = BatteryAlertMonitor(player)
        monitor.update(_telemetry(8))
        monitor.update(_telemetry(8, status="usb", charging=True))
        self.assertTrue(monitor.low_alerted)
        monitor.update(_telemetry(8))
        self.assertEqual(
            player.calls,
            ["Battery low", "Battery low", "Battery low"],
        )

    def test_low_alert_is_not_repeated_without_a_state_transition(self) -> None:
        player = RecordingPlayer()
        monitor = BatteryAlertMonitor(player)
        critical = _telemetry(9)
        monitor.update(critical)
        monitor.update(critical)
        monitor.update(critical)
        self.assertEqual(player.calls, ["Battery low"])

    def test_full_alert_is_once_and_resets_when_leaving_full_charge(self) -> None:
        player = RecordingPlayer()
        monitor = BatteryAlertMonitor(player)
        full = _telemetry(100, status="usb", charging=True)

        monitor.update(full)
        monitor.update(full)
        self.assertEqual(player.calls, ["Battery complete"])
        self.assertTrue(monitor.full_alerted)

        monitor.update(_telemetry(99, status="usb", charging=True))
        self.assertFalse(monitor.full_alerted)
        monitor.update(full)
        self.assertEqual(player.calls, ["Battery complete", "Battery complete"])

    def test_charged_state_triggers_full_alert_once(self) -> None:
        player = RecordingPlayer()
        monitor = BatteryAlertMonitor(player)
        charged = _telemetry(
            100,
            status="usb",
            charging=True,
            battery_state="charged",
        )
        monitor.update(charged)
        monitor.update(charged)
        self.assertEqual(player.calls, ["Battery complete"])

    def test_full_alert_resets_when_disconnected(self) -> None:
        player = RecordingPlayer()
        monitor = BatteryAlertMonitor(player)
        monitor.update(_telemetry(100, status="usb", charging=True))
        monitor.update(_telemetry(100, status="wireless", charging=False))
        self.assertFalse(monitor.full_alerted)
        monitor.update(_telemetry(100, status="usb", charging=True))
        self.assertEqual(player.calls, ["Battery complete", "Battery complete"])

    def test_unknown_battery_does_not_trigger_alerts(self) -> None:
        player = RecordingPlayer()
        monitor = BatteryAlertMonitor(player)
        monitor.update(_telemetry(None, charging=None))
        self.assertEqual(player.calls, [])
        self.assertFalse(monitor.low_alerted)
        self.assertFalse(monitor.full_alerted)


if __name__ == "__main__":
    unittest.main()

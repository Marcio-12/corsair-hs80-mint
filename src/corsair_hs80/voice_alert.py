"""Alertas de voz nao bloqueantes para bateria do HS80."""

from __future__ import annotations

import shutil
import subprocess
import threading
from collections.abc import Callable

from .telemetry import Telemetry


def play_voice_alert(text: str) -> bool:
    """Fala texto com spd-say ou espeak-ng sem aguardar o processo."""
    if not text.strip() or "\0" in text:
        return False

    try:
        for program in ("spd-say", "espeak-ng"):
            executable = shutil.which(program)
            if executable is None:
                continue
            try:
                subprocess.Popen(
                    [executable, text],
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    close_fds=True,
                )
                return True
            except OSError:
                continue
    except OSError:
        return False
    return False


class BatteryAlertMonitor:
    """Dispara alertas de baixa carga e carga completa uma vez por ciclo."""

    def __init__(
        self, player: Callable[[str], bool] | None = None
    ) -> None:
        self.low_alerted = False
        self.full_alerted = False
        self._player = player or play_voice_alert
        self._lock = threading.Lock()

    def update(self, telemetry: Telemetry) -> None:
        """Atualiza as travas e reproduz alertas quando os limiares mudam."""
        with self._lock:
            battery_pct = telemetry.battery_pct
            low_reset = battery_pct is not None and (
                battery_pct > 15
                or telemetry.status == "usb"
                or telemetry.charging is True
            )
            if low_reset:
                self.low_alerted = False
            elif (
                battery_pct is not None
                and battery_pct <= 10
                and (
                    telemetry.status == "wireless"
                    or telemetry.charging is False
                )
                and not self.low_alerted
            ):
                self.low_alerted = True
                self._player("Battery low")

            full_reset = battery_pct is not None and (
                battery_pct < 98
                or telemetry.status == "wireless"
                or telemetry.charging is False
            )
            if full_reset:
                self.full_alerted = False
            elif (
                battery_pct is not None
                and battery_pct >= 100
                and (
                    telemetry.status == "usb"
                    or telemetry.charging is True
                )
                and not self.full_alerted
            ):
                self.full_alerted = True
                self._player("Battery complete")

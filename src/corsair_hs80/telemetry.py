"""Cache local e nao destrutivo do ultimo estado conhecido do HS80."""

from __future__ import annotations

import json
import logging
import os
import tempfile
import threading
import time
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Literal

from .bragi import read_battery
from .device_finder import HIDDevice, find_devices

LOGGER = logging.getLogger(__name__)
DeviceStatus = Literal["wireless", "usb", "offline"]
BatteryState = Literal["discharging", "charging", "charged", "unknown"]

_STATE_HOME = Path(os.environ.get("XDG_STATE_HOME", Path.home() / ".local/state"))
DEFAULT_CACHE_PATH = _STATE_HOME / "corsair-hs80" / "telemetry.json"
_VALID_STATUSES = {"wireless", "usb", "offline"}
_VALID_BATTERY_STATES = {"discharging", "charging", "charged", "unknown"}
_BATTERY_POLL_INTERVAL_SECONDS = 30.0
_BATTERY_POLL_LOCK = threading.Lock()
_LAST_BATTERY_KEY: tuple[str, ...] | None = None
_LAST_BATTERY_TIME = 0.0
_LAST_BATTERY_READING: int | None = None


@dataclass(frozen=True, slots=True)
class Telemetry:
    """Estado observado sem enviar comandos para o dispositivo HID."""

    status: DeviceStatus
    updated_at: str
    receiver: str | None
    headset: str | None
    battery_pct: int | None = None
    charging: bool | None = None
    battery_state: BatteryState = "unknown"


def compute_battery_label(
    battery_pct: int | None, charging: bool | None
) -> str:
    """Formata nivel e carga sem inferir estado quando nao ha leitura."""
    if battery_pct is None:
        return "N/D (aguardando protocolo HID)"
    if charging is True and battery_pct >= 100:
        return "100% • Carregado"
    if charging is True and battery_pct < 100:
        return f"{battery_pct}% • Carregando"
    return f"{battery_pct}%"


def _read_battery_with_throttle(
    devices: list[HIDDevice],
) -> int | None:
    """Limita consultas BRAGI a uma por dispositivo a cada 30 segundos."""
    global _LAST_BATTERY_KEY, _LAST_BATTERY_TIME, _LAST_BATTERY_READING

    if not devices:
        with _BATTERY_POLL_LOCK:
            _LAST_BATTERY_KEY = None
            _LAST_BATTERY_TIME = 0.0
            _LAST_BATTERY_READING = None
        return None

    key = tuple(f"{device.kind}:{device.node}" for device in devices)
    with _BATTERY_POLL_LOCK:
        now = time.monotonic()
        if (
            key == _LAST_BATTERY_KEY
            and now - _LAST_BATTERY_TIME < _BATTERY_POLL_INTERVAL_SECONDS
        ):
            return _LAST_BATTERY_READING

        try:
            reading = read_battery(devices)
        except OSError as error:
            LOGGER.warning("Leitura BRAGI de bateria indisponivel: %s", error)
            reading = None

        _LAST_BATTERY_KEY = key
        _LAST_BATTERY_TIME = time.monotonic()
        _LAST_BATTERY_READING = reading
        return reading


def collect_telemetry() -> Telemetry:
    """Detecta conexao e consulta a bateria do receiver HS80."""
    devices = find_devices()
    receivers = [device for device in devices if device.kind == "receiver"]
    headsets = [device for device in devices if device.kind == "headset"]
    receiver = next(iter(receivers), None)
    headset = next(iter(headsets), None)

    if headset is not None:
        status: DeviceStatus = "usb"
    elif receiver is not None:
        status = "wireless"
    else:
        status = "offline"

    battery_pct = _read_battery_with_throttle(receivers)
    charging = True if status == "usb" else False if status == "wireless" else None
    if charging is True:
        battery_state: BatteryState = (
            "charged" if battery_pct is not None and battery_pct >= 100 else "charging"
        )
    elif charging is False:
        battery_state = "discharging"
    else:
        battery_state = "unknown"
    return Telemetry(
        status=status,
        updated_at=datetime.now(timezone.utc).isoformat(),
        receiver=str(receiver.node) if receiver else None,
        headset=str(headset.node) if headset else None,
        battery_pct=battery_pct,
        charging=charging,
        battery_state=battery_state,
    )


def save_telemetry(state: Telemetry, path: Path = DEFAULT_CACHE_PATH) -> bool:
    """Grava cache JSON por substituicao atomica; retorna False se indisponivel."""
    temporary_path: Path | None = None
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            dir=path.parent,
            prefix=f".{path.name}.",
            suffix=".tmp",
            delete=False,
        ) as cache_file:
            temporary_path = Path(cache_file.name)
            json.dump(asdict(state), cache_file, ensure_ascii=False, indent=2)
            cache_file.write("\n")
        os.replace(temporary_path, path)
        return True
    except OSError as error:
        LOGGER.warning("Nao foi possivel salvar cache em %s: %s", path, error)
        if temporary_path is not None:
            try:
                temporary_path.unlink(missing_ok=True)
            except OSError as cleanup_error:
                LOGGER.warning("Nao foi possivel remover temporario %s: %s", temporary_path, cleanup_error)
        return False


def load_telemetry(path: Path = DEFAULT_CACHE_PATH) -> Telemetry | None:
    """Carrega o ultimo estado; arquivo ausente ou ilegivel nao bloqueia o app."""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None
    except (OSError, json.JSONDecodeError, UnicodeError) as error:
        LOGGER.warning("Nao foi possivel carregar cache %s: %s", path, error)
        return None

    try:
        status = data["status"]
        battery_pct = data.get("battery_pct")
        charging = data.get("charging")
        battery_state = data.get("battery_state", "unknown")
        if status not in _VALID_STATUSES:
            raise ValueError(f"status invalido: {status!r}")
        if battery_pct is not None and (
            type(battery_pct) is not int or not 0 <= battery_pct <= 100
        ):
            raise ValueError("battery_pct deve ser null ou um inteiro entre 0 e 100")
        if charging is not None and not isinstance(charging, bool):
            raise ValueError("charging deve ser true, false ou null")
        if battery_state not in _VALID_BATTERY_STATES:
            raise ValueError(f"battery_state invalido: {battery_state!r}")
        return Telemetry(
            status=status,
            updated_at=str(data["updated_at"]),
            receiver=data.get("receiver"),
            headset=data.get("headset"),
            battery_pct=battery_pct,
            charging=charging,
            battery_state=battery_state,
        )
    except (KeyError, TypeError, ValueError) as error:
        LOGGER.warning("Cache de telemetria invalido em %s: %s", path, error)
        return None

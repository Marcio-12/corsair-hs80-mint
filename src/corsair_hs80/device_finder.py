"""Descoberta dos dispositivos hidraw do Corsair HS80."""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from pathlib import Path

LOGGER = logging.getLogger(__name__)

VENDOR_ID = "1b1c"
RECEIVER_PRODUCT_ID = "0a6b"
HEADSET_PRODUCT_ID = "0a6a"
SYS_CLASS_HIDRAW = Path("/sys/class/hidraw")

_HID_ID_PATTERN = re.compile(r"HID_ID=\d+:([0-9a-fA-F]{8}):([0-9a-fA-F]{8})")


@dataclass(frozen=True, slots=True)
class HIDDevice:
    """Um dispositivo Corsair encontrado pelo barramento hidraw."""

    kind: str
    vendor_id: str
    product_id: str
    node: Path
    sysfs_path: Path


def classify_device(vendor_id: str, product_id: str) -> str | None:
    """Classifica apenas os IDs conhecidos do receiver e do headset."""
    vendor = vendor_id.lower().removeprefix("0x").zfill(4)
    product = product_id.lower().removeprefix("0x").zfill(4)
    if vendor != VENDOR_ID:
        return None
    if product == RECEIVER_PRODUCT_ID:
        return "receiver"
    if product == HEADSET_PRODUCT_ID:
        return "headset"
    return None


def _read_ids(device_path: Path) -> tuple[str, str] | None:
    """Procura VID/PID nos atributos sysfs do dispositivo ou de seus pais."""
    for parent in (device_path, *device_path.parents):
        try:
            vendor_file = parent / "idVendor"
            product_file = parent / "idProduct"
            if vendor_file.is_file() and product_file.is_file():
                return vendor_file.read_text(encoding="ascii").strip(), product_file.read_text(
                    encoding="ascii"
                ).strip()

            uevent = parent / "uevent"
            if uevent.is_file():
                for line in uevent.read_text(encoding="ascii").splitlines():
                    match = _HID_ID_PATTERN.fullmatch(line)
                    if match:
                        return match.group(1)[-4:], match.group(2)[-4:]
        except (OSError, UnicodeError) as error:
            LOGGER.warning("Nao foi possivel ler identificadores em %s: %s", parent, error)
    return None


def find_devices(sys_class_hidraw: Path = SYS_CLASS_HIDRAW) -> list[HIDDevice]:
    """Varre dinamicamente hidraw e retorna somente os dois produtos HS80."""
    devices: list[HIDDevice] = []
    try:
        entries = sorted(sys_class_hidraw.glob("hidraw*"))
    except OSError as error:
        LOGGER.warning("Nao foi possivel listar %s: %s", sys_class_hidraw, error)
        return devices

    for entry in entries:
        try:
            device_path = (entry / "device").resolve(strict=True)
            ids = _read_ids(device_path)
        except (OSError, PermissionError) as error:
            LOGGER.warning("Nao foi possivel inspecionar %s: %s", entry, error)
            continue
        if ids is None:
            continue

        vendor_id, product_id = ids
        kind = classify_device(vendor_id, product_id)
        if kind is not None:
            devices.append(
                HIDDevice(
                    kind=kind,
                    vendor_id=vendor_id.lower().zfill(4),
                    product_id=product_id.lower().zfill(4),
                    node=Path("/dev") / entry.name,
                    sysfs_path=device_path,
                )
            )
    return devices

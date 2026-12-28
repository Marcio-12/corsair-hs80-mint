"""Reconhecimento somente-leitura das colecoes vendor do Corsair HS80."""

from __future__ import annotations

import logging
import os
import select
from pathlib import Path
from typing import Sequence

from .device_finder import HIDDevice

LOGGER = logging.getLogger(__name__)
HS80_VENDOR_USAGE_PAGES = frozenset({0xFF40, 0xFF41, 0xFF42, 0xFF58})
_BATTERY_QUERY = bytes([0x02, 0x01, 0x00]) + bytes(62)
_BATTERY_RESPONSE_SIZE = 65
_BATTERY_RESPONSE_LIMIT = 5
_BATTERY_RESPONSE_TIMEOUT_SECONDS = 0.5


def _report_descriptor(device: HIDDevice) -> bytes | None:
    for parent in (device.sysfs_path, *device.sysfs_path.parents):
        descriptor = parent / "report_descriptor"
        try:
            if descriptor.is_file():
                return descriptor.read_bytes()
        except FileNotFoundError:
            continue
    return None


def vendor_usage_pages(descriptor: bytes) -> frozenset[int]:
    """Retorna as paginas vendor permitidas usadas por colecoes do descritor."""
    usage_page = 0
    global_stack: list[int] = []
    found: set[int] = set()
    offset = 0

    while offset < len(descriptor):
        prefix = descriptor[offset]
        offset += 1
        if prefix == 0xFE:
            if offset + 2 > len(descriptor):
                return frozenset()
            long_size = descriptor[offset]
            offset += 2 + long_size
            if offset > len(descriptor):
                return frozenset()
            continue

        item_size = (0, 1, 2, 4)[prefix & 0x03]
        if offset + item_size > len(descriptor):
            return frozenset()
        item_type = (prefix >> 2) & 0x03
        item_tag = (prefix >> 4) & 0x0F
        value = int.from_bytes(
            descriptor[offset : offset + item_size], byteorder="little"
        )
        offset += item_size

        if item_type == 1 and item_tag == 0:
            usage_page = value
        elif item_type == 1 and item_tag == 10:
            global_stack.append(usage_page)
        elif item_type == 1 and item_tag == 11:
            if not global_stack:
                return frozenset()
            usage_page = global_stack.pop()
        elif item_type == 0 and item_tag == 10:
            if usage_page in HS80_VENDOR_USAGE_PAGES:
                found.add(usage_page)

    return frozenset(found)


def detect_vendor_collections(
    devices: Sequence[HIDDevice],
) -> dict[Path, frozenset[int]]:
    """Detecta colecoes vendor HS80 lendo somente o descritor em sysfs."""
    detected: dict[Path, frozenset[int]] = {}
    valid_products = {"receiver": "0a6b", "headset": "0a6a"}
    for device in devices:
        if (
            device.vendor_id.lower() != "1b1c"
            or device.product_id.lower() != valid_products.get(device.kind)
        ):
            continue
        descriptor = _report_descriptor(device)
        if descriptor is None:
            continue
        pages = vendor_usage_pages(descriptor)
        if pages:
            detected[device.node] = pages
    return detected


def _parse_battery_response(data: bytes) -> int | None:
    if len(data) < 7 or data[3] != 0x0F:
        return None
    percentage = round((data[5] | (data[6] << 8)) / 10.0)
    if not 0 <= percentage <= 100:
        LOGGER.debug(
            "Percentual BRAGI fora da faixa (%s) em %s",
            percentage,
            data[:16].hex(),
        )
        return None
    return percentage


def read_battery(devices: Sequence[HIDDevice]) -> int | None:
    """Consulta a bateria do receiver HS80 por BRAGI, com timeout limitado."""
    try:
        collections = detect_vendor_collections(devices)
    except OSError as error:
        LOGGER.warning("Nao foi possivel validar descritores do HS80: %s", error)
        return None
    for device in devices:
        if (
            device.kind != "receiver"
            or device.node not in collections
            or not collections[device.node].intersection(HS80_VENDOR_USAGE_PAGES)
        ):
            continue

        descriptor = -1
        try:
            descriptor = os.open(device.node, os.O_RDWR | os.O_NONBLOCK)
            written = os.write(descriptor, _BATTERY_QUERY)
            if written != len(_BATTERY_QUERY):
                LOGGER.warning("Consulta BRAGI incompleta enviada a %s", device.node)
                return None

            for _ in range(_BATTERY_RESPONSE_LIMIT):
                readable, _, _ = select.select(
                    [descriptor],
                    [],
                    [],
                    _BATTERY_RESPONSE_TIMEOUT_SECONDS,
                )
                if not readable:
                    break
                data = os.read(descriptor, _BATTERY_RESPONSE_SIZE)
                percentage = _parse_battery_response(data)
                if percentage is not None:
                    return percentage
                LOGGER.debug(
                    "Resposta BRAGI ignorada em %s: %s",
                    device.node,
                    data[:16].hex(),
                )
        except (OSError, ValueError) as error:
            LOGGER.warning("Leitura BRAGI indisponivel em %s: %s", device.node, error)
            return None
        finally:
            if descriptor >= 0:
                try:
                    os.close(descriptor)
                except OSError as error:
                    LOGGER.warning("Nao foi possivel fechar %s: %s", device.node, error)

    return None

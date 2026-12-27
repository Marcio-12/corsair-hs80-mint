from __future__ import annotations

import os
import unittest
from pathlib import Path
from unittest.mock import patch

from corsair_hs80.bragi import (
    HS80_VENDOR_USAGE_PAGES,
    detect_vendor_collections,
    read_battery,
    vendor_usage_pages,
)
from corsair_hs80.device_finder import HIDDevice


def _collection_descriptor(usage_page: int) -> bytes:
    return bytes(
        (
            0x06,
            usage_page & 0xFF,
            usage_page >> 8,
            0x09,
            0x01,
            0xA1,
            0x01,
            0xC0,
        )
    )


def _device(
    node_name: str,
    *,
    kind: str = "receiver",
    vendor_id: str = "1b1c",
    product_id: str = "0a6b",
) -> HIDDevice:
    return HIDDevice(
        kind=kind,
        vendor_id=vendor_id,
        product_id=product_id,
        node=Path("/dev") / node_name,
        sysfs_path=Path("/sys/devices") / node_name,
    )


class VendorCollectionDetectionTests(unittest.TestCase):
    def test_detects_each_observed_hs80_vendor_usage_page(self) -> None:
        for page in HS80_VENDOR_USAGE_PAGES:
            with self.subTest(page=f"0x{page:04x}"):
                self.assertEqual(
                    vendor_usage_pages(_collection_descriptor(page)),
                    frozenset({page}),
                )

    def test_ignores_unrecognized_page_malformed_input_and_non_collection(self) -> None:
        self.assertEqual(
            vendor_usage_pages(_collection_descriptor(0xFF43)),
            frozenset(),
        )
        self.assertEqual(vendor_usage_pages(b"\x06\x42"), frozenset())
        self.assertEqual(
            vendor_usage_pages(bytes.fromhex("06 42 ff 09 01")),
            frozenset(),
        )

    def test_detects_only_matching_hs80_devices(self) -> None:
        receiver = _device("hidraw6")
        headset = _device(
            "hidraw7", kind="headset", product_id="0a6a"
        )
        other_product = _device("hidraw9", product_id="1234")
        other_vendor = _device("hidraw10", vendor_id="1234")
        with patch(
            "corsair_hs80.bragi._report_descriptor",
            side_effect={
                receiver: _collection_descriptor(0xFF40),
                headset: _collection_descriptor(0xFF41),
                other_product: _collection_descriptor(0xFF41),
                other_vendor: _collection_descriptor(0xFF58),
            }.get,
        ):
            detected = detect_vendor_collections(
                [receiver, headset, other_product, other_vendor]
            )

        self.assertEqual(
            detected,
            {
                receiver.node: frozenset({0xFF40}),
                headset.node: frozenset({0xFF41}),
            },
        )

    def test_headset_query_is_not_used_without_receiver_validation(self) -> None:
        headset = _device("hidraw8", kind="headset", product_id="0a6a")
        with patch(
            "corsair_hs80.bragi._report_descriptor",
            return_value=_collection_descriptor(0xFF58),
        ):
            self.assertIsNone(read_battery([headset]))

    def test_reads_real_receiver_response_as_45_percent(self) -> None:
        device = _device("hidraw6")
        fd = 41
        response = bytes.fromhex("01 f1 00 0f 00 c2 01") + bytes(58)
        with (
            patch(
                "corsair_hs80.bragi.detect_vendor_collections",
                return_value={device.node: frozenset({0xFF42})},
            ),
            patch("corsair_hs80.bragi.os.open", return_value=fd) as open_device,
            patch("corsair_hs80.bragi.os.write", return_value=65) as write_report,
            patch(
                "corsair_hs80.bragi.select.select",
                return_value=([fd], [], []),
            ) as wait_readable,
            patch("corsair_hs80.bragi.os.read", return_value=response) as read_report,
            patch("corsair_hs80.bragi.os.close") as close_device,
        ):
            self.assertEqual(read_battery([device]), 45)

        open_device.assert_called_once_with(device.node, os.O_RDWR | os.O_NONBLOCK)
        write_report.assert_called_once_with(fd, bytes([0x02, 0x01, 0x00]) + bytes(62))
        wait_readable.assert_called_once_with([fd], [], [], 0.5)
        read_report.assert_called_once_with(fd, 65)
        close_device.assert_called_once_with(fd)

    def test_timeout_and_invalid_responses_return_unknown(self) -> None:
        device = _device("hidraw6")
        fd = 42
        invalid_response = bytes.fromhex("01 f1 00 0e 00 c2 01") + bytes(58)
        with (
            patch(
                "corsair_hs80.bragi.detect_vendor_collections",
                return_value={device.node: frozenset({0xFF42})},
            ),
            patch("corsair_hs80.bragi.os.open", return_value=fd),
            patch("corsair_hs80.bragi.os.write", return_value=65),
            patch(
                "corsair_hs80.bragi.select.select",
                side_effect=[([fd], [], []), ([], [], [])],
            ) as wait_readable,
            patch("corsair_hs80.bragi.os.read", return_value=invalid_response) as read_report,
            patch("corsair_hs80.bragi.os.close"),
        ):
            self.assertIsNone(read_battery([device]))

        self.assertEqual(wait_readable.call_count, 2)
        read_report.assert_called_once_with(fd, 65)

    def test_out_of_range_battery_value_is_rejected(self) -> None:
        device = _device("hidraw6")
        fd = 44
        response = bytes.fromhex("01 f1 00 0f 00 f2 03") + bytes(58)
        with (
            patch(
                "corsair_hs80.bragi.detect_vendor_collections",
                return_value={device.node: frozenset({0xFF42})},
            ),
            patch("corsair_hs80.bragi.os.open", return_value=fd),
            patch("corsair_hs80.bragi.os.write", return_value=65),
            patch(
                "corsair_hs80.bragi.select.select",
                side_effect=[([fd], [], []), ([], [], [])],
            ),
            patch("corsair_hs80.bragi.os.read", return_value=response),
            patch("corsair_hs80.bragi.os.close"),
        ):
            self.assertIsNone(read_battery([device]))

    def test_reads_no_more_than_five_invalid_responses(self) -> None:
        device = _device("hidraw6")
        fd = 45
        invalid_response = bytes.fromhex("01 f1 00 0e 00 c2 01") + bytes(58)
        with (
            patch(
                "corsair_hs80.bragi.detect_vendor_collections",
                return_value={device.node: frozenset({0xFF42})},
            ),
            patch("corsair_hs80.bragi.os.open", return_value=fd),
            patch("corsair_hs80.bragi.os.write", return_value=65),
            patch(
                "corsair_hs80.bragi.select.select",
                return_value=([fd], [], []),
            ) as wait_readable,
            patch("corsair_hs80.bragi.os.read", return_value=invalid_response) as read_report,
            patch("corsair_hs80.bragi.os.close"),
        ):
            self.assertIsNone(read_battery([device]))

        self.assertEqual(wait_readable.call_count, 5)
        self.assertEqual(read_report.call_count, 5)

    def test_permission_error_returns_unknown(self) -> None:
        device = _device("hidraw6")
        with (
            patch(
                "corsair_hs80.bragi.detect_vendor_collections",
                return_value={device.node: frozenset({0xFF42})},
            ),
            patch(
                "corsair_hs80.bragi.os.open",
                side_effect=PermissionError("access denied"),
            ),
        ):
            self.assertIsNone(read_battery([device]))


if __name__ == "__main__":
    unittest.main()

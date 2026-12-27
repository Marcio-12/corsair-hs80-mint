from __future__ import annotations

import unittest
import tempfile
from pathlib import Path

from corsair_hs80.device_finder import classify_device, find_devices


class DeviceClassificationTests(unittest.TestCase):
    def test_classifies_requested_receiver_and_headset_ids(self) -> None:
        self.assertEqual(classify_device("1b1c", "0a6b"), "receiver")
        self.assertEqual(classify_device("0x1B1C", "0x0A6A"), "headset")

    def test_ignores_other_products_and_vendors(self) -> None:
        self.assertIsNone(classify_device("1b1c", "0001"))
        self.assertIsNone(classify_device("1234", "0a6b"))

    def test_discovers_dynamic_hidraw_node_from_sysfs_ids(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            sys_class = root / "sys/class/hidraw"
            sys_device = root / "sys/devices/usb1/1-1"
            sys_class.mkdir(parents=True)
            sys_device.mkdir(parents=True)
            (sys_device / "idVendor").write_text("1b1c\n", encoding="ascii")
            (sys_device / "idProduct").write_text("0a6b\n", encoding="ascii")
            (sys_class / "hidraw23").mkdir()
            (sys_class / "hidraw23/device").symlink_to(sys_device)

            devices = find_devices(sys_class)

        self.assertEqual(len(devices), 1)
        self.assertEqual(devices[0].kind, "receiver")
        self.assertEqual(devices[0].node, Path("/dev/hidraw23"))


if __name__ == "__main__":
    unittest.main()

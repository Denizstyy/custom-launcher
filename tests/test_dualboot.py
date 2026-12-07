import json
import unittest
from unittest import mock

import tests.helpers  # noqa: F401  (sys.path ayarı)

from launcher.core import dualboot
from launcher.core.dualboot import DualBootInfo, efibootmgr_has, lsblk_windows_hint, partitions_linux_hint, resolve
from launcher.core.models import Settings

EFI_DUAL = """BootCurrent: 0001
Timeout: 0 seconds
BootOrder: 0001,0000
Boot0000* Windows Boot Manager\tHD(1,GPT,...)/File(\\EFI\\Microsoft\\Boot\\bootmgfw.efi)
Boot0001* ubuntu\tHD(1,GPT,...)/File(\\EFI\\ubuntu\\shimx64.efi)
"""
EFI_SINGLE = """BootCurrent: 0001
BootOrder: 0001,0002
Boot0001* ubuntu\tHD(1,GPT,...)
Boot0002* UEFI: PXE IPv4\tPciRoot(0x0)
"""


class ParserTests(unittest.TestCase):
    def test_efibootmgr_windows_found(self):
        self.assertEqual(efibootmgr_has(EFI_DUAL, dualboot.DEFAULT_WINDOWS_PATTERN), "Windows Boot Manager")

    def test_efibootmgr_single_os(self):
        self.assertIsNone(efibootmgr_has(EFI_SINGLE, dualboot.DEFAULT_WINDOWS_PATTERN))

    def test_lsblk_ntfs(self):
        data = {"blockdevices": [{"name": "nvme0n1", "fstype": None, "rm": False, "hotplug": False, "children": [
            {"name": "nvme0n1p1", "fstype": "vfat", "rm": False, "hotplug": False},
            {"name": "nvme0n1p3", "fstype": "ntfs", "rm": False, "hotplug": False}]}]}
        self.assertIn("ntfs", lsblk_windows_hint(json.dumps(data)))

    def test_lsblk_ignores_usb_ntfs(self):
        data = {"blockdevices": [{"name": "sdb", "fstype": None, "rm": True, "hotplug": True, "children": [
            {"name": "sdb1", "fstype": "ntfs", "rm": "0", "hotplug": "0"}]}]}
        self.assertIsNone(lsblk_windows_hint(json.dumps(data)))

    def test_lsblk_msr_partition(self):
        data = {"blockdevices": [{"name": "sda2", "fstype": None, "rm": "0", "hotplug": "0",
                                  "parttype": "e3c9e316-0b5c-4db8-817d-f92df00215ae"}]}
        self.assertIsNotNone(lsblk_windows_hint(json.dumps(data)))

    def test_lsblk_linux_only(self):
        data = {"blockdevices": [{"name": "sda", "children": [{"name": "sda1", "fstype": "ext4"}]}]}
        self.assertIsNone(lsblk_windows_hint(json.dumps(data)))
        self.assertIsNone(lsblk_windows_hint("bozuk"))

    def test_partitions_linux_gpt(self):
        out = json.dumps([{"DiskNumber": 0, "PartitionNumber": 3, "GptType": "{ebd0a0a2-b9e5-4433-87c0-68b6b72699c7}"},
                          {"DiskNumber": 0, "PartitionNumber": 5, "GptType": "{0FC63DAF-8483-4772-8E79-3D69D8477DE4}"}])
        self.assertIn("Disk 0 / 5", partitions_linux_hint(out))

    def test_partitions_linux_mbr_int(self):
        out = json.dumps({"DiskNumber": 1, "PartitionNumber": 2, "GptType": None, "MbrType": 131})
        self.assertIsNotNone(partitions_linux_hint(out))

    def test_partitions_windows_only(self):
        out = json.dumps([{"DiskNumber": 0, "PartitionNumber": 1, "GptType": "{ebd0a0a2-b9e5-4433-87c0-68b6b72699c7}"}])
        self.assertIsNone(partitions_linux_hint(out))


class ResolveTests(unittest.TestCase):
    def test_modes(self):
        no = DualBootInfo(False, "windows")
        yes = DualBootInfo(True, "windows")
        unknown = DualBootInfo(None, "windows")
        self.assertTrue(resolve("on", no))
        self.assertFalse(resolve("off", yes))
        self.assertTrue(resolve("auto", yes))
        self.assertFalse(resolve("auto", no))
        self.assertTrue(resolve("auto", unknown))  # emin değilsek düğmeyi saklamayız

    def test_detect_never_raises(self):
        with mock.patch.object(dualboot, "_detect_on_linux", side_effect=RuntimeError("x")):
            self.assertIsNone(dualboot.detect("linux").detected)

    def test_detect_linux_via_efibootmgr(self):
        with mock.patch.object(dualboot.shutil, "which", return_value="/usr/bin/efibootmgr"), \
             mock.patch.object(dualboot, "_run", return_value=EFI_DUAL), \
             mock.patch.dict(dualboot.os.environ, {}, clear=False) as env:
            env.pop("FLATPAK_ID", None)
            info = dualboot.detect("linux")
        self.assertTrue(info.detected)
        self.assertEqual(info.other_os, "windows")

    def test_settings_value(self):
        self.assertEqual(Settings.from_dict({}).dual_boot, "auto")
        self.assertEqual(Settings.from_dict({"dual_boot": "off"}).dual_boot, "off")
        self.assertEqual(Settings.from_dict({"dual_boot": "nonsense"}).dual_boot, "auto")


if __name__ == "__main__":
    unittest.main()

"""Workflow-level tests that mock the device to catch progress/regression bugs."""
from __future__ import annotations

import hashlib
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

from recameralab.devices import Device
from recameralab.exporter import Exporter
from recameralab.firmware import FirmwarePackage, inspect_package
from recameralab.flash import Flasher


def _package(tmp: Path) -> FirmwarePackage:
    return FirmwarePackage(
        id="test",
        name="sg2002_reCamera_1.2.3_emmc_ota.zip",
        path=str(tmp / "fw.zip"),
        version="1.2.3",
        kind="ota",
        source="local",
        size=1024,
        sha256="a" * 64,
        images={
            "fip.bin": {"name": "fip.bin", "size": 1024, "md5": "b" * 32},
            "boot.emmc": {"name": "boot.emmc", "size": 2048, "md5": "c" * 32},
            "rootfs_ext4.emmc": {"name": "rootfs_ext4.emmc", "size": 4096, "md5": "d" * 32},
        },
    )


class ExporterWorkflowTests(unittest.TestCase):
    def test_pack_computes_package_sha256(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            fip = root / "fip.raw"
            boot = root / "boot.raw"
            rootfs = root / "rootfs.raw"
            fip.write_bytes(b"F" * 1024)
            boot.write_bytes(b"B" * 2048)
            rootfs.write_bytes(b"R" * 4096)
            exp = Exporter(Device(ip="127.0.0.1"), output_dir=root / "out")
            pkg = exp._pack(fip, boot, rootfs, "1.2.3")
            self.assertTrue(pkg.sha256)
            expected = hashlib.sha256(Path(pkg.path).read_bytes()).hexdigest()
            self.assertEqual(pkg.sha256, expected)

    def test_run_reaches_completion_progress(self):
        app_dir = Path("/tmp")
        pkg = _package(app_dir)
        progress: list[float] = []

        class FakeExporter(Exporter):
            def _connect(self):
                pass

            def _preflight(self):
                return "/dev/mmcblk0p3", 4096

            def _version(self):
                return "1.2.3"

            def _dump(self, cmd, dest, size, rng, label):
                dest.write_bytes(b"x" * 16)

            def _pack(self, fip, boot, rootfs, version):
                return pkg

        exp = FakeExporter(Device(ip="127.0.0.1"), output_dir=app_dir,
                           progress=lambda p, t: progress.append(p))
        result = exp.run()
        self.assertTrue(result.ok, result.message)
        self.assertIs(result.package, pkg)
        self.assertEqual(progress[-1], 100)


class FlasherWorkflowTests(unittest.TestCase):
    def test_verify_package_backfills_missing_sha256(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "legacy.zip"
            with zipfile.ZipFile(path, "w") as zf:
                zf.writestr("fip.bin", b"F" * 16)
                zf.writestr("boot.emmc", b"B" * 16)
                zf.writestr("rootfs_ext4.emmc", b"R" * 16)
            pkg = inspect_package(path)
            self.assertFalse(pkg.sha256)

            class FakeSession:
                def file_sha256(self, remote, timeout=0):
                    return hashlib.sha256(path.read_bytes()).hexdigest()

            flasher = Flasher(Device(ip="127.0.0.1"), pkg)
            flasher._session = FakeSession()
            flasher._remote_zip = "/userdata/upload.zip"
            flasher._verify_package()
            self.assertTrue(pkg.sha256)
            self.assertEqual(
                pkg.sha256, hashlib.sha256(path.read_bytes()).hexdigest())

    def test_run_reaches_completion_progress(self):
        pkg = _package(Path("/tmp"))
        progress: list[float] = []

        class FakeFlasher(Flasher):
            def _connect(self):
                pass

            def _preflight(self):
                self._target = "/dev/mmcblk0p3"

            def _pause_apps(self):
                pass

            def _backup(self):
                pass

            def _upload(self):
                self._remote_zip = "/userdata/x.zip"

            def _verify_package(self):
                pass

            def _write_rootfs(self):
                pass

            def _cleanup_upload(self):
                pass

            def _write_fip(self):
                pass

            def _write_boot(self):
                pass

            def _switch_slot(self):
                pass

            def _wipe(self):
                pass

            def _reboot(self):
                pass

            def _wait(self):
                return "1.2.3"

            def _postcheck(self, version):
                pass

        flasher = FakeFlasher(Device(ip="127.0.0.1"), pkg,
                              progress=lambda p, t: progress.append(p))
        result = flasher.run()
        self.assertTrue(result.ok, result.message)
        self.assertEqual(result.version, "1.2.3")
        self.assertEqual(progress[-1], 100)


class VersionPickTests(unittest.TestCase):
    def test_official_build_uses_issue_when_api_is_baseline(self):
        from recameralab.flash import pick_reported_version
        self.assertEqual(pick_reported_version("0.2.4", "0.2.6", "0.2.6"), "0.2.6")

    def test_custom_build_uses_api_when_issue_is_baseline(self):
        from recameralab.flash import pick_reported_version
        self.assertEqual(pick_reported_version("0.4.13", "0.2.4", "0.4.13"), "0.4.13")

    def test_unknown_package_prefers_api(self):
        from recameralab.flash import pick_reported_version
        self.assertEqual(pick_reported_version("1.2.3", "1.0.0", "未知"), "1.2.3")


if __name__ == "__main__":
    unittest.main()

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

            def _collect_config(self, work):
                return None

            def _pack(self, fip, boot, rootfs, version, config=None):
                return pkg

        exp = FakeExporter(Device(ip="127.0.0.1"), output_dir=app_dir,
                           progress=lambda p, t: progress.append(p))
        result = exp.run()
        self.assertTrue(result.ok, result.message)
        self.assertIs(result.package, pkg)
        self.assertEqual(progress[-1], 100)


class ConfigPackageTests(unittest.TestCase):
    def test_config_archive_round_trip(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            out = root / "out"
            out.mkdir()
            fip = root / "fip"
            boot = root / "boot"
            rootfs = root / "rootfs"
            config = root / "cfg"
            fip.write_bytes(b"F" * 1024)
            boot.write_bytes(b"B" * 2048)
            rootfs.write_bytes(b"R" * 4096)
            config.write_bytes(b"C" * 512)
            exp = Exporter(Device(ip="127.0.0.1"), output_dir=out)
            pkg = exp._pack(fip, boot, rootfs, "1.2.3", config)
            self.assertTrue(pkg.has_config)
            reparsed = inspect_package(pkg.path)
            self.assertTrue(reparsed.has_config)
            self.assertEqual(
                reparsed.image("userdata_config.tar.gz").size, 512)

    def test_flash_options_gate_config_archive(self):
        pkg = _package(Path("/tmp"))
        self.assertFalse(pkg.has_config)
        f = Flasher(Device(ip="127.0.0.1"), pkg)
        self.assertFalse(f.has_config)
        self.assertFalse(f.apply_config)
        self.assertFalse(f.wipe_userdata)


class ConfigImplementationTests(unittest.TestCase):
    def test_exporter_collect_config_uses_command_timeout(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)

            class FakeSession:
                def __init__(self):
                    self.timeouts = []

                def sudo(self, cmd, timeout=600):
                    self.timeouts.append(timeout)
                    if cmd.startswith("test -d"):
                        return 0, "ok", ""
                    if "tar -czf" in cmd:
                        return 0, "1024", ""
                    return 0, "", ""

                def download_command(self, cmd, dest, total_size=0,
                                     progress=None, timeout=900, **kwargs):
                    Path(dest).write_bytes(b"x" * 1024)
                    if progress:
                        progress(1024, 1024)
                    return 1024

            exp = Exporter(Device(ip="192.0.2.1"), output_dir=root)
            exp._session = FakeSession()
            path = exp._collect_config(root)
            self.assertIsNotNone(path)
            self.assertEqual(path.stat().st_size, 1024)
            self.assertGreaterEqual(max(exp._session.timeouts), 1800)

    def test_apply_config_preserves_dirs_missing_from_archive(self):
        pkg = _package(Path("/tmp"))
        pkg.images["userdata_config.tar.gz"] = {
            "name": "userdata_config.tar.gz", "size": 1024, "md5": "e" * 32}
        flasher = Flasher(Device(ip="192.0.2.2"), pkg, apply_config=True)
        flasher._remote_zip = "/userdata/upload.zip"

        class FakeSession:
            def __init__(self):
                self.commands = []

            def sudo(self, cmd, timeout=600):
                self.commands.append(cmd)
                return 0, "local", ""

        flasher._session = FakeSession()
        flasher._apply_config()
        joined = "\n".join(flasher._session.commands)
        self.assertIn("if [ -d /userdata/.recameralab-config/.overlay_fs ]", joined)
        self.assertIn("if [ -d /userdata/.recameralab-config/local ]", joined)
        self.assertNotIn("rm -rf /userdata/.overlay_fs /userdata/local", joined)

    def test_wipe_remaining_exists_and_is_used_with_config(self):
        pkg = _package(Path("/tmp"))
        pkg.images["userdata_config.tar.gz"] = {
            "name": "userdata_config.tar.gz", "size": 1024, "md5": "e" * 32}
        calls: list[str] = []

        class FakeSession:
            def sudo(self, cmd, timeout=600):
                calls.append(cmd)
                return 0, "", ""

            def close(self):
                pass

        class FakeFlasher(Flasher):
            def _connect(self): pass
            def _preflight(self): self._target = "/dev/mmcblk0p3"
            def _pause_apps(self): pass
            def _wipe_pre(self): calls.append("wipe_pre")
            def _backup(self): pass
            def _upload(self): self._remote_zip = "/userdata/x.zip"
            def _verify_package(self): pass
            def _write_rootfs(self): pass
            def _write_fip(self): pass
            def _write_boot(self): pass
            def _apply_config(self): calls.append("config")
            def _cleanup_upload(self): calls.append("cleanup")
            def _wipe_full(self): calls.append("wipe_full")
            def _switch_slot(self): calls.append("switch")
            def _reboot(self): pass
            def _wait(self): return "1.2.3"
            def _postcheck(self, version): return version

        flasher = FakeFlasher(Device(ip="192.0.2.3"), pkg,
                              wipe_userdata=True, apply_config=True)
        flasher._session = FakeSession()
        result = flasher.run()
        self.assertTrue(result.ok, result.message)
        self.assertIn("config", calls)
        self.assertIn("cleanup", calls)
        self.assertNotIn("wipe_full", calls)
        self.assertLess(calls.index("config"), calls.index("cleanup"))
        joined = "\n".join(calls)
        self.assertIn("/userdata/.swapfile", joined)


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

            def _wipe_pre(self):
                pass

            def _wipe_full(self):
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

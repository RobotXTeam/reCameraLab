"""Unit tests for package parsing and validation."""
from __future__ import annotations

import hashlib
import tempfile
import unittest
import zipfile
from pathlib import Path

from unittest import mock

from recameralab.firmware import (
    IMAGE_NAMES,
    FirmwareError,
    GitHubClient,
    inspect_package,
    package_sha256,
    _version_from_name,
)


def _make_ota(path: Path, version: str, md5sum: bool = True,
              images: dict | None = None,
              extra: dict | None = None) -> dict:
    images = dict(images or {
        "fip.bin": b"F" * 1024,
        "boot.emmc": b"B" * 4096,
        "rootfs_ext4.emmc": b"R" * (1024 * 1024),
    })
    images.update(extra or {})
    md5s = {n: hashlib.md5(data).hexdigest() for n, data in images.items()}
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as zf:
        for name, data in images.items():
            zf.writestr(name, data)
        if md5sum:
            zf.writestr("md5sum.txt",
                        "".join(f"{md5s[n]}  {n}\n" for n in images))
    return md5s


class PackageTests(unittest.TestCase):
    def test_version_from_name(self):
        cases = {
            "sg2002_reCamera_0.4.13_emmc_ota.zip": "0.4.13",
            "reCamera-0.4.2-hotfix-555b069-ota.zip": "0.4.2",
            "sg2002_reCamera_0.2.6_emmc_ota_export2.zip": "0.2.6",
            "firmware.zip": "未知",
        }
        for name, expected in cases.items():
            self.assertEqual(_version_from_name(name), expected)

    def test_ota_package_with_config(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "sg2002_reCamera_0.4.13_emmc_ota.zip"
            md5s = _make_ota(path, "0.4.13", extra={
                "userdata_config.tar.gz": b"C" * 2048})
            pkg = inspect_package(path)
            self.assertTrue(pkg.has_config)
            self.assertEqual(
                pkg.image("userdata_config.tar.gz").md5,
                md5s["userdata_config.tar.gz"])

    def test_ota_package(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "sg2002_reCamera_0.4.13_emmc_ota.zip"
            md5s = _make_ota(path, "0.4.13")
            pkg = inspect_package(path)
            self.assertEqual(pkg.version, "0.4.13")
            self.assertEqual(pkg.kind, "ota")
            self.assertEqual(set(pkg.images), set(IMAGE_NAMES))
            for name in IMAGE_NAMES:
                self.assertEqual(pkg.image(name).md5, md5s[name])
            self.assertEqual(pkg.image("rootfs_ext4.emmc").size, 1024 * 1024)

    def test_full_package_hashes_computed(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "sg2002_reCamera_0.2.4_emmc.zip"
            md5s = _make_ota(path, "0.2.4", md5sum=False)
            pkg = inspect_package(path)
            self.assertEqual(pkg.kind, "full")
            for name in IMAGE_NAMES:
                self.assertEqual(pkg.image(name).md5, md5s[name])

    def test_rejects_missing_image(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "bad.zip"
            with zipfile.ZipFile(path, "w") as zf:
                zf.writestr("fip.bin", b"x")
            with self.assertRaises(FirmwareError):
                inspect_package(path)

    def test_rejects_non_zip(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "bad.zip"
            path.write_bytes(b"not a zip")
            with self.assertRaises(FirmwareError):
                inspect_package(path)

    def test_sha256(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "sg2002_reCamera_0.4.13_emmc_ota.zip"
            _make_ota(path, "0.4.13")
            pkg = inspect_package(path)
            expected = hashlib.sha256(path.read_bytes()).hexdigest()
            self.assertEqual(package_sha256(pkg), expected)


if __name__ == "__main__":
    unittest.main()

class GitHubReleaseFilterTests(unittest.TestCase):
    def test_prereleases_and_drafts_are_skipped(self):
        class Response:
            status_code = 200

            @staticmethod
            def json():
                def asset(name):
                    return {
                        "name": name,
                        "size": 123,
                        "browser_download_url": "https://example/" + name,
                    }

                return [
                    {
                        "tag_name": "v0.5.0-rc1",
                        "prerelease": True,
                        "draft": False,
                        "assets": [asset("sg2002_reCamera_0.5.0_emmc_ota.zip")],
                    },
                    {
                        "tag_name": "v0.4.20",
                        "prerelease": False,
                        "draft": False,
                        "assets": [asset("sg2002_reCamera_0.4.20_emmc_ota.zip")],
                    },
                    {
                        "tag_name": "v0.6.0-draft",
                        "prerelease": False,
                        "draft": True,
                        "assets": [asset("sg2002_reCamera_0.6.0_emmc_ota.zip")],
                    },
                ]

        with mock.patch("recameralab.firmware.requests.get",
                        return_value=Response()):
            releases = GitHubClient("Seeed-Studio/reCamera-OS").releases()
        self.assertEqual([r["tag"] for r in releases], ["v0.4.20"])


if __name__ == "__main__":
    unittest.main()

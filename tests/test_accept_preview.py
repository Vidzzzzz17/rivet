"""Release-package integrity checks without running untrusted executables."""
import base64
import hashlib
import json
from pathlib import Path
import platform
from zipfile import ZipFile
import tempfile
import unittest

from scripts.accept_preview import inspect_package


class PackageAcceptanceTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.version = "1.2.0a45"
        self.wheel = self.root / f"rivet_lang-{self.version}-py3-none-any.whl"
        self.dist = f"rivet_lang-{self.version}.dist-info"
        self.files = {
            f"{self.dist}/METADATA": (
                f"Metadata-Version: 2.4\nName: rivet-lang\nVersion: {self.version}\n"
                "License-Expression: Apache-2.0\n\n"
            ).encode(),
            f"{self.dist}/WHEEL": b"Wheel-Version: 1.0\nRoot-Is-Purelib: true\nTag: py3-none-any\n",
            f"{self.dist}/licenses/LICENSE": b"license fixture",
            f"{self.dist}/licenses/NOTICE": b"notice fixture",
            "rivet/__init__.py": b"version fixture",
        }
        self.manifest = {"rivet": self.version, "assets": [], "preview": True, "signed": False,
                         "system": platform.system(), "machine": platform.machine()}
        self.write_wheel()
        self.asset = self.manifest["assets"][0]

    def write_wheel(self, corrupt_record=False, extra=None):
        record = []
        for path, data in self.files.items():
            digest = base64.urlsafe_b64encode(hashlib.sha256(data).digest()).decode().rstrip("=")
            record.append(f"{path},sha256={digest},{len(data)}\n")
        record.append(f"{self.dist}/RECORD,,\n")
        if corrupt_record:
            record[0] = record[0].replace("sha256=", "sha256=invalid")
        with ZipFile(self.wheel, "w") as z:
            for path, data in self.files.items():
                z.writestr(path, data)
            z.writestr(f"{self.dist}/RECORD", "".join(record))
            if extra:
                z.writestr(extra, b"extra")
        asset = {"name": self.wheel.name, "bytes": self.wheel.stat().st_size,
                 "sha256": hashlib.sha256(self.wheel.read_bytes()).hexdigest()}
        self.manifest["assets"] = [asset]
        self.update_manifest()
        (self.root / "SHA256SUMS").write_text(
            f"{asset['sha256']}  {asset['name']}\n", encoding="utf-8")

    def update_manifest(self):
        (self.root / "manifest.json").write_text(json.dumps(self.manifest), encoding="utf-8")

    def test_valid(self):
        _, wheel = inspect_package(self.root)
        self.assertEqual(wheel, self.wheel)

    def test_modified_asset(self):
        data = bytearray(self.wheel.read_bytes())
        data[0] ^= 1
        self.wheel.write_bytes(data)
        with self.assertRaisesRegex(RuntimeError, "Checksum mismatch"):
            inspect_package(self.root)

    def test_duplicate_asset(self):
        self.manifest["assets"].append(self.asset.copy())
        self.update_manifest()
        with self.assertRaisesRegex(RuntimeError, "Duplicate"):
            inspect_package(self.root)

    def test_unexpected_file(self):
        (self.root / "unexpected.exe").write_bytes(b"unlisted")
        with self.assertRaisesRegex(RuntimeError, "Unexpected package contents"):
            inspect_package(self.root)

    def test_wrong_size(self):
        self.asset["bytes"] += 1
        self.update_manifest()
        with self.assertRaisesRegex(RuntimeError, "Wrong asset size"):
            inspect_package(self.root)

    def test_path_escape(self):
        self.asset["name"] = "../outside.whl"
        self.update_manifest()
        with self.assertRaisesRegex(RuntimeError, "Invalid asset name"):
            inspect_package(self.root)

    def test_mismatched_checksum_listing(self):
        (self.root / "SHA256SUMS").write_text("incorrect", encoding="utf-8")
        with self.assertRaisesRegex(RuntimeError, "Checksum listing"):
            inspect_package(self.root)

    def test_duplicate_manifest_key(self):
        original = (self.root / "manifest.json").read_text(encoding="utf-8")
        (self.root / "manifest.json").write_text('{"rivet":"0.0.0",' + original[1:], encoding="utf-8")
        with self.assertRaisesRegex(RuntimeError, "Duplicate manifest key"):
            inspect_package(self.root)

    def test_windows_device_alias(self):
        self.asset["name"] = "NUL.exe"
        self.update_manifest()
        with self.assertRaisesRegex(RuntimeError, "Invalid asset name"):
            inspect_package(self.root)

    def test_wrong_package_version(self):
        with self.assertRaisesRegex(RuntimeError, "Unexpected package version"):
            inspect_package(self.root, expected_version="1.2.0a46")

    def test_wrong_platform(self):
        self.manifest["machine"] = "wrong"
        self.update_manifest()
        with self.assertRaisesRegex(RuntimeError, "platform mismatch"):
            inspect_package(self.root)

    def test_false_signed_claim(self):
        self.manifest["signed"] = True
        self.update_manifest()
        with self.assertRaisesRegex(RuntimeError, "unsigned preview"):
            inspect_package(self.root)

    def test_wrong_wheel_identity_even_with_fresh_outer_hashes(self):
        file = f"{self.dist}/METADATA"
        self.files[file] = self.files[file].replace(b"rivet-lang", b"other-lang")
        self.write_wheel()
        with self.assertRaisesRegex(RuntimeError, "Wheel identity"):
            inspect_package(self.root)

    def test_wrong_wheel_license(self):
        file = f"{self.dist}/METADATA"
        self.files[file] = self.files[file].replace(b"Apache-2.0", b"MIT")
        self.write_wheel()
        with self.assertRaisesRegex(RuntimeError, "Wheel identity"):
            inspect_package(self.root)

    def test_missing_notice(self):
        del self.files[f"{self.dist}/licenses/NOTICE"]
        self.write_wheel()
        with self.assertRaisesRegex(RuntimeError, "omits metadata or license"):
            inspect_package(self.root)

    def test_corrupt_record_with_fresh_outer_hashes(self):
        self.write_wheel(corrupt_record=True)
        with self.assertRaisesRegex(RuntimeError, "Wheel RECORD mismatch"):
            inspect_package(self.root)

    def test_unlisted_wheel_member(self):
        self.write_wheel(extra="rivet/unlisted.py")
        with self.assertRaisesRegex(RuntimeError, "Incomplete wheel RECORD"):
            inspect_package(self.root)

    def test_wheel_escape(self):
        self.write_wheel(extra="../escape.py")
        with self.assertRaisesRegex(RuntimeError, "Unsafe wheel member"):
            inspect_package(self.root)


if __name__ == "__main__":
    unittest.main()

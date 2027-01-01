"""Release-package integrity checks without running untrusted executables."""
import hashlib
import json
from pathlib import Path
import tempfile
import unittest

from scripts.accept_preview import inspect_package


class PackageAcceptanceTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.wheel = self.root / "test-1-py3-none-any.whl"
        self.wheel.write_bytes(b"wheel fixture")
        self.asset = {"name": self.wheel.name, "bytes": self.wheel.stat().st_size,
                      "sha256": hashlib.sha256(self.wheel.read_bytes()).hexdigest()}
        self.manifest = {"rivet": "test", "assets": [self.asset]}
        self.update_manifest()
        (self.root / "SHA256SUMS").write_text(
            f"{self.asset['sha256']}  {self.asset['name']}\n", encoding="utf-8")

    def update_manifest(self):
        (self.root / "manifest.json").write_text(json.dumps(self.manifest), encoding="utf-8")

    def test_valid(self):
        _, wheel = inspect_package(self.root)
        self.assertEqual(wheel, self.wheel)

    def test_modified_asset(self):
        self.wheel.write_bytes(b"Wheel fixture")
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


if __name__ == "__main__":
    unittest.main()

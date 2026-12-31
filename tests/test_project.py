"""Offline project manifest and lock acceptance tests."""
from pathlib import Path
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

from rivet.errors import RivetError
from rivet.project import build_project, lock_project, verify_project, ProjectError

CC = next((c for c in ("clang", "gcc", "cc") if shutil.which(c)), None)


class ProjectTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        (self.root / "src").mkdir()
        (self.root / "src/main.rvt").write_text(
            'import "math.rvt" as m\nsay m.double(21)\n', encoding="utf-8")
        (self.root / "src/math.rvt").write_text(
            "fn double(x:i64):i64\nreturn x*2\nend\n", encoding="utf-8")
        self.doc = {
            "schema": 1, "name": "sample", "version": "0.1.0",
            "entry": "src/main.rvt", "sources": ["src/main.rvt", "src/math.rvt"],
            "output": "build/sample",
        }
        self.write()

    def write(self):
        (self.root / "rivet.json").write_text(json.dumps(self.doc), encoding="utf-8")

    def test_lock_is_deterministic_and_tampering_is_refused(self):
        dest = lock_project(self.root)
        original = dest.read_bytes()
        self.assertEqual(original, lock_project(self.root).read_bytes())
        self.assertEqual(json.loads(original)["sources"][0]["path"], "src/main.rvt")
        verify_project(self.root)
        # Any source edit invalidates the pinned bytes.
        (self.root / "src/math.rvt").write_text("fn double(x:i64):i64\nreturn x*3\nend\n", encoding="utf-8")
        with self.assertRaisesRegex(ProjectError, "stale"):
            verify_project(self.root)
        with self.assertRaises(ProjectError):
            build_project(self.root, CC)
        self.assertFalse((self.root / "build").exists())
        with self.assertRaisesRegex(ProjectError, "differs"):
            lock_project(self.root)
        self.assertEqual(dest.read_bytes(), original)
        lock_project(self.root, update=True)
        self.assertNotEqual(dest.read_bytes(), original)
        verify_project(self.root)
        # Manifest and lock bytes also count.
        self.doc["version"] = "0.2.0"
        self.write()
        with self.assertRaisesRegex(ProjectError, "stale"):
            verify_project(self.root)
        lock_project(self.root, update=True)
        dest.write_bytes(dest.read_bytes() + b" ")
        with self.assertRaisesRegex(ProjectError, "stale"):
            verify_project(self.root)

    def test_missing_lock_refused(self):
        with self.assertRaisesRegex(ProjectError, "lock command"):
            build_project(self.root, CC)
        self.assertFalse((self.root / "build").exists())

    def test_unlisted_import_refused(self):
        self.doc["sources"] = ["src/main.rvt"]
        self.write()
        with self.assertRaises(RivetError):
            lock_project(self.root)
        self.assertFalse((self.root / "rivet.lock").exists())

    def test_path_escape_and_invalid_metadata(self):
        cases = [
            {"entry": "../main.rvt", "sources": ["../main.rvt"]},
            {"output": "build/../../victim"},
            {"output": "/tmp/victim"},
            {"output": "C:/victim"},
            {"output": "build/a:stream"},
            {"output": "build/CON.exe"},
            {"output": "build/x."},
            {"output": "src/main.rvt"},
            {"sources": ["src/main.rvt", "src/MAIN.rvt"]},
            {"sources": ["src/main.rvt", "SRC/math.rvt"]},
            {"schema": True}, {"name": "../bad"}, {"version": "latest"},
            {"sources": ["src/main.rvt"] * 65},
            {"extra": "not permitted"},
        ]
        original = self.doc.copy()
        for changes in cases:
            self.doc = {**original, **changes}
            self.write()
            with self.subTest(changes=changes), self.assertRaises(ProjectError):
                lock_project(self.root)
            self.assertFalse((self.root / "rivet.lock").exists())
        (self.root / "rivet.json").write_text('{"schema":1,"schema":1}', encoding="utf-8")
        with self.assertRaisesRegex(ProjectError, "Duplicate"):
            lock_project(self.root)

    def test_symlink_sources_lock_and_output_directory_refused(self):
        external = self.root / "outside"
        external.mkdir()
        (external / "file.rvt").write_text("say 9\n", encoding="utf-8")
        source = self.root / "src/linked.rvt"
        try:
            source.symlink_to(external / "file.rvt")
        except (OSError, NotImplementedError):
            self.skipTest("Symlinks unavailable")
        self.doc["sources"].append("src/linked.rvt")
        self.write()
        with self.assertRaisesRegex(ProjectError, "Links"):
            lock_project(self.root)
        self.doc["sources"].pop()
        self.write()
        # A link at the lock path must not be followed or overwritten.
        outside_lock = external / "lock"
        outside_lock.write_bytes(b"preserve")
        (self.root / "rivet.lock").symlink_to(outside_lock)
        with self.assertRaisesRegex(ProjectError, "Links"):
            lock_project(self.root, update=True)
        self.assertEqual(outside_lock.read_bytes(), b"preserve")
        (self.root / "rivet.lock").unlink()
        lock_project(self.root)
        try:
            (self.root / "build").symlink_to(external, target_is_directory=True)
        except (OSError, NotImplementedError):
            self.skipTest("Directory symlinks unavailable")
        with self.assertRaisesRegex(ProjectError, "Links"):
            build_project(self.root, CC)

    def test_source_size_limit(self):
        (self.root / "src/math.rvt").write_bytes(b" " * (1024 * 1024 + 1))
        with self.assertRaisesRegex(ProjectError, "size limit"):
            lock_project(self.root)

    @unittest.skipUnless(CC, "C compiler required")
    def test_locked_native_build_and_no_overwrite(self):
        lock_project(self.root)
        output = build_project(self.root, CC)
        result = subprocess.run([str(output)], capture_output=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.splitlines(), [b"42"])
        original = output.read_bytes()
        with self.assertRaisesRegex(ProjectError, "already exists"):
            build_project(self.root, CC)
        self.assertEqual(output.read_bytes(), original)

    @unittest.skipUnless(CC, "C compiler required")
    def test_public_cli(self):
        base = [sys.executable, "-m", "rivet.project", "--root", str(self.root)]
        for command in (["lock"], ["verify"], ["build", "--cc", CC]):
            result = subprocess.run(base + command, capture_output=True, timeout=30)
            self.assertEqual(result.returncode, 0, result.stderr)
        binary = self.root / "build" / ("sample.exe" if os.name == "nt" else "sample")
        self.assertEqual(subprocess.check_output([str(binary)], timeout=10).splitlines(), [b"42"])


if __name__ == "__main__":
    unittest.main()

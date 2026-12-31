"""Native argument bytes and exclusive binary file creation."""
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

from rivet.errors import RivetError
from rivet.native import build_native, emit_c

CC = next((c for c in ("clang", "gcc", "cc") if shutil.which(c)), None)


class FileTypeTests(unittest.TestCase):
    def test_os_effect_and_bad_argument_diagnostics(self):
        programs = [
            "fn f():i64\n requires arg_count()==0\n return 1\nend\n",
            "let b=arg_bytes(true)\n",
            "let b=arg_bytes()\n",
            "let f=buffer(1)\nlet b=read_file(f,1)\n",
            "let f=buffer(1)\nlet b=read_file(&mut f,1)\n",
            "let f=buffer(1)\nwrite_file_new(&f,f)\n",
            "fn f(x:&bytes): i64\n ensures write_file_new(&x,&x)==1\n return 1\nend\n",
            "fn consume(x:bytes):i64\n return len(x)\nend\nlet p=buffer(1)\nlet b=read_file(&p,consume(move(p)))\n",
        ]
        for src in programs:
            with self.subTest(src=src), self.assertRaises(RivetError):
                emit_c(src)


@unittest.skipUnless(CC, "C compiler required")
class FileExecutionTests(unittest.TestCase):
    def run_fixture(self, src, root, args):
        path = root / ("test.exe" if os.name == "nt" else "test")
        build_native(src, path, compiler=CC)
        return subprocess.run([str(path), *args], cwd=root, capture_output=True, timeout=10)

    def test_binary_copy_cli_and_no_overwrite(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            original = bytes(range(256)) * 256
            (root / "input.bin").write_bytes(original)
            src = Path("examples/systems/file_copy.rvt").read_text(encoding="utf-8")
            first = self.run_fixture(src, root, ["input.bin", "output.bin"])
            self.assertEqual(first.returncode, 0, first.stderr)
            self.assertEqual(first.stdout.splitlines(), [b"65536"])
            self.assertEqual((root / "output.bin").read_bytes(), original)
            (root / "output.bin").write_bytes(b"leave intact")
            exe = root / ("test.exe" if os.name == "nt" else "test")
            repeat = subprocess.run([str(exe), "input.bin", "output.bin"], cwd=root,
                                    capture_output=True, timeout=10)
            self.assertNotEqual(repeat.returncode, 0)
            self.assertIn(b"cannot create new output file", repeat.stderr)
            self.assertEqual((root / "output.bin").read_bytes(), b"leave intact")
            self.assertEqual((root / "input.bin").read_bytes(), original)

    def test_read_limit_does_not_silently_truncate(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "input.bin").write_bytes(b"abc")
            result = self.run_fixture("let path=arg_bytes(0)\nlet data=read_file(&path,2)\nsay len(data)\n",
                                      root, ["input.bin"])
            self.assertNotEqual(result.returncode, 0)
            self.assertIn(b"input file exceeds read limit", result.stderr)
            self.assertEqual(result.stdout, b"")

    def test_missing_argument_and_non_path_bytes(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            result = self.run_fixture("let a=arg_bytes(0)\nsay len(a)\n", root, [])
            self.assertNotEqual(result.returncode, 0)
            self.assertIn(b"argument index out of bounds", result.stderr)
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            result = self.run_fixture("let p=buffer(1)\nlet d=read_file(&p,1)\nsay len(d)\n", root, [])
            self.assertNotEqual(result.returncode, 0)
            self.assertIn(b"file path must be printable ASCII", result.stderr)

    def test_empty_file_and_empty_argument(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "empty.bin").write_bytes(b"")
            src = "let p=arg_bytes(0)\nlet data=read_file(&p,0)\nsay len(data)\nlet arg=arg_bytes(1)\nsay len(arg)\n"
            result = self.run_fixture(src, root, ["empty.bin",""])
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(result.stdout.splitlines(), [b"0", b"0"])


if __name__ == "__main__":
    unittest.main()

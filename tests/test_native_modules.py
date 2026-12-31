"""Native project linking and explicit local module authority."""
from pathlib import Path
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

from rivet.errors import RivetError
from rivet.native import emit_c, build_native

CC = next((c for c in ("clang", "gcc", "cc") if shutil.which(c)), None)


class ModuleTests(unittest.TestCase):
    def project(self, root, mapping):
        for name, source in mapping.items():
            path = root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(source, encoding="utf-8")
        return root / "main.rvt"

    def emit(self, entry, root=None):
        return emit_c(entry.read_text(encoding="utf-8"), filename=str(entry),
                      module_root=root)

    def test_api_requires_explicit_import_authority(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            entry = self.project(root, {"main.rvt": 'import "a.rvt" as a\nsay a.f()\n',
                                        "a.rvt": "fn f(): i64\n return 1\nend\n"})
            with self.assertRaises(RivetError):
                self.emit(entry)
            self.assertIn("int main(int argc, char **argv)", self.emit(entry, root))

    def test_cycles_missing_exports_alias_collision_and_module_effects_rejected(self):
        cases = [
            {"main.rvt": 'import "a.rvt"\n', "a.rvt": 'import "b.rvt"\n', "b.rvt": 'import "a.rvt"\n'},
            {"main.rvt": 'import "main.rvt"\n'},
            {"main.rvt": 'from "a.rvt" import missing\n', "a.rvt": 'fn f()\n return 1\nend\n'},
            {"main.rvt": 'import "a.rvt" as a\nsay a.missing()\n', "a.rvt": 'fn f()\n return 1\nend\n'},
            {"main.rvt": 'import "a.rvt" as x\nlet x=1\n', "a.rvt": 'fn f()\n return 1\nend\n'},
            {"main.rvt": 'import "a.rvt" as x\nimport "b.rvt" as x\n', "a.rvt": '', "b.rvt": ''},
            {"main.rvt": 'say 1\nimport "a.rvt"\n', "a.rvt": ''},
            {"main.rvt": 'import "a.rvt"\n', "a.rvt": 'say 9\n'},
            {"main.rvt": 'import "a.rvt"\n', "a.rvt": 'let data=buffer(1)\n'},
            {"main.rvt": 'import "does_not_exist.rvt"\n'},
            {"main.rvt": 'import "a.txt"\n', "a.txt": ''},
        ]
        for files in cases:
            with tempfile.TemporaryDirectory() as tmp, self.subTest(files=files):
                root = Path(tmp)
                entry = self.project(root, files)
                with self.assertRaises(RivetError):
                    self.emit(entry, root)

    def test_escape_paths_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            parent = Path(tmp)
            outside = parent / "outside.rvt"
            outside.write_text("fn outside()\n return 1\nend\n", encoding="utf-8")
            root = parent / "project"
            root.mkdir()
            for raw in ("../outside.rvt", str(outside).replace("\\", "/"), "C:/outside.rvt"):
                entry = self.project(root, {"main.rvt": f'import "{raw}"\n'})
                with self.subTest(raw=raw), self.assertRaises(RivetError):
                    self.emit(entry, root)
            link = root / "linked.rvt"
            try:
                link.symlink_to(outside)
            except OSError:
                return  # Windows symlink privilege not always available
            entry = self.project(root, {"main.rvt": 'import "linked.rvt"\n'})
            with self.assertRaises(RivetError):
                self.emit(entry, root)

    def test_module_source_diagnostic_uses_actual_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            entry = self.project(root, {
                "main.rvt": 'import "ops.rvt" as ops\nsay ops.f()\n',
                "ops.rvt": "fn f(): bool\n return 15\nend\n",
            })
            with self.assertRaises(RivetError) as caught:
                self.emit(entry, root)
            error = caught.exception.format()
            self.assertIn("ops.rvt:2", error)
            self.assertIn("return 15", error)

    def test_bounded_module_count(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            mapping = {"main.rvt": 'import "m0.rvt"\n'}
            for i in range(64):
                mapping[f"m{i}.rvt"] = f'import "m{i+1}.rvt"\n'
            mapping["m64.rvt"] = ""
            entry = self.project(root, mapping)
            with self.assertRaises(RivetError) as caught:
                self.emit(entry, root)
            self.assertIn("64 source files", caught.exception.format())

    @unittest.skipUnless(CC, "C compiler required")
    def test_same_names_in_modules_and_diamond_imports(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            entry = self.project(root, {
                "main.rvt": 'import "left.rvt" as l\nimport "right.rvt" as r\nsay l.f()+r.f()\n',
                "base.rvt": "fn f(): i64\n return 3\nend\n",
                "left.rvt": 'from "base.rvt" import f as base\nfn f(): i64\n return base()+2\nend\n',
                "right.rvt": 'from "base.rvt" import f as base\nfn f(): i64\n return base()+4\nend\n',
            })
            first = self.emit(entry, root)
            self.assertEqual(first, self.emit(entry, root))
            out = root / ("run.exe" if os.name == "nt" else "run")
            build_native(entry.read_text(encoding="utf-8"), out, filename=str(entry),
                         module_root=root, compiler=CC)
            result = subprocess.run([str(out)], capture_output=True, text=True, timeout=5)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(result.stdout.splitlines(), ["12"])

    @unittest.skipUnless(CC, "C compiler required")
    def test_native_module_cli_cross_file_record_and_ownership(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / ("project.exe" if os.name == "nt" else "project")
            entry = "examples/systems/project/main.rvt"
            check = subprocess.run([sys.executable, "-m", "rivet", "native-check", entry],
                                   capture_output=True, text=True, timeout=10)
            self.assertEqual(check.returncode, 0, check.stderr)
            build = subprocess.run([sys.executable, "-m", "rivet", "build", entry,
                                    "-o", str(out), "--cc", CC],
                                   capture_output=True, text=True, timeout=120)
            self.assertEqual(build.returncode, 0, build.stderr)
            result = subprocess.run([str(out)], capture_output=True, text=True, timeout=10)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(result.stdout.splitlines(), ["7", "45", "45"])


if __name__ == "__main__":
    unittest.main()

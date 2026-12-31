"""Executable and differential checks for the checked native subset."""
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

from rivet import run_source
from rivet.native import NativeError, emit_c, build_native

CC = next((x for x in ("clang", "gcc", "cc") if shutil.which(x)), None)


class NativeTypeTests(unittest.TestCase):
    def test_rejects_unsupported_and_invalid_programs(self):
        programs = [
            'say "hello {1}"\n', "say [1, 2]\n", "say 1 / 2\n",
            "say 9223372036854775808\n", "let n = 1\nn = true\n",
            "if 1\n say 1\nend\n", "say true + 1\n",
            "say unknown\n", "say missing(1)\n", "break\n",
            "fn rec(x)\n return missing(x)\nend\n",
            "fn f(x)\n if x > 0\n return x\n end\nend\n",
            'import "fs"\n',
            "fn f(x)\n ensures old(result) == 0\n return x\nend\n",
            "fn f(x = 1)\n return x\nend\n",
            "fn f(x)\n return x\nend\nsay f(true)\n",
        ]
        for src in programs:
            with self.subTest(src=src):
                with self.assertRaises(NativeError):
                    emit_c(src)

    def test_c_generation_deterministic(self):
        src = "let x = 1\nsay x + 2\n"
        self.assertEqual(emit_c(src), emit_c(src))
        self.assertIn("int main(int argc, char **argv)", emit_c(src))


@unittest.skipUnless(CC, "C compiler required for executable tests")
class NativeExecutionTests(unittest.TestCase):
    def execute(self, src):
        with tempfile.TemporaryDirectory() as tmp:
            output = Path(tmp) / ("test.exe" if os.name == "nt" else "test")
            build_native(src, output, compiler=CC)
            return subprocess.run([str(output)], capture_output=True, text=True, timeout=10)

    def differential(self, src):
        expected = []
        run_source(src, output=expected.append, engine="vm")
        actual = self.execute(src)
        self.assertEqual(actual.returncode, 0, actual.stderr)
        self.assertEqual(actual.stdout.splitlines(), expected)

    def test_example_vm_and_native(self):
        self.differential(Path("examples/native.rvt").read_text(encoding="utf-8"))

    def test_branches_and_loop_control(self):
        self.differential("""let n = 0
let total = 0
while n < 12
    n += 1
    if n == 3
        continue
    elif n == 8
        break
    else
        total += n
    end
end
say total
say not false and true
say false and (1 % 0 == 0)
say true or (1 % 0 == 0)
""")

    def test_signed_remainder_and_boundaries(self):
        self.differential("""say -5 % 3
say 5 % -3
say -5 % -3
say -9223372036854775808 % -1
say -9223372036854775808
say 9223372036854775807
say -2 * -3
say -2 * 3
say 2 * -3
say 2 * 3
""")

    def test_contracts_and_returns(self):
        self.differential("""fn abs(x)
    ensures result >= 0
    if x < 0
        return -x
    else
        return x
    end
end
fn add(x, y)
    requires y >= 0
    ensures result == old(x) + y
    x += y
    return x
end
say add(abs(-7), 3)
""")
        for src, message in [
            ("fn f(x)\n requires x > 0\n return x\nend\nsay f(0)\n", "requires contract failed"),
            ("fn f(x)\n ensures result > x\n return x\nend\nsay f(0)\n", "ensures contract failed"),
        ]:
            result = self.execute(src)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn(message, result.stderr)

    def test_overflow_and_zero_fail_closed(self):
        for expr in ("9223372036854775807 + 1", "-9223372036854775808 - 1",
                     "-(-9223372036854775808)", "9223372036854775807 * 2",
                     "-9223372036854775808 * -1", "-2 * 9223372036854775807",
                     "9223372036854775807 * -2", "1 % 0"):
            with self.subTest(expr=expr):
                result = self.execute("say " + expr + "\n")
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("modulo by zero" if expr == "1 % 0" else "integer overflow", result.stderr)
                self.assertEqual(result.stdout, "")

    def test_build_cli_and_no_overwrite(self):
        with tempfile.TemporaryDirectory() as tmp:
            output = Path(tmp) / ("app.exe" if os.name == "nt" else "app")
            cmd = [sys.executable, "-m", "rivet", "build", "examples/native.rvt",
                   "-o", str(output), "--cc", CC]
            first = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
            self.assertEqual(first.returncode, 0, first.stderr)
            data = output.read_bytes()
            second = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
            self.assertNotEqual(second.returncode, 0)
            self.assertEqual(output.read_bytes(), data)
            run = subprocess.run([str(output)], capture_output=True, text=True, timeout=10)
            self.assertEqual(run.stdout.splitlines(), ["45000", "true"])
            c = subprocess.run([sys.executable, "-m", "rivet", "emit-c", "examples/native.rvt"],
                               capture_output=True, text=True, timeout=10)
            self.assertEqual(c.returncode, 0, c.stderr)
            self.assertIn("int main(int argc, char **argv)", c.stdout)


if __name__ == "__main__":
    unittest.main()

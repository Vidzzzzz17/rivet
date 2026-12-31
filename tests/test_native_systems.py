"""Executable tests of typed value memory and binary systems operations."""
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

from rivet import run_source, check_source
from rivet.errors import RivetError
from rivet.native import NativeError, build_native, emit_c

CC = next((name for name in ("clang", "gcc", "cc") if shutil.which(name)), None)


class NativeSystemsTypeTests(unittest.TestCase):
    def test_type_errors_and_invalid_memory(self):
        cases = (
            "let x: mystery = 1\n",
            "let x: i64 = u8(1)\n",
            "let x: [u8;2] = [u8(1)]\n",
            "let x: [i64;0] = [1]\n",
            "let x: [i64;1025] = [1]\n",
            "let x = [1,true]\n",
            "let x = [[1],[2]]\n",
            "let x = []\n",
            "let x = [1]\nx[0] = true\n",
            "let x = [1]\nsay x[true]\n",
            "let x = [1]\nsay x == x\n",
            "let x = 1\nsay x[0]\n",
            "fn yes(): bool\n return 1\nend\n",
            "fn byte(x: u8): u8\n return x\nend\nsay byte(1)\n",
            "fn f(x: bool): bool\n requires read_byte() == 1\n return x\nend\n",
            "fn f(x: u8): u8\n ensures write_byte(x) == 0\n return x\nend\n",
            "let x = u8(1) + 2\n",
            "write_byte(1)\n",
            "say idiv(true,1)\n",
            "for i in [1,2]\n say i\nend\n",
        )
        for source in cases:
            with self.subTest(source=source), self.assertRaises(RivetError):
                emit_c(source)

    def test_record_diagnostics(self):
        cases = [
            "struct X\n field a: i64\n field a: bool\nend\n",
            "struct X\n field a: X\nend\n",
            "struct X\n field a: Unknown\nend\n",
            "struct X\n field x: [i64;1024]\n field y: [i64;1024]\n field z: i64\nend\n",
            "struct X\n field a: i64\nend\nlet x = X(true)\n",
            "struct X\n field a: i64\nend\nlet x = X(1)\nx.a = false\n",
            "struct X\n field a: i64\nend\nlet x = X(1)\nsay x.b\n",
            "struct X\n field a: i64\nend\nlet x = X(1)\nsay x == x\n",
            "struct X\n field a: i64\n invariant true\nend\n",
        ]
        for source in cases:
            with self.subTest(source=source), self.assertRaises(RivetError):
                emit_c(source)

    def test_vm_does_not_silently_ignore_annotations(self):
        for source in ("let x: i64 = 1\n", "fn f(x: u8): u8\n return x\nend\n"):
            with self.subTest(source=source):
                with self.assertRaises(RivetError):
                    run_source(source)
                self.assertTrue(check_source(source))

    def test_native_check_needs_no_toolchain(self):
        path = "examples/systems/packet.rvt"
        result = subprocess.run([sys.executable, "-m", "rivet", "native-check", path],
                                capture_output=True, text=True, timeout=15)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("native type and subset checks passed", result.stdout)


@unittest.skipUnless(CC, "C compiler required")
class NativeSystemsExecutionTests(unittest.TestCase):
    def run_native(self, source, input_data=b""):
        with tempfile.TemporaryDirectory() as temp:
            out = Path(temp) / ("test.exe" if os.name == "nt" else "test")
            build_native(source, out, compiler=CC)
            return subprocess.run([str(out)], input=input_data,
                                  capture_output=True, timeout=10)

    def success(self, source, expected, input_data=b"", *, binary=False):
        result = self.run_native(source, input_data)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout if binary else result.stdout.replace(b"\r\n", b"\n"), expected)

    def test_typed_arrays_return_by_value_and_contract_snapshot(self):
        self.success(Path("examples/systems/packet.rvt").read_text(encoding="utf-8"),
                     b"100\n189\n10\n99\n")

    def test_record_nested_fields_and_copy(self):
        self.success(Path("examples/systems/record.rvt").read_text(encoding="utf-8"),
                     b"1\n2\n0\n255\n")

    def test_record_compound_and_immutable_snapshot(self):
        self.success("""struct X
    field a: i64
    field bytes: [u8; 2]
end
let x = X(4,[u8(1),u8(2)])
let y = x
y.a += 3
y.bytes[1] += u8(4)
say y.a
say y.bytes[1]
say x.a
say x.bytes[1]
""", b"7\n6\n4\n2\n")

    def test_array_local_copy_and_compound_assignment(self):
        self.success("""let a: [i64; 3] = [1,2,3]
let b = a
b[1] += 8
say a[1]
say b[1]
say len(b)
let flags: [bool;2] = [true,false]
flags[1] = flags[0]
say flags[1]
""", b"2\n10\n3\ntrue\n")

    def test_typed_boolean_function_and_pure_intrinsics_in_contracts(self):
        self.success("""fn safe(x: u8): bool
    ensures result == (i64(x) > 127)
    return x > u8(127)
end
say safe(u8(128))
say safe(u8(127))
say idiv(-7, 3)
say i64(bit_xor(u8(128), u8(255)))
say i64(shl(u8(3), 2))
say i64(shr(u8(128), 7))
say i64(bit_and(u8(170), u8(240)))
say i64(bit_or(u8(1), u8(2)))
""", b"true\nfalse\n-2\n127\n12\n1\n160\n3\n")

    def test_bounds_and_arithmetic_trap(self):
        cases = [
            ("let x = [1,2]\nsay x[-1]\n", b"array index out of bounds"),
            ("let x = [1,2]\nx[2] = 4\n", b"array index out of bounds"),
            ("let x = [1,2]\nx[9223372036854775807] += 1\n", b"array index out of bounds"),
            ("say u8(256)\n", b"u8 overflow"),
            ("say u8(-1)\n", b"u8 overflow"),
            ("say u8(255) + u8(1)\n", b"u8 overflow"),
            ("say u8(0) - u8(1)\n", b"u8 overflow"),
            ("say u8(16) * u8(16)\n", b"u8 overflow"),
            ("say shl(u8(128), 1)\n", b"u8 overflow"),
            ("say shr(u8(1), 8)\n", b"invalid u8 shift"),
            ("say shl(u8(1), -1)\n", b"invalid u8 shift"),
            ("say idiv(1,0)\n", b"division by zero"),
            ("say idiv(-9223372036854775808,-1)\n", b"integer overflow"),
            ("fn f(x: [i64;1]): [i64;1]\n ensures result[0] == old(x)[0]\n x[0] = 9\n return x\nend\nlet y = f([1])\n", b"ensures contract failed"),
        ]
        for src, error in cases:
            with self.subTest(src=src):
                result = self.run_native(src)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn(error, result.stderr)

    def test_ranges_evaluate_endpoints_once_and_continue_advances(self):
        self.success("""let stop = 7
let total = 0
for i in 0..stop
    stop = 0
    if i == 2
        continue
    elif i == 5
        break
    end
    total += i
    i = 99
end
say total
for i in 4..1
    say i
end
for i in 9223372036854775806..9223372036854775807
    say i
end
""", b"8\n9223372036854775806\n")

    def test_binary_stdin_stdout_all_byte_values(self):
        source = Path("examples/systems/byte_filter.rvt").read_text(encoding="utf-8")
        data = bytes(range(256)) * 64
        self.success(source, bytes(255 - x for x in data), data, binary=True)
        self.success(source, b"", b"", binary=True)

    def test_binary_filter_cli_build(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / ("filter.exe" if os.name == "nt" else "filter")
            args = [sys.executable, "-m", "rivet", "build",
                    "examples/systems/byte_filter.rvt", "-o", str(path), "--cc", CC]
            built = subprocess.run(args, capture_output=True, timeout=120)
            self.assertEqual(built.returncode, 0, built.stderr)
            run = subprocess.run([str(path)], input=b"\x00\r\n\x1a\xff", capture_output=True, timeout=10)
            self.assertEqual(run.stdout, b"\xff\xf2\xf5\xe5\x00")
            self.assertEqual(run.returncode, 0, run.stderr)


if __name__ == "__main__":
    unittest.main()

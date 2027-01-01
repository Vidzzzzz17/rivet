"""Native binary64 arithmetic, checked conversions, and C ABI boundaries."""

import math
import random
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

from rivet.errors import RivetError
from rivet.lexer import Lexer
from rivet.native import build_library, build_native, emit_c, emit_library, library_suffix

CC = next((name for name in ("clang", "gcc", "cc") if shutil.which(name)), None)


class FloatTypes(unittest.TestCase):
    def test_rejects_mixed_types_and_unsupported_float_operations(self):
        for source in (
            "say 1.0+1\n", "say 1<1.0\n", "say 1.0==true\n",
            "say 1.0%0.5\n", "say idiv(1.0,2.0)\n", "say u8(1.0)\n",
            "say f64(true)\n", "let x:i64=1.0\n", "let x:f64=1\n",
            "let x=1.0\nx=1\n", "let x=[1.0,2]\n",
            "let a=[1.0]\nsay a[0.0]\n",
            "let v:Vec[f64]=vec()\npush(&mut v,1)\n",
            "let v:Vec[f64]=vec()\nsay sum_range(&v,0,0)\n",
            "say 1e309\n", "say 1.0/2\n", "say 1/2\n",
            "fn f(x:f64):i64\n return x\nend\n",
        ):
            with self.subTest(source=source), self.assertRaises(RivetError):
                emit_c(source)

    def test_scientific_literals_preserve_range_tokens(self):
        tokens = Lexer("1e3 2.5E-2 1..3 1.5").tokenize()
        self.assertEqual([t.literal for t in tokens if t.type.name in ("INT","FLOAT")],
                         [1000.0, 0.025, 1, 3, 1.5])
        self.assertIn("0x1.", emit_c("say 1.5\n"))

    def test_abi_header_has_double(self):
        _, header = emit_library("fn twice(x:f64):f64 = x*2.0\n", ["twice"])
        self.assertIn("int32_t rivet_twice(double a0, double *out);", header)


@unittest.skipUnless(CC, "C compiler required")
class FloatExecution(unittest.TestCase):
    def run_native(self, source, level="2", *, module=None):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            module_root = None
            filename = "<float>"
            if module is not None:
                (root / "numbers.rvt").write_text(module, encoding="utf-8")
                filename = str(root / "main.rvt")
                (root / "main.rvt").write_text(source, encoding="utf-8")
                module_root = root
            output = root / ("program.exe" if os.name == "nt" else "program")
            build_native(source, output, compiler=CC, opt_level=level,
                         filename=filename, module_root=module_root)
            return subprocess.run([str(output)], capture_output=True, text=True, timeout=10)

    def test_native_demo_and_all_optimization_levels(self):
        demo = Path("examples/systems/numerics.rvt").read_text(encoding="utf-8")
        for level in ("0","1","2","3","s"):
            with self.subTest(level=level):
                result = self.run_native(demo, level)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(result.stdout.splitlines(), ["3","4.5","20.25","-4","0.125","true"])

    def test_float_arrays_vectors_views_nominal_types_and_modules(self):
        source = """import "numbers.rvt" as n
struct Box[T]
    field value: T
end
enum Choice[T]
    Some(T)
    None
end
let a:[f64;2]=[1.25,2.5]
a[0]/=0.5
let b=Box[f64](a[0])
let v:Vec[f64]=vec()
push(&mut v,b.value)
push(&mut v,a[1])
fill_range(&mut v,1,2,4.5)
let choice=Choice[f64].Some(n.add(v[0],v[1]))
match choice
    case Choice[f64].Some(x)
        say x
    case Choice[f64].None
        say 0.0
end
say pop(&mut v)
"""
        # Generic enum syntax is handled by native specialization.
        result = self.run_native(source, module="fn add(x:f64,y:f64):f64 = x+y\n")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.splitlines(), ["7","4.5"])

    def test_conversions_and_binary64_precision(self):
        source = """say f64(u8(7))
say f64(9007199254740993)
say i64(-9223372036854775808.0)
say i64(9223372036854774784.0)
say i64(-0.75)
say i64(3.99)
say -0.0
say 5e-324
say 1e-300 * 1e-300
say 0.1+0.2
say 1.0e100 > 0.0
say false and (1.0 / 0.0 == 0.0)
"""
        result = self.run_native(source, "3")
        self.assertEqual(result.returncode, 0, result.stderr)
        lines = result.stdout.splitlines()
        self.assertEqual([int(v) for v in lines[2:6]],
                         [-2**63, 9223372036854774784, 0, 3])
        self.assertEqual(float(lines[0]), 7)
        self.assertEqual(float(lines[1]), 9007199254740992)
        self.assertEqual(math.copysign(1.0, float(lines[6])), -1.0)
        self.assertEqual(float(lines[7]), 5e-324)
        self.assertEqual(float(lines[8]), 0.0)
        self.assertEqual(float(lines[9]), 0.1+0.2)
        self.assertEqual(lines[10:], ["true","false"])

    def test_differential_binary64_arithmetic(self):
        randomizer = random.Random(2501)
        cases = [(randomizer.uniform(-1e5, 1e5),
                  randomizer.uniform(1e-4, 1e5)) for _ in range(20)]
        lines, expected = [], []
        for x,y in cases:
            for op, result in (("+",x+y),("-",x-y),("*",x*y),("/",x/y)):
                lines.append(f"say ({x!r}) {op} ({y!r})")
                expected.append(result)
        output = self.run_native("\n".join(lines)+"\n", "3")
        self.assertEqual(output.returncode, 0, output.stderr)
        self.assertEqual([float(v) for v in output.stdout.splitlines()], expected)

    def test_fast_math_is_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "numeric.c"
            path.write_text(emit_c("say 1.0/2.0\n"),encoding="utf-8")
            result = subprocess.run([CC,"-std=c11","-ffast-math","-c",str(path),"-o",
                                     str(Path(tmp)/"numeric.o")],
                                    capture_output=True,text=True,timeout=30)
            self.assertNotEqual(result.returncode,0)
            self.assertIn("disable fast math",result.stderr)

    def test_nonfinite_and_conversion_traps(self):
        for expr, diagnostic in (
            ("1e308 + 1e308", "non-finite floating-point result"),
            ("-1e308 - 1e308", "non-finite floating-point result"),
            ("1e308 * 2.0", "non-finite floating-point result"),
            ("1e308 / 1e-308", "non-finite floating-point result"),
            ("1.0 / 0.0", "floating-point division by zero"),
            ("0.0 / -0.0", "floating-point division by zero"),
            ("i64(9223372036854775808.0)", "conversion out of i64 range"),
            ("i64(-1e30)", "conversion out of i64 range"),
            ("i64(f64(9223372036854775807))", "conversion out of i64 range"),
        ):
            with self.subTest(expr=expr):
                result = self.run_native("say "+expr+"\n", "3")
                self.assertEqual(result.returncode, 1)
                self.assertEqual(result.stdout, "")
                self.assertIn(diagnostic, result.stderr)

    def test_contracts_and_no_contraction(self):
        source = """fn double_it(x:f64):f64
    requires x>=0.0
    ensures result==old(x)*2.0
    return x*2.0
end
say double_it(2.5)
say (1.0 + 1.1102230246251565e-16) - 1.0
say (1.0000000000000002 * 0.9999999999999998) - 1.0
"""
        result = self.run_native(source, "3")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.splitlines(), ["5","0","0"])
        result = self.run_native(source.split("say double_it")[0]+"say double_it(-1.0)\n")
        self.assertEqual(result.returncode, 1)
        self.assertIn("requires contract failed", result.stderr)

    def test_abi_rejects_nonfinite_preserves_output_and_recovers(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / ("numeric" + library_suffix())
            build_library("fn twice(x:f64):f64 = x*2.0\n"
                          "fn whole(x:f64):i64 = i64(x)\n",
                          path, ["twice","whole"], compiler=CC, opt_level="3")
            # A separate process releases the Windows DLL before temporary
            # directory cleanup, and catches unexpected host termination.
            import sys
            script = r"""
import ctypes as c,sys
lib=c.CDLL(sys.argv[1])
twice,whole=lib.rivet_twice,lib.rivet_whole
twice.argtypes=[c.c_double,c.POINTER(c.c_double)]
whole.argtypes=[c.c_double,c.POINTER(c.c_int64)]
twice.restype=whole.restype=c.c_int32
out=c.c_double(17.0); integer=c.c_int64(19)
for x in (float('nan'),float('inf'),-float('inf')):
    assert twice(x,c.byref(out))==1 and out.value==17
    assert whole(x,c.byref(integer))==1 and integer.value==19
assert twice(1e308,c.byref(out))==2 and out.value==17
assert whole(2.0**63,c.byref(integer))==2 and integer.value==19
assert twice(1.25,c.byref(out))==0 and out.value==2.5
assert whole(-4.75,c.byref(integer))==0 and integer.value==-4
assert twice(1.25,None)==1
"""
            result = subprocess.run([sys.executable, "-c", script, str(path)],
                                    capture_output=True, timeout=10)
            self.assertEqual(result.returncode, 0, result.stderr)


if __name__ == "__main__":
    unittest.main()

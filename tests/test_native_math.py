"""Alpha 27 checked libm functions, optimization and native ABI."""
import math
import os
from pathlib import Path
import random
import shutil
import subprocess
import sys
import tempfile
import unittest

from rivet.errors import RivetError
from rivet.native import build_library, build_native, emit_c, library_suffix

CC = next((c for c in ("clang", "gcc", "cc") if shutil.which(c)), None)


class MathTypes(unittest.TestCase):
    def test_arity_and_explicit_types(self):
        for source in (
            "say f64_sqrt()\n", "say f64_sqrt(1.0,2.0)\n",
            "say f64_pow(1.0)\n", "say f64_clamp(1.0,2.0)\n",
            "say f64_sqrt(9)\n", "say f64_pow(2.0,true)\n",
            "say f64_fma(1.0,2.0,3)\n", "say f64_hypot(1.0,2)\n",
            "fn f64_sqrt(x:f64):f64 = x\n",
        ):
            with self.subTest(source=source), self.assertRaises(RivetError):
                emit_c(source)

    def test_math_flag_only_when_used(self):
        self.assertNotIn("#define RIVET_MATH 1\n", emit_c("say 1.0\n"))
        self.assertTrue(emit_c("say f64_sqrt(4.0)\n").startswith("#define RIVET_MATH 1\n"))
        # Previously legal short function names remain legal.
        emit_c("fn abs(x:i64):i64 = x\nsay abs(2)\n")


@unittest.skipUnless(CC, "C compiler required")
class NativeMath(unittest.TestCase):
    def execute(self, src, level="2", module=None):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            path = root / ("math.exe" if os.name == "nt" else "math")
            filename = "<math>"
            if module is not None:
                filename = str(root / "main.rvt")
                (root / "main.rvt").write_text(src, encoding="utf-8")
                (root / "geometry.rvt").write_text(module, encoding="utf-8")
            build_native(src, path, compiler=CC, opt_level=level, filename=filename,
                         module_root=root if module is not None else None)
            return subprocess.run([str(path)], capture_output=True, text=True, timeout=15)

    def test_demo_all_optimization_levels(self):
        src = Path("examples/systems/math.rvt").read_text(encoding="utf-8")
        for level in ("0","1","2","3","s"):
            with self.subTest(level=level):
                p = self.execute(src, level)
                self.assertEqual(p.returncode, 0, p.stderr)
                self.assertEqual(p.stdout.splitlines(), ["5","9","-3","-3","10","-8","10","0","true"])

    def test_rounding_and_signed_zero(self):
        p = self.execute("""say f64_abs(-0.0)
say f64_min(0.0,-0.0)
say f64_max(-0.0,0.0)
say f64_max(-0.0,-0.0)
say f64_sqrt(-0.0)
say f64_trunc(-0.75)
say f64_round(2.5)
say f64_round(-2.5)
say f64_ceil(-2.5)
say f64_floor(2.5)
say f64_clamp(-5.0,-3.0,4.0)
say f64_clamp(1.0,-3.0,4.0)
say f64_pow(0.0,0.0)
""", "3")
        self.assertEqual(p.returncode, 0, p.stderr)
        values = list(map(float, p.stdout.splitlines()))
        self.assertEqual([math.copysign(1,x) for x in values[:6]], [1,-1,1,-1,-1,-1])
        self.assertEqual(values[6:], [3,-3,-2,2,-3,1,1])

    def test_fused_operation_and_large_small_hypot(self):
        p = self.execute("""say f64_fma(1.0000000000000002,0.9999999999999998,-1.0)
say 1.0000000000000002*0.9999999999999998-1.0
say f64_fma(1e308,2.0,-1e308)
say f64_hypot(1e308,1e308)
say f64_hypot(1e-300,1e-300)
say f64_exp(-1000.0)
""", "3")
        self.assertEqual(p.returncode,0,p.stderr)
        v=list(map(float,p.stdout.splitlines()))
        self.assertEqual(v[:3],[-2.0**-104,0.0,1e308])
        self.assertTrue(math.isclose(v[3],math.hypot(1e308,1e308),rel_tol=4e-15))
        self.assertTrue(math.isclose(v[4],math.hypot(1e-300,1e-300),rel_tol=4e-15))
        self.assertEqual(v[5],0.0)

    def test_domain_and_overflow_traps(self):
        cases = [
            ("f64_sqrt(-1.0)", "f64_sqrt domain"),
            ("f64_log(-0.0)", "f64_log domain"),
            ("f64_log10(-1.0)", "f64_log10 domain"),
            ("f64_asin(1.0000000000000002)", "f64_asin domain"),
            ("f64_acos(-1.0000000000000002)", "f64_acos domain"),
            ("f64_pow(-2.0,0.5)", "f64_pow domain"),
            ("f64_pow(-0.0,-1.0)", "f64_pow domain"),
            ("f64_clamp(1.0,2.0,1.0)", "f64_clamp domain"),
            ("f64_exp(1000.0)", "non-finite floating-point result"),
            ("f64_pow(1e308,2.0)", "non-finite floating-point result"),
            ("f64_hypot(1.7e308,1.7e308)", "non-finite floating-point result"),
            ("f64_fma(1e308,2.0,1e308)", "non-finite floating-point result"),
        ]
        for expression, diagnostic in cases:
            with self.subTest(expression=expression):
                p = self.execute("say "+expression+"\n","3")
                self.assertEqual(p.returncode,1)
                self.assertEqual(p.stdout,"")
                self.assertIn(diagnostic,p.stderr)

    def test_differential_transcendentals(self):
        rng=random.Random(2701)
        calls=[]
        for _ in range(18):
            x=rng.uniform(-0.95,0.95); y=rng.uniform(0.01,8.0)
            for name, f, a in (
                ("sqrt",math.sqrt,(y,)), ("sin",math.sin,(x,)),
                ("cos",math.cos,(x,)), ("tan",math.tan,(x,)),
                ("asin",math.asin,(x,)), ("acos",math.acos,(x,)),
                ("atan",math.atan,(x,)), ("atan2",math.atan2,(x,y)),
                ("exp",math.exp,(x,)), ("log",math.log,(y,)),
                ("log10",math.log10,(y,)), ("pow",math.pow,(y,x)),
                ("hypot",math.hypot,(x,y)),
                ("min",min,(x,y)), ("max",max,(x,y)),
            ):
                calls.append(("say f64_"+name+"("+",".join(repr(v) for v in a)+")", f(*a)))
        p=self.execute("\n".join(s for s,_ in calls)+"\n","3")
        self.assertEqual(p.returncode,0,p.stderr)
        values=list(map(float,p.stdout.splitlines()))
        self.assertEqual(len(values),len(calls))
        for got,(call,expected) in zip(values,calls):
            self.assertTrue(math.isclose(got,expected,rel_tol=8e-14,abs_tol=1e-15),(call,got,expected))

    def test_module_generic_contract_and_parallel(self):
        src="""import "geometry.rvt" as g
fn magnitude[T](x:T):T = f64_abs(x)
fn worker(x:i64):i64
    return i64(f64_sqrt(f64(x)))
end
fn length(x:f64,y:f64):f64
    ensures result>=0.0
    ensures result==f64_hypot(old(x),old(y))
    return g.norm(x,y)
end
say magnitude[f64](-2.5)
say length(3.0,4.0)
let pair=parallel_pair(worker,81,worker,100)
say pair[0]
say pair[1]
say false and (f64_sqrt(-1.0)>0.0)
"""
        p=self.execute(src,module="fn norm(x:f64,y:f64):f64 = f64_hypot(x,y)\n")
        self.assertEqual(p.returncode,0,p.stderr)
        self.assertEqual(p.stdout.splitlines(),["2.5","5","9","10","false"])

    def test_abi_domain_errors_preserve_out_and_recover(self):
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/("math"+library_suffix())
            build_library("fn root(x:f64):f64 = f64_sqrt(x)\nfn power(x:f64,y:f64):f64 = f64_pow(x,y)\n",
                          path, ["root","power"], compiler=CC, opt_level="0")
            script="""
import ctypes as c,sys
lib=c.CDLL(sys.argv[1]); root=lib.rivet_root; power=lib.rivet_power
root.argtypes=[c.c_double,c.POINTER(c.c_double)]
power.argtypes=[c.c_double,c.c_double,c.POINTER(c.c_double)]
root.restype=power.restype=c.c_int32
out=c.c_double(7)
for x in (float('nan'),float('inf'),-float('inf')):
    assert root(x,c.byref(out))==1 and out.value==7
assert root(-1,c.byref(out))==2 and out.value==7
assert power(1e308,2,c.byref(out))==2 and out.value==7
assert power(-2,0.5,c.byref(out))==2 and out.value==7
assert root(81,c.byref(out))==0 and out.value==9
assert power(-2,3,c.byref(out))==0 and out.value==-8
"""
            p=subprocess.run([sys.executable,"-c",script,str(path)],capture_output=True,timeout=15)
            self.assertEqual(p.returncode,0,p.stderr)

if __name__=="__main__":
    unittest.main()

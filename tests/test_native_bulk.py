"""Checked bulk operations retain exact range, loan, and arithmetic semantics."""
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
from rivet.errors import RivetError
from rivet.native import emit_c, build_native

CC = next((x for x in ("clang","gcc","cc") if shutil.which(x)),None)
V = "let values:Vec[u32]=vec()\npush(&mut values,u32(1))\n"

class BulkTypeTests(unittest.TestCase):
    def test_invalid_types_aliases_contracts(self):
        invalid = [
            V+"sum_range(&mut values,0,1)\n",
            V+"sum_range(&values,0,clear(&mut values))\n",
            V+"fill_range(&values,0,1,u32(1))\n",
            V+"fill_range(&mut values,0,1,1)\n",
            V+"copy_range(&mut values,0,&values,0,1)\n",
            V+"let dst:Vec[i64]=vec()\ncopy_range(&mut dst,0,&values,0,1)\n",
            "let flags:Vec[bool]=vec()\nsum_range(&flags,0,0)\n",
            "let b=buffer(2)\nfill_range(&mut b,0,1,u8(1))\n",
            "fn bad(v:&Vec[u32]):i64=fill_range(&mut v,0,1,u32(1))\n",
            "fn bad(v:&mut Vec[u32]):i64\nrequires fill_range(&mut v,0,1,u32(1))>0\nreturn 0\nend\n",
        ]
        for src in invalid:
            with self.subTest(src=src),self.assertRaises(RivetError):
                emit_c(src)

    def test_wide_narrow_guards(self):
        c=emit_c("let a=u32(3)\nlet b=u32(4)\nsay a+b\nsay a-b\nsay a*b\n")
        generated=c.split("int main(",1)[1]
        self.assertIn("rv_mul(",generated)
        self.assertNotIn("rv_add(",generated)
        self.assertNotIn("rv_sub(",generated)
        c=emit_c("let a=i32(-1)\nlet b=i32(4)\nsay a*b\n")
        self.assertNotIn("rv_mul(",c.split("int main(",1)[1])

@unittest.skipUnless(CC,"installed C compiler required")
class BulkExecutionTests(unittest.TestCase):
    def execute(self, source, root, name="test"):
        path=root/(name+(".exe" if os.name=="nt" else ""))
        build_native(source,path,compiler=CC)
        return subprocess.run([str(path)],capture_output=True,timeout=15)

    def test_bulk_demo(self):
        with tempfile.TemporaryDirectory() as t:
            p=self.execute(Path("examples/systems/bulk_vectors.rvt").read_text(),Path(t))
            self.assertEqual(p.returncode,0,p.stderr)
            self.assertEqual(p.stdout.splitlines(),[b"10",b"3",b"31",b"4",b"27",b"5",b"27"])

    def test_unsigned_signed_bytes_and_empty_sums(self):
        src="""let a:Vec[u32]=vec()
push(&mut a,u32(4294967295))
push(&mut a,u32(4294967295))
say sum_range(&a,0,2)
say sum_range(&a,2,2)
let b:Vec[i32]=vec()
push(&mut b,i32(-2147483648))
push(&mut b,i32(-2147483648))
say sum_range(&b,0,2)
let c:Vec[i64]=vec()
push(&mut c,9223372036854775807)
push(&mut c,-9223372036854775808)
say sum_range(&c,0,2)
let d=bytes_from("abc")
say sum_range(&d,0,3)
let e:Vec[i16]=vec()
push(&mut e,i16(-32768))
push(&mut e,i16(32767))
say sum_range(&e,0,2)
let f:Vec[u16]=vec()
push(&mut f,u16(65535))
say sum_range(&f,0,1)
"""
        with tempfile.TemporaryDirectory() as t:
            p=self.execute(src,Path(t))
            self.assertEqual(p.returncode,0,p.stderr)
            self.assertEqual(p.stdout.splitlines(),[b"8589934590",b"0",b"-4294967296",b"-1",b"294",b"-1",b"65535"])

    def test_nominal_fill_and_overlap_both_directions(self):
        s="""struct Pair
field x:i64
field y:i64
end
let a:Vec[Pair]=vec()
for i in 0..5
push(&mut a,Pair(i,i+100))
end
copy_within(&mut a,1,0,4)
copy_within(&mut a,0,1,5)
fill_range(&mut a,3,5,Pair(9,9))
for i in 0..5
let item=a[i]
say item.x
end
"""
        with tempfile.TemporaryDirectory() as t:
            p=self.execute(s,Path(t))
            self.assertEqual(p.returncode,0,p.stderr)
            self.assertEqual(p.stdout.splitlines(),[b"0",b"1",b"2",b"9",b"9"])

    def test_traps_even_when_final_sum_would_fit(self):
        cases=[
            (V+"say sum_range(&values,0,2)\n",b"slice range"),
            (V+"fill_range(&mut values,-1,0,u32(0))\n",b"slice range"),
            (V+"copy_within(&mut values,1,0,1)\n",b"destination vector range"),
            (V+"copy_within(&mut values,9223372036854775807,0,0)\n",b"destination vector range"),
            ("let v:Vec[i64]=vec()\npush(&mut v,9223372036854775807)\npush(&mut v,1)\npush(&mut v,-1)\nsay sum_range(&v,0,3)\n",b"integer overflow"),
            ("say i32(2147483647)+i32(1)\n",b"i32 overflow"),
            ("say u32(0)-u32(1)\n",b"u32 overflow"),
            ("say u32(4294967295)*u32(4294967295)\n",b"integer overflow"),
        ]
        with tempfile.TemporaryDirectory() as t:
            for i,(src,error) in enumerate(cases):
                with self.subTest(src=src):
                    p=self.execute(src,Path(t),str(i))
                    self.assertEqual(p.returncode,1,p.stderr)
                    self.assertEqual(p.stdout,b"")
                    self.assertIn(error,p.stderr)

    def test_seeded_range_differential(self):
        import random
        randomizer=random.Random(20270101)
        lines=[]
        expected=[]
        for name,typ,lo,hi in (("a","u8",0,255),("b","i16",-32768,32767),
                               ("c","u32",0,4294967295),("d","i64",-100000,100000)):
            values=[randomizer.randint(lo,hi) for _ in range(35)]
            lines.append(f"let {name}:Vec[{typ}]=vec()")
            for value in values:
                expr=str(value) if typ=="i64" else f"{typ}({value})"
                lines.append(f"push(&mut {name},{expr})")
            for _ in range(8):
                start=randomizer.randrange(len(values)+1)
                end=randomizer.randrange(start,len(values)+1)
                lines.append(f"say sum_range(&{name},{start},{end})")
                expected.append(str(sum(values[start:end])).encode("ascii"))
        with tempfile.TemporaryDirectory() as t:
            p=self.execute("\n".join(lines)+"\n",Path(t))
            self.assertEqual(p.returncode,0,p.stderr)
            self.assertEqual(p.stdout.splitlines(),expected)

    def test_reference_range_access_generic_functions(self):
        s="""fn fill[T](v:&mut Vec[T],value:T):i64
let n=len(v)
return fill_range(&mut v,0,n,value)
end
fn total(v:&Vec[u32]):i64=sum_range(&v,0,len(v))
let a:Vec[u32]=vec()
push(&mut a,u32(1))
push(&mut a,u32(2))
say fill[u32](&mut a,u32(42))
say total(&a)
"""
        with tempfile.TemporaryDirectory() as t:
            p=self.execute(s,Path(t))
            # Argument evaluation under shared borrow can inspect the same owner.
            self.assertEqual(p.returncode,0,p.stderr)
            self.assertEqual(p.stdout.splitlines(),[b"2",b"84"])

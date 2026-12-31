"""Checked width arithmetic, bounded recursion and isolated OS thread pairs."""
from pathlib import Path
import os
import shutil
import subprocess
import tempfile
import unittest

from rivet.errors import RivetError
from rivet.native import build_native, emit_c

CC=next((c for c in ("clang","gcc","cc") if shutil.which(c)),None)


class ParallelTypes(unittest.TestCase):
    def test_effect_rejections(self):
        cases=[
            "fn f(x:i64):i64\nsay x\nreturn x\nend\nlet q=parallel_pair(f,1,f,2)\n",
            "fn f(x:i64):i64\nlet b=buffer(1)\nreturn len(b)\nend\nlet q=parallel_pair(f,1,f,2)\n",
            "fn f(x:i64):i64\nreturn helper(x)\nend\nfn helper(x:i64):i64\nreturn read_byte()\nend\nlet q=parallel_pair(f,1,f,2)\n",
            "fn f(x:i64):bool\nreturn true\nend\nlet q=parallel_pair(f,1,f,2)\n",
            "fn f(x:i64):i64\nreturn x\nend\nlet q=parallel_pair(f,true,f,2)\n",
            "fn f(x:i64):i64\nlet q=parallel_pair(f,1,f,2)\nreturn q[0]\nend\nlet q=parallel_pair(f,1,f,2)\n",
            "let q=parallel_pair(1,1,2,2)\n",
            "fn h(x:&i64):i64\nreturn x\nend\nfn f(x:i64):i64\nreturn h(&x)\nend\nlet q=parallel_pair(f,1,f,2)\n",
        ]
        for s in cases:
            with self.subTest(s=s),self.assertRaises(RivetError):
                emit_c(s)

    def test_width_type_mismatches(self):
        for s in ["say i32(1)+i64(2)\n","say i16(true)\n","let x:i16=1\n","say idiv(i32(1),u32(2))\n","say u32(1)==i32(1)\n"]:
            with self.subTest(s=s),self.assertRaises(RivetError):
                emit_c(s)


@unittest.skipUnless(CC,"C compiler required")
class ParallelExecution(unittest.TestCase):
    def run_src(self,s,root,**kwargs):
        out=root/("test.exe" if os.name=="nt" else "test")
        build_native(s,out,compiler=CC,**kwargs)
        return subprocess.run([str(out)],capture_output=True,cwd=root,timeout=15)

    def test_native_example(self):
        s=Path("examples/systems/parallel.rvt").read_text(encoding="utf-8")
        with tempfile.TemporaryDirectory() as tmp:
            r=self.run_src(s,Path(tmp))
        self.assertEqual(r.returncode,0,r.stderr)
        self.assertEqual(r.stdout.splitlines(),[b"55",b"210",b"1",b"0",b"-32768",b"4294967294",b"-3"])

    def test_mutual_recursion_with_generic_and_contracts(self):
        s="""fn generic[T](x:T):T
return x
end
fn even(n:i64):bool
requires n>=0
if n==0
return true
end
return odd(n-1)
end
fn odd(n:i64):bool
requires n>=0
if n==0
return false
end
return even(n-1)
end
say generic[bool](even(10))
say odd(10)
"""
        with tempfile.TemporaryDirectory() as tmp:
            r=self.run_src(s,Path(tmp))
        self.assertEqual(r.returncode,0,r.stderr)
        self.assertEqual(r.stdout.splitlines(),[b"true",b"false"])

    def test_recursion_is_bounded_and_repeat_sequential_calls_reset_depth(self):
        s="""fn f(n:i64):i64
if n==0
return 1
end
return f(n-1)
end
for i in 0..100
let n=f(3)
end
say f(64)
"""
        with tempfile.TemporaryDirectory() as tmp:
            r=self.run_src(s,Path(tmp))
        self.assertNotEqual(r.returncode,0)
        self.assertIn(b"call depth limit",r.stderr)

    def test_recursive_owned_transfer(self):
        s="""fn walk(x:bytes,n:i64):bytes
if n==0
return move(x)
else
x[0]=x[0]+u8(1)
return walk(move(x),n-1)
end
end
let b=buffer(1)
let c=walk(move(b),10)
say c[0]
"""
        with tempfile.TemporaryDirectory() as tmp:
            r=self.run_src(s,Path(tmp))
        self.assertEqual(r.returncode,0,r.stderr)
        self.assertEqual(r.stdout.splitlines(),[b"10"])

    def test_widths_arrays_generics_and_overflow(self):
        s="""fn id[T](x:T):T
return x
end
let a:[u16;2]=[u16(1),u16(65535)]
say a[1]
say id[i16](i16(-32768))
say i32(-2147483648)
say u32(4294967295)
say i64(u32(4294967295))
"""
        with tempfile.TemporaryDirectory() as tmp:
            r=self.run_src(s,Path(tmp))
        self.assertEqual(r.returncode,0,r.stderr)
        self.assertEqual(r.stdout.splitlines(),[b"65535",b"-32768",b"-2147483648",b"4294967295",b"4294967295"])
        for broken in ["say i16(32768)\n","say u16(-1)\n","say i32(2147483647)+i32(1)\n","say u32(4294967295)*u32(4294967295)\n","say idiv(i32(-2147483648),i32(-1))\n","say -u32(1)\n"]:
            with self.subTest(broken=broken),tempfile.TemporaryDirectory() as tmp:
                r=self.run_src(broken,Path(tmp))
                self.assertNotEqual(r.returncode,0)
                self.assertIn(b"overflow",r.stderr)

    def test_module_worker_namespaces(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            (root/"work.rvt").write_text("fn task(n:i64):i64\nreturn n+worker_lane()\nend\n",encoding="utf-8")
            src='import "work.rvt" as w\nfrom "work.rvt" import task as run\nlet x=parallel_pair(w.task,3,run,4)\nsay x[0]\nsay x[1]\n'
            r=self.run_src(src,root,filename=str(root/"main.rvt"),module_root=root)
            self.assertEqual(r.returncode,0,r.stderr)
            self.assertEqual(r.stdout.splitlines(),[b"4",b"4"])


if __name__=="__main__":
    unittest.main()

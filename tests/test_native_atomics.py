"""Real sequentially consistent atomic cell operations and joined workers."""
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

from rivet.errors import RivetError
from rivet.native import build_native, emit_c, emit_library

CC=next((c for c in ("clang","gcc","cc") if shutil.which(c)),None)
WORKER="""fn increment(cell:&AtomicI64,n:i64):i64
for i in 0..n
let previous=atomic_add(&cell,1)
end
return worker_lane()
end
"""


class AtomicChecks(unittest.TestCase):
    def test_unique_owner_atomic_access_and_no_storage(self):
        for src in (
            "let h=atomic_i64(0)\nlet copy=h\n",
            "let h=atomic_i64(0)\nlet other=move(h)\nsay atomic_read(&h)\n",
            "let h=atomic_i64(0)\nsay atomic_read(h)\n",
            "let h=atomic_i64(0)\nsay atomic_add(&mut h,1)\n",
            "let h=atomic_i64(0)\nsay atomic_add(&h,true)\n",
            "let v:Vec[AtomicI64]=vec()\n",
            "struct Box\nfield h:AtomicI64\nend\n",
            "enum E\nSome(AtomicI64)\nNone\nend\n",
            "fn f[T:Scalar](x:T):T=x\nlet h=atomic_i64(0)\nlet b=f[AtomicI64](move(h))\n",
            "let h=atomic_i64(0)\nlet alias=h\n",
            "let h=atomic_i64(0)\nsay atomic_exchange(&h,1,2)\n",
        ):
            with self.subTest(src=src),self.assertRaises(RivetError):
                emit_c(src)

    def test_atomic_worker_static_effect_and_signature_rejections(self):
        for body in (
            "say n\nreturn n",
            "let b=buffer(2)\nreturn n",
            "let h=atomic_i64(1)\nreturn n",
            "return read_byte()",
            "let p=atomic_pair(&cell,work,n,work,n)\nreturn p[0]",
            "let a=parallel_pair(g,n,g,n)\nreturn a[0]",
        ):
            src=f"fn g(x:i64):i64=x\nfn work(cell:&AtomicI64,n:i64):i64\n{body}\nend\nlet h=atomic_i64(0)\nsay atomic_pair(&h,work,1,work,2)[0]\n"
            with self.subTest(body=body),self.assertRaises(RivetError):
                emit_c(src)
        for signature in ("cell:&mut AtomicI64,n:i64","cell:&bytes,n:i64","cell:i64,n:i64","n:i64"):
            with self.subTest(signature=signature),self.assertRaises(RivetError):
                emit_c(f"fn work({signature}):i64=n\nlet h=atomic_i64(0)\nsay atomic_pair(&h,work,1,work,2)[0]\n")
        for src in (
            WORKER+"let h=atomic_i64(0)\nsay atomic_pair(&mut h,increment,1,increment,2)[0]\n",
            WORKER+"let h=atomic_i64(0)\nsay atomic_pair(&h,increment,1,increment,true)[0]\n",
            WORKER+"fn consume(h:AtomicI64):i64=atomic_read(&h)\nlet h=atomic_i64(0)\nsay atomic_pair(&h,increment,1,increment,consume(move(h)))[0]\n",
            "fn r(cell:&AtomicI64):i64=atomic_read(&cell)\nfn f(cell:&AtomicI64,n:i64):i64\nrequires atomic_read(&cell)>0\nreturn r(&cell)\nend\n",
            "fn handler(req:&bytes,reply:&mut bytes):bool\nlet cell=atomic_i64(0)\nreturn true\nend\nlet host=bytes_from(\"127.0.0.1\")\nsay tcp_serve(&host,12345,handler,1,1,1,100)==ServerStatus.Ok\n",
        ):
            with self.subTest(src=src),self.assertRaises(RivetError):
                emit_c(src)
        with self.assertRaises(RivetError):
            emit_library("fn f(x:i64):i64\nlet h=atomic_i64(x)\nreturn atomic_read(&h)\nend\n",["f"])

    def test_non_atomic_legacy_worker_cannot_smuggle_atomic_helper(self):
        source="""fn helper(x:&AtomicI64):i64=atomic_read(&x)
fn worker(x:i64):i64
let h=atomic_i64(x)
return helper(&h)
end
say parallel_pair(worker,1,worker,2)[0]
"""
        with self.assertRaises(RivetError):
            emit_c(source)

@unittest.skipUnless(CC,"C compiler required")
class AtomicExecution(unittest.TestCase):
    def run_source(self,source,expected=None,error=None,level="2",sanitized=False,root=None):
        with tempfile.TemporaryDirectory() as tmp:
            exe=Path(tmp)/("atomic.exe" if os.name=="nt" else "atomic")
            if sanitized:
                c=Path(tmp)/"atomic.c";c.write_text(emit_c(source),encoding="utf-8")
                subprocess.run([CC,"-std=c11","-O"+level,"-DRIVET_TRACK_HEAP","-fsanitize=undefined",
                                "-fno-sanitize-recover=all",str(c),"-o",str(exe),"-pthread"],check=True,timeout=45)
            else:
                build_native(source,exe,compiler=CC,opt_level=level,
                             filename=str(root/"main.rvt") if root else "<native>",module_root=root)
            p=subprocess.run([str(exe)],capture_output=True,timeout=20)
            if error:
                self.assertEqual(p.returncode,1)
                self.assertIn(error,p.stderr)
                self.assertNotIn(b"runtime error:",p.stderr)
            else:
                self.assertEqual((p.returncode,p.stdout.splitlines(),p.stderr),(0,expected,b""))

    def test_sequential_ops_move_ownership_and_cas(self):
        src="""let h=atomic_i64(19)
say atomic_read(&h)
say atomic_add(&h,23)
say atomic_read(&h)
say atomic_compare_exchange(&h,42,7)
say atomic_compare_exchange(&h,42,9)
let other=move(h)
say atomic_exchange(&other,-4)
say atomic_add(&other,-2)
say atomic_read(&other)
"""
        expected=[b"19",b"19",b"42",b"true",b"false",b"7",b"-4",b"-6"]
        self.run_source(src,expected)
        if os.name!="nt" and os.uname().sysname=="Linux":
            self.run_source(src,expected,sanitized=True)

    def test_actual_joined_contention_and_repeated_pairs(self):
        src=WORKER+"""let cell=atomic_i64(0)
for cycle in 0..4
let lanes=atomic_pair(&cell,increment,25000,increment,25000)
say lanes[0]
say lanes[1]
say atomic_read(&cell)
end
"""
        expected=[v for cycle in range(1,5) for v in (b"1",b"0",str(cycle*50000).encode())]
        for level in ("0","2","3"):
            self.run_source(src,expected,level=level)
        if os.name!="nt" and os.uname().sysname=="Linux":
            self.run_source(src,expected,sanitized=True)

    def test_exactly_one_compare_exchange_winner(self):
        src="""fn race(cell:&AtomicI64,n:i64):i64
if atomic_compare_exchange(&cell,0,n)
return 1
end
return 0
end
let cell=atomic_i64(0)
for i in 0..100
let prior=atomic_exchange(&cell,0)
let pair=atomic_pair(&cell,race,1,race,2)
say pair[0]+pair[1]
let value=atomic_read(&cell)
say value==1 or value==2
end
"""
        self.run_source(src,[b"1",b"true"]*100,level="3")

    def test_checked_atomic_overflow_and_boundary(self):
        self.run_source("let h=atomic_i64(-9223372036854775808)\nsay atomic_add(&h,9223372036854775807)\nsay atomic_read(&h)\n",
                        [b"-9223372036854775808",b"-1"])
        for value,delta in (("9223372036854775807","1"),("-9223372036854775808","-1")):
            src=f"let h=atomic_i64({value})\nsay atomic_add(&h,{delta})\n"
            self.run_source(src,error=b"atomic integer overflow")
            if os.name!="nt" and os.uname().sysname=="Linux":
                self.run_source(src,error=b"atomic integer overflow",sanitized=True)
        src=WORKER+"let h=atomic_i64(9223372036854775807)\nsay atomic_pair(&h,increment,1,increment,1)[0]\n"
        self.run_source(src,error=b"atomic integer overflow")

    def test_module_generic_ownership_and_helper_calls(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            (root/"atomic.rvt").write_text("""fn held[T](v:T):T=move(v)
fn helper(cell:&AtomicI64,n:i64):i64=atomic_add(&cell,n)
fn task(cell:&AtomicI64,n:i64):i64
let previous=helper(&cell,n)
return worker_lane()
end
""",encoding="utf-8")
            src="""import "atomic.rvt" as a
let h=atomic_i64(1)
let cell=a.held[AtomicI64](move(h))
let pair=atomic_pair(&cell,a.task,20,a.task,21)
say pair[0]
say pair[1]
say atomic_read(&cell)
"""
            self.run_source(src,[b"1",b"0",b"42"],root=root)

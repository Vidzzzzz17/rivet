"""Ordered native map: actual threads, bounded input loans and pure workers."""
import os
from pathlib import Path
import random
import shutil
import subprocess
import tempfile
import unittest

from rivet.errors import RivetError
from rivet.native import build_native, emit_c, emit_library

CC=next((c for c in ("clang","gcc","cc") if shutil.which(c)),None)
PREFIX="""fn square(x:i64):i64=x*x
let v:Vec[i64]=vec()
let n=push(&mut v,3)
"""

class MapChecks(unittest.TestCase):
    def test_types_and_owned_binding(self):
        for statement in (
            "let out=parallel_map(&mut v,square,2)",
            "let out=parallel_map(v,square,2)",
            "let out=parallel_map(&v,square,true)",
            "let out=parallel_map(&v,missing,2)",
            "let out=parallel_map(&v,square)",
            "say parallel_map(&v,square,2)",
            "let out:Vec[u8]=parallel_map(&v,square,2)",
            "let out=parallel_map(view(&mut v,0,1),square,2)",
            "let other:Vec[u8]=vec()\nlet out=parallel_map(&other,square,2)",
        ):
            with self.subTest(statement=statement),self.assertRaises(RivetError):
                emit_c(PREFIX+statement+"\n")

    def test_transitive_worker_effects_and_signature(self):
        for body in (
            "say x\nreturn x",
            "return worker_lane()",
            "let b=buffer(3)\nreturn x",
            "let c=atomic_i64(x)\nreturn atomic_read(&c)",
            "let p=parallel_pair(square,x,square,x)\nreturn p[0]",
            "let q:Vec[i64]=vec()\nlet r=parallel_map(&q,square,2)\nreturn len(r)",
            "return read_byte()",
        ):
            src=PREFIX.replace("let v:",f"fn helper(x:i64):i64\n{body}\nend\nfn task(x:i64):i64=helper(x)\nlet v:")
            with self.subTest(body=body),self.assertRaises(RivetError):
                emit_c(src+"let out=parallel_map(&v,task,2)\n")
        with self.assertRaises(RivetError):
            emit_c(PREFIX+"fn wrong(x:bool):i64=1\nlet out=parallel_map(&v,wrong,2)\n")
        with self.assertRaises(RivetError):
            emit_library("fn square(x:i64):i64=x*x\nfn f(x:i64):i64\nlet v:Vec[i64]=vec()\nlet out=parallel_map(&v,square,2)\nreturn len(out)\nend\n",["f"])

    def test_later_lane_argument_cannot_mutate_or_move_input(self):
        for arg in ("push(&mut v,4)", "consume(move(v))"):
            with self.subTest(arg=arg),self.assertRaises(RivetError):
                emit_c(PREFIX+"fn consume(v:Vec[i64]):i64=len(v)\n"+f"let out=parallel_map(&v,square,{arg})\n")
        with self.assertRaises(RivetError):
            emit_c(PREFIX+"let s=view(&mut v,0,1)\nlet out=parallel_map(&s,square,push(&mut v,4))\n")

@unittest.skipUnless(CC,"C compiler required")
class MapExecution(unittest.TestCase):
    def run_source(self,src,expected=None,error=None,level="2",sanitize=False,root=None):
        with tempfile.TemporaryDirectory() as d:
            exe=Path(d)/("map.exe" if os.name=="nt" else "map")
            if sanitize:
                c=Path(d)/"map.c";c.write_text(emit_c(src),encoding="utf-8")
                subprocess.run([CC,"-std=c11","-O"+level,"-DRIVET_TRACK_HEAP","-fsanitize=undefined","-fno-sanitize-recover=all",str(c),"-o",str(exe),"-pthread"],check=True,timeout=45)
            else:
                build_native(src,exe,compiler=CC,opt_level=level,filename=str(root/"main.rvt") if root else "<native>",module_root=root)
            result=subprocess.run([str(exe)],capture_output=True,timeout=20)
            if error:
                self.assertEqual(result.returncode,1)
                self.assertIn(error,result.stderr)
                self.assertNotIn(b"runtime error:",result.stderr)
            else:
                self.assertEqual((result.returncode,result.stdout.splitlines(),result.stderr),(0,expected,b""))

    def test_order_against_randomized_oracle_all_lane_counts(self):
        rng=random.Random(1544)
        values=[rng.randint(-1000,1000) for _ in range(113)]
        src="fn square(x:i64):i64=x*x\nlet v:Vec[i64]=vec()\n"+"".join(f"let p{i}=push(&mut v,{n})\n" for i,n in enumerate(values))
        src+="""for lanes in 1..9
let out=parallel_map(&v,square,lanes)
for i in 0..len(out)
say out[i]
end
end
"""
        expected=[str(n*n).encode() for n in values]*8
        for level in ("0","2","3"):
            self.run_source(src,expected,level=level)
        if os.name!="nt" and os.uname().sysname=="Linux":
            self.run_source(src,expected,sanitize=True)

    def test_empty_small_named_and_direct_views(self):
        src=PREFIX+"""let empty:Vec[i64]=vec()
let e=parallel_map(&empty,square,8)
say len(e)
let n2=push(&mut v,7)
let full=parallel_map(&v,square,8)
say full[0]
say full[1]
let part=parallel_map(view(&v,1,2),square,4)
say part[0]
let zero=parallel_map(view(&v,2,2),square,3)
say len(zero)
let s=view(&mut v,0,2)
let output=parallel_map(&s,square,2)
say output[1]
s[0]=6
say s[0]
"""
        self.run_source(src,[b"0",b"9",b"49",b"49",b"0",b"49",b"6"])
        if os.name!="nt" and os.uname().sysname=="Linux":
            self.run_source(src,[b"0",b"9",b"49",b"49",b"0",b"49",b"6"],sanitize=True)

    def test_invalid_lane_counts_even_empty_and_checked_worker_failure(self):
        for lanes in (-1,0,9,9223372036854775807):
            self.run_source("fn f(x:i64):i64=x\nlet v:Vec[i64]=vec()\n"+f"let out=parallel_map(&v,f,{lanes})\n",error=b"lanes must be 1..8")
        self.run_source(PREFIX+"let n2=push(&mut v,9223372036854775807)\nlet out=parallel_map(&v,square,2)\n",error=b"integer overflow")

    def test_owned_return_releases_input_loan(self):
        src="""fn square(x:i64):i64=x*x
fn mapped(v:&Vec[i64]):Vec[i64]=parallel_map(&v,square,4)
let v:Vec[i64]=vec()
let n=push(&mut v,8)
let out=mapped(&v)
let later=push(&mut v,9)
say out[0]
say v[1]
"""
        self.run_source(src,[b"64",b"9"])

    def test_internal_and_qualified_module_callbacks(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)
            (root/"worker.rvt").write_text("""fn square(x:i64):i64=x*x
fn mapped(v:&Vec[i64]):Vec[i64]=parallel_map(&v,square,2)
fn tick(cell:&AtomicI64,n:i64):i64=atomic_add(&cell,n)
fn atomic_sum(n:i64):i64
let cell=atomic_i64(0)
let pair=atomic_pair(&cell,tick,n,tick,n)
return atomic_read(&cell)
end
""",encoding="utf-8")
            src="""import "worker.rvt" as w
let v:Vec[i64]=vec()
let n=push(&mut v,9)
let a=w.mapped(&v)
let b=parallel_map(&v,w.square,2)
say a[0]
say b[0]
say w.atomic_sum(21)
"""
            self.run_source(src,[b"81",b"81",b"42"],root=root)

    def test_runtime_chunks_really_use_distinct_threads(self):
        # Compiler forbids lane-sensitive Rivet map callbacks. This C-only
        # test inspects the actual runtime partition/worker lane directly.
        source=emit_c(PREFIX+"let out=parallel_map(&v,square,2)\n")
        marker="int main("
        self.assertIn(marker,source)
        source=source.replace(marker,"int rivet_original_main(",1)
        source+="""\nstatic rv_atomic_handle barrier;
static _Thread_local bool arrived;
static int64_t observer(int64_t x) {
    if (!arrived) {
        arrived=true;
        (void)rv_atomic_add(&barrier,1,1);
        while (rv_atomic_read(&barrier,1)!=8) {}
    }
    return x*10+rv_lane;
}
int main(void) {
    int64_t input[17]={0};
    for (int i=0;i<17;i++) input[i]=i;
    barrier=rv_atomic_new(0,1);
    rv_buffer out=rv_parallel_map(input,17,observer,8,1);
    rv_atomic_drop(&barrier);
    int64_t *v=(int64_t *)out.data;
    for (int i=0;i<17;i++) printf("%lld\\n",(long long)v[i]);
    rv_drop(&out);
    rv_heap_check();
    return 0;
}\n"""
        with tempfile.TemporaryDirectory() as d:
            p=Path(d);c=p/"test.c";exe=p/("test.exe" if os.name=="nt" else "test")
            c.write_text(source,encoding="utf-8")
            cmd=[CC,"-std=c11","-O2","-DRIVET_TRACK_HEAP",str(c),"-o",str(exe)]
            if os.name!="nt":cmd.append("-pthread")
            subprocess.run(cmd,check=True,timeout=45)
            result=subprocess.run([str(exe)],capture_output=True,check=True,timeout=20)
            lanes=[0]*3+[i for i in range(1,8) for _ in range(2)]
            self.assertEqual(result.stdout.splitlines(),[str(i*10+l).encode() for i,l in enumerate(lanes)])

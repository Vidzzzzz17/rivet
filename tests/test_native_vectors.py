"""Native growable owned vectors: value types, lifetime, and checked operations."""
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

from rivet.errors import RivetError
from rivet.native import emit_c, emit_library, build_native

CC = next((x for x in ("clang", "gcc", "cc") if shutil.which(x)), None)
V = "let values:Vec[i64]=vec()\n"
CONSUME = "fn consume(x:Vec[i64]):i64= len(x)\n"


class VectorCheckTests(unittest.TestCase):
    def test_type_and_ownership_errors(self):
        invalid = [
            "let a=vec()\n",
            "let a:Vec[i64]=vec(1)\n",
            "let a:Vec[bytes]=vec()\n",
            "let a:Vec[Vec[i64]]=vec()\n",
            "let a:Vec[i64,bool]=vec()\n",
            "let a:Vec[Unknown]=vec()\n",
            V+"push(&mut values,true)\n",
            V+"push(&values,1)\n",
            V+"capacity(&mut values)\n",
            V+"let duplicate=values\n",
            V+"let duplicate:Vec[bool]=move(values)\n",
            V+"let b:bytes=move(values)\n",
            V+"resize(&mut values,1)\n",
            V+"let b=move(values)\nsay len(values)\n",
            V+"values=vec()\n",
            V+"if true\nlet b=move(values)\nend\nsay len(values)\n",
            V+"for i in 0..2\nlet b=move(values)\nend\n",
            CONSUME+V+"say consume(values)\n",
            CONSUME+V+"say push(&mut values,consume(move(values)))\n",
            CONSUME+V+"say values[consume(move(values))]\n",
            "fn bad(x:&Vec[i64]):i64=pop(&mut x)\n",
            "fn bad(x:&Vec[i64]):i64\nx[0]=1\nreturn 0\nend\n",
            "fn bad(x:&mut Vec[i64]):Vec[i64]=move(x)\n",
            "fn double(x:&mut Vec[i64],y:&Vec[i64]):i64=len(y)\n"+V+"say double(&mut values,&values)\n",
            "struct Bad\nfield values:Vec[i64]\nend\n",
            "enum Bad\nSome(Vec[i64])\nend\n",
            "struct Bad[T]\nfield values:Vec[T]\nend\n",
            "fn make():Vec[i64]\nreturn buffer(1)\nend\n",
            "fn make():Vec[i64]\nreturn vec()\nend\nmake()\n",
        ]
        for source in invalid:
            with self.subTest(source=source), self.assertRaises(RivetError):
                emit_c(source)

    def test_parallel_and_library_effect_guards(self):
        source = "fn f(x:i64):i64\nlet a:Vec[i64]=vec()\npush(&mut a,x)\nreturn len(a)\nend\n"
        with self.assertRaises(RivetError):
            emit_library(source, ["f"])
        with self.assertRaises(RivetError):
            emit_c(source+"let v=parallel_pair(f,1,f,2)\n")
        with self.assertRaises(RivetError):
            emit_c("fn f(a:&mut Vec[i64]):i64\nrequires push(&mut a,1)>0\nreturn 1\nend\n")


@unittest.skipUnless(CC, "installed C compiler required")
class VectorExecutionTests(unittest.TestCase):
    def run_source(self, source, root, name="test", **kwargs):
        exe = root/(name+(".exe" if os.name=="nt" else ""))
        build_native(source, exe, compiler=CC, **kwargs)
        return subprocess.run([str(exe)], capture_output=True, timeout=15)

    def test_growth_move_and_collection_demo(self):
        source = Path("examples/systems/vectors.rvt").read_text(encoding="utf-8")
        with tempfile.TemporaryDirectory() as tmp:
            result = self.run_source(source, Path(tmp))
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(result.stdout.replace(b"\r\n",b"\n"), b"100\n42\n43\n4951\n7\n0\n4\n")

    def test_copyable_generic_records_and_enum_values(self):
        source = """struct Box[T]
field value:T
end
enum Choice[T]
Some(T)
None
end
fn empty[T]():Vec[T]=vec()
let values=empty[Box[i64]]()
let first=Box[i64](42)
push(&mut values,first)
first.value=7
let fetched=values[0]
say fetched.value
let options:Vec[Choice[bool]]=vec()
push(&mut options,Choice[bool].Some(true))
match pop(&mut options)
case Choice[bool].Some(x)
say x
case Choice[bool].None
say false
end
let strings:Vec[str]=vec()
push(&mut strings,"café")
say pop(&mut strings)
"""
        with tempfile.TemporaryDirectory() as tmp:
            result=self.run_source(source,Path(tmp))
            self.assertEqual(result.returncode,0,result.stderr)
            self.assertEqual(result.stdout,"42\ntrue\ncafé\n".encode())

    def test_reserve_clear_and_growth_limit(self):
        source = V + """say capacity(&values)
reserve(&mut values,10000)
say capacity(&values)>=10000
for i in 0..10000
push(&mut values,i)
end
say values[9999]
say clear(&mut values)
say capacity(&values)>=10000
push(&mut values,42)
say values[0]
let growth:Vec[i64]=vec()
for i in 0..4097
push(&mut growth,i)
end
say len(growth)
say capacity(&growth)>=4097
say pop(&mut growth)
say growth[0]
"""
        with tempfile.TemporaryDirectory() as tmp:
            r=self.run_source(source,Path(tmp))
            self.assertEqual(r.returncode,0,r.stderr)
            self.assertEqual(r.stdout.replace(b"\r\n",b"\n"),b"0\ntrue\n9999\n0\ntrue\n42\n4097\ntrue\n4096\n0\n")

    def test_checked_traps_and_index_revalidation(self):
        cases=[
            (V+"say values[0]\n",b"index out of bounds"),
            (V+"say pop(&mut values)\n",b"pop from empty vector"),
            (V+"reserve(&mut values,2097153)\n",b"vector capacity out of range"),
            (V+"reserve(&mut values,-1)\n",b"vector capacity out of range"),
            (V+"push(&mut values,1)\nvalues[0]=clear(&mut values)\n",b"index out of bounds"),
            (V+"push(&mut values,1)\nvalues[0]+=clear(&mut values)\n",b"index out of bounds"),
            (V+"push(&mut values,1)\nsay values[-1]\n",b"index out of bounds"),
        ]
        with tempfile.TemporaryDirectory() as tmp:
            for i,(source,error) in enumerate(cases):
                with self.subTest(source=source):
                    r=self.run_source(source,Path(tmp),str(i))
                    self.assertEqual(r.returncode,1,r.stderr)
                    self.assertEqual(r.stdout,b"")
                    self.assertIn(error,r.stderr)

    def test_cleanup_in_loop_branch_and_return(self):
        source="""fn worker(n:i64):i64
let total=0
for i in 0..n
let v:Vec[i64]=vec()
push(&mut v,i)
if i==2
continue
end
if i==4
break
end
total+=v[0]
end
return total
end
say worker(10)
"""
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            c=root/"test.c"
            c.write_text(emit_c(source),encoding="utf-8")
            exe=root/("test.exe" if os.name=="nt" else "test")
            subprocess.run([CC,"-std=c11","-O2","-DRIVET_TRACK_HEAP",str(c),"-o",str(exe)],check=True,timeout=60)
            p=subprocess.run([str(exe)],capture_output=True,timeout=10)
            self.assertEqual(p.returncode,0,p.stderr)
            self.assertEqual(p.stdout.replace(b"\r\n",b"\n"),b"4\n")

    def test_native_module_vector_type_and_scoped_reference(self):
        module="struct Item\nfield value:i64\nend\nfn new():Vec[Item]=vec()\nfn insert(x:&mut Vec[Item],v:i64):i64=push(&mut x,Item(v))\n"
        source='import "module.rvt" as data\nlet items=data.new()\ndata.insert(&mut items,42)\nlet item=pop(&mut items)\nsay item.value\n'
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            (root/"module.rvt").write_text(module,encoding="utf-8")
            entry=root/"main.rvt"
            entry.write_text(source,encoding="utf-8")
            result=self.run_source(source,root,filename=str(entry),module_root=root)
            self.assertEqual(result.returncode,0,result.stderr)
            self.assertEqual(result.stdout.replace(b"\r\n",b"\n"),b"42\n")

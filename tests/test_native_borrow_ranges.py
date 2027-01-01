"""Checked independently positioned dynamic exclusive ranges; no copying."""
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

from rivet.errors import RivetError
from rivet.native import build_native,emit_c,emit_library,build_library,library_suffix

CC=next((c for c in ("clang","gcc","cc") if shutil.which(c)),None)
VEC="let v:Vec[i64]=vec()\npush(&mut v,1)\npush(&mut v,2)\npush(&mut v,3)\n"
RANGES="let a,b=borrow_ranges(&mut v,0,1,2,3)\n"

class RangeChecks(unittest.TestCase):
    def test_parent_loan_and_sibling_conflicts(self):
        for suffix in ("say v[0]","v[0]=7","push(&mut v,5)","let moved=move(v)",
                       "let again=view(&v,0,1)","let x,y=borrow_ranges(&mut v,0,0,1,1)",
                       "let copy=a","a=b","let alias=view(&mut a,0,1)\na[0]=9",
                       "let a,b=borrow_ranges(&mut v,0,1,2,3)"):
            with self.subTest(suffix=suffix),self.assertRaises(RivetError):
                emit_c(VEC+RANGES+suffix+"\n")
        with self.assertRaises(RivetError):
            emit_c("fn f(a:&mut Slice[i64],b:&mut Slice[i64]):i64=0\n"+VEC+RANGES+"say f(&mut a,&mut a)\n")

    def test_invalid_bindings_types_and_escape(self):
        for source in (
            VEC+"let a,a=borrow_ranges(&mut v,0,1,2,3)\n",
            VEC+"let a,b=borrow_ranges(&v,0,1,2,3)\n",
            VEC+"let only=borrow_ranges(&mut v,0,1,2,3)\n",
            VEC+"say borrow_ranges(&mut v,0,1,2,3)\n",
            VEC+"let a,b=borrow_ranges(&mut v,0,1,2)\n",
            VEC+"let a,b=borrow_ranges(&mut v,0,1,2,true)\n",
            VEC+"let a,b=borrow_ranges(&mut v,0,push(&mut v,1),2,3)\n",
            VEC+"let a,b=borrow_ranges(&mut v,0,1,2,len(v))\n",
            "let n=1\nlet a,b=borrow_ranges(&mut n,0,0,0,0)\n",
            "let v:Vec[bytes]=vec()\nlet a,b=borrow_ranges(&mut v,0,0,0,0)\n",
            "fn f(v:&Slice[i64]):i64\nlet a,b=borrow_ranges(&mut v,0,0,0,0)\nreturn 0\nend\n",
            "fn f(v:&mut Slice[i64]):&mut Slice[i64] from v\nlet a,b=borrow_ranges(&mut v,0,0,0,0)\nreturn b\nend\n",
            "fn f(v:&mut Slice[i64]):&mut i64 from v\nlet a,b=borrow_ranges(&mut v,0,1,1,2)\nreturn &mut b[0]\nend\n",
            VEC+"if true\n"+RANGES+"end\nsay a[0]\n",
        ):
            with self.subTest(source=source),self.assertRaises(RivetError):
                emit_c(source)

    def test_compiler_output_editor_and_managed_rejection(self):
        source="let v=[0,1,2,3]\nlet a,b=borrow_ranges(&mut v,0,1,2,4)\nsay len(a)+len(b)\n"
        generated=emit_c(source).split("int main(int argc, char **argv)",1)[1]
        self.assertEqual(generated.count("rv_range("),2)
        self.assertEqual(generated.count("(rv_mut_slice)"),2)
        self.assertNotIn("rv_allocate(",generated)
        self.assertNotIn("memcpy(",generated)
        self.assertIn("overlapping mutable slice ranges",generated)
        from rivet.lsp import analyze
        diagnostics,symbols=analyze(source,"native","file:///ranges.rvt")
        self.assertEqual(diagnostics,[])
        self.assertEqual([s["name"] for s in symbols],["v","a","b"])
        from rivet import run_source
        with self.assertRaises(RivetError):
            run_source(source)

@unittest.skipUnless(CC,"C compiler required")
class RangeExecution(unittest.TestCase):
    def run_source(self,source,expected=None,error=None,level="2",sanitized=False,root=None):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d);exe=p/("ranges.exe" if os.name=="nt" else "ranges")
            filename=str(root/"main.rvt") if root else "<native>"
            if sanitized:
                c=p/"ranges.c";c.write_text(emit_c(source,filename=filename,module_root=root),encoding="utf-8")
                subprocess.run([CC,"-std=c11","-O"+level,"-DRIVET_TRACK_HEAP","-fsanitize=undefined","-fno-sanitize-recover=all",str(c),"-o",str(exe)],check=True,timeout=45)
            else:
                build_native(source,exe,compiler=CC,opt_level=level,filename=filename,module_root=root)
            r=subprocess.run([str(exe)],capture_output=True,timeout=20)
            if error:
                self.assertEqual(r.returncode,1)
                self.assertIn(error,r.stderr)
                self.assertNotIn(b"runtime error:",r.stderr)
                self.assertEqual(r.stdout,b"")
            else:
                self.assertEqual((r.returncode,r.stdout.splitlines(),r.stderr),(0,expected,b""))

    def test_exhaustive_small_disjoint_ranges_independent_set_oracle(self):
        source="""for n in 0..7
let v:Vec[i64]=vec()
for i in 0..n
push(&mut v,i)
end
for a in 0..(n+1)
for b in a..(n+1)
for c in 0..(n+1)
for d in c..(n+1)
if a==b or c==d or b<=c or d<=a
for i in 0..n
v[i]=i
end
if true
let l,r=borrow_ranges(&mut v,a,b,c,d)
say len(l)
say len(r)
for i in 0..len(l)
l[i]=100+i
end
for i in 0..len(r)
r[i]=200+i
end
end
for i in 0..n
say v[i]
end
end
end
end
end
end
end
"""
        results=[];cases=0
        for n in range(7):
            for a in range(n+1):
                for b in range(a,n+1):
                    for c in range(n+1):
                        for d in range(c,n+1):
                            if set(range(a,b)) & set(range(c,d)):continue
                            values=list(range(n))
                            for i,k in enumerate(range(a,b)):values[k]=100+i
                            for i,k in enumerate(range(c,d)):values[k]=200+i
                            results.extend((b-a,d-c,*values));cases+=1
        self.assertGreater(cases,1000)
        expected=[str(x).encode() for x in results]
        self.run_source(source,expected,level="3")
        if os.name!="nt" and os.uname().sysname=="Linux":
            self.run_source(source,expected,sanitized=True)

    def test_reversed_nested_gaps_and_exact_left_to_right_evaluation(self):
        source="""fn step(n:&mut i64):i64
n+=1
return n
end
fn pair(a:&mut Slice[i64],b:&mut Slice[i64]):i64
a[0]=20
b[0]=22
return a[0]+b[0]
end
let v=[0,1,2,3,4,5,6,7]
let index=-1
if true
let a,b=borrow_ranges(&mut v,step(&mut index),step(&mut index),step(&mut index),step(&mut index))
say index
say pair(&mut a,&mut b)
end
if true
let later,earlier=borrow_ranges(&mut v,5,8,1,4)
let inner0,inner1=borrow_ranges(&mut later,2,3,0,1)
inner0[0]=70
inner1[0]=50
earlier[0]=10
end
for j in 0..8
say v[j]
end
"""
        expected=[b"3",b"42",b"20",b"10",b"22",b"3",b"4",b"50",b"6",b"70"]
        for level in ("0","2","3"):
            self.run_source(source,expected,level=level)
        if os.name!="nt" and os.uname().sysname=="Linux":
            self.run_source(source,expected,sanitized=True)

    def test_invalid_bounds_overlap_and_empty_intervals(self):
        for args in ("-1,1,1,2","0,4,1,2","2,1,0,1","0,1,-1,2","0,1,2,4","0,1,2,1","0,1,3,9223372036854775807"):
            with self.subTest(args=args):
                self.run_source(VEC+f"let a,b=borrow_ranges(&mut v,{args})\nsay 42\n",error=b"slice range out of bounds")
        for args in ("0,2,1,3","1,3,0,2","0,3,1,2","1,2,1,2"):
            with self.subTest(args=args):
                self.run_source(VEC+f"let a,b=borrow_ranges(&mut v,{args})\nsay 42\n",error=b"overlapping mutable slice ranges")
        self.run_source(VEC+"let a,b=borrow_ranges(&mut v,1,1,0,3)\nsay len(a)\nsay len(b)\n",[b"0",b"3"])
        self.run_source(VEC+"let a,b=borrow_ranges(&mut v,0,1,1,1)\nsay b[0]\n",error=b"array index out of bounds")
        self.run_source("let v:Vec[i64]=vec()\nlet a,b=borrow_ranges(&mut v,0,0,0,0)\nsay len(a)+len(b)\n",[b"0"])

    def test_module_generic_projected_and_loop_scope_release(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)
            (root/"ranges.rvt").write_text("""fn edit[T](v:&mut Slice[T],x:T):i64
let l,r=borrow_ranges(&mut v,2,3,0,1)
l[0]=x
r[0]=x
return len(l)+len(r)
end
""",encoding="utf-8")
            src="""import "ranges.rvt" as module
struct Box
field data:bytes
field tag:i64
end
fn read_tag(value:&i64):i64=value
let data=buffer(3)
let box=Box(move(data),7)
say module.edit[u8](view(&mut box.data,0,3),u8(21))
for i in 0..3
let l,r=borrow_ranges(&mut box.data,0,1,2,3)
l[0]=u8(i64(l[0])+1)
say read_tag(&box.tag)
if i==0
continue
end
break
end
say i64(box.data[0])
say i64(box.data[1])
say i64(box.data[2])
"""
            self.run_source(src,[b"2",b"7",b"7",b"23",b"0",b"21"],root=root)

    def test_library_export_valid_ranges_and_recoverable_overlap(self):
        src="""fn change(v:&mut Slice[i64],a:i64,b:i64,c:i64,d:i64):i64
let first,second=borrow_ranges(&mut v,a,b,c,d)
first[0]=20
second[0]=22
return first[0]+second[0]
end
"""
        with tempfile.TemporaryDirectory() as d:
            lib=Path(d)/("ranges"+library_suffix())
            build_library(src,lib,["change"],compiler=CC)
            script=r"""import ctypes as c,sys
lib=c.CDLL(sys.argv[1]);I=c.c_int64;f=lib.rivet_change
f.argtypes=[c.POINTER(I),I,I,I,I,I,c.POINTER(I)];f.restype=c.c_int32
x=(I*5)(0,1,2,3,4);out=I(99)
assert f(x,5,0,3,2,4,c.byref(out))==2 and list(x)==[0,1,2,3,4] and out.value==99
assert f(x,5,4,5,1,2,c.byref(out))==0 and list(x)==[0,22,2,3,20] and out.value==42
"""
            p=subprocess.run([sys.executable,"-c",script,str(lib)],capture_output=True,timeout=15)
            self.assertEqual((p.returncode,p.stderr),(0,b""),p.stderr)

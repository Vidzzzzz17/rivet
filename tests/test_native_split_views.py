"""Checked dynamic disjoint mutable lexical slices (no pointer exposure)."""
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

from rivet.errors import RivetError
from rivet.native import build_native, emit_c

CC=next((c for c in ("clang","gcc","cc") if shutil.which(c)),None)
VECTOR="let v:Vec[i64]=vec()\npush(&mut v,1)\npush(&mut v,2)\n"
SPLIT="let left,right=split_at(&mut v,1)\n"


class SplitChecks(unittest.TestCase):
    def test_conflicts_no_copy_no_escape(self):
        for suffix in (
            "say v[0]\n", "v[0]=9\n", "push(&mut v,9)\n",
            "let moved=move(v)\n", "let again=view(&v,0,1)\n",
            "let x,y=split_at(&mut v,1)\n", "let copy=left\n",
            "left=right\n", "let left,right=split_at(&mut v,1)\n",
            "let alias=view(&mut left,0,1)\nleft[0]=9\n",
        ):
            with self.subTest(suffix=suffix),self.assertRaises(RivetError):
                emit_c(VECTOR+SPLIT+suffix)
        for source in (
            VECTOR+"let left,left=split_at(&mut v,1)\n",
            VECTOR+"let left,right=split_at(&v,1)\n",
            VECTOR+"let left=split_at(&mut v,1)\n",
            VECTOR+"say split_at(&mut v,1)\n",
            VECTOR+"let left,right=view(&mut v,0,1)\n",
            VECTOR+"let left,right=split_at(&mut v,true)\n",
            "let n=1\nlet a,b=split_at(&mut n,0)\n",
            "let v:Vec[bytes]=vec()\nlet a,b=split_at(&mut v,0)\n",
            "fn f(v:&bytes):i64\nlet a,b=split_at(&mut v,0)\nreturn len(a)\nend\n",
            "fn f(v:&Slice[u8]):i64\nlet a,b=split_at(&mut v,0)\nreturn len(a)\nend\n",
            "fn f(v:&mut Slice[u8]):&mut Slice[u8] from v\nlet a,b=split_at(&mut v,0)\nreturn b\nend\n",
            "fn f(v:&mut Slice[u8]):&mut u8 from v\nlet a,b=split_at(&mut v,0)\nreturn &mut b[0]\nend\n",
            "fn f(v:&mut Slice[u8]):&mut Slice[u8] from v\nlet a,b=split_at(&mut v,0)\nreturn view(&mut b,0,1)\nend\n",
            "fn f(v:&mut Vec[i64]):i64\npush(&mut v,3)\nreturn 1\nend\n"+VECTOR+"let a,b=split_at(&mut v,f(&mut v))\n",
            "fn f(a:&mut Slice[i64],b:&mut Slice[i64]):i64=0\n"+VECTOR+SPLIT+"say f(&mut left,&mut left)\n",
            VECTOR+"if true\n"+SPLIT+"end\nsay left[0]\n",
        ):
            with self.subTest(source=source),self.assertRaises(RivetError):
                emit_c(source)

    def test_module_and_generic_binding_shadow_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            (root/"lib.rvt").write_text("fn f(x:i64):i64=x\n",encoding="utf-8")
            src='import "lib.rvt" as lib\n'+VECTOR+'let lib,right=split_at(&mut v,1)\n'
            with self.assertRaises(RivetError):
                emit_c(src,filename=str(root/"main.rvt"),module_root=root)
        src="""fn g[T](x:&mut Slice[T]):i64
let T,right=split_at(&mut x,0)
return len(right)
end
let v=buffer(1)
say g[u8](view(&mut v,0,1))
"""
        with self.assertRaises(RivetError):
            emit_c(src)

    def test_editor_symbols_and_no_managed_syntax(self):
        src=VECTOR+SPLIT+"say len(left)\n"
        from rivet.lsp import analyze
        diagnostics,symbols=analyze(src,"native","file:///split.rvt")
        self.assertEqual(diagnostics,[])
        self.assertEqual([s["name"] for s in symbols],["v","left","right"])
        from rivet import run_source
        with self.assertRaises(RivetError):
            run_source(src)
        from rivet.formatter import format_source
        self.assertIn("let left,right=split_at",format_source(src))

    def test_emitted_split_neither_allocates_nor_copies(self):
        c=emit_c("let a=[1,2,3,4]\nlet left,right=split_at(&mut a,2)\nsay len(left)+len(right)\n")
        main=c.split("int main(int argc, char **argv)",1)[1]
        self.assertEqual(main.count("rv_range(0,"),1)
        self.assertEqual(main.count("(rv_mut_slice)"),2)
        self.assertNotIn("rv_allocate(",main)
        self.assertNotIn("memcpy(",main)


@unittest.skipUnless(CC,"C compiler required")
class SplitExecution(unittest.TestCase):
    def run_source(self,source,expected=None,error=None,level="2",sanitized=False,root=None):
        with tempfile.TemporaryDirectory() as tmp:
            exe=Path(tmp)/("split.exe" if os.name=="nt" else "split")
            if sanitized:
                c=Path(tmp)/"split.c";c.write_text(emit_c(source),encoding="utf-8")
                subprocess.run([CC,"-std=c11","-O"+level,"-DRIVET_TRACK_HEAP","-fsanitize=undefined",
                                "-fno-sanitize-recover=all",str(c),"-o",str(exe)],check=True,timeout=40)
            else:
                build_native(source,exe,compiler=CC,opt_level=level,
                             filename=str(root/"main.rvt") if root else "<native>",module_root=root)
            p=subprocess.run([str(exe)],capture_output=True,timeout=10)
            if error:
                self.assertEqual(p.returncode,1)
                self.assertIn(error,p.stderr)
                self.assertNotIn(b"runtime error:",p.stderr)
            else:
                self.assertEqual((p.returncode,p.stdout.splitlines(),p.stderr),(0,expected,b""))

    def test_dynamic_partition_nested_two_borrows_and_scope_release(self):
        source="""fn set_pair(a:&mut Slice[i64],b:&mut Slice[i64]):i64
a[0]=12
b[0]=30
return a[0]+b[0]
end
fn once(n:&mut i64):i64
n+=1
return n
end
let a=[0,0,0,0]
let index=1
if true
let left,right=split_at(&mut a,once(&mut index))
say index
say set_pair(&mut left,&mut right)
if true
let inner1,inner2=split_at(&mut left,1)
inner1[0]+=1
inner2[0]=7
right[1]=9
end
say left[0]
say len(right)
end
say a[0]
say a[1]
say a[2]
say a[3]
"""
        expected=[b"2",b"42",b"13",b"2",b"13",b"7",b"30",b"9"]
        for level in ("0","2","3"):
            self.run_source(source,expected,level=level)
        if os.name!="nt" and os.uname().sysname=="Linux":
            self.run_source(source,expected,sanitized=True)

    def test_empty_boundary_and_checked_traps(self):
        src="""let v:Vec[i64]=vec()
if true
let a,b=split_at(&mut v,0)
say len(a)
say len(b)
end
push(&mut v,5)
if true
let a,b=split_at(&mut v,0)
say len(a)
say b[0]
end
if true
let a,b=split_at(&mut v,1)
say a[0]
say len(b)
end
"""
        self.run_source(src,[b"0",b"0",b"0",b"5",b"5",b"0"])
        for k in ("-1","3","9223372036854775807"):
            self.run_source(VECTOR+f"let a,b=split_at(&mut v,{k})\nsay len(a)\n",error=b"slice range out of bounds")
        self.run_source(VECTOR+"let a,b=split_at(&mut v,0)\nsay a[0]\n",error=b"array index out of bounds")

    def test_vector_loop_break_continue_and_return(self):
        source="""fn edit(v:&mut Vec[i64]):i64
let a,b=split_at(&mut v,1)
a[0]=2
b[0]=40
return a[0]+b[0]
end
"""+VECTOR+"""say edit(&mut v)
for i in 0..3
let a,b=split_at(&mut v,1)
a[0]+=1
if i==0
continue
end
if i==1
break
end
end
push(&mut v,9)
say v[0]
say len(v)
"""
        self.run_source(source,[b"42",b"4",b"3"])

    def test_all_small_dynamic_partitions_against_independent_oracle(self):
        source="""for n in 0..25
let v:Vec[i64]=vec()
for j in 0..n
push(&mut v,0)
end
for midpoint in 0..(n+1)
if true
let l,r=split_at(&mut v,midpoint)
for i in 0..len(l)
l[i]=i+1
end
for i in 0..len(r)
r[i]=100+i
end
end
for j in 0..n
say v[j]
end
end
end
"""
        expected=[str(v).encode() for n in range(25) for m in range(n+1)
                  for v in list(range(1,m+1))+list(range(100,100+n-m))]
        self.run_source(source,expected,level="3")
        if os.name!="nt" and os.uname().sysname=="Linux":
            self.run_source(source,expected,sanitized=True)

    def test_module_generic_and_projected_byte_storage(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            (root/"split.rvt").write_text("""fn change[T](data:&mut Slice[T],value:T):i64
let a,b=split_at(&mut data,1)
a[0]=value
b[0]=value
return len(a)+len(b)
end
""",encoding="utf-8")
            source="""import "split.rvt" as s
struct Box
field data:bytes
field other:i64
end
let buf=buffer(2)
let box=Box(move(buf),7)
say s.change[u8](view(&mut box.data,0,2),u8(21))
if true
let left,right=split_at(&mut box.data,1)
say i64(left[0])+i64(right[0])
end
say box.other
"""
            self.run_source(source,[b"2",b"42",b"7"],root=root)

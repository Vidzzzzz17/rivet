"""Explicit native return-source relationships and loan lifetime precision."""
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

from rivet.errors import RivetError
from rivet.native import build_native, emit_c, emit_library
from rivet.formatter import format_source

CC=next((c for c in ("clang","gcc","cc") if shutil.which(c)),None)
CHOOSE="""fn choose(a:&Slice[i64], b:&Slice[i64]):&Slice[i64] from b
    return b
end
"""
MUT="""fn choose(a:&mut Slice[i64], b:&mut Slice[i64]):&mut Slice[i64] from b
    a[0]+=1
    let count=len(b)
    return view(&mut b,0,count)
end
"""
DIRECT="""fn head(v:&mut Vec[i64], scratch:&mut bytes):&mut Slice[i64] from v
    resize(&mut scratch,1)
    scratch[0]=u8(7)
    let count=len(v)
    return view(&mut v,0,count)
end
"""
VEC="""let v:Vec[i64]=vec()
push(&mut v,21)
let scratch=buffer(0)
"""

class LifetimeTypes(unittest.TestCase):
    def rejects(self, cases):
        for src in cases:
            with self.subTest(src=src),self.assertRaises(RivetError):
                emit_c(src)

    def test_signature_requires_explicit_borrow_and_correct_source(self):
        self.rejects([
            "fn bad(a:&Slice[i64],b:&Slice[i64]):&Slice[i64]\nreturn a\nend\n",
            "fn bad(a:&Slice[i64]):&Slice[i64] from missing\nreturn a\nend\n",
            "fn bad(a:&Slice[i64],b:i64):&Slice[i64] from b\nreturn a\nend\n",
            "fn bad(a:&Slice[i64]):&mut Slice[i64] from a\nreturn view(&mut a,0,0)\nend\n",
            "fn bad(a:&Slice[i64]):&Slice[u8] from a\nreturn a\nend\n",
            "fn bad(a:&i64):&Slice[i64] from a\nlet b=[1]\nreturn view(&b,0,1)\nend\n",
            "fn bad(a:&bytes):i64 from a = 1\n",
            "fn bad[T](a:&Slice[T],b:T):&Slice[T] from b\nreturn a\nend\n",
            "fn bad[T](a:&Slice[T]):T from a = a[0]\n",
            "fn bad(a:&bytes):&i64 from a\nreturn a[0]\nend\n",
        ])

    def test_reject_wrong_origin_all_return_paths(self):
        self.rejects([
            "fn bad(a:&Slice[i64],b:&Slice[i64]):&Slice[i64] from a\nreturn b\nend\n",
            "fn bad(a:&bytes,b:&bytes):&Slice[u8] from a\nreturn view(&b,0,len(b))\nend\n",
            "fn bad(a:&bytes):&Slice[u8] from a\nlet local=buffer(2)\nreturn view(&local,0,1)\nend\n",
            CHOOSE+"fn bad(a:&Slice[i64],b:&Slice[i64]):&Slice[i64] from a\nreturn choose(&a,&b)\nend\n",
            "fn bad(a:&Slice[i64],b:&Slice[i64],flag:bool):&Slice[i64] from a\nif flag\nreturn a\nelse\nlet part=view(&b,0,len(b))\nreturn part\nend\nend\n",
            "fn bad(a:&bytes,b:bytes):&Slice[u8] from a\nreturn view(&b,0,len(b))\nend\n",
            "fn wrong[T](a:&Slice[T],b:&Slice[T]):&Slice[T] from a\nreturn b\nend\nlet a=[1]\nlet b=[2]\nlet r=wrong[i64](view(&a,0,1),view(&b,0,1))\n",
        ])

    def test_source_loan_retained_non_source_released(self):
        start=DIRECT+VEC+"let r=head(&mut v,&mut scratch)\n"
        self.rejects([start+suffix for suffix in (
            "say v[0]\n","push(&mut v,1)\n","let x=move(v)\n",
            "let s=view(&v,0,1)\n","v[0]=2\n",
        )])
        emit_c(start+"resize(&mut scratch,2)\nlet owner=move(scratch)\nr[0]=42\nsay r[0]\n")
        shared="""fn shared(v:&mut Vec[i64], scratch:&mut bytes):&Slice[i64] from v
    return view(&v,0,len(v))
end
"""+VEC+"let r=shared(&mut v,&mut scratch)\n"
        self.rejects([shared+"say v[0]\n",shared+"push(&mut v,1)\n"])
        emit_c(shared+"resize(&mut scratch,2)\nsay r[0]\n")

    def test_conflicts_rejected_even_for_non_source_arguments(self):
        self.rejects([
            MUT+"let data=[1,2]\nlet r=choose(view(&mut data,0,1),view(&mut data,1,2))\n",
            """fn head(v:&mut Vec[i64],other:&Vec[i64]):&mut Slice[i64] from v
           let count=len(v)
           return view(&mut v,0,count)
end
let v:Vec[i64]=vec()
let part=head(&mut v,&v)
""",
            "fn head(v:&Vec[i64],other:&mut Vec[i64]):&Slice[i64] from v = view(&v,0,len(v))\nlet v:Vec[i64]=vec()\nlet part=head(&v,&mut v)\n",
            CHOOSE+"let a=[1,2]\nlet part=choose(view(&a,0,1),view(&a,1,2))\na[1]=3\n",
        ])

    def test_projected_root_and_non_source_mutation(self):
        src="""struct Outer
    field values:Vec[i64]
    field other:bytes
end
fn head(x:&mut Outer, count:i64):&mut Slice[i64] from x
    return view(&mut x.values,0,count)
end
let v:Vec[i64]=vec()
push(&mut v,9)
let b=buffer(1)
let root=Outer(move(v),move(b))
let r=head(&mut root,1)
"""
        self.rejects([src+"root.other[0]=u8(1)\n",src+"say root.values[0]\n",src+"let out=move(root)\n"])

    def test_no_c_abi_slice_export_no_managed_annotation(self):
        with self.assertRaises(RivetError):emit_library(CHOOSE,["choose"])
        self.rejects([CHOOSE+"let a=[1]\nlet b=[2]\nsay choose(view(&a,0,1),view(&b,0,1))\n"])
        # Expression-body formatting must not leave the next statement nested.
        src="fn h(a:&bytes):&Slice[u8] from a = view(&a,0,len(a))\nlet x=buffer(0)\nlet y=h(&x)\nsay len(y)\n"
        self.assertEqual(format_source(src),src)
        emit_c(src)

@unittest.skipUnless(CC,"C compiler required")
class LifetimeExecution(unittest.TestCase):
    def run_native(self, source, expected, module=None):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);binary=root/("program.exe" if os.name=="nt" else "program")
            opts={}
            if module is not None:
                (root/"windows.rvt").write_text(module,encoding="utf-8")
                path=root/"main.rvt";path.write_text(source,encoding="utf-8")
                opts={"filename":str(path),"module_root":root}
            build_native(source,binary,compiler=CC,**opts)
            p=subprocess.run([str(binary)],capture_output=True,text=True,timeout=10)
            self.assertEqual(p.returncode,0,p.stderr)
            self.assertEqual(p.stdout.splitlines(),expected)

    def test_demo(self):
        self.run_native(Path("examples/systems/explicit_lifetimes.rvt").read_text(encoding="utf-8"),["20","42","42","2"])

    def test_non_source_exclusive_loan_released_at_return(self):
        self.run_native(MUT+"""let a=[10,20]
let b=[30,40]
if true
    let part=choose(view(&mut a,0,2),view(&mut b,0,2))
    a[1]=42
    part[1]=99
    say a[0]
    say a[1]
    say part[1]
end
say b[1]
""",["11","42","99","99"])

    def test_same_root_shared_loan_count_preserved(self):
        self.run_native(CHOOSE+"""let data=[1,2]
if true
    let part=choose(view(&data,0,1),view(&data,1,2))
    let again=choose(view(&data,0,1),&part)
    say again[0]
end
data[1]=42
say data[1]
""",["2","42"])

    def test_nested_call_releases_unrelated_before_later_argument(self):
        self.run_native(MUT+"""fn combine(x:&mut Slice[i64],y:&mut Slice[i64]):i64
    x[0]+=y[0]
    return x[0]
end
let a=[1]
let b=[2]
say combine(choose(view(&mut a,0,1),view(&mut b,0,1)),view(&mut a,0,1))
say a[0]
say b[0]
""",["4","2","4"])

    def test_record_projection_and_nested_reference_origin(self):
        self.run_native("""struct Outer
    field values:Vec[i64]
    field other:bytes
end
fn window(x:&mut Outer, count:i64, pad:&mut bytes):&mut Slice[i64] from x
    resize(&mut pad,2)
    return view(&mut x.values,0,count)
end
fn forward(x:&mut Outer, pad:&mut bytes):&mut Slice[i64] from x
    return window(&mut x,1,&mut pad)
end
let v:Vec[i64]=vec()
push(&mut v,10)
let b=buffer(1)
let root=Outer(move(v),move(b))
let pad=buffer(0)
if true
    let part=forward(&mut root,&mut pad)
    resize(&mut pad,4)
    part[0]+=32
    say part[0]
end
root.other[0]=u8(43)
say root.values[0]
say i64(root.other[0])
say len(pad)
""",["42","42","43","4"])

    def test_generic_module_and_shared_return_from_mutable_reference(self):
        self.run_native('import "windows.rvt" as w\n'+"""let a=[10,20]
let spare=buffer(0)
if true
    let part=w.tail[i64](view(&mut a,0,2),&mut spare,1)
    resize(&mut spare,3)
    say part[0]
end
a[0]=42
say a[0]
say len(spare)
""",["20","42","3"],module="""fn tail[T](source:&mut Slice[T], scratch:&mut bytes, start:i64):&Slice[T] from source
    requires start>=0
    ensures len(result)==len(source)-start
    resize(&mut scratch,1)
    return view(&source,start,len(source))
end
""")

    def test_direct_container_bytes_and_empty_slice(self):
        self.run_native("""fn tail(data:&bytes, start:i64):&Slice[u8] from data = view(&data,start,len(data))
let bytes_value=bytes_from("abc")
let last=tail(&bytes_value,2)
say i64(last[0])
let empty=tail(&bytes_value,3)
say len(empty)
""",["99","0"])

    def test_direct_fixed_array_and_copyable_record_projection(self):
        self.run_native("""struct Frame
    field values:[i64;2]
end
fn first(values:&[i64;2], ignored:&i64):&Slice[i64] from values
    return view(&values,0,1)
end
fn projected(frame:&Frame, ignored:&i64):&Slice[i64] from frame
    return view(&frame.values,0,2)
end
let values=[7,8]
let ignored=1
let r=first(&values,&ignored)
ignored=2
say r[0]
let frame=Frame([40,42])
let p=projected(&frame,&ignored)
ignored=3
say p[1]
say ignored
""",["7","42","3"])

    def test_returned_slice_is_descriptor_not_element_copy(self):
        src=DIRECT+VEC+"let part=head(&mut v,&mut scratch)\nsay part[0]\n"
        c=emit_c(src);main=c.split("int main(int argc, char **argv)",1)[1]
        self.assertIn("rv_mut_slice",main)
        self.assertNotIn("memcpy(",main)
        self.run_native(src,["21"])

if __name__=="__main__":unittest.main()

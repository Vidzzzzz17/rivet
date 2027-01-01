"""Borrowed native slice parameters and nested lifetime chains."""
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

from rivet.errors import RivetError
from rivet.native import build_native, emit_c, emit_library

CC = next((x for x in ("clang", "gcc", "cc") if shutil.which(x)), None)
VEC = "let v:Vec[i64]=vec()\npush(&mut v,10)\npush(&mut v,20)\n"
READ = "fn read(s:&Slice[i64]):i64\n return s[0]\nend\n"
WRITE = "fn write(s:&mut Slice[i64]):i64\n s[0]+=1\n return s[0]\nend\n"
PAIR = "fn pair(a:&mut Slice[i64],b:&Slice[i64]):i64\n a[0]+=b[0]\n return a[0]\nend\n"
LATER = "fn with_value(a:&mut Slice[i64],n:i64):i64\n a[0]+=n\n return a[0]\nend\n"


class SliceParameterChecks(unittest.TestCase):
    def reject(self, cases):
        for source in cases:
            with self.subTest(source=source), self.assertRaises(RivetError):
                emit_c(source)

    def test_conflicts_on_temporary_and_named_views(self):
        self.reject([
            PAIR+VEC+"say pair(view(&mut v,0,1),view(&v,1,2))\n",
            "fn mixed(a:&mut bytes,b:&Slice[u8]):i64\n return len(a)+len(b)\nend\n"
            "let a=buffer(2)\nsay mixed(&mut a,view(&a,0,1))\n",
            "fn mixed(a:&Slice[u8],b:&mut bytes):i64\n return len(a)+len(b)\nend\n"
            "let a=buffer(2)\nsay mixed(view(&a,0,1),&mut a)\n",
            PAIR+VEC+"let s=view(&mut v,0,2)\nsay pair(&mut s,&s)\n",
            LATER+VEC+"let s=view(&mut v,0,2)\nsay with_value(&mut s,s[0])\n",
            LATER+VEC+"say with_value(view(&mut v,0,1),v[0])\n",
            LATER+VEC+"say with_value(view(&mut v,0,1),push(&mut v,5))\n",
            WRITE+LATER+VEC+"let s=view(&mut v,0,2)\nsay with_value(&mut s,write(&mut s))\n",
            "fn eat(v:Vec[i64]):i64\n return len(v)\nend\n"+LATER+VEC+
            "say with_value(view(&mut v,0,1),eat(move(v)))\n",
        ])

    def test_immutable_and_type_mismatch(self):
        self.reject([
            WRITE+VEC+"let s=view(&v,0,1)\nsay write(&mut s)\n",
            WRITE+VEC+"say write(view(&v,0,1))\n",
            READ+"let b=buffer(2)\nsay read(view(&b,0,1))\n",
            READ+VEC+"let s=view(&v,0,1)\nsay read(s)\n",
            READ+VEC+"say read(&v)\n",
            "fn bad(s:&Slice[i64]):i64\n s[0]=8\n return s[0]\nend\n",
            "fn bad(s:&Slice[i64]):i64\n let c=view(&mut s,0,1)\n return c[0]\nend\n",
            "fn bad(s:&mut Slice[i64]):i64\n let c=view(&s,0,1)\n s[0]=8\n return c[0]\nend\n",
            "fn bad(s:&mut Slice[i64]):i64\n let c=view(&mut s,0,1)\n return s[0]\nend\n",
            "fn bad(s:&Slice[bytes]):i64\n return len(s)\nend\n",
            "fn bad(s:&Slice[Vec[i64]]):i64\n return len(s)\nend\n",
        ])

    def test_non_escaping_slice_types(self):
        self.reject([
            "fn leak(s:&Slice[i64]):&Slice[i64]\n let local=[1]\n return view(&local,0,1)\nend\n",
            "fn leak(s:&Slice[i64]):Slice[i64]\n return s\nend\n",
            "fn leak(s:&Slice[i64]):i64\n let x=s\n return len(x)\nend\n",
            "fn leak(s:&mut Slice[i64]):i64\n s=s\n return 1\nend\n",
            "fn leak(s:Slice[i64]):i64\n return len(s)\nend\n",
            "struct R\n field v:Slice[i64]\nend\n",
            "let v:Vec[Slice[i64]]=vec()\n",
            "fn bad(s:&Slice[i64]):i64\n ensures old(s)==s\n return 1\nend\n",
            "fn leak[T](s:&Slice[T]):Slice[T]\n return s\nend\n",
        ])
        _,header=emit_library(READ,["read"])
        self.assertIn("const int64_t *a0, int64_t n0",header)
        with self.assertRaises(RivetError):
            emit_library("fn read(s:&Slice[bool]):i64=len(s)\n",["read"])
        with self.assertRaises(RivetError):
            emit_c("fn worker(s:&Slice[i64]):i64\n return len(s)\nend\n"
                   "say parallel_pair(worker,1,worker,1)\n")

    def test_descriptor_no_copy_allocation(self):
        generated=emit_c(READ+"let arr=[5,6]\nsay read(view(&arr,0,1))\n")
        main=generated.split("int main(int argc, char **argv)",1)[1]
        self.assertIn("rv_slice",main)
        self.assertNotIn("rv_allocate(", main)
        self.assertNotIn("memcpy(",main)


@unittest.skipUnless(CC,"C compiler required")
class SliceParameterExecution(unittest.TestCase):
    def run_native(self, source, expected=None, error=None, *, module=None):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            out=root/("slices.exe" if os.name=="nt" else "slices")
            filename="<test>"
            if module is not None:
                (root/"sliceops.rvt").write_text(module,encoding="utf-8")
                filename=str(root/"main.rvt")
                (root/"main.rvt").write_text(source,encoding="utf-8")
            build_native(source,out,compiler=CC,filename=filename,module_root=root if module is not None else None)
            p=subprocess.run([str(out)],capture_output=True,text=True,timeout=10)
            if error is None:
                self.assertEqual(p.returncode,0,p.stderr)
                self.assertEqual(p.stdout.splitlines(),expected)
            else:
                self.assertNotEqual(p.returncode,0)
                self.assertIn(error,p.stderr)

    def test_generic_reborrow_and_subviews(self):
        self.run_native(Path("examples/systems/view_params.rvt").read_text(encoding="utf-8"),
                        ["25","25","10","32","32","4","98"])

    def test_independent_roots_and_lifetime_release(self):
        self.run_native(PAIR+VEC+"""let b=[3,4]
say pair(view(&mut v,0,2),view(&b,0,2))
push(&mut v,30)
let moved=move(v)
say moved[0]
say len(moved)
""",["13","13","3"])

    def test_read_before_mutable_reborrow_and_explicit_order(self):
        self.run_native(READ+"""fn mix(n:i64,s:&mut Slice[i64]):i64
    s[0]+=n
    return s[0]
end
"""+VEC+"""let s=view(&mut v,0,2)
say mix(read(&s),&mut s)
say s[0]
""",["20","20"])

    def test_bounds_and_empty_view(self):
        self.run_native("fn size(s:&Slice[i64]):i64\n return len(s)\nend\n"
                        "let v:Vec[i64]=vec()\nsay size(view(&v,0,0))\n",["0"])
        self.run_native(READ+VEC+"say read(view(&v,0,0))\n",error="array index out of bounds")
        self.run_native(READ+VEC+"say read(view(&v,0,3))\n",error="slice range out of bounds")

    def test_module_linked_slice_parameters(self):
        module="""fn first(s:&Slice[i64]):i64
    requires len(s)>0
    return s[0]
end
"""
        self.run_native('import "sliceops.rvt" as ops\nlet a=[42,9]\nsay ops.first(view(&a,0,2))\n',
                        ["42"],module=module)

    def test_recursive_shared_subviews(self):
        self.run_native("""fn total(s:&Slice[i64]):i64
    if len(s)==0
        return 0
    end
    return s[0]+total(view(&s,1,len(s)))
end
let a=[10,20,12]
say total(view(&a,0,3))
say a[0]
""", ["42","10"])

    def test_generic_nominal_element(self):
        self.run_native("""struct Point
    field x:i64
    field y:i64
end
fn first[T](s:&Slice[T]):T
    return s[0]
end
let points:Vec[Point]=vec()
push(&mut points,Point(8,9))
let item=first[Point](view(&points,0,1))
say item.x
say item.y
""",["8","9"])


if __name__=="__main__":
    unittest.main()

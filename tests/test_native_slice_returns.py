"""Input-derived slice returns hold caller-side loans until lexical release."""
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

from rivet.errors import RivetError
from rivet.native import build_native, emit_c, emit_library
CC = next((x for x in ("clang", "gcc", "cc") if shutil.which(x)), None)

SHARED = """fn window(s:&Slice[i64], start:i64, end_at:i64):&Slice[i64]
    return view(&s,start,end_at)
end
"""
MUT = """fn edit(s:&mut Slice[i64], start:i64,end_at:i64):&mut Slice[i64]
    return view(&mut s,start,end_at)
end
"""
VEC = "let v:Vec[i64]=vec()\npush(&mut v,10)\npush(&mut v,20)\n"
READ = "fn read(s:&Slice[i64]):i64 = s[0]\n"
WRITE = "fn write(s:&mut Slice[i64]):i64\n s[0]+=1\n return s[0]\nend\n"

class SliceReturnTypes(unittest.TestCase):
    def reject(self, cases):
        for source in cases:
            with self.subTest(source=source), self.assertRaises(RivetError):
                emit_c(source)

    def test_reject_escaping_local_storage_and_wrong_signature(self):
        self.reject([
            "fn bad():&Slice[i64]\n let a=[1]\n return view(&a,0,1)\nend\n",
            "fn bad(s:&Slice[i64]):&Slice[i64]\n let a=[1]\n return view(&a,0,1)\nend\n",
            "fn bad(s:&Slice[i64]):&Slice[i64]\n let v:Vec[i64]=vec()\n push(&mut v,1)\n let part=view(&v,0,1)\n return part\nend\n",
            SHARED+"fn bad(s:&Slice[i64]):&Slice[i64]\n let a=[1]\n return window(view(&a,0,1),0,1)\nend\n",
            "fn bad(s:&Slice[i64], t:&Slice[i64]):&Slice[i64]\n return s\nend\n",
            "fn bad(s:&Slice[i64], x:&i64):&Slice[i64]\n return s\nend\n",
            "fn bad(s:&Slice[i64]):&mut Slice[i64]\n return view(&mut s,0,1)\nend\n",
            "fn bad(s:&mut Slice[i64]):&Slice[u8]\n return view(&s,0,1)\nend\n",
            "fn bad(s:&Slice[i64]):&i64\n return s[0]\nend\n",
            "fn bad(s:&Vec[i64]):&Slice[i64]\n return view(&s,0,1)\nend\n",
            "fn bad(s:&Slice[i64], flag:bool):&Slice[i64]\n if flag\n return s\n else\n let x=[42]\n return view(&x,0,1)\n end\nend\n",
            "fn bad[T](s:&Slice[T]):&Slice[T]\n let a=[1]\n return view(&a,0,1)\nend\nlet a=[1]\nlet b=bad[i64](view(&a,0,1))\n",
        ])

    def test_caller_shared_loan_survives_return(self):
        start=SHARED+VEC+"let s=window(view(&v,0,2),0,1)\n"
        self.reject([start+suffix for suffix in (
            "push(&mut v,30)\n", "v[0]=1\n", "let taken=move(v)\n",
            "let other=view(&mut v,0,1)\n", "s[0]=1\n", "let copy=s\n",
            "let record:Slice[i64]=s\n",
        )])

    def test_caller_exclusive_loan_survives_return_and_nested_call(self):
        start=MUT+VEC+"let s=edit(view(&mut v,0,2),0,1)\n"
        self.reject([start+suffix for suffix in (
            "say v[0]\n", "v[0]=1\n", "push(&mut v,3)\n", "let copy=move(v)\n",
            "let other=view(&v,0,1)\n", "let child=edit(&mut s,0,1)\ns[0]=7\n",
        )])
        self.reject([
            MUT+VEC+"let s=edit(view(&mut v,0,2),v[0],1)\n",
            MUT+"fn pair(x:&mut Slice[i64],y:&Slice[i64]):i64 = x[0]+y[0]\n"+VEC+
            "say pair(edit(view(&mut v,0,2),0,1),view(&v,1,2))\n",
            SHARED+VEC+"let part=window(view(&v,0,2),0,1)\nlet other=view(&mut v,1,2)\n",
            MUT+VEC+"let x=edit(view(&mut v,0,2),0,1)\nx=edit(&mut x,0,1)\n",
        ])

    def test_no_implicit_slice_use_or_abi_escape(self):
        self.reject([SHARED+VEC+e for e in (
            "say window(view(&v,0,2),0,1)\n",
            "window(view(&v,0,2),0,1)\n",
            "let s:&Slice[i64]=window(view(&v,0,2),0,1)\n",
            "say len(window(view(&v,0,2),0,1))\n",
        )])
        with self.assertRaises(RivetError):
            emit_library(SHARED,["window"])

    def test_no_copy_on_return(self):
        c=emit_c(SHARED+"let a=[1,2]\nlet s=window(view(&a,0,2),0,1)\nsay s[0]\n")
        main=c.split("int main(int argc, char **argv)",1)[1]
        self.assertIn("rv_slice",main)
        self.assertNotIn("rv_allocate(",main)
        self.assertNotIn("memcpy(",main)


@unittest.skipUnless(CC, "C compiler required")
class SliceReturnExecution(unittest.TestCase):
    def run_native(self, source, expected=None, error=None, module=None):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            filename="<test>"
            if module is not None:
                (root/"windows.rvt").write_text(module,encoding="utf-8")
                filename=str(root/"main.rvt")
                (root/"main.rvt").write_text(source,encoding="utf-8")
            binary=root/("borrowed.exe" if os.name=="nt" else "borrowed")
            build_native(source,binary,compiler=CC,filename=filename,module_root=root if module else None)
            p=subprocess.run([str(binary)],capture_output=True,text=True,timeout=10)
            if error:
                self.assertNotEqual(p.returncode,0)
                self.assertIn(error,p.stderr)
            else:
                self.assertEqual(p.returncode,0,p.stderr)
                self.assertEqual(p.stdout.splitlines(),expected)

    def test_demo_generic_shared_and_mutable(self):
        self.run_native(Path("examples/systems/borrowed_returns.rvt").read_text(encoding="utf-8"),
                        ["3","20","42","42","30"])

    def test_return_nested_calls_and_lexical_release(self):
        self.run_native(MUT+WRITE+"""fn next(s:&mut Slice[i64]):&mut Slice[i64]
    let child=edit(&mut s,0,2)
    return edit(&mut child,1,2)
end
"""+VEC+"""if true
    let part=next(view(&mut v,0,2))
    say write(&mut part)
    say part[0]
end
push(&mut v,30)
say v[1]
say v[2]
say write(next(view(&mut v,0,3)))
push(&mut v,40)
say len(v)
say v[1]
""", ["21","21","21","30","22","4","22"])

    def test_shared_return_from_mutable_source_and_branch(self):
        self.run_native("""fn select(s:&mut Slice[i64], flag:bool):&Slice[i64]
    if flag
        let part=view(&s,0,1)
        return part
    else
        return view(&s,1,2)
    end
end
"""+VEC+"""if true
    let part=select(view(&mut v,0,2),false)
    say part[0]
end
v[0]=9
say v[0]
""", ["20","9"])

    def test_module_return_projected_record_and_owned_container(self):
        self.run_native('import "windows.rvt" as w\n'+"""struct Outer
    field values: Vec[i64]
end
let values:Vec[i64]=vec()
push(&mut values,11)
push(&mut values,22)
let outer=Outer(move(values))
if true
    let part=w.edit(view(&mut outer.values,0,2),0,2)
    part[0]+=1
    say part[0]
end
push(&mut outer.values,33)
say outer.values[0]
say len(outer.values)
""",["12","12","3"],module=MUT)

    def test_return_empty_and_invalid_bounds(self):
        self.run_native(SHARED+"let a=[1]\nlet s=window(view(&a,0,1),1,1)\nsay len(s)\n",["0"])
        self.run_native(SHARED+"let a=[1]\nlet s=window(view(&a,0,1),0,2)\nsay s[0]\n",error="range out of bounds")

    def test_return_contract_can_read_length_and_elements(self):
        self.run_native("""fn first(s:&Slice[i64]):&Slice[i64]
    requires len(s)>=1
    ensures len(result)==1
    ensures result[0]==s[0]
    return view(&s,0,1)
end
let data=[70,80]
let part=first(view(&data,0,2))
say part[0]
""",["70"])

    def test_forward_return_and_owned_parameter_cleanup(self):
        self.run_native("""fn forward(s:&Slice[i64]):&Slice[i64]
    let unused=buffer(4096)
    return identity(&s)
end
fn identity(s:&Slice[i64]):&Slice[i64]
    return s
end
let a=[1,2]
for i in 0..100
    let p=forward(view(&a,0,2))
    if p[1]!=2
        exit_status(9)
    end
end
say a[1]
""",["2"])

if __name__=="__main__":
    unittest.main()

"""Checked projected owned-value replacement without consuming the parent."""
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

from rivet.errors import RivetError
from rivet.native import build_native, emit_c

CC=next((c for c in ("clang","gcc","cc") if shutil.which(c)),None)
RECORD="""struct Box
field data:bytes
field sibling:bytes
field id:i64
end
let a=bytes_from("a")
let b=bytes_from("b")
let box=Box(move(a),move(b),7)
"""
VECTOR="""let v:Vec[bytes]=vec()
let a=bytes_from("a")
let b=bytes_from("b")
push(&mut v,move(a))
push(&mut v,move(b))
"""


class ReplaceChecks(unittest.TestCase):
    def test_ownership_type_and_replacement_rejections(self):
        for source in (
            RECORD+"let prev=replace_owned(&box.data,bytes_from(\"c\"))\n",
            RECORD+"let prev=replace_owned(&mut box.id,bytes_from(\"c\"))\n",
            RECORD+"let prev=replace_owned(&mut box.data,1)\n",
            RECORD+"let prev=replace_owned(&mut box.data,box.sibling)\n",
            RECORD+"let prev=replace_owned(&mut box.data,move(box))\n",
            RECORD+"let prev=replace_owned(&mut box.data,replace_owned(&mut box.data,bytes_from(\"c\")))\n",
            RECORD+"let prev=replace_owned(&mut box.data,take_field(move(box),\"sibling\"))\n",
            RECORD+"let loan=view(&box.data,0,1)\nlet prev=replace_owned(&mut box.data,bytes_from(\"c\"))\n",
            RECORD+"let x=bytes_from(\"c\")\nlet prev=replace_owned(&mut box.data,move(x))\nlet copy=move(x)\n",
            RECORD+"say replace_owned(&mut box.data,bytes_from(\"c\"))\n",
            RECORD+"replace_owned(&mut box.data,bytes_from(\"c\"))\n",
            RECORD+"let prev=replace_owned(&mut box,move(box))\n",
            RECORD+"box.data=bytes_from(\"c\")\n",
            VECTOR+"let prev=replace_owned(&mut v[0],pop(&mut v))\n",
            VECTOR+"let i=0\nlet prev=replace_owned(&mut v[i],replace_owned(&mut v[1],bytes_from(\"c\")))\n",
            "let x:Vec[i64]=vec()\npush(&mut x,1)\nlet p=replace_owned(&mut x[0],2)\n",
        ):
            with self.subTest(source=source),self.assertRaises(RivetError):
                emit_c(source)

    def test_shared_borrow_and_effects_rejected(self):
        declarations=RECORD.split("let a=")[0]
        for source in (
            declarations+"fn f(x:&Box):bytes=replace_owned(&mut x.data,bytes_from(\"c\"))\n",
            "fn f(x:&mut Vec[bytes]):i64\nrequires len(replace_owned(&mut x[0],bytes_from(\"c\")))>0\nreturn 1\nend\n",
            "fn f(x:i64):i64\nlet v:Vec[bytes]=vec()\nlet prev=replace_owned(&mut v[0],bytes_from(\"c\"))\nreturn x\nend\nsay parallel_pair(f,1,f,2)[0]\n",
        ):
            with self.subTest(source=source),self.assertRaises(RivetError):
                emit_c(source)


@unittest.skipUnless(CC,"C compiler required")
class ReplaceExecution(unittest.TestCase):
    def run_source(self,src,expected=None,error=None,level="2",sanitized=False,root=None):
        with tempfile.TemporaryDirectory() as tmp:
            exe=Path(tmp)/("swap.exe" if os.name=="nt" else "swap")
            if sanitized:
                c=Path(tmp)/"swap.c"
                c.write_text(emit_c(src),encoding="utf-8")
                flags=["-DRIVET_TRACK_HEAP","-fsanitize=undefined","-fno-sanitize-recover=all"]
                subprocess.run([CC,"-std=c11","-O"+level,*flags,str(c),"-o",str(exe)],check=True,timeout=45)
            else:
                build_native(src,exe,compiler=CC,opt_level=level,
                             filename=str(root/"main.rvt") if root else "<native>",module_root=root)
            p=subprocess.run([str(exe)],capture_output=True,timeout=10)
            if error:
                self.assertEqual(p.returncode,1)
                self.assertIn(error,p.stderr)
                self.assertNotIn(b"runtime error:",p.stderr)
            else:
                self.assertEqual((p.returncode,p.stdout.splitlines(),p.stderr),(0,expected,b""))

    def test_record_swap_preserves_other_fields_and_both_values(self):
        src=RECORD+"""let replacement=bytes_from("new")
let previous=replace_owned(&mut box.data,move(replacement))
say_utf8(&previous)
say_utf8(&box.data)
say_utf8(&box.sibling)
say box.id
let prior=replace_owned(&mut box.sibling,bytes_from("fresh"))
say_utf8(&prior)
say_utf8(&box.sibling)
let keep=move(box)
say keep.id
say_utf8(&keep.data)
"""
        expected=[b"a",b"new",b"b",b"7",b"b",b"fresh",b"7",b"new"]
        for level in ("0","2","3"):
            self.run_source(src,expected,level=level)
        if os.name!="nt" and os.uname().sysname=="Linux":
            self.run_source(src,expected,sanitized=True)

    def test_disjoint_nested_replacements_and_vector_capacity_preserved(self):
        src=VECTOR+"""let initial=capacity(&v)
let former=replace_owned(&mut v[0],replace_owned(&mut v[1],bytes_from("c")))
say_utf8(&former)
say_utf8(&v[0])
say_utf8(&v[1])
say len(v)
say capacity(&v)==initial
let data=pop(&mut v)
say_utf8(&data)
"""
        expected=[b"a",b"b",b"c",b"2",b"true",b"c"]
        self.run_source(src,expected)
        if os.name!="nt" and os.uname().sysname=="Linux":
            self.run_source(src,expected,sanitized=True)

    def test_nested_owned_records_enums_and_recursive_drop(self):
        source="""struct Inner
field value:bytes
end
enum Maybe
Some(Inner)
None
end
struct Outer
field wrapped:Maybe
field keep:Vec[bytes]
end
let data=bytes_from("first")
let inner=Inner(move(data))
let value=Maybe.Some(move(inner))
let v:Vec[bytes]=vec()
let stash=bytes_from("retained")
push(&mut v,move(stash))
let outer=Outer(move(value),move(v))
let data2=bytes_from("second")
let next=Inner(move(data2))
let newvalue=Maybe.Some(move(next))
let prior=replace_owned(&mut outer.wrapped,move(newvalue))
match move(prior)
case Maybe.Some(x)
say_utf8(&x.value)
case Maybe.None
say 0
end
let olditem=replace_owned(&mut outer.keep[0],bytes_from("new"))
say_utf8(&olditem)
say_utf8(&outer.keep[0])
let stored=take_field(move(outer),"wrapped")
match move(stored)
case Maybe.Some(x)
say_utf8(&x.value)
case Maybe.None
say 0
end
"""
        expected=[b"first",b"retained",b"new",b"second"]
        self.run_source(source,expected)
        if os.name!="nt" and os.uname().sysname=="Linux":
            self.run_source(source,expected,sanitized=True)

    def test_vector_index_checked_once_and_before_replacement(self):
        src="""fn index(n:&mut i64):i64
n+=1
return n
end
"""+VECTOR+"""let n=-1
let previous=replace_owned(&mut v[index(&mut n)],bytes_from("changed"))
say n
say_utf8(&previous)
say_utf8(&v[0])
"""
        self.run_source(src,[b"0",b"a",b"changed"])
        for index in ("-1","2","9223372036854775807"):
            self.run_source(VECTOR+f"let previous=replace_owned(&mut v[{index}],bytes_from(\"changed\"))\n",
                            error=b"array index out of bounds")
        # Invalid target is checked before a trapping replacement expression.
        self.run_source(VECTOR+"let previous=replace_owned(&mut v[9],buffer(-1))\n",
                        error=b"array index out of bounds")

    def test_repeating_loop_fresh_replacement_and_projected_generic_return(self):
        src="""fn swap[T](items:&mut Vec[T],i:i64,new:T):T
return replace_owned(&mut items[i],move(new))
end
"""+VECTOR+"""for i in 0..4
let prev=replace_owned(&mut v[0],bytes_from("loop"))
say_utf8(&prev)
end
let new=bytes_from("generic")
let prior=swap[bytes](&mut v,1,move(new))
say_utf8(&prior)
say_utf8(&v[1])
"""
        expected=[b"a",b"loop",b"loop",b"loop",b"b",b"generic"]
        self.run_source(src,expected)
        if os.name!="nt" and os.uname().sysname=="Linux":
            self.run_source(src,expected,sanitized=True)

    def test_linked_function_replaces_projected_record_field(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            (root/"lib.rvt").write_text("""struct Box
field data:bytes
field id:i64
end
fn swap(x:&mut Box,new:bytes):bytes=replace_owned(&mut x.data,move(new))
""",encoding="utf-8")
            src="""import "lib.rvt" as lib
let bytes1=bytes_from("first")
let box=lib.Box(move(bytes1),42)
let bytes2=bytes_from("last")
let previous=lib.swap(&mut box,move(bytes2))
say_utf8(&previous)
say_utf8(&box.data)
say box.id
"""
            self.run_source(src,[b"first",b"last",b"42"],root=root)

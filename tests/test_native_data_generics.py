"""Native generic records/enums are concrete nominal layouts, not dynamic boxes."""
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import unittest

from rivet.errors import RivetError
from rivet.native import build_native, emit_c
from rivet.formatter import format_source

CC=next((c for c in ("clang","gcc","cc") if shutil.which(c)),None)
BOX="struct Box[T]\nfield value:T\nend\n"
OPTION="enum Option[T]\nSome(T)\nNone\nend\n"
PAIR="struct Pair[A,B]\nfield first:A\nfield second:B\nend\n"

class GenericDataTypeTests(unittest.TestCase):
    def test_invalid_layouts_application_and_type_identity(self):
        cases=[
            "struct Box[T,T]\nfield value:T\nend\n",
            "struct Box[i64]\nfield value:i64\nend\n",
            "struct Box[T]\nfield value:Missing\nend\n",
            "struct Box[T]\nfield value:Box[T]\nend\n",
            "struct Box[T]\nfield value:&T\nend\n",
            "struct Box[T]\nfield value:bytes\nend\n",
            "struct Box[T]\nfield value:T\nfield value:T\nend\n",
            "enum Option[T]\nSome(T)\nSome(T)\nend\n",
            "enum Option[T]\nSome(Option[T])\nend\n",
            BOX+"let x=Box(1)\n",
            BOX+"let x=Box[i64,bool](1)\n",
            BOX+"let x=Box[i64](true)\n",
            BOX+"let x:Box[bool]=Box[i64](1)\n",
            BOX+"let x=Box[bytes](buffer(1))\n",
            BOX+"let x=Box[Unknown](1)\n",
            BOX+"let x=Box[i64]\n",
            BOX+"let Box=1\n",
            OPTION+"let x=Option[i64].Some(true)\n",
            OPTION+"let x=Option[i64].Some\n",
            OPTION+"let x=Option[bytes].None\n",
            OPTION+"match Option[i64].Some(1)\ncase Option[bool].Some(x)\nsay x\ncase Option[i64].None\nsay 0\nend\n",
            OPTION+"match Option[i64].Some(1)\ncase Option[i64].Some(x)\nsay x\nend\n",
            BOX+"fn update(x:&Box[i64]):i64\nx.value=2\nreturn x.value\nend\nlet v=Box[i64](1)\nsay update(&v)\n",
            BOX+"fn update(x:&mut Box[i64],y:&Box[i64]):i64\nx.value=y.value\nreturn x.value\nend\nlet v=Box[i64](1)\nsay update(&mut v,&v)\n",
            "struct Big[T]\nfield a:[T;1024]\nfield b:[T;1024]\nfield c:[T;1024]\nend\nlet x:Big[i64]=true\n",
        ]
        for source in cases:
            with self.subTest(source=source),self.assertRaises(RivetError):
                emit_c(source)

    def test_formatter_aligns_generic_enum_and_nested_match_cases(self):
        source="enum Option[T]\nSome(T)\nNone\nend\nmatch Option[i64].Some(7)\ncase Option[i64].Some(x)\nif x>0\nsay x\nend\ncase Option[i64].None\nsay 0\nend\nsay 1\n"
        expected="enum Option[T]\n    Some(T)\n    None\nend\nmatch Option[i64].Some(7)\n    case Option[i64].Some(x)\n        if x>0\n            say x\n        end\n    case Option[i64].None\n        say 0\nend\nsay 1\n"
        self.assertEqual(format_source(source),expected)
        self.assertEqual(format_source(expected),expected)
        emit_c(expected)
        self.assertEqual(format_source("match  = 3\nsay match\n"),"match  = 3\nsay match\n")

    def test_depth_is_bounded_and_unused_bad_templates_rejected(self):
        nested="i64"
        for _ in range(25):nested="Box["+nested+"]"
        for source in (BOX+"let value:"+nested+"=1\n",BOX+"let value="+nested+"(1)\n"):
            with self.assertRaisesRegex(RivetError,"nesting limit"):
                emit_c(source)

    def test_deduplicates_layouts_and_bounds_instances(self):
        source=BOX+"let a=Box[i64](1)\nlet b=Box[i64](2)\nlet c=Box[bool](true)\n"
        c=emit_c(source)
        # The two i64 values share one layout; bool uses a different nominal type.
        self.assertEqual(len(re.findall(r"typedef struct \{ (?:int64_t|bool) f0; \} rv_v\d+;",c)),2)
        # 4^4 copyable type combinations, instantiate 129 > cap 128.
        from itertools import product
        source="struct Container[A,B,C,D]\nfield value:A\nend\n"
        values={"i64":"1","bool":"true","u8":"u8(1)","u16":"u16(1)"}
        for i,args in enumerate(list(product(values,repeat=4))[:129]):
            source+=f"let x{i}=Container[{','.join(args)}]({values[args[0]]})\n"
        with self.assertRaisesRegex(RivetError,"data specialization limit"):
            emit_c(source)

@unittest.skipUnless(CC,"C compiler required")
class GenericDataExecutionTests(unittest.TestCase):
    def run_src(self,source,root,**kwargs):
        out=root/("test.exe" if os.name=="nt" else "test")
        build_native(source,out,compiler=CC,**kwargs)
        return subprocess.run([str(out)],capture_output=True,cwd=root,timeout=10)

    def test_nested_generic_record_enum_function_and_copy(self):
        src=BOX+OPTION+PAIR+"""struct Envelope[T]
field item:Option[Box[T]]
end
enum Outcome[T,E]
Ok(T)
Error(E)
end
fn make[T](x:T):Box[T] = Box[T](x)
fn replace_value[T](box:&mut Box[T],value:T):T
box.value=value
return box.value
end
let original=make[i64](42)
let copied=original
say replace_value[i64](&mut original,7)
say copied.value
let answer=Envelope[i64](Option[Box[i64]].Some(copied))
match answer.item
case Option[Box[i64]].Some(value)
say value.value
case Option[Box[i64]].None
say -1
end
let pair=Pair[bool,u8](true,u8(255))
say pair.first
say pair.second
let empty=Option[bool].None
match empty
case Option[bool].Some(value)
say value
case Option[bool].None
say false
end
let outcome=Outcome[bool,i64].Error(9)
match outcome
case Outcome[bool,i64].Ok(value)
say value
case Outcome[bool,i64].Error(code)
say code
end
"""
        with tempfile.TemporaryDirectory() as tmp:
            result=self.run_src(src,Path(tmp))
        self.assertEqual(result.returncode,0,result.stderr)
        self.assertEqual(result.stdout.splitlines(),[b"7",b"42",b"42",b"true",b"255",b"false",b"9"])

    def test_non_generic_record_contains_specialized_type_and_arrays(self):
        src=BOX+"""struct Array[T]
field data:[T;3]
end
struct Header
field count:Box[i64]
end
let h=Header(Box[i64](123))
let a=Array[u8]([u8(1),u8(2),u8(3)])
say h.count.value
say a.data[2]
"""
        with tempfile.TemporaryDirectory() as tmp:
            result=self.run_src(src,Path(tmp))
        self.assertEqual(result.returncode,0,result.stderr)
        self.assertEqual(result.stdout.splitlines(),[b"123",b"3"])

    def test_module_generic_types_and_generic_functions(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            (root/"types.rvt").write_text(BOX+OPTION+"fn wrap[T](value:T):Box[T] = Box[T](value)\n",encoding="utf-8")
            source="""import "types.rvt" as t
from "types.rvt" import Option as Maybe
fn wrap_option[T](x:T):Maybe[t.Box[T]] = Maybe[t.Box[T]].Some(t.wrap[T](x))
let value:Maybe[t.Box[i64]]=wrap_option[i64](42)
match value
case Maybe[t.Box[i64]].Some(v)
say v.value
case Maybe[t.Box[i64]].None
say 0
end
"""
            result=self.run_src(source,root,filename=str(root/"main.rvt"),module_root=root)
        self.assertEqual(result.returncode,0,result.stderr)
        self.assertEqual(result.stdout.splitlines(),[b"42"])

    def test_generic_container_with_existing_value_record(self):
        src="struct Header\nfield size:i64\nend\n"+BOX+"""fn ident[T](x:T):T = x
let one=Box[Header](Header(7))
let two=ident[Box[Header]](one)
say two.value.size
"""
        with tempfile.TemporaryDirectory() as tmp:
            result=self.run_src(src,Path(tmp))
        self.assertEqual(result.returncode,0,result.stderr)
        self.assertEqual(result.stdout.splitlines(),[b"7"])

if __name__=="__main__":unittest.main()

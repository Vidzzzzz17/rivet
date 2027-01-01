"""Move-only enum payloads, consuming match and variant-aware cleanup."""
from pathlib import Path
import os
import shutil
import subprocess
import tempfile
import unittest
from rivet.errors import RivetError
from rivet.native import emit_c, emit_library

CC=next((x for x in ("clang","gcc","cc") if shutil.which(x)),None)
DECL="enum Outcome\nOk(bytes)\nFailed(i64)\nEmpty\nend\n"
INIT='let b=bytes_from("hello")\nlet item=Outcome.Ok(move(b))\n'
MATCH='match move(item)\ncase Outcome.Ok(msg)\nsay len(msg)\ncase Outcome.Failed(code)\nsay code\ncase Outcome.Empty\nsay 0\nend\n'


class OwnedEnumChecks(unittest.TestCase):
    def test_compile_fail_ownership_and_patterns(self):
        for src in [
            DECL+'let b=buffer(0)\nlet item=Outcome.Ok(b)\n',
            DECL+'let item=Outcome.Ok(buffer(0))\n',
            DECL+'let b=buffer(0)\nlet item=Outcome.Ok(move(b))\nsay len(b)\n',
            DECL+'let item=Outcome.Ok\n',
            DECL+'let item=Outcome.Empty()\n',
            DECL+'let item=Outcome.Empty(1)\n',
            DECL+'let item=Outcome.Failed(true)\n',
            DECL+INIT+'let copy=item\n',
            DECL+INIT+'let copy=move(item)\nlet again=move(item)\n',
            DECL+INIT+MATCH.replace('move(item)','item'),
            DECL+INIT+MATCH+'let copy=move(item)\n',
            DECL+INIT+'match move(item)\ncase Outcome.Ok(msg)\nsay len(msg)\nend\n',
            DECL+INIT+MATCH.replace('Outcome.Ok(msg)','Outcome.Ok(1)'),
            DECL+INIT+MATCH.replace('Outcome.Empty','Outcome.Ok(_)'),
            DECL+INIT+MATCH+'say len(msg)\n',
            DECL+INIT+MATCH.replace('say len(msg)','let copy=msg'),
            DECL+INIT+MATCH.replace('say len(msg)','let copy=move(msg)\nsay len(msg)'),
            DECL+'fn f(x:&Outcome):i64\nmatch move(x)\ncase Outcome.Ok(_)\nreturn 1\ncase Outcome.Failed(_)\nreturn 2\ncase Outcome.Empty\nreturn 0\nend\nend\n',
            DECL+INIT+'let v:Vec[Outcome]=vec()\npush(&mut v,item)\n',
            DECL+INIT+'let v:Vec[Outcome]=vec()\npush(&mut v,move(item))\nlet e=v[0]\n',
            DECL+INIT+'let v:Vec[Outcome]=vec()\nlet s=view(&v,0,0)\n',
            DECL+INIT+'let v:Vec[Outcome]=vec()\ncopy_within(&mut v,0,0,0)\n',
            DECL+INIT+'let s=view(&item,0,1)\n',
            DECL+INIT+'for i in 0..2\n'+MATCH+'end\n',
            DECL+'fn f():Outcome\nreturn Outcome.Empty\nend\nf()\n',
            DECL+'say Outcome.Empty==Outcome.Empty\n',
        ]:
            with self.subTest(src=src),self.assertRaises(RivetError):
                emit_c(src)

    def test_abi_parallel_guards(self):
        src=DECL+'fn f(x:i64):i64\nlet v=Outcome.Empty\nreturn x\nend\n'
        with self.assertRaises(RivetError):
            emit_library(src,["f"])
        with self.assertRaises(RivetError):
            emit_c(src+'let p=parallel_pair(f,1,f,2)\n')


@unittest.skipUnless(CC,"C compiler required")
class OwnedEnumExecution(unittest.TestCase):
    def checked(self, source, expected, *, module=None):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            entry=root/"main.rvt"
            entry.write_text(source,encoding="utf-8")
            if module:
                (root/"outcome.rvt").write_text(module,encoding="utf-8")
            c=root/"test.c"
            c.write_text(emit_c(source,filename=str(entry),module_root=root),encoding="utf-8")
            exe=root/("test.exe" if os.name=="nt" else "test")
            subprocess.run([CC,"-std=c11","-O2","-DRIVET_TRACK_HEAP",str(c),"-o",str(exe)],check=True,timeout=60)
            p=subprocess.run([str(exe)],capture_output=True,timeout=15)
            self.assertEqual(p.returncode,0,p.stderr)
            self.assertEqual(p.stdout.replace(b"\r\n",b"\n"),expected)
            self.assertEqual(p.stderr,b"")

    def test_generic_owned_record_demo(self):
        self.checked(Path("examples/systems/owned_enums.rvt").read_text(encoding="utf-8"),b"42\nhello\n0\n")

    def test_wildcard_scope_break_continue_return(self):
        self.checked(DECL+"""fn run():i64
for i in 0..200
let data=buffer(4096)
let stop=Outcome.Ok(move(data))
match move(stop)
case Outcome.Ok(_)
if i<199
continue
end
break
case Outcome.Failed(code)
return code
case Outcome.Empty
return 0
end
end
let data=buffer(8)
let stop=Outcome.Ok(move(data))
match move(stop)
case Outcome.Ok(bytes)
return len(bytes)
case Outcome.Failed(code)
return code
case Outcome.Empty
return 0
end
end
say run()
""",b"8\n")

    def test_owned_enum_inside_record_and_nested_enum(self):
        self.checked(DECL+"""enum Nested
Some(Outcome)
None
end
struct Box
field value:Nested
field spare:bytes
end
let data=bytes_from("nested")
let item=Outcome.Ok(move(data))
let outer=Nested.Some(move(item))
let extra=buffer(10)
let box=Box(move(outer),move(extra))
let extracted=take_field(move(box),"value")
match move(extracted)
case Nested.Some(inner)
match move(inner)
case Outcome.Ok(payload)
say_utf8(&payload)
case Outcome.Failed(code)
say code
case Outcome.Empty
say 0
end
case Nested.None
say 1
end
""",b"nested\n")

    def test_typed_nominal_vectors_recursive_cleanup(self):
        self.checked(Path("examples/systems/owned_nominal_vectors.rvt").read_text(encoding="utf-8"),b"0\n4096\n0\ntrue\n")

    def test_typed_vector_owned_record_direct(self):
        self.checked("""struct Packet
field body:bytes
end
let v:Vec[Packet]=vec()
let text=bytes_from("record")
let item=Packet(move(text))
push(&mut v,move(item))
let extracted=pop(&mut v)
let body=take_field(move(extracted),"body")
say_utf8(&body)
""",b"record\n")

    def test_module_owned_parameter_and_owned_return(self):
        module=DECL+"""fn make():Outcome
let data=bytes_from("module")
return Outcome.Ok(move(data))
end
fn transfer(value:Outcome):Outcome
return move(value)
end
"""
        self.checked('import "outcome.rvt" as m\nlet p=m.make()\nlet q=m.transfer(move(p))\nmatch move(q)\ncase m.Outcome.Ok(b)\nsay_utf8(&b)\ncase m.Outcome.Failed(code)\nsay code\ncase m.Outcome.Empty\nsay 0\nend\n',b"module\n",module=module)

    def test_unmatched_owner_dropped_and_copyable_variant(self):
        self.checked(DECL+INIT+'''let err=Outcome.Failed(17)
match move(err)
case Outcome.Ok(_)
say 1
case Outcome.Failed(code)
say code
case Outcome.Empty
say 0
end
''',b"17\n")

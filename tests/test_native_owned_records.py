"""Move-only native record layouts with recursive destruction."""
from pathlib import Path
import os
import shutil
import subprocess
import tempfile
import unittest

from rivet.errors import RivetError
from rivet.native import emit_c, emit_library

CC = next((x for x in ("clang","gcc","cc") if shutil.which(x)),None)
RECORD = "struct Packet\nfield id:i64\nfield body:bytes\nend\n"
INIT = 'let b=bytes_from("data")\nlet packet=Packet(7,move(b))\n'


class OwnedRecordChecks(unittest.TestCase):
    def test_invalid_copies_moves_and_projections(self):
        snippets = [
            RECORD+'let b=buffer(1)\nlet p=Packet(1,b)\n',
            RECORD+'let b=buffer(1)\nlet p=Packet(1,move(b))\nsay len(b)\n',
            RECORD+INIT+'let duplicate=packet\n',
            RECORD+INIT+'let duplicate=packet.body\n',
            RECORD+INIT+'let other=move(packet)\nsay packet.id\n',
            RECORD+INIT+'let other=move(packet)\nsay len(packet.body)\n',
            RECORD+INIT+'let other=move(packet)\nsay packet.body[0]\n',
            RECORD+INIT+'let other=move(packet)\npacket.id=1\n',
            RECORD+INIT+'let other=move(packet)\npacket.body[0]=u8(1)\n',
            RECORD+INIT+'packet.body=buffer(2)\n',
            RECORD+INIT+'let other=take_field(move(packet),"id")\n',
            RECORD+INIT+'let other=take_field(move(packet),"missing")\n',
            RECORD+INIT+'let other=take_field(packet,"body")\n',
            RECORD+INIT+'let other=take_field(move(packet),"body")\nsay packet.id\n',
            RECORD+INIT+'take_field(move(packet),"body")\n',
            RECORD+INIT+'let v:Vec[Packet]=vec()\n',
            RECORD+'enum Bad\nSome(Packet)\nend\n',
            RECORD+'fn f(p:&Packet):i64\np.id=1\nreturn 0\nend\n',
            RECORD+'fn f(p:&Packet):i64\np.body[0]=u8(1)\nreturn 0\nend\n',
            RECORD+'fn f(p:&mut Packet):bytes=take_field(move(p),"body")\n',
            RECORD+'fn f(p:&Packet,q:Packet):i64=p.id\n'+INIT+'say f(&packet,move(packet))\n',
            RECORD+'fn f(p:Packet):i64=0\n'+INIT+'packet.id=f(move(packet))\n',
            RECORD+'fn f(p:Packet):i64=0\n'+INIT+'packet.id+=f(move(packet))\n',
            RECORD+'fn f(p:Packet):i64=0\n'+INIT+'packet.body[f(move(packet))]=u8(1)\n',
            RECORD+'fn f(p:Packet):u8=u8(1)\n'+INIT+'packet.body[0]=f(move(packet))\n',
            RECORD+INIT+'if true\nlet other=move(packet)\nend\nsay packet.id\n',
            RECORD+INIT+'for i in 0..3\nlet other=move(packet)\nend\n',
            RECORD+INIT+'let v=view(&packet,0,1)\n',
            RECORD+'fn f(p:&Slice[Packet]):i64=len(p)\n',
        ]
        for s in snippets:
            with self.subTest(source=s),self.assertRaises(RivetError):
                emit_c(s)

    def test_worker_and_abi_reject_owned_effects(self):
        src=RECORD+'fn f(x:i64):i64\nlet b=buffer(1)\nlet p=Packet(x,move(b))\nreturn p.id\nend\n'
        with self.assertRaises(RivetError):
            emit_library(src,["f"])
        with self.assertRaises(RivetError):
            emit_c(src+'let r=parallel_pair(f,1,f,2)\n')


@unittest.skipUnless(CC,"C compiler required")
class OwnedRecordExecution(unittest.TestCase):
    def run_tracked(self, source, expected, module=None):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            entry=root/"main.rvt"
            entry.write_text(source, encoding="utf-8")
            if module:
                (root/"packet.rvt").write_text(module, encoding="utf-8")
            c=root/"test.c"
            c.write_text(emit_c(source,filename=str(entry),module_root=root),encoding="utf-8")
            exe=root/("test.exe" if os.name=="nt" else "test")
            subprocess.run([CC,"-std=c11","-O2","-DRIVET_TRACK_HEAP",str(c),"-o",str(exe)],check=True,timeout=60)
            p=subprocess.run([str(exe)],capture_output=True,timeout=15)
            self.assertEqual(p.returncode,0,p.stderr)
            self.assertEqual(p.stdout.replace(b"\r\n",b"\n"),expected)
            self.assertEqual(p.stderr,b"")

    def test_demo_nested_cleanup_and_field_mutation(self):
        self.run_tracked(Path("examples/systems/owned_records.rvt").read_text(encoding="utf-8"),b"5\n8\nHello\n")

    def test_generic_owned_records_and_copyable_specializations(self):
        self.run_tracked("""struct Box[T]
field value:T
field count:i64
end
struct Group
field first:Box[bytes]
field second:Box[i64]
end
let msg=bytes_from("generic")
let a=Box[bytes](move(msg),1)
let b=Box[i64](42,2)
let g=Group(move(a),b)
say g.second.value
say len(g.first.value)
let a2=take_field(move(g),"first")
let text=take_field(move(a2),"value")
say_utf8(&text)
""",b"42\n7\ngeneric\n")

    def test_loop_return_ownership_and_cleanup(self):
        self.run_tracked(RECORD+"""fn make(id:i64):Packet
let data=buffer(4096)
return Packet(id,move(data))
end
fn consume(p:Packet):i64
for i in 0..300
let local=make(i)
if i<299
continue
end
if local.id==299
break
end
end
return p.id
end
let p=make(42)
say consume(move(p))
""",b"42\n")

    def test_module_return_and_consume(self):
        module=RECORD+'fn make():Packet\nlet body=bytes_from("module")\nreturn Packet(9,move(body))\nend\n'
        self.run_tracked('import "packet.rvt" as data\nlet p=data.make()\nsay p.id\nlet body=take_field(move(p),"body")\nsay_utf8(&body)\n',b"9\nmodule\n",module=module)

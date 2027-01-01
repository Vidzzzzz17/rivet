"""Checked direct-member partial moves, restoration, sibling access and cleanup."""
import os
from itertools import product
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

from rivet.errors import RivetError
from rivet.native import build_native, emit_c

CC=next((c for c in ("clang","gcc","cc") if shutil.which(c)),None)
DECL="""struct Box
field data:bytes
field sibling:bytes
field id:i64
end
"""
RECORD=DECL+"""let a=bytes_from("a")
let b=bytes_from("b")
let box=Box(move(a),move(b),7)
"""
TAKE="let extracted=take_member(&mut box.data)\n"


class PartialChecks(unittest.TestCase):
    def test_invalid_places_and_double_move(self):
        for source in (
            RECORD+"let x=take_member(&box.data)\n",
            RECORD+"let x=take_member(&mut box.id)\n",
            RECORD+"let x=take_member(&mut box)\n",
            RECORD+"let x=take_member(&mut box.data[0])\n",
            RECORD+"let v=view(&box.data,0,1)\n"+TAKE,
            RECORD+TAKE+"let x=take_member(&mut box.data)\n",
            RECORD+TAKE+"let x=move(box)\n",
            RECORD+TAKE+"say len(box.data)\n",
            RECORD+TAKE+"say len(&box.data)\n",
            RECORD+TAKE+"let old=replace_owned(&mut box.data,bytes_from(\"c\"))\n",
            RECORD+"restore_member(&mut box.data,bytes_from(\"c\"))\n",
            RECORD+TAKE+"let x=restore_member(&mut box.data,move(extracted))\n",
            RECORD+TAKE+"restore_member(&mut box.data,1)\n",
            RECORD+TAKE+"restore_member(&mut box.data,move(box))\n",
            RECORD+TAKE+"restore_member(&mut box.data,take_member(&mut box.sibling))\n",
            DECL+"fn f(x:&mut Box):bytes=take_member(&mut x.data)\n",
            "let v:Vec[bytes]=vec()\nlet a=buffer(1)\npush(&mut v,move(a))\nlet x=take_member(&mut v[0])\n",
            RECORD+"for i in 0..2\n"+TAKE+"end\n",
            RECORD+TAKE+"while false\nrestore_member(&mut box.data,move(extracted))\nend\n",
            RECORD+"if true\n"+TAKE+"end\nsay_utf8(&box.data)\n",
            RECORD+TAKE+"if true\nrestore_member(&mut box.data,move(extracted))\nend\nlet x=move(box)\n",
            DECL+"fn f(x:i64):i64\nlet a=bytes_from(\"a\")\nlet b=bytes_from(\"b\")\nlet box=Box(move(a),move(b),7)\n"+TAKE+"return x\nend\nsay parallel_pair(f,1,f,2)[0]\n",
        ):
            with self.subTest(source=source),self.assertRaises(RivetError):
                emit_c(source)

    def test_independent_partial_state_oracle(self):
        # Every length-three sequence of operations over two direct fields.
        # The oracle is a plain set of missing names, independent of C lowering.
        actions=("take:data","take:sibling","restore:data","restore:sibling","read:data","read:sibling","whole:")
        for ops in product(actions,repeat=3):
            missing=set()
            alive=True
            valid=True
            lines=[]
            for i,op in enumerate(ops):
                action,field=op.split(":")
                if action=="take":
                    lines.append(f"let extracted{i}=take_member(&mut box.{field})")
                    valid=valid and alive and field not in missing
                    missing.add(field)
                elif action=="restore":
                    lines.append(f'restore_member(&mut box.{field},bytes_from("r"))')
                    valid=valid and alive and field in missing
                    missing.discard(field)
                elif action=="read":
                    lines.append(f"say_utf8(&box.{field})")
                    valid=valid and alive and field not in missing
                else:
                    lines.append(f"let whole{i}=move(box)")
                    valid=valid and alive and not missing
                    alive=False
            source=RECORD+"\n".join(lines)+"\n"
            with self.subTest(ops=ops,valid=valid):
                if valid:
                    emit_c(source)
                else:
                    with self.assertRaises(RivetError):
                        emit_c(source)

    def test_independent_branch_join_oracle(self):
        members=("data","sibling")
        masks=[set(m for i,m in enumerate(members) if n & (1<<i)) for n in range(4)]
        for left,right in product(masks,repeat=2):
            then="\n".join(f"let cut_{m}=take_member(&mut box.{m})" for m in sorted(left)) or "say 0"
            other="\n".join(f"let cut_{m}=take_member(&mut box.{m})" for m in sorted(right)) or "say 0"
            entry=RECORD+"if true\n"+then+"\nelse\n"+other+"\nend\n"
            for restored in masks:
                valid=restored==(left|right)
                tail="".join(f'restore_member(&mut box.{m},bytes_from("r"))\n' for m in sorted(restored))
                source=entry+tail+"let whole=move(box)\n"
                with self.subTest(left=left,right=right,restored=restored):
                    if valid:
                        emit_c(source)
                    else:
                        with self.assertRaises(RivetError):
                            emit_c(source)

    def test_whole_borrow_and_invalid_partial_projection_rejected(self):
        for source in (
            DECL+"fn show(x:&Box):i64=x.id\n"+RECORD[len(DECL):]+TAKE+"say show(&box)\n",
            DECL+"struct Outer\nfield inner:Box\nfield id:i64\nend\n"+RECORD[len(DECL):]+"let p=Outer(move(box),2)\nlet x=take_member(&mut p.inner.data[0])\n",
            RECORD+TAKE+"let r=view(&box.data,0,0)\n",
            RECORD+"let x=take_member(&mut box.data)\nlet v=view(&box.sibling,0,1)\nrestore_member(&mut box.data,move(x))\n",
        ):
            with self.subTest(source=source),self.assertRaises(RivetError):
                emit_c(source)


@unittest.skipUnless(CC,"C compiler required")
class PartialExecution(unittest.TestCase):
    def run_native(self,source,expected,*,level="2",sanitize=False):
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder)
            exe=root/("partial.exe" if os.name=="nt" else "partial")
            if sanitize:
                c=root/"partial.c"
                c.write_text(emit_c(source),encoding="utf-8")
                subprocess.run([CC,"-std=c11","-O"+level,"-DRIVET_TRACK_HEAP","-fsanitize=undefined","-fno-sanitize-recover=all",str(c),"-o",str(exe)],check=True,timeout=45)
            else:
                build_native(source,exe,compiler=CC,opt_level=level)
            p=subprocess.run([str(exe)],capture_output=True,timeout=10)
            self.assertEqual((p.returncode,p.stdout.splitlines(),p.stderr),(0,[x.encode() for x in expected],b""))

    def test_extract_siblings_restore_and_transfer_whole(self):
        source=RECORD+TAKE+"""say_utf8(&extracted)
say_utf8(&box.sibling)
box.id=8
box.id+=4
say box.id
if true
    let view_sibling=view(&box.sibling,0,1)
    say i64(view_sibling[0])
end
restore_member(&mut box.data,move(extracted))
let all=move(box)
say_utf8(&all.data)
say_utf8(&all.sibling)
say all.id
"""
        for level in ("0","2","3"):
            self.run_native(source,["a","b","12","98","a","b","12"],level=level)

    def test_branch_maybe_missing_restore_drops_live_or_absent_field(self):
        source=DECL+"""fn work(flag:bool):i64
    let a=bytes_from("a")
    let b=bytes_from("b")
    let box=Box(move(a),move(b),7)
    if flag
        let x=take_member(&mut box.data)
        say_utf8(&x)
    end
    say_utf8(&box.sibling)
    restore_member(&mut box.data,bytes_from("fresh"))
    let all=move(box)
    say_utf8(&all.data)
    return all.id
end
say work(true)
say work(false)
"""
        self.run_native(source,["a","b","fresh","7","b","fresh","7"])
        if sys.platform.startswith("linux"):
            self.run_native(source,["a","b","fresh","7","b","fresh","7"],sanitize=True)

    def test_restore_in_both_branches_and_match(self):
        source=RECORD+TAKE+"""if true
    restore_member(&mut box.data,bytes_from("yes"))
else
    restore_member(&mut box.data,bytes_from("no"))
end
let prior=take_member(&mut box.data)
"""
        source="enum Choice\n    Yes\n    No\nend\n"+source+"""match Choice.Yes
case Choice.Yes
    restore_member(&mut box.data,bytes_from("match"))
case Choice.No
    restore_member(&mut box.data,bytes_from("other"))
end
let whole=move(box)
say_utf8(&prior)
say_utf8(&whole.data)
say_utf8(&whole.sibling)
"""
        self.run_native(source,["yes","match","b"])

    def test_multiple_missing_and_loop_local_cleanup(self):
        source=RECORD+TAKE+"""let y=take_member(&mut box.sibling)
say_utf8(&extracted)
say_utf8(&y)
say box.id
restore_member(&mut box.data,bytes_from("x"))
say_utf8(&box.data)
for i in 0..3
    let loop_a=bytes_from("a")
    let loop_b=bytes_from("b")
    let local=Box(move(loop_a),move(loop_b),i)
    let previous=take_member(&mut local.data)
    say_utf8(&local.sibling)
    if i==0
        continue
    end
    break
end
"""
        self.run_native(source,["a","b","7","x","b","b"])
        if sys.platform.startswith("linux"):
            self.run_native(source,["a","b","7","x","b","b"],sanitize=True)

    def test_generic_and_module_linked_owned_members(self):
        source="""struct Cell[T]
field value:T
field count:i64
end
let body=bytes_from("generic")
let value=Cell[bytes](move(body),4)
let cut=take_member(&mut value.value)
say value.count
restore_member(&mut value.value,move(cut))
say_utf8(&value.value)
"""
        self.run_native(source,["4","generic"])
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder)
            (root/"packet.rvt").write_text(DECL+"""fn make():Box
let a=bytes_from("module")
let b=bytes_from("sibling")
return Box(move(a),move(b),8)
end
""",encoding="utf-8")
            source='import "packet.rvt" as packet\nlet value=packet.make()\nlet cut=take_member(&mut value.data)\nsay_utf8(&cut)\nsay_utf8(&value.sibling)\nrestore_member(&mut value.data,move(cut))\nsay value.id\n'
            executable=root/("module.exe" if os.name=="nt" else "module")
            build_native(source,executable,compiler=CC,filename=str(root/"main.rvt"),module_root=root)
            result=subprocess.run([str(executable)],capture_output=True,timeout=10)
            self.assertEqual((result.returncode,result.stdout.splitlines(),result.stderr),(0,[b"module",b"sibling",b"8"],b""))

    def test_nested_owner_member_and_function_return_cleanup(self):
        source=DECL+"""struct Outer
field child:Box
field label:bytes
end
fn extract(x:Outer):Box
    let child=take_member(&mut x.child)
    say_utf8(&x.label)
    return move(child)
end
"""+RECORD[len(DECL):]+"""let label=bytes_from("label")
let outer=Outer(move(box),move(label))
let child=extract(move(outer))
say_utf8(&child.data)
say_utf8(&child.sibling)
"""
        self.run_native(source,["label","a","b"])
        if sys.platform.startswith("linux"):
            self.run_native(source,["label","a","b"],sanitize=True)

"""Checked dynamic vector removal, relocation and recursive owner cleanup."""
import os
from pathlib import Path
import random
import shutil
import subprocess
import sys
import tempfile
import unittest

from rivet.errors import RivetError
from rivet.native import build_native, emit_c, emit_library

CC=next((x for x in ("clang","gcc","cc") if shutil.which(x)),None)
SCALAR="let items:Vec[i64]=vec()\npush(&mut items,42)\n"
OWNED="let items:Vec[bytes]=vec()\nlet a=bytes_from(\"a\")\npush(&mut items,move(a))\n"

class RemovalChecks(unittest.TestCase):
    def test_loans_types_and_owned_result(self):
        for op in ("remove_at","swap_remove"):
            for source in (
                SCALAR+f"say {op}(&items,0)\n",
                SCALAR+f"say {op}(&mut items,true)\n",
                SCALAR+f"say {op}(&mut items)\n",
                SCALAR+f"say {op}(&mut items,len(items)-1)\n",
                SCALAR+f"let v=view(&items,0,1)\nsay {op}(&mut items,0)\n",
                SCALAR+f"let a=move(items)\nsay {op}(&mut items,0)\n",
                OWNED+f"{op}(&mut items,0)\n",
                f"fn f(v:&Vec[i64]):i64={op}(&mut v,0)\n",
                f"fn f(v:&mut Vec[i64]):i64\nrequires {op}(&mut v,0)==1\nreturn 1\nend\n",
            ):
                with self.subTest(op=op,source=source),self.assertRaises(RivetError):
                    emit_c(source)
            with self.assertRaises(RivetError):
                emit_library(f"fn f(x:i64):i64\n"+SCALAR+f"return {op}(&mut items,0)\nend\n",["f"])

@unittest.skipUnless(CC,"C compiler required")
class RemovalExecution(unittest.TestCase):
    def execute(self,source,*,sanitized=False):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            exe=root/("remove.exe" if os.name=="nt" else "remove")
            if sanitized:
                c=root/"remove.c"
                c.write_text(emit_c(source),encoding="utf8")
                subprocess.run([CC,"-std=c11","-O2","-DRIVET_TRACK_HEAP","-fsanitize=undefined","-fno-sanitize-recover=all",str(c),"-o",str(exe)],check=True,timeout=60)
            else:
                build_native(source,exe,compiler=CC)
            return subprocess.run([str(exe)],capture_output=True,timeout=20)

    def assert_native(self,source,expected):
        for sanitized in (False,True) if sys.platform.startswith("linux") else (False,):
            result=self.execute(source,sanitized=sanitized)
            self.assertEqual((result.returncode,result.stdout.splitlines(),result.stderr),(0,[str(x).encode() for x in expected],b""))

    def test_independent_random_list_oracle(self):
        rng=random.Random(5300)
        model=[]
        source=["let items:Vec[i64]=vec()"]
        expected=[]
        for _ in range(240):
            if not model or rng.random()<0.43:
                value=rng.randrange(-1000,1001)
                model.append(value)
                source.append(f"push(&mut items,{value})")
            else:
                index=rng.randrange(len(model))
                swap=rng.randrange(2)
                old=model[index]
                if swap:
                    model[index]=model[-1]
                    model.pop()
                else:
                    model.pop(index)
                source.append(f"say {'swap_remove' if swap else 'remove_at'}(&mut items,{index})")
                expected.append(old)
            source.append("say len(items)")
            expected.append(len(model))
        source.append("for i in 0..len(items)\nsay items[i]\nend")
        self.assert_native("\n".join(source)+"\n",expected+model)

    def test_index_once_capacity_and_copyable_values(self):
        source="""fn index(counter:&mut i64):i64
counter+=1
return 1
end
let count=0
let items:Vec[str]=vec()
reserve(&mut items,8)
push(&mut items,"a")
push(&mut items,"b")
push(&mut items,"c")
say remove_at(&mut items,index(&mut count))
say count
say items[1]
say swap_remove(&mut items,0)
say items[0]
say capacity(&items)>=8
"""
        self.assert_native(source,["b",1,"c","a","c","true"])

    def test_nested_owned_records_enum_and_reuse(self):
        source="""struct Packet
field data:bytes
field serial:i64
end
enum Event
Message(Packet)
Empty
end
fn make(n:i64):Packet
let data=buffer(1)
data[0]=u8(n)
return Packet(move(data),n)
end
fn remove(v:&mut Vec[Packet],index:i64):Packet=remove_at(&mut v,index)
fn serial(p:&Packet):i64=p.serial
let items:Vec[Packet]=vec()
for i in 1..6
let p=make(i)
push(&mut items,move(p))
end
let second=remove(&mut items,1)
say second.serial
let first=swap_remove(&mut items,0)
say first.serial
say serial(&items[0])
say serial(&items[1])
say serial(&items[2])
let last=remove_at(&mut items,2)
say last.serial
let p=make(9)
push(&mut items,move(p))
say serial(&items[2])
let nested:Vec[Vec[Packet]]=vec()
push(&mut nested,move(items))
let moved=swap_remove(&mut nested,0)
say len(moved)
let events:Vec[Event]=vec()
let e=Event.Message(move(second))
push(&mut events,move(e))
let empty=Event.Empty
push(&mut events,move(empty))
let obtained=remove_at(&mut events,0)
match move(obtained)
case Event.Message(msg)
say msg.serial
case Event.Empty
say 0
end
clear(&mut events)
"""
        self.assert_native(source,[2,1,5,3,4,4,9,3,2])

    def test_numeric_and_projected_generic_storage(self):
        source="""struct Bucket[T]
field rows:Vec[T]
field label:bytes
end
fn remove[T](v:&mut Vec[T],i:i64):T=swap_remove(&mut v,i)
let items:Vec[f64]=vec()
push(&mut items,1.5)
push(&mut items,2.25)
push(&mut items,3.75)
let label=bytes_from("ok")
let b=Bucket[f64](move(items),move(label))
say remove[f64](&mut b.rows,0)
say b.rows[0]
say remove_at(&mut b.rows,1)
say_utf8(&b.label)
"""
        self.assert_native(source,["1.5","3.75","2.25","ok"])

    def test_checked_bounds(self):
        for op in ("remove_at","swap_remove"):
            for init,index in (("let items:Vec[i64]=vec()\n",0),(SCALAR,-1),(SCALAR,1)):
                with self.subTest(op=op,index=index):
                    result=self.execute(init+f"say {op}(&mut items,{index})\n")
                    self.assertNotEqual(result.returncode,0)
                    self.assertIn(b"index",result.stderr.lower())

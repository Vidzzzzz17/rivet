"""Checked insertion with exclusive loans and relocation of unique owners."""
import random
import unittest

from rivet.errors import RivetError
from rivet.native import emit_c, emit_library
import test_native_vector_remove as harness

CC, SCALAR, OWNED = harness.CC, harness.SCALAR, harness.OWNED

class InsertionChecks(unittest.TestCase):
    def test_rejected_aliases_types_and_effects(self):
        for source in (
            SCALAR+"insert_at(&items,0,2)\n",
            SCALAR+"insert_at(&mut items,true,2)\n",
            SCALAR+"insert_at(&mut items,0,true)\n",
            SCALAR+"insert_at(&mut items,0)\n",
            SCALAR+"insert_at(&mut items,len(items),2)\n",
            SCALAR+"insert_at(&mut items,0,items[0])\n",
            SCALAR+"let s=view(&items,0,1)\ninsert_at(&mut items,0,2)\n",
            OWNED+"let b=bytes_from(\"b\")\ninsert_at(&mut items,0,b)\n",
            "fn f(v:&mut Vec[i64]):i64\nrequires insert_at(&mut v,0,1)==1\nreturn 1\nend\n",
        ):
            with self.subTest(source=source),self.assertRaises(RivetError):
                emit_c(source)
        with self.assertRaises(RivetError):
            emit_library("fn f(x:i64):i64\n"+SCALAR+"return insert_at(&mut items,0,x)\nend\n",["f"])

# Reuse the native/sanitizer execution harness without inheriting its tests.
@unittest.skipUnless(CC,"C compiler required")
class InsertionExecution(unittest.TestCase):
    execute=harness.RemovalExecution.execute
    assert_native=harness.RemovalExecution.assert_native

    def test_independent_mixed_oracle(self):
        rng=random.Random(5400)
        model=[]; source=["let items:Vec[i64]=vec()"]; expected=[]
        for _ in range(300):
            if not model or rng.random()<0.61:
                i=rng.randrange(len(model)+1); value=rng.randrange(-999,1000)
                model.insert(i,value)
                source.append(f"say insert_at(&mut items,{i},{value})")
                expected.append(len(model))
            else:
                i=rng.randrange(len(model))
                expected.append(model[i])
                if rng.randrange(2):
                    model[i]=model[-1];model.pop()
                    source.append(f"say swap_remove(&mut items,{i})")
                else:
                    model.pop(i)
                    source.append(f"say remove_at(&mut items,{i})")
        source.append("for i in 0..len(items)\nsay items[i]\nend")
        self.assert_native("\n".join(source)+"\n",expected+model)

    def test_argument_order_and_bounds(self):
        code="""fn next(counter:&mut i64):i64
counter+=1
return counter-1
end
let counter=0
let items:Vec[i64]=vec()
say insert_at(&mut items,next(&mut counter),next(&mut counter))
say counter
say items[0]
"""
        self.assert_native(code,[1,2,1])
        for index in (-1,2):
            r=self.execute(SCALAR+f"insert_at(&mut items,{index},idiv(1,0))\n")
            self.assertNotEqual(r.returncode,0)
            self.assertIn(b"insertion index",r.stderr)

    def test_owned_nested_reallocation_and_cleanup(self):
        code="""struct Packet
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
let events:Vec[Event]=vec()
for i in 1..18
let p=make(i)
let e=Event.Message(move(p))
insert_at(&mut events,0,move(e))
end
let empty=Event.Empty
insert_at(&mut events,8,move(empty))
let outer:Vec[Vec[Event]]=vec()
insert_at(&mut outer,0,move(events))
let items=remove_at(&mut outer,0)
let removed=remove_at(&mut items,0)
match move(removed)
case Event.Message(p)
say p.serial
case Event.Empty
say 0
end
let middle=remove_at(&mut items,7)
match move(middle)
case Event.Message(p)
say p.serial
case Event.Empty
say 0
end
say len(items)
clear(&mut items)
"""
        self.assert_native(code,[17,0,16])

    def test_generic_projected_copyable_and_owner_values(self):
        code="""struct Bucket[T]
field rows:Vec[T]
field label:bytes
end
fn insert[T](v:&mut Vec[T],i:i64,x:T):i64=insert_at(&mut v,i,x)
let rows:Vec[f64]=vec()
let label=bytes_from("ok")
let b=Bucket[f64](move(rows),move(label))
reserve(&mut b.rows,16)
say insert[f64](&mut b.rows,0,2.5)
say insert_at(&mut b.rows,0,1.25)
say insert_at(&mut b.rows,2,3.75)
say b.rows[0]
say b.rows[1]
say b.rows[2]
say capacity(&b.rows)>=16
say_utf8(&b.label)
let bytes:Vec[bytes]=vec()
let a=bytes_from("a")
insert_at(&mut bytes,0,move(a))
let c=bytes_from("c")
insert_at(&mut bytes,0,move(c))
let first=remove_at(&mut bytes,0)
say_utf8(&first)
"""
        self.assert_native(code,[1,2,3,"1.25","2.5","3.75","true","ok","c"])

    def test_empty_and_end_insertion(self):
        self.assert_native("""let items:Vec[str]=vec()
say insert_at(&mut items,0,"start")
say insert_at(&mut items,1,"end")
say insert_at(&mut items,1,"middle")
say items[0]
say items[1]
say items[2]
""",[1,2,3,"start","middle","end"])
        r=self.execute("let items:Vec[i64]=vec()\ninsert_at(&mut items,1,2)\n")
        self.assertNotEqual(r.returncode,0)
        self.assertIn(b"insertion index",r.stderr)

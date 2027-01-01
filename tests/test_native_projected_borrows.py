"""Whole-root loans for checked field and indexed native projections."""
from pathlib import Path
import os
import shutil
import subprocess
import tempfile
import unittest
from rivet.errors import RivetError
from rivet.native import build_native,emit_c

CC=next((x for x in ("clang","gcc","cc") if shutil.which(x)),None)
DECL="struct Packet\nfield data:bytes\nfield count:i64\nend\n"
INIT='let v:Vec[Packet]=vec()\nlet data=bytes_from("abc")\nlet p=Packet(move(data),1)\npush(&mut v,move(p))\n'


class ProjectedChecks(unittest.TestCase):
    def test_reject_alias_escape_and_stale_addresses(self):
        for s in [
            DECL+INIT+'append_bytes(&mut v[0].data,&v[0].data)\n',
            DECL+'fn f(a:&mut i64,b:&mut i64):i64=a+b\n'+INIT+'say f(&mut v[0].count,&mut v[0].count)\n',
            DECL+'fn f(a:&mut i64,b:&Vec[Packet]):i64=a+len(b)\n'+INIT+'say f(&mut v[0].count,&v)\n',
            DECL+'fn f(a:&i64,b:Vec[Packet]):i64=a\n'+INIT+'say f(&v[0].count,move(v))\n',
            DECL+'fn f(a:&i64,b:i64):i64=a+b\n'+INIT+'say f(&v[0].count,clear(&mut v))\n',
            DECL+'fn f(a:&mut i64,b:i64):i64=a+b\n'+INIT+'say f(&mut v[0].count,len(v))\n',
            DECL+'fn consume(x:Vec[Packet]):i64=0\n'+INIT+'say_utf8(&v[consume(move(v))].data)\n',
            DECL+INIT+'say_utf8(&v[clear(&mut v)].data)\n',
            DECL+INIT+'let b=&v[0].data\n',
            DECL+INIT+'let b=view(&v[0].data,0,1)\nclear(&mut v)\n',
            DECL+INIT+'let b=view(&mut v[0].data,0,1)\nsay len(v)\n',
            DECL+INIT+'let b=view(&v[0].data,0,1)\nlet moved=move(v)\n',
            DECL+INIT+'let b=view(&v[0].data,0,1)\nlet p2=pop(&mut v)\n',
            DECL+'fn bad(p:&Packet):i64=resize(&mut p.data,4)\n',
            'fn bad(s:&Slice[u8]):i64=mutate(&mut s[0])\nfn mutate(x:&mut u8):i64=1\n',
            'fn mutate(x:&mut i64):i64=1\nlet a=[1,2]\nlet s=view(&a,0,1)\nsay mutate(&mut s[0])\n',
            DECL+INIT+'say_utf8(&v[0].count)\n',
            DECL+INIT+'say_utf8(&v[0].missing)\n',
            DECL+INIT+'say_utf8(&v[true].data)\n',
            DECL+INIT+'say_utf8(&v[0].data[0])\n',
        ]:
            with self.subTest(source=s),self.assertRaises(RivetError):
                emit_c(s)


@unittest.skipUnless(CC,"C compiler required")
class ProjectedExecution(unittest.TestCase):
    def run_src(self,source,*,module=None,tracked=True):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            entry=root/"main.rvt"
            entry.write_text(source,encoding="utf-8")
            if module:
                (root/"helpers.rvt").write_text(module,encoding="utf-8")
            c=root/"test.c"
            c.write_text(emit_c(source,filename=str(entry),module_root=root),encoding="utf-8")
            exe=root/("test.exe" if os.name=="nt" else "test")
            flags=["-DRIVET_TRACK_HEAP"] if tracked else []
            subprocess.run([CC,"-std=c11","-O2",*flags,str(c),"-o",str(exe)],check=True,timeout=60)
            return subprocess.run([str(exe)],capture_output=True,timeout=15)

    def checked(self,source,expected,**kwargs):
        p=self.run_src(source,**kwargs)
        self.assertEqual(p.returncode,0,p.stderr)
        self.assertEqual(p.stdout.replace(b"\r\n",b"\n"),expected)
        self.assertEqual(p.stderr,b"")

    def test_demo_zero_copy_growth_and_lexical_view(self):
        self.checked(Path("examples/systems/projected_borrows.rvt").read_text(encoding="utf-8"),b"hello world\n42\n11\nHello world\n42\n")

    def test_index_evaluation_once_and_left_to_right(self):
        self.checked("""fn index(counter:&mut i64):i64
let old_counter=counter
counter+=1
return old_counter
end
fn put(x:&mut i64,value:i64):i64
x=value
return x
end
let v=[10,20,30]
let counter=0
say put(&mut v[index(&mut counter)],counter)
say counter
say v[0]
say v[1]
""",b"1\n1\n1\n20\n")

    def test_nested_owned_vector_operations_and_module_function(self):
        module="fn change[T](item:&mut Vec[T],value:T):i64=push(&mut item,value)\n"
        self.checked('import "helpers.rvt" as h\n'+"""let v:Vec[Vec[i64]]=vec()
let item:Vec[i64]=vec()
push(&mut v,move(item))
say h.change[i64](&mut v[0],42)
say sum_range(&v[0],0,1)
say clear(&mut v[0])
say clear(&mut v)
""",b"1\n42\n0\n0\n",module=module)

    def test_slice_projection_reborrow_and_field_reference(self):
        self.checked("""fn bump(x:&mut i64):i64
x+=1
return x
end
let a=[5,6,7]
if true
let view_part=view(&mut a,1,3)
say bump(&mut view_part[0])
end
say a[1]
""",b"7\n7\n")

    def test_bounds_are_checked_before_call(self):
        for index in ("-1","100"):
            p=self.run_src(DECL+INIT+f"say_utf8(&v[{index}].data)\n",tracked=False)
            self.assertEqual(p.returncode,1,p.stderr)
            self.assertEqual(p.stdout,b"")
            self.assertIn(b"index out of bounds",p.stderr)

    def test_owned_pop_from_nested_vector_field(self):
        self.checked("""struct Group
field children:Vec[bytes]
end
let items:Vec[bytes]=vec()
let text=bytes_from("child")
push(&mut items,move(text))
let group=Group(move(items))
let result_value=pop(&mut group.children)
say_utf8(&result_value)
say len(group.children)
""",b"child\n0\n")

    def test_two_shared_projections_and_disjoint_roots(self):
        self.checked(DECL+"""fn both(x:&i64,y:&i64):i64=x+y
fn set(x:&mut i64,y:&i64):i64
x=y
return x
end
"""+INIT+"""let d=bytes_from("other")
let other=Packet(move(d),9)
say both(&v[0].count,&v[0].count)
say set(&mut v[0].count,&other.count)
say both(&v[0].count,&other.count)
""",b"2\n9\n18\n")

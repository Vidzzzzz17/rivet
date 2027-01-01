"""Nested native owner transfer, guarded operations and recursive cleanup."""
from pathlib import Path
import os
import shutil
import subprocess
import tempfile
import unittest

from rivet.errors import RivetError
from rivet.native import emit_c

CC = next((x for x in ("clang", "gcc", "cc") if shutil.which(x)), None)
V = 'let v:Vec[bytes]=vec()\nlet item=bytes_from("test")\n'
N = "let v:Vec[Vec[i64]]=vec()\nlet item:Vec[i64]=vec()\n"


class NestedChecks(unittest.TestCase):
    def test_explicit_transfer_and_type_guards(self):
        for code in [
            V+"push(&mut v,item)\n",
            V+"push(&mut v,move(item))\nsay len(item)\n",
            V+"push(&mut v,move(item))\npush(&mut v,move(item))\n",
            V+"push(&mut v,move(v))\n",
            V+"push(&v,move(item))\n",
            N+"push(&mut v,move(v))\n",
            N+"let b=bytes_from(\"b\")\npush(&mut v,move(b))\n",
            V+"let b:Vec[i64]=pop(&mut v)\n",
            V+"pop(&mut v)\n",
            V+"let p=v[0]\n",
            V+"v[0]=item\n",
            V+"v[0]+=item\n",
            V+"let p=view(&v,0,0)\n",
            V+"let p=view(&mut v,0,0)\n",
            V+"fill_range(&mut v,0,0,item)\n",
            V+"copy_within(&mut v,0,0,0)\n",
            V+"let src:Vec[bytes]=vec()\ncopy_range(&mut v,0,&src,0,0)\n",
            V+"sum_range(&v,0,0)\n",
            V+"let p=view(&item,0,1)\npush(&mut v,move(item))\n",
            V+"for i in 0..2\npush(&mut v,move(item))\nend\n",
            "fn bad(v:&Vec[bytes]):bytes=pop(&mut v)\n",
            "fn bad(v:&mut Vec[bytes], b:&mut bytes):i64=push(&mut v,move(b))\n",
            "fn bad(v:&mut Vec[bytes]):i64\nrequires clear(&mut v)==0\nreturn 0\nend\n",
            "fn bad(v:&Slice[bytes]):i64=len(v)\n",
            "let v:Vec[&bytes]=vec()\n",
            "struct Bad\nfield items:Vec[bytes]\nend\n",
            "enum Bad\nSome(Vec[bytes])\nend\n",
        ]:
            with self.subTest(code=code), self.assertRaises(RivetError):
                emit_c(code)


@unittest.skipUnless(CC, "installed C compiler required")
class NestedExecution(unittest.TestCase):
    def run_tracked(self, source, *, module=None):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            entry = root/"main.rvt"
            entry.write_text(source, encoding="utf-8")
            if module:
                (root/"helpers.rvt").write_text(module, encoding="utf-8")
            c = root/"test.c"
            c.write_text(emit_c(source, filename=str(entry), module_root=root), encoding="utf-8")
            exe = root/("test.exe" if os.name=="nt" else "test")
            subprocess.run([CC,"-std=c11","-O2","-DRIVET_TRACK_HEAP",str(c),"-o",str(exe)],check=True,timeout=60)
            return subprocess.run([str(exe)],capture_output=True,timeout=15)

    def assert_output(self, source, output, **kwargs):
        p = self.run_tracked(source, **kwargs)
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(p.stdout.replace(b"\r\n",b"\n"),output)
        self.assertEqual(p.stderr,b"")

    def test_native_demo_and_generic_transfer(self):
        self.assert_output(Path("examples/systems/nested_vectors.rvt").read_text(encoding="utf-8"), b"2\nworld\n0\n42\n")

    def test_recursive_cleanup_growth_and_reuse(self):
        self.assert_output("""let batches:Vec[Vec[Vec[bytes]]]=vec()
for i in 0..200
let batch:Vec[Vec[bytes]]=vec()
for j in 0..7
let messages:Vec[bytes]=vec()
let message=bytes_from("hello")
push(&mut messages,move(message))
push(&mut batch,move(messages))
end
push(&mut batches,move(batch))
end
let recent=pop(&mut batches)
let message_list=pop(&mut recent)
let value=pop(&mut message_list)
say_utf8(&value)
let previous=capacity(&batches)
say clear(&mut batches)
say capacity(&batches)==previous
let empty:Vec[Vec[bytes]]=vec()
push(&mut batches,move(empty))
say len(batches)
""",b"hello\n0\ntrue\n1\n")

    def test_early_cleanup_owned_parameters_and_return(self):
        self.assert_output("""fn create():Vec[bytes]
let list:Vec[bytes]=vec()
let text=bytes_from("one")
push(&mut list,move(text))
return move(list)
end
fn consume(v:Vec[Vec[bytes]]):bytes
for i in 0..5
let words=create()
let tree:Vec[Vec[bytes]]=vec()
push(&mut tree,move(words))
if i==0
continue
end
if i==1
break
end
end
let words=pop(&mut v)
return pop(&mut words)
end
let v:Vec[Vec[bytes]]=vec()
for i in 0..4
let words=create()
push(&mut v,move(words))
end
let output=consume(move(v))
say_utf8(&output)
""", b"one\n")

    def test_module_nested_owner_return(self):
        module="""fn make():Vec[Vec[bytes]]
let outer:Vec[Vec[bytes]]=vec()
let inner:Vec[bytes]=vec()
let msg=bytes_from("module")
push(&mut inner,move(msg))
push(&mut outer,move(inner))
return move(outer)
end
"""
        self.assert_output('import "helpers.rvt" as helpers\nlet v=helpers.make()\nlet inner=pop(&mut v)\nlet msg=pop(&mut inner)\nsay_utf8(&msg)\n',b"module\n",module=module)

    def test_empty_pop_traps(self):
        result=self.run_tracked("let v:Vec[bytes]=vec()\nlet b=pop(&mut v)\n")
        self.assertEqual(result.returncode,1)
        self.assertIn(b"pop from empty vector",result.stderr)

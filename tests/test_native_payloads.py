"""Tagged value variants and exhaustive, lexical payload binding."""
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
from rivet.errors import RivetError
from rivet.native import build_native, emit_c

CC=next((c for c in ("clang","gcc","cc") if shutil.which(c)),None)
DECL="enum E\n A(i64)\n B\nend\n"

class PayloadTypeTests(unittest.TestCase):
    def test_bad_constructors_patterns_and_ownership(self):
        cases=[
            "enum E\n A(bytes)\nend\n",
            "enum E\n A(&i64)\nend\n",
            "enum E\n A(E)\nend\n",
            DECL+"let x=E.A\n",
            DECL+"let x=E.A(true)\n",
            DECL+"let x=E.A()\n",
            DECL+"let x=E.B(1)\n",
            DECL+"match E.A(1)\ncase E.A\nsay 1\ncase E.B\nsay 0\nend\n",
            DECL+"match E.A(1)\ncase E.A(2)\nsay 1\ncase E.B\nsay 0\nend\n",
            DECL+"match E.A(1)\ncase E.A(x)\nsay x\ncase E.B(x)\nsay 0\nend\n",
            DECL+"match E.A(1)\ncase E.A(x)\nsay x\nend\n",
            DECL+"match E.A(1)\ncase E.A(x)\nsay x\ncase E.B\nsay 0\nend\nsay x\n",
            DECL+"say E.A(1)==E.A(1)\n",
        ]
        for src in cases:
            with self.subTest(src=src),self.assertRaises(RivetError):
                emit_c(src)

@unittest.skipUnless(CC,"C compiler required")
class PayloadExecutionTests(unittest.TestCase):
    def run_src(self,src,root,**kwargs):
        path=root/("test.exe" if os.name=="nt" else "test")
        build_native(src,path,compiler=CC,**kwargs)
        return subprocess.run([str(path)],capture_output=True,cwd=root,timeout=15)

    def test_example(self):
        src=Path("examples/systems/payloads.rvt").read_text(encoding="utf-8")
        with tempfile.TemporaryDirectory() as tmp:
            r=self.run_src(src,Path(tmp))
        self.assertEqual(r.returncode,0,r.stderr)
        self.assertEqual(r.stdout.splitlines(),[b"42",b"-1",b"0",b"negative length"])

    def test_value_copy_and_generic(self):
        src=DECL+"""struct Box
field value:E
end
fn identity[T](x:T):T
return x
end
let box=Box(identity[E](E.A(43)))
let copy=box
box.value=E.B
match copy.value
case E.A(n)
say n
case E.B
say 0
end
"""
        with tempfile.TemporaryDirectory() as tmp:
            r=self.run_src(src,Path(tmp))
        self.assertEqual(r.returncode,0,r.stderr)
        self.assertEqual(r.stdout.splitlines(),[b"43"])

    def test_imported_payload_type_and_pattern(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            (root/"types.rvt").write_text("struct Header\nfield size:i64\nend\n",encoding="utf-8")
            (root/"result.rvt").write_text('import "types.rvt" as t\nenum E\n A(t.Header)\n B\nend\nfn get():E\nreturn E.A(t.Header(17))\nend\n',encoding="utf-8")
            src='import "result.rvt" as r\nmatch r.get()\ncase r.E.A(header)\nsay header.size\ncase r.E.B\nsay 0\nend\n'
            r=self.run_src(src,root,filename=str(root/"main.rvt"),module_root=root)
            self.assertEqual(r.returncode,0,r.stderr)
            self.assertEqual(r.stdout.splitlines(),[b"17"])
if __name__=="__main__":
    unittest.main()

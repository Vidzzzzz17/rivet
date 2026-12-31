"""Resizable unique byte memory and exact Unicode validation."""
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
from rivet.native import build_native, emit_c
from rivet.errors import RivetError

CC=next((c for c in ("clang","gcc","cc") if shutil.which(c)),None)

class DynamicTypes(unittest.TestCase):
    def test_borrow_and_effect_guards(self):
        for src in [
            'let b=buffer(1)\nresize(&b,2)\n',
            'let b=buffer(1)\nappend_bytes(&mut b,&b)\n',
            'let b=buffer(1)\nlet c=move(b)\nresize(&mut b,2)\n',
            'fn f(b:&bytes):i64\nreturn resize(&mut b,1)\nend\n',
            'fn f(b:&mut bytes):i64\nrequires resize(&mut b,2)==2\nreturn 1\nend\n',
            'fn f(b:&bytes):i64\nrequires say_utf8(&b)==1\nreturn 1\nend\n',
        ]:
            with self.subTest(src=src),self.assertRaises(RivetError):
                emit_c(src)

@unittest.skipUnless(CC,"C compiler required")
class DynamicExecution(unittest.TestCase):
    def run_src(self,src,root):
        exe=root/("test.exe" if os.name=="nt" else "test")
        build_native(src,exe,compiler=CC)
        return subprocess.run([str(exe)],cwd=root,capture_output=True,timeout=15)

    def test_dynamic_utf8_and_resize(self):
        src=Path("examples/systems/dynamic_text.rvt").read_text(encoding="utf-8")
        with tempfile.TemporaryDirectory() as tmp:
            r=self.run_src(src,Path(tmp))
        self.assertEqual(r.returncode,0,r.stderr)
        self.assertEqual(r.stdout, "true\nHello, दुनिया\n7\n0\n1\n".encode("utf-8"))

    def test_utf8_validation_matches_reference(self):
        vectors=[b"",b"a",b"\0",b"\xc0\x80",b"\xc2",b"\xe0\x80\x80",b"\xed\xa0\x80",b"\xf0\x8f\xbf\xbf",b"\xf4\x90\x80\x80",b"\xf5\x80\x80\x80",b"\xff",b"\xc2\x80",b"\xf4\x8f\xbf\xbf", "🌍".encode()]
        lines=[]
        expected=[]
        for i,data in enumerate(vectors):
            name=f"b{i}"
            lines.append(f"let {name}=buffer({len(data)})")
            lines.extend(f"{name}[{j}]=u8({b})" for j,b in enumerate(data))
            lines.append(f"say is_utf8(&{name})")
            try:
                data.decode("utf-8")
                expected.append(b"true")
            except UnicodeDecodeError:
                expected.append(b"false")
        with tempfile.TemporaryDirectory() as tmp:
            r=self.run_src("\n".join(lines)+"\n",Path(tmp))
        self.assertEqual(r.returncode,0,r.stderr)
        self.assertEqual(r.stdout.splitlines(),expected)

    def test_index_store_rechecks_after_rhs_resize(self):
        for op in ("=", "+="):
            with self.subTest(op=op),tempfile.TemporaryDirectory() as tmp:
                r=self.run_src("let b=buffer(1)\nb[0] "+op+" u8(resize(&mut b,0))\n",Path(tmp))
                self.assertNotEqual(r.returncode,0)
                self.assertIn(b"index out of bounds",r.stderr)
        with tempfile.TemporaryDirectory() as tmp:
            r=self.run_src("let b=buffer(1)\nb[0]=u8(resize(&mut b,3))\nsay b[0]\n",Path(tmp))
            self.assertEqual(r.stdout.splitlines(),[b"3"])
            self.assertEqual(r.returncode,0,r.stderr)

    def test_resize_and_output_failures(self):
        for src,expected in [
            ('let b=buffer(1)\nresize(&mut b,-1)\n',b"buffer length"),
            ('let b=buffer(1)\nresize(&mut b,16777217)\n',b"buffer length"),
            ('let b=buffer(16777216)\nlet c=buffer(1)\nappend_bytes(&mut b,&c)\n',b"buffer length"),
            ('let b=buffer(1)\nb[0]=u8(255)\nsay_utf8(&b)\n',b"invalid UTF-8"),
        ]:
            with self.subTest(src=src),tempfile.TemporaryDirectory() as tmp:
                r=self.run_src(src,Path(tmp))
                self.assertNotEqual(r.returncode,0)
                self.assertIn(expected,r.stderr)
                self.assertEqual(r.stdout,b"")

if __name__=="__main__":
    unittest.main()

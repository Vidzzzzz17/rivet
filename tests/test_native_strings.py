"""Native immutable UTF-8 strings, bounded owned copies and safe borrow writes."""
from pathlib import Path
import os
import shutil
import subprocess
import tempfile
import unittest

from rivet.errors import RivetError
from rivet.native import build_native, emit_c

CC = next((c for c in ("clang", "gcc", "cc") if shutil.which(c)), None)


class StringTypeTests(unittest.TestCase):
    def test_invalid_types_and_loans(self):
        cases = [
            'let s:str=1\n',
            'say "x"+1\n',
            'say "x"+"y"\n',
            'say "x"<"y"\n',
            'say "x"==1\n',
            'let a=["a","b"]\n',
            'let s="abc"\ns[0]=u8(1)\n',
            'say "abc"[true]\n',
            'say "abc"[0..true]\n',
            'let b=bytes_from(1)\n',
            'let b=bytes_from("x")\nlet s:str=b\n',
            'let b=bytes_from("abc")\nlet c=slice_bytes(b,0,1)\n',
            'let b=bytes_from("abc")\nlet c=slice_bytes(&mut b,0,1)\n',
            'let b=bytes_from("abc")\ncopy_into(&mut b,0,&b,0,1)\n',
            'let b=bytes_from("abc")\nlet c=buffer(1)\ncopy_into(&b,0,&c,0,1)\n',
            'let b=bytes_from("abc")\nlet c=move(b)\nlet d=slice_bytes(&b,0,1)\n',
            'fn f(x:&bytes,y:&bytes):i64\nrequires copy_into(&mut x,0,&y,0,1)==1\nreturn 1\nend\n',
            'fn consume(x:bytes):i64\nreturn len(x)\nend\nlet b=bytes_from("abc")\nlet c=slice_bytes(&b,0,consume(move(b)))\n',
        ]
        for src in cases:
            with self.subTest(src=src), self.assertRaises(RivetError):
                emit_c(src)

    def test_literal_limit_and_escape(self):
        with self.assertRaisesRegex(RivetError, "16 KiB"):
            emit_c('say "'+"a"*16385+'"\n')
        c=emit_c('say "café"\n')
        self.assertIn(r'\xc3\xa9',c)
        self.assertNotIn("café",c)


@unittest.skipUnless(CC,"C compiler required")
class StringExecutionTests(unittest.TestCase):
    def run_src(self,src,root,args=(),**kwargs):
        path=root/("test.exe" if os.name=="nt" else "test")
        build_native(src,path,compiler=CC,**kwargs)
        return subprocess.run([str(path),*args],cwd=root,capture_output=True,timeout=10)

    def test_example(self):
        src=Path("examples/systems/strings.rvt").read_text(encoding="utf-8")
        with tempfile.TemporaryDirectory() as tmp:
            result=self.run_src(src,Path(tmp))
        self.assertEqual(result.returncode,0,result.stderr)
        self.assertEqual(result.stdout,"Hello\ncafé\n12\n72\ntrue\n5\n5\n".encode()+b"\0caf\xc3\xa9\0")

    def test_utf8_and_embedded_nul_static_lifetime(self):
        src=r"""
struct Label
field text:str
end
fn get():str
    let local=Label("A\0🌍Z")
    return local.text[1..6]
end
let s=get()
say len(s)
say s
say s[1]
say s=="\0🌍"
say s!=""
say len(s[5..5])
"""
        with tempfile.TemporaryDirectory() as tmp:
            result=self.run_src(src,Path(tmp))
        self.assertEqual(result.returncode,0,result.stderr)
        self.assertEqual(result.stdout,b"5\n\0"+ "🌍".encode()+b"\n240\ntrue\ntrue\n0\n")

    def test_buffer_copies_do_not_alias_and_empty_ranges(self):
        src="""let a=bytes_from("abc")
let b=slice_bytes(&a,0,3)
b[0]=u8(255)
say a[0]
say b[0]
let dst=buffer(6)
say copy_into(&mut dst,2,&b,0,3)
say dst[2]
say dst[1]
let empty=slice_bytes(&b,3,3)
say len(empty)
say copy_into(&mut dst,6,&empty,0,0)
"""
        with tempfile.TemporaryDirectory() as tmp:
            result=self.run_src(src,Path(tmp))
        self.assertEqual(result.returncode,0,result.stderr)
        self.assertEqual(result.stdout.splitlines(),[b"97",b"255",b"3",b"255",b"0",b"0",b"0"])

    def test_checked_failures(self):
        cases=[
            ('say "café"[0..4]\n',b"splits UTF-8"),
            ('say "🌍"[1..4]\n',b"splits UTF-8"),
            ('say "x"[0..9223372036854775807]\n',b"slice range out of bounds"),
            ('say "x"[-1..1]\n',b"slice range out of bounds"),
            ('say "x"[1..0]\n',b"slice range out of bounds"),
            ('say "x"[1]\n',b"index out of bounds"),
            ('let a=bytes_from("abc")\nlet b=slice_bytes(&a,0,4)\n',b"slice range out of bounds"),
            ('let a=bytes_from("abc")\nlet b=buffer(1)\ncopy_into(&mut b,0,&a,0,2)\n',b"destination slice range"),
            ('let a=bytes_from("abc")\nlet b=buffer(1)\ncopy_into(&mut b,9223372036854775807,&a,0,0)\n',b"destination slice range"),
        ]
        for src,expected in cases:
            with self.subTest(src=src),tempfile.TemporaryDirectory() as tmp:
                r=self.run_src(src,Path(tmp))
                self.assertNotEqual(r.returncode,0)
                self.assertIn(expected,r.stderr)

    def test_large_binary_slice_preserves_surroundings(self):
        src="""let p=bytes_from("input.bin")
let source=read_file(&p,65536)
let piece=slice_bytes(&source,128,65408)
let target=buffer(65536)
say copy_into(&mut target,128,&piece,0,len(piece))
let output=bytes_from("output.bin")
say write_file_new(&output,&target)
"""
        data=bytes(range(256))*256
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            (root/"input.bin").write_bytes(data)
            result=self.run_src(src,root)
            self.assertEqual(result.returncode,0,result.stderr)
            self.assertEqual(result.stdout.splitlines(),[b"65280",b"65536"])
            self.assertEqual((root/"input.bin").read_bytes(),data)
            self.assertEqual((root/"output.bin").read_bytes(),bytes(128)+data[128:65408]+bytes(128))

    def test_native_literal_filepath_and_binary_write(self):
        src='let p=bytes_from("new.bin")\nlet data=bytes_from("a\\0é")\nsay write_file_new(&p,&data)\n'
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            r=self.run_src(src,root)
            self.assertEqual(r.returncode,0,r.stderr)
            self.assertEqual((root/"new.bin").read_bytes(),b"a\0\xc3\xa9")
            self.assertEqual(r.stdout.splitlines(),[b"4"])


if __name__=="__main__":
    unittest.main()

"""Checked native Unicode scalar encoding against independent Python bytes."""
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

class Utf8EncodingChecks(unittest.TestCase):
    def test_types_borrows_and_effects(self):
        base="let b=buffer(8)\n"
        for source in (
            base+"say utf8_width(u32(1))\n",
            base+"say utf8_store(&b,0,1)\n",
            base+"say utf8_store(&mut b,true,1)\n",
            base+"say utf8_store(&mut b,0,u32(1))\n",
            base+"say utf8_store(&mut b,resize(&mut b,1),1)\n",
            base+"say utf8_store(&mut b,0,i64(b[0]))\n",
            base+"let s=view(&b,0,4)\nsay utf8_store(&mut s,0,1)\n",
            "let a=[1,2]\nsay utf8_store(view(&mut a,0,2),0,1)\n",
            "fn f(n:i64):i64\nrequires utf8_width(n)==1\nreturn n\nend\n",
            "fn f(n:i64):i64=utf8_width(n)\nlet p=parallel_pair(f,1,f,2)\n",
        ):
            with self.subTest(source=source),self.assertRaises(RivetError): emit_c(source)
        with self.assertRaises(RivetError):
            emit_library("fn f(n:i64):i64=utf8_width(n)\n",["f"])
        emit_c("""fn handler(req:&bytes,res:&mut bytes):bool
resize(&mut res,4)
utf8_store(&mut res,0,127757)
return true
end
let host=bytes_from("127.0.0.1")
say tcp_serve(&host,1234,handler,1,4,4,100)==ServerStatus.Ok
""")

@unittest.skipUnless(CC,"native C compiler required")
class Utf8EncodingExecution(unittest.TestCase):
    def execute(self,source,fixture=None):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);exe=root/("encode.exe" if os.name=="nt" else "encode")
            if fixture is not None: (root/"corpus.bin").write_bytes(fixture)
            if sys.platform.startswith("linux"):
                c=root/"encode.c";c.write_text(emit_c(source),encoding="utf-8")
                subprocess.run([CC,"-std=c11","-O2","-DRIVET_TRACK_HEAP","-fsanitize=undefined",
                                "-fno-sanitize-recover=all",str(c),"-o",str(exe)],check=True,timeout=60)
            else: build_native(source,exe,compiler=CC,opt_level="3")
            return subprocess.run([str(exe)],cwd=root,capture_output=True,timeout=15)

    def test_independent_encoding_oracle(self):
        rng=random.Random(67)
        scalars=[0,1,0x7f,0x80,0x7ff,0x800,0xd7ff,0xe000,0xffff,0x10000,0x10ffff]
        for _ in range(500):
            x=rng.randrange(0x110000)
            if not 0xd800<=x<=0xdfff: scalars.append(x)
        fixture=b"".join(x.to_bytes(4,"big") for x in scalars)
        expected=bytearray()
        for cp in scalars:
            b=chr(cp).encode()
            expected.extend(bytes([len(b),len(b)])+b"\xa5\xa5"+b+b"\xa5"*(6-len(b)))
        source="""let path=bytes_from("corpus.bin")
let input=read_file(&path,65536)
let output=buffer(8)
let pos=0
while pos<len(input)
    let scalar=i64(load_u32_be(&input,pos))
    for i in 0..8
        output[i]=u8(165)
    end
    let width=utf8_width(scalar)
    write_byte(u8(width))
    if true
        let span=view(&mut output,1,7)
        write_byte(u8(utf8_store(&mut span,1,scalar)))
    end
    let cp=-1
    let next=-1
    let status=utf8_decode(view(&output,2,2+width),0,&mut cp,&mut next)
    if status!=Utf8Status.Ok or cp!=scalar or next!=width
        exit_status(3)
    end
    for i in 0..8
        write_byte(output[i])
    end
    pos=pos+4
end
"""
        p=self.execute(source,fixture)
        self.assertEqual(p.returncode,0,p.stderr)
        self.assertEqual(p.stdout,bytes(expected))

    def test_invalid_scalars_and_bounds(self):
        for source,reason in (
            ("say utf8_width(-1)\n","invalid Unicode scalar"),
            ("say utf8_width(55296)\n","invalid Unicode scalar"),
            ("say utf8_width(57343)\n","invalid Unicode scalar"),
            ("let b=buffer(4)\nsay utf8_store(&mut b,0,1114112)\n","invalid Unicode scalar"),
            ("let b=buffer(4)\nsay utf8_store(&mut b,0,9223372036854775807)\n","invalid Unicode scalar"),
            ("let b=buffer(4)\nsay utf8_store(&mut b,-1,65)\n","store out of bounds"),
            ("let b=buffer(4)\nsay utf8_store(&mut b,1,127757)\n","store out of bounds"),
            ("let b=buffer(0)\nsay utf8_store(&mut b,0,0)\n","store out of bounds"),
            ("let b=buffer(4)\nsay utf8_store(view(&mut b,1,3),0,2344)\n","store out of bounds"),
            ("let b=buffer(4)\nsay utf8_store(&mut b,9223372036854775807,65)\n","store out of bounds"),
        ):
            with self.subTest(source=source):
                p=self.execute(source)
                self.assertNotEqual(p.returncode,0)
                self.assertIn(reason.encode(),p.stderr)
                self.assertFalse(p.stdout)

    @unittest.skipUnless(sys.platform.startswith("linux"),"Linux trap containment fixture")
    def test_no_partial_writes(self):
        generated,_=emit_library("fn answer():i64=42\n",["answer"])
        fixture=r'''
static uint8_t data[]={1,2,3,4};
int main(void) {
    static const uint8_t expected[]={1,2,3,4};
    jmp_buf trap;
    rv_trap_target=&trap;
    if (setjmp(trap)==0) {
        rv_utf8_store(data,4,1,127757,1);
        return 1;
    }
    if (memcmp(data,expected,4)) return 2;
    if (setjmp(trap)==0) {
        rv_utf8_store(data,4,0,55296,1);
        return 3;
    }
    if (memcmp(data,expected,4)) return 4;
    if (setjmp(trap)==0) {
        rv_utf8_store(NULL,0,0,0,1);
        return 5;
    }
    rv_trap_target=NULL;
    return memcmp(data,expected,4)!=0;
}
'''
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);c=root/"trap.c";exe=root/"trap"
            c.write_text(generated+fixture,encoding="utf-8")
            subprocess.run([CC,"-std=c11","-O2","-fsanitize=undefined","-fno-sanitize-recover=all",
                            str(c),"-o",str(exe)],check=True,timeout=60)
            p=subprocess.run([str(exe)],capture_output=True,timeout=10)
            self.assertEqual(p.returncode,0,p.stderr)

"""Independent binary comparison/search oracles and borrow boundaries."""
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

class ByteSequenceChecks(unittest.TestCase):
    def test_types_and_loans(self):
        for text in (
            "say bytes_equal(a,&b)",
            "say bytes_compare(&mut a,&b)",
            "say bytes_find(&a,&b,true)",
            "say bytes_find(&a,&b,resize(&mut a,2))",
            "say bytes_find(&a,&b,resize(&mut b,2))",
            "say bytes_equal(&a,view(&mut a,0,2))",
            "let v=view(&mut a,0,2)\nsay bytes_equal(&a,&b)",
            "let v=[1,2]\nsay bytes_equal(view(&v,0,2),&b)",
            "let result:bool=bytes_compare(&a,&b)",
        ):
            with self.subTest(text=text),self.assertRaises(RivetError):
                emit_c("let a=buffer(4)\nlet b=buffer(4)\n"+text+"\n")

    def test_effect_boundaries(self):
        for source in (
            "fn f(a:&bytes):i64\nrequires bytes_equal(&a,&a)\nreturn 1\nend\n",
            "fn f(n:i64):i64\nlet a=buffer(2)\nreturn bytes_find(&a,&a,0)\nend\nlet p=parallel_pair(f,1,f,2)\n",
        ):
            with self.assertRaises(RivetError): emit_c(source)
        with self.assertRaises(RivetError):
            emit_library("fn f(a:&Slice[u8]):i64=bytes_find(&a,&a,0)\n",["f"])
        emit_c("""fn handler(req:&bytes,res:&mut bytes):bool
let pattern=bytes_from("x")
return bytes_find(&req,&pattern,0)>=0
end
let host=bytes_from("127.0.0.1")
say tcp_serve(&host,1234,handler,1,2,2,100)==ServerStatus.Ok
""")

@unittest.skipUnless(CC,"native C compiler required")
class ByteSequenceExecution(unittest.TestCase):
    def execute(self,source,sanitized=False,fixture=None):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);exe=root/("bytes.exe" if os.name=="nt" else "bytes")
            if fixture is not None:
                (root/"corpus.bin").write_bytes(fixture)
            if sanitized:
                c=root/"bytes.c";c.write_text(emit_c(source),encoding="utf-8")
                subprocess.run([CC,"-std=c11","-O2","-DRIVET_TRACK_HEAP",
                                "-fsanitize=undefined","-fno-sanitize-recover=all",
                                str(c),"-o",str(exe)],check=True,timeout=90)
            else:
                build_native(source,exe,compiler=CC,opt_level="3")
            return subprocess.run([str(exe)],cwd=root,capture_output=True,timeout=15)

    def test_independent_oracle_random_binary_spans(self):
        rng=random.Random(65)
        cases=[(b"",b""),(b"",b"a"),(b"abc",b""),(b"abc",b"abc"),
               (b"\x00\xff\x80",b"\xff"),(b"\x80",b"\x7f"),
               (b"aaaaab",b"aaab"),(b"ababa",b"aba"),(b"abc",b"abcdef")]
        for i in range(75):
            a=bytes(rng.randrange(256) for _ in range(rng.randrange(0,33)))
            if i%3==0:
                x,y=sorted((rng.randrange(len(a)+1),rng.randrange(len(a)+1)))
                b=a[x:y]
            else:
                b=bytes(rng.randrange(256) for _ in range(rng.randrange(0,12)))
            cases.append((a,b))
        # Feed independent binary cases as runtime data rather than generating
        # thousands of unrolled statements for an optimizer to process.
        corpus=bytearray();expected=[]
        def boolean(x): return "true" if x else "false"
        for a,b in cases:
            for start in sorted({0,len(a),rng.randrange(len(a)+1)}):
                corpus.extend(bytes((len(a),len(b),start)))
                corpus.extend(a)
                corpus.extend(b)
                expected.extend([boolean(a==b),str((a>b)-(a<b)),
                                 boolean(a.startswith(b)),boolean(a.endswith(b)),
                                 str(a.find(b,start))])
        source="""let path=bytes_from("corpus.bin")
let data=read_file(&path,65536)
let pos=0
while pos<len(data)
    let an=i64(data[pos])
    let bn=i64(data[pos+1])
    let start=i64(data[pos+2])
    let a=view(&data,pos+3,pos+3+an)
    let b=view(&data,pos+3+an,pos+3+an+bn)
    say bytes_equal(&a,&b)
    say bytes_compare(&a,&b)
    say bytes_starts_with(&a,&b)
    say bytes_ends_with(&a,&b)
    say bytes_find(&a,&b,start)
    pos=pos+3+an+bn
end
"""
        p=self.execute(source,sys.platform.startswith("linux"),fixture=bytes(corpus))
        self.assertEqual(p.returncode,0,p.stderr)
        self.assertEqual(p.stdout.decode().splitlines(),expected)

    def test_adversarial_prefix_and_maximum_needle(self):
        # 262144 repeated bytes, 65536-byte needle with last byte different.
        # A quadratic scan would perform billions of comparisons.
        source="""let data=buffer(262144)
let needle=buffer(65536)
data[262143]=u8(1)
needle[65535]=u8(1)
say bytes_find(&data,&needle,0)
data[262143]=u8(0)
say bytes_find(&data,&needle,0)
say bytes_find(&data,view(&needle,0,0),262144)
say bytes_find(&data,view(&needle,65535,65536),0)
say bytes_equal(&data,&data)
if true
    let sub=view(&data,0,2)
    say bytes_compare(&sub,&sub)
end
"""
        p=self.execute(source,sys.platform.startswith("linux"))
        self.assertEqual(p.returncode,0,p.stderr)
        self.assertEqual(p.stdout.splitlines(),b"196608 -1 262144 -1 true 0".split())

    def test_explicit_search_bounds(self):
        for source,reason in (
            ("let a=buffer(2)\nlet b=buffer(0)\nsay bytes_find(&a,&b,-1)\n","offset out of bounds"),
            ("let a=buffer(2)\nlet b=buffer(0)\nsay bytes_find(&a,&b,3)\n","offset out of bounds"),
            ("let a=buffer(0)\nlet b=buffer(65537)\nsay bytes_find(&a,&b,0)\n","needle exceeds 65536"),
        ):
            with self.subTest(source=source):
                p=self.execute(source)
                self.assertNotEqual(p.returncode,0)
                self.assertIn(reason.encode(),p.stderr)
                self.assertFalse(p.stdout)

    @unittest.skipUnless(sys.platform.startswith("linux"),"Linux sanitizer null-span fixture")
    def test_null_empty_descriptor_and_heap_balance(self):
        generated,_=emit_library("fn answer():i64=42\n",["answer"])
        fixture=r'''
int main(void) {
    if (!rv_bytes_equal(NULL,0,NULL,0)) return 1;
    if (rv_bytes_compare(NULL,0,NULL,0)!=0) return 2;
    if (!rv_bytes_starts_with(NULL,0,NULL,0)) return 3;
    if (!rv_bytes_ends_with(NULL,0,NULL,0)) return 4;
    if (rv_bytes_find(NULL,0,NULL,0,0,1)!=0) return 5;
    static const uint8_t a[]={0,0,0,255}, b[]={0,255}, c[]={255,0};
    if (rv_bytes_find(a,4,b,2,0,1)!=2) return 6;
    if (rv_bytes_find(a,4,c,2,0,1)!=-1) return 7;
    return rv_heap_live!=0;
}
'''
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);c=root/"null.c";exe=root/"null"
            c.write_text(generated+fixture,encoding="utf-8")
            subprocess.run([CC,"-std=c11","-O2","-DRIVET_TRACK_HEAP","-fsanitize=undefined",
                            "-fno-sanitize-recover=all",str(c),"-o",str(exe)],check=True,timeout=60)
            p=subprocess.run([str(exe)],capture_output=True,timeout=10)
            self.assertEqual(p.returncode,0,p.stderr)

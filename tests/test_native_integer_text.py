"""Checked integer text conversion with independent radix oracles."""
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
MIN=-(2**63)
MAX=2**63-1
DIGITS="0123456789abcdefghijklmnopqrstuvwxyz"

def format_base(value,base):
    n=abs(value);result=""
    while n:
        n,d=divmod(n,base);result=DIGITS[d]+result
    return (("-" if value<0 else "")+(result or "0")).encode("ascii")

def parse_oracle(raw,base):
    if not 2<=base<=36: return "base",12345
    if raw[:1] in (b"+",b"-"): digits=raw[1:]
    else: digits=raw
    allowed=DIGITS[:base].encode()+DIGITS[:base].upper().encode()
    if not digits or any(d not in allowed for d in digits): return "syntax",12345
    n=int(raw,base)
    return ("ok",n) if MIN<=n<=MAX else ("overflow",12345)

class IntegerTextChecks(unittest.TestCase):
    def test_types_and_effects(self):
        base="let b=buffer(70)\nlet out=0\n"
        for src in (
            base+"say parse_i64(&mut b,10,&mut out)==IntParseStatus.Ok\n",
            base+"say parse_i64(&b,true,&mut out)==IntParseStatus.Ok\n",
            base+"say parse_i64(&b,10,&out)==IntParseStatus.Ok\n",
            base+"say parse_i64(&b,resize(&mut b,1),&mut out)==IntParseStatus.Ok\n",
            base+"say format_i64(&b,0,1,10)\n",
            base+"say format_i64(&mut b,0,true,10)\n",
            base+"say format_i64(&mut b,0,1,resize(&mut b,5))\n",
            base+"let v=view(&b,0,1)\nsay format_i64(&mut v,0,1,10)\n",
            "fn f(n:i64):i64\nrequires i64_text_width(n,10)==1\nreturn n\nend\n",
            "fn f(n:i64):i64=i64_text_width(n,10)\nlet p=parallel_pair(f,1,f,2)\n",
        ):
            with self.subTest(src=src),self.assertRaises(RivetError): emit_c(src)
        with self.assertRaises(RivetError):
            emit_library("fn f(n:i64):i64=i64_text_width(n,10)\n",["f"])
        emit_c("fn identity[T](x:T):T=x\nlet s=identity[IntParseStatus](IntParseStatus.Ok)\nsay s==IntParseStatus.Ok\n")
        emit_c("""fn handler(req:&bytes,res:&mut bytes):bool
let n=0
if parse_i64(&req,10,&mut n)!=IntParseStatus.Ok
    return false
end
resize(&mut res,i64_text_width(n,16))
format_i64(&mut res,0,n,16)
return true
end
let host=bytes_from("127.0.0.1")
say tcp_serve(&host,1234,handler,1,64,64,100)==ServerStatus.Ok
""")

@unittest.skipUnless(CC,"native C compiler required")
class IntegerTextExecution(unittest.TestCase):
    def execute(self,source,fixture=None):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);exe=root/("integer.exe" if os.name=="nt" else "integer")
            if fixture is not None: (root/"corpus.bin").write_bytes(fixture)
            if sys.platform.startswith("linux"):
                c=root/"integer.c";c.write_text(emit_c(source),encoding="utf-8")
                subprocess.run([CC,"-std=c11","-O2","-DRIVET_TRACK_HEAP","-fsanitize=undefined",
                                "-fno-sanitize-recover=all",str(c),"-o",str(exe)],check=True,timeout=60)
            else: build_native(source,exe,compiler=CC,opt_level="3")
            return subprocess.run([str(exe)],cwd=root,capture_output=True,timeout=15)

    def test_parse_python_oracle(self):
        rng=random.Random(68);cases=[]
        for base in range(2,37):
            for value in (MIN,MAX,MIN-1,MAX+1,-1,0,1):
                cases.append((base,format_base(value,base)))
            for _ in range(10):
                n=rng.randrange(MIN,MAX+1)
                raw=format_base(n,base)
                if n>=0 and rng.randrange(2): raw=b"+"+raw
                if rng.randrange(2): raw=raw.upper()
                cases.append((base,raw))
        cases.extend((10,raw) for raw in (b"",b"+",b"-",b"-0",b"00012",b" 1",b"1 ",b"1_2",b"1\x002",
            b"922337203685477580899999x",b"9"*100,b"\xff",b"++1",b"--1"))
        cases.extend([(0,b"1"),(1,b"1"),(37,b"1"),(255,b"1"),(2,b"2"),(16,b"0x2"),(36,b"Z")])
        corpus=bytearray();expected=[]
        for base,raw in cases:
            corpus.extend(bytes([base,len(raw)]));corpus.extend(raw)
            status,value=parse_oracle(raw,base);expected.extend([status,str(value)])
        source="""let path=bytes_from("corpus.bin")
let input=read_file(&path,65536)
let pos=0
while pos<len(input)
    let base=i64(input[pos])
    let n=i64(input[pos+1])
    let data=view(&input,pos+2,pos+2+n)
    let out=12345
    let status=parse_i64(&data,base,&mut out)
    match status
        case IntParseStatus.Ok
            say "ok"
        case IntParseStatus.InvalidBase
            say "base"
        case IntParseStatus.InvalidSyntax
            say "syntax"
        case IntParseStatus.Overflow
            say "overflow"
    end
    say out
    pos=pos+2+n
end
"""
        p=self.execute(source,bytes(corpus))
        self.assertEqual(p.returncode,0,p.stderr)
        self.assertEqual(p.stdout.decode().splitlines(),expected)

    def test_format_python_oracle_and_roundtrip(self):
        rng=random.Random(69)
        cases=[(base,n) for base in range(2,37)
               for n in [MIN,MAX,0,-1,1]+[rng.randrange(MIN,MAX+1) for _ in range(10)]]
        corpus=b"".join(bytes([base])+n.to_bytes(8,"little",signed=True) for base,n in cases)
        expected=bytearray()
        for base,n in cases:
            raw=format_base(n,base)
            expected.extend(bytes([len(raw),len(raw)])+b"\xa5\xa5"+raw+b"\xa5"*(68-len(raw)))
        source="""let path=bytes_from("corpus.bin")
let input=read_file(&path,65536)
let pos=0
let output=buffer(70)
while pos<len(input)
    let base=i64(input[pos])
    let value=load_i64_le(&input,pos+1)
    let width=i64_text_width(value,base)
    for i in 0..70
        output[i]=u8(165)
    end
    write_byte(u8(width))
    if true
        let view1=view(&mut output,1,69)
        write_byte(u8(format_i64(&mut view1,1,value,base)))
    end
    let n=0
    if parse_i64(view(&output,2,2+width),base,&mut n)!=IntParseStatus.Ok or n!=value
        exit_status(4)
    end
    for i in 0..70
        write_byte(output[i])
    end
    pos=pos+9
end
"""
        p=self.execute(source,corpus)
        self.assertEqual(p.returncode,0,p.stderr)
        self.assertEqual(p.stdout,bytes(expected))

    def test_invalid_format_traps(self):
        for source,reason in (
            ("say i64_text_width(1,-1)\n","radix out of range"),
            ("say i64_text_width(1,37)\n","radix out of range"),
            ("let b=buffer(4)\nsay format_i64(&mut b,0,1,1)\n","radix out of range"),
            ("let b=buffer(4)\nsay format_i64(&mut b,-1,1,10)\n","store out of bounds"),
            ("let b=buffer(4)\nsay format_i64(&mut b,0,12345,10)\n","store out of bounds"),
            ("let b=buffer(0)\nsay format_i64(&mut b,0,0,2)\n","store out of bounds"),
            ("let b=buffer(4)\nsay format_i64(view(&mut b,1,3),0,123,10)\n","store out of bounds"),
        ):
            with self.subTest(source=source):
                p=self.execute(source)
                self.assertNotEqual(p.returncode,0)
                self.assertIn(reason.encode(),p.stderr)
                self.assertFalse(p.stdout)

    @unittest.skipUnless(sys.platform.startswith("linux"),"Linux UBSan containment fixture")
    def test_no_partial_write_and_null_input(self):
        generated,_=emit_library("fn answer():i64=42\n",["answer"])
        fixture=r'''
static uint8_t data[]={1,2,3,4};
int main(void) {
    static const uint8_t expected[]={1,2,3,4};
    int64_t n=99;
    if (rv_parse_i64(NULL,0,10,&n)!=RV_PARSE_INT_INVALID_SYNTAX || n!=99) return 1;
    jmp_buf trap;
    rv_trap_target=&trap;
    if (setjmp(trap)==0) { rv_format_i64(data,4,0,12345,10,1); return 2; }
    if (memcmp(data,expected,4)) return 3;
    if (setjmp(trap)==0) { rv_format_i64(data,4,0,1,37,1); return 4; }
    if (memcmp(data,expected,4)) return 5;
    if (setjmp(trap)==0) { rv_format_i64(NULL,0,0,0,10,1); return 6; }
    rv_trap_target=NULL;
    return 0;
}
'''
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);c=root/"trap.c";exe=root/"trap"
            c.write_text(generated+fixture,encoding="utf-8")
            subprocess.run([CC,"-std=c11","-O2","-fsanitize=undefined","-fno-sanitize-recover=all",
                            str(c),"-o",str(exe)],check=True,timeout=60)
            p=subprocess.run([str(exe)],capture_output=True,timeout=10)
            self.assertEqual(p.returncode,0,p.stderr)

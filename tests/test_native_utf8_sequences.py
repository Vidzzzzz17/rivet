"""Strict UTF-8 borrowed-span validation and transactional scalar decoding."""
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

class Utf8Checks(unittest.TestCase):
    def test_types_and_borrow_conflicts(self):
        base="let input=buffer(4)\nlet scalar=0\nlet next=0\n"
        for text in (
            "say utf8_count(input)",
            "say utf8_validate(&mut input)",
            "say utf8_decode(&input,true,&mut scalar,&mut next)==Utf8Status.Ok",
            "say utf8_decode(&input,0,&mut scalar,&mut scalar)==Utf8Status.Ok",
            "say utf8_decode(&input,resize(&mut input,1),&mut scalar,&mut next)==Utf8Status.Ok",
            "say utf8_decode(&input,0,&scalar,&mut next)==Utf8Status.Ok",
            "let b=[1,2]\nsay utf8_count(view(&b,0,2))",
            "let v=view(&mut input,0,4)\nsay utf8_count(&input)",
        ):
            with self.subTest(text=text),self.assertRaises(RivetError):
                emit_c(base+text+"\n")

    def test_effect_boundaries(self):
        with self.assertRaises(RivetError):
            emit_c("fn f(b:&bytes):i64\nrequires utf8_validate(&b)\nreturn 1\nend\n")
        with self.assertRaises(RivetError):
            emit_c("fn f(n:i64):i64\nlet b=buffer(1)\nreturn utf8_count(&b)\nend\nlet p=parallel_pair(f,1,f,2)\n")
        with self.assertRaises(RivetError):
            emit_library("fn f(b:&Slice[u8]):i64=utf8_count(&b)\n",["f"])
        emit_c("fn identity[T](s:T):T=s\nlet status=identity[Utf8Status](Utf8Status.Ok)\n"
               "say status==Utf8Status.Ok\n")
        # Existing contract validation remains valid for the original API.
        emit_c("fn f(b:&bytes):i64\nrequires is_utf8(&b)\nreturn 1\nend\n")
        emit_c("""fn handler(req:&bytes,res:&mut bytes):bool
return utf8_validate(&req)
end
let host=bytes_from("127.0.0.1")
say tcp_serve(&host,1234,handler,1,2,2,100)==ServerStatus.Ok
""")

@unittest.skipUnless(CC,"native C compiler required")
class Utf8Execution(unittest.TestCase):
    def execute(self,source,fixture=None):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);exe=root/("utf8.exe" if os.name=="nt" else "utf8")
            if fixture is not None: (root/"corpus.bin").write_bytes(fixture)
            if sys.platform.startswith("linux"):
                c=root/"utf8.c";c.write_text(emit_c(source),encoding="utf-8")
                subprocess.run([CC,"-std=c11","-O2","-DRIVET_TRACK_HEAP","-fsanitize=undefined",
                                "-fno-sanitize-recover=all",str(c),"-o",str(exe)],check=True,timeout=60)
            else:
                build_native(source,exe,compiler=CC,opt_level="3")
            return subprocess.run([str(exe)],cwd=root,capture_output=True,timeout=15)

    def test_python_codec_oracle(self):
        rng=random.Random(66)
        cases=[b"",b"\x00",b"\xc0\x80",b"\xc1\xbf",b"\xe0\x9f\xbf",
               b"\xed\xa0\x80",b"\xed\xbf\xbf",b"\xf0\x8f\xbf\xbf",
               b"\xf4\x90\x80\x80",b"\xf5\x80\x80\x80",b"\xe2\x82",
               b"\xf0\x9f\x8c",b"\xe2A\xac",b"\x80A",b"A\xffB",
               "नमस्ते 🌍\x00".encode(), "\x7f\u0080\u07ff\u0800\ud7ff\ue000\uffff\U00010000\U0010ffff".encode()]
        cases.extend(bytes([v]) for v in range(256))
        for _ in range(100):
            cases.append(bytes(rng.randrange(256) for _ in range(rng.randrange(1,17))))
            values=[]
            for _ in range(rng.randrange(1,7)):
                cp=rng.randrange(0x110000)
                values.append(chr(cp if not 0xd800<=cp<=0xdfff else 0x20))
            cases.append("".join(values).encode())
        corpus=bytearray();expected=[]
        for b in cases:
            corpus.append(len(b));corpus.extend(b)
            try: count=len(b.decode("utf-8","strict"))
            except UnicodeDecodeError: count=-1
            expected.extend(["true" if count>=0 else "false",str(count)])
            for offset in range(len(b)+1):
                if offset==len(b):
                    expected.extend(["end","-17","-19"]);continue
                for width in range(1,min(4,len(b)-offset)+1):
                    try: value=b[offset:offset+width].decode("utf-8","strict")
                    except UnicodeDecodeError: continue
                    if len(value)==1:
                        expected.extend(["ok",str(ord(value)),str(offset+width)]);break
                else: expected.extend(["invalid","-17","-19"])
        source="""let path=bytes_from("corpus.bin")
let input=read_file(&path,65536)
let pos=0
while pos<len(input)
    let n=i64(input[pos])
    let b=view(&input,pos+1,pos+1+n)
    say utf8_validate(&b)
    say utf8_count(&b)
    let bound=n+1
    for offset in 0..bound
        let cp=-17
        let next=-19
        let status=utf8_decode(&b,offset,&mut cp,&mut next)
        match status
            case Utf8Status.Ok
                say "ok"
            case Utf8Status.End
                say "end"
            case Utf8Status.InvalidEncoding
                say "invalid"
            case Utf8Status.InvalidOffset
                say "offset"
        end
        say cp
        say next
    end
    pos=pos+1+n
end
"""
        p=self.execute(source,bytes(corpus))
        self.assertEqual(p.returncode,0,p.stderr)
        self.assertEqual(p.stdout.decode().splitlines(),expected)

    def test_error_outputs_and_original_validation(self):
        source="""let b=bytes_from("A🌍")
let cp=17
let next=19
say is_utf8(&b)
say utf8_count(&b)
say utf8_decode(&b,-1,&mut cp,&mut next)==Utf8Status.InvalidOffset
say utf8_decode(&b,9223372036854775807,&mut cp,&mut next)==Utf8Status.InvalidOffset
say utf8_decode(&b,2,&mut cp,&mut next)==Utf8Status.InvalidEncoding
say utf8_decode(&b,len(b),&mut cp,&mut next)==Utf8Status.End
say cp
say next
say utf8_decode(view(&b,1,5),0,&mut cp,&mut next)==Utf8Status.Ok
say cp
say next
b[1]=u8(255)
say is_utf8(&b)
say utf8_validate(&b)
say utf8_count(&b)
"""
        p=self.execute(source)
        self.assertEqual(p.returncode,0,p.stderr)
        self.assertEqual(p.stdout.splitlines(),b"true 2 true true true true 17 19 true 127757 4 false false -1".split())

    @unittest.skipUnless(sys.platform.startswith("linux"),"Linux UBSan null descriptor")
    def test_null_empty_and_truncated_outputs(self):
        generated,_=emit_library("fn answer():i64=42\n",["answer"])
        fixture=r'''
int main(void) {
    int64_t cp=100,next=200;
    if (rv_utf8_count(NULL,0)!=0) return 1;
    if (rv_utf8_decode(NULL,0,0,&cp,&next)!=RV_UTF8_END) return 2;
    if (rv_utf8_decode(NULL,0,-1,&cp,&next)!=RV_UTF8_INVALID_OFFSET) return 3;
    static const uint8_t truncated[]={0xf0,0x9f,0x8c};
    if (rv_utf8_decode(truncated,3,0,&cp,&next)!=RV_UTF8_INVALID_ENCODING) return 4;
    return cp!=100 || next!=200;
}
'''
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);c=root/"null.c";exe=root/"null"
            c.write_text(generated+fixture,encoding="utf-8")
            subprocess.run([CC,"-std=c11","-O2","-fsanitize=undefined","-fno-sanitize-recover=all",
                            str(c),"-o",str(exe)],check=True,timeout=60)
            p=subprocess.run([str(exe)],capture_output=True,timeout=10)
            self.assertEqual(p.returncode,0,p.stderr)

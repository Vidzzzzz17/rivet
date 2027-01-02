"""Portable checked binary field loads and stores, including borrowed views."""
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
BASE="let data=buffer(8)\n"

class BinaryChecks(unittest.TestCase):
    def test_types_mutability_and_active_loans(self):
        for src in (
            BASE+"say load_u16_be(data,0)\n",
            BASE+"say load_u16_be(&mut data,0)\n",
            BASE+"say store_u32_le(&data,0,u32(3))\n",
            BASE+"say store_u32_le(&mut data,0,3)\n",
            BASE+"say store_u16_le(&mut data,0,u32(3))\n",
            BASE+"say load_u16_le(&data,true)\n",
            BASE+"let s=view(&data,0,4)\nsay store_u16_be(&mut s,0,u16(3))\n",
            BASE+"let s=view(&data,0,4)\nsay store_u16_be(&mut data,0,u16(3))\n",
            BASE+"say store_u16_be(&mut data,len(data),u16(3))\n",
            BASE+"say store_u16_be(view(&mut data,0,4),0,u16(data[0]))\n",
            BASE+"say load_u16_le(&data,resize(&mut data,1))\n",
            "let a=[1,2,3]\nsay load_u16_be(view(&a,0,2),0)\n",
            BASE+"let s=view(&mut data,0,4)\nsay load_u16_le(s,0)\n",
            BASE+"let answer:u16=load_u32_le(&data,0)\n",
        ):
            with self.subTest(src=src),self.assertRaises(RivetError):
                emit_c(src)

    def test_effect_boundaries_and_handler_compatibility(self):
        for src in (
            "fn f(data:&bytes):i64\nrequires load_u16_be(&data,0)==u16(3)\nreturn 1\nend\n",
            "fn f(data:&mut bytes):i64\nrequires store_u16_be(&mut data,0,u16(3))==2\nreturn 1\nend\n",
            "fn f(n:i64):i64\nlet a=[u8(1),u8(2)]\nreturn i64(load_u16_be(view(&a,0,2),0))\nend\nlet p=parallel_pair(f,1,f,2)\n",
        ):
            with self.subTest(src=src),self.assertRaises(RivetError): emit_c(src)
        with self.assertRaises(RivetError):
            emit_library("fn f(s:&Slice[u8]):i64=i64(load_u16_be(&s,0))\n",["f"])
        # Deterministic, bounded buffer mutation is allowed in TCP handlers.
        emit_c("""fn handler(req:&bytes,res:&mut bytes):bool
if len(req)<2
    return false
end
resize(&mut res,2)
let value=load_u16_be(&req,0)
store_u16_le(&mut res,0,value)
return true
end
let host=bytes_from("127.0.0.1")
say tcp_serve(&host,1234,handler,1,2,2,100)==ServerStatus.Ok
""")

    def test_generated_inline_views_do_not_allocate(self):
        c=emit_c("let a=[u8(1),u8(2),u8(3)]\nsay load_u16_be(view(&a,1,3),0)\n")
        main=c.split("int main(int argc, char **argv)",1)[1]
        self.assertIn("rv_binary_load",main)
        self.assertNotIn("rv_allocate(",main)
        self.assertNotIn("memcpy(",main)

@unittest.skipUnless(CC,"installed native C compiler required")
class BinaryExecution(unittest.TestCase):
    def execute(self,source,*,sanitized=False):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);exe=root/("fields.exe" if os.name=="nt" else "fields")
            if sanitized:
                c=root/"fields.c";c.write_text(emit_c(source),encoding="utf-8")
                subprocess.run([CC,"-std=c11","-O2","-DRIVET_TRACK_HEAP","-fsanitize=undefined",
                                "-fno-sanitize-recover=all",str(c),"-o",str(exe)],check=True,timeout=60)
            else:
                build_native(source,exe,compiler=CC)
            return subprocess.run([str(exe)],capture_output=True,timeout=15)

    def test_known_bytes_and_nested_borrowed_views(self):
        source="""let data=buffer(10)
data[0]=u8(77)
data[9]=u8(88)
say store_u16_be(&mut data,1,u16(4660))
say store_u32_le(&mut data,3,u32(4278190335))
say load_u16_le(&data,1)
say load_u32_be(&data,3)
if true
    let a=view(&mut data,3,9)
    let b=view(&mut a,1,5)
    say store_u32_be(&mut b,0,u32(305419896))
    say load_u32_be(&b,0)
end
say data[0]
say data[9]
say load_u16_be(&data,1)
say load_u32_be(view(&data,4,8),0)
let a=[u8(1),u8(2),u8(3),u8(4)]
say load_u32_le(view(&a,0,4),0)
let v:Vec[u8]=vec()
push(&mut v,u8(0))
push(&mut v,u8(0))
say store_u16_le(view(&mut v,0,2),0,u16(65535))
say v[0]
say v[1]
"""
        p=self.execute(source)
        self.assertEqual(p.returncode,0,p.stderr)
        self.assertEqual(p.stdout.splitlines(),b"2 4 13330 4278190335 4 305419896 77 88 4660 305419896 67305985 2 255 255".split())

    def test_randomized_independent_byte_oracle(self):
        # Exercise all eight functions at unaligned offsets against Python's
        # integer-byte conversion, never use a Rivet store to create the
        # independent bytes that are subsequently tested by a load.
        rng=random.Random(63)
        source=["let data=buffer(12)"]
        expected=bytearray()
        for width in (2,4):
            typ=f"u{width*8}"
            maximum=(1<<(width*8))-1
            for order in ("le","be"):
                endian="little" if order=="le" else "big"
                for value in [0,1,maximum,maximum-1]+[rng.randrange(maximum+1) for _ in range(24)]:
                    offset=rng.randrange(13-width)
                    initial=bytearray(rng.randrange(256) for _ in range(12))
                    initial[offset:offset+width]=value.to_bytes(width,endian)
                    source.extend(f"data[{i}]=u8({b})" for i,b in enumerate(initial))
                    source.extend([f"if load_{typ}_{order}(&data,{offset})!={typ}({value})",
                                   "exit_status(2)","end"])
                    alternate=rng.randrange(maximum+1)
                    source.extend([f"if store_{typ}_{order}(&mut data,{offset},{typ}({alternate}))!={width}",
                                   "exit_status(3)","end"])
                    initial[offset:offset+width]=alternate.to_bytes(width,endian)
                    expected.extend(initial)
                    source.extend(["for i in 0..len(data)","write_byte(data[i])","end"])
        p=self.execute("\n".join(source)+"\n",sanitized=sys.platform.startswith("linux"))
        self.assertEqual(p.returncode,0,p.stderr)
        self.assertEqual(p.stdout,bytes(expected))

    def test_bounds_trap_including_empty_and_extreme_offset(self):
        cases=[
            BASE+"say load_u16_be(&data,-1)\n",
            BASE+"say load_u32_le(&data,5)\n",
            BASE+"say store_u32_be(&mut data,9223372036854775807,u32(1))\n",
            BASE+"say store_u16_le(&mut data,7,u16(1))\n",
            BASE+"say load_u32_be(view(&data,2,5),0)\n",
            BASE+"say store_u16_le(view(&mut data,4,4),0,u16(1))\n",
            "let empty=buffer(0)\nsay load_u16_le(&empty,0)\n",
        ]
        for src in cases:
            with self.subTest(src=src):
                p=self.execute(src)
                self.assertNotEqual(p.returncode,0)
                self.assertIn(b"binary field out of bounds",p.stderr)

    @unittest.skipUnless(sys.platform.startswith("linux"),"Linux sanitizer containment fixture")
    def test_invalid_store_never_changes_sentinel_bytes(self):
        # Directly exercise the generated runtime helper with a trap target
        # solely in this C fixture; public native builds retain fatal traps.
        generated,_=emit_library("fn answer():i64=42\n",["answer"])
        fixture=r'''
static uint8_t sentinel[]={1,2,3,4,5,6};
int main(void) {
    static const uint8_t expected[]={1,2,3,4,5,6};
    jmp_buf trap;
    rv_trap_target=&trap;
    if (setjmp(trap)==0) {
        rv_binary_store(sentinel,6,4,4,true,UINT32_C(0xffffffff),1);
        return 1;
    }
    rv_trap_target=NULL;
    if (memcmp(sentinel,expected,6)!=0) return 2;
    return 0;
}
'''
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);c=root/"trap.c";exe=root/"trap"
            c.write_text(generated+fixture,encoding="utf-8")
            subprocess.run([CC,"-std=c11","-O2","-fsanitize=undefined","-fno-sanitize-recover=all",
                            str(c),"-o",str(exe)],check=True,timeout=60)
            result=subprocess.run([str(exe)],capture_output=True,timeout=10)
            self.assertEqual(result.returncode,0,result.stderr)

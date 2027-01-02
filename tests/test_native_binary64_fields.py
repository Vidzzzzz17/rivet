"""Checked signed i64 and finite IEEE binary64 wire fields."""
import math
import os
from pathlib import Path
import random
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest

from rivet.errors import RivetError
from rivet.native import build_native, emit_c, emit_library

CC=next((x for x in ("clang","gcc","cc") if shutil.which(x)),None)
BASE="let data=buffer(16)\n"

class WideFieldChecks(unittest.TestCase):
    def test_strict_types_borrow_and_effects(self):
        for src in (
            BASE+"say store_i64_le(&mut data,0,u32(1))\n",
            BASE+"say store_i64_le(&mut data,0,1.0)\n",
            BASE+"say store_f64_be(&mut data,0,1)\n",
            BASE+"let n:i64=load_f64_be(&data,0)\n",
            BASE+"let n:f64=load_i64_be(&data,0)\n",
            BASE+"let part=view(&data,0,8)\nsay store_f64_le(&mut part,0,1.0)\n",
            BASE+"say store_f64_le(view(&mut data,0,8),0,f64(data[0]))\n",
            BASE+"say load_f64_be(&data,resize(&mut data,0))\n",
            "fn f(b:&bytes):i64\nrequires load_i64_be(&b,0)==1\nreturn 1\nend\n",
        ):
            with self.subTest(src=src),self.assertRaises(RivetError):
                emit_c(src)
        with self.assertRaises(RivetError):
            emit_library("fn f(s:&Slice[u8]):f64=load_f64_be(&s,0)\n",["f"])

@unittest.skipUnless(CC,"native C compiler required")
class WideFieldExecution(unittest.TestCase):
    def execute(self,source,*,sanitized=False):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);exe=root/("wide.exe" if os.name=="nt" else "wide")
            if sanitized:
                c=root/"wide.c"
                c.write_text(emit_c(source),encoding="utf-8")
                subprocess.run([CC,"-std=c11","-O2","-DRIVET_TRACK_HEAP",
                                "-fsanitize=undefined","-fno-sanitize-recover=all",
                                str(c),"-o",str(exe)],check=True,timeout=90)
            else:
                build_native(source,exe,compiler=CC,opt_level="3")
            return subprocess.run([str(exe)],capture_output=True,timeout=15)

    def test_known_signed_and_float_values_in_views(self):
        source="""let data=buffer(18)
data[0]=u8(111)
data[17]=u8(222)
say store_i64_be(view(&mut data,1,9),0,-9223372036854775808)
say load_i64_be(&data,1)
say store_i64_le(view(&mut data,9,17),0,9223372036854775807)
say load_i64_le(&data,9)
say data[0]
say data[17]
if true
    let a=view(&mut data,1,17)
    let b=view(&mut a,1,9)
    say store_f64_le(&mut b,0,-0.0)
    say load_f64_le(&b,0)
    say b[7]
end
say store_f64_be(&mut data,9,5e-324)
say load_f64_be(&data,9)
say data[16]
say data[0]
say data[17]
"""
        p=self.execute(source)
        self.assertEqual(p.returncode,0,p.stderr)
        lines=p.stdout.splitlines()
        self.assertEqual(lines[:7],b"8 -9223372036854775808 8 9223372036854775807 111 222 8".split())
        self.assertEqual(math.copysign(1.0,float(lines[7])),-1.0)
        self.assertEqual(lines[8:10],b"128 8".split())
        self.assertEqual(float(lines[10]),5e-324)
        self.assertEqual(lines[11:],b"1 111 222".split())

    def test_signed_and_finite_randomized_independent_byte_oracle(self):
        rng=random.Random(64)
        ints=[-2**63,-2**63+1,-1,0,1,2**63-1]+[rng.randrange(-2**63,2**63) for _ in range(22)]
        fbits=[0,0x8000000000000000,1,0x8000000000000001,0x0010000000000000,
               0x7fefffffffffffff,0xffefffffffffffff,0x3ff8000000000000,
               0x000fffffffffffff,0x800fffffffffffff]
        while len(fbits)<28:
            bits=rng.getrandbits(64)
            if (bits>>52)&0x7ff!=0x7ff:
                fbits.append(bits)
        source=["let data=buffer(12)"]
        expected=bytearray()
        for kind,values in (("i64",ints),("f64",fbits)):
            for order in ("le","be"):
                endian="little" if order=="le" else "big"
                prefix="<" if order=="le" else ">"
                fmt=prefix+("q" if kind=="i64" else "d")
                opposite="be" if order=="le" else "le"
                oppfmt=(">" if order=="le" else "<")+("q" if kind=="i64" else "d")
                for case,bits in enumerate(values):
                    value=bits if kind=="i64" else struct.unpack(">d",bits.to_bytes(8,"big"))[0]
                    literal=repr(value)
                    raw=struct.pack(fmt,value)
                    offset=rng.randrange(5)
                    field=bytearray(rng.randrange(256) for _ in range(12))
                    field[offset:offset+8]=raw
                    source.extend(f"data[{i}]=u8({b})" for i,b in enumerate(field))
                    binding=f"v{kind}{order}{case}"
                    source.extend([f"let {binding}=load_{kind}_{order}(&data,{offset})",
                                   f"if {binding}!={literal}","exit_status(2)","end",
                                   f"store_{kind}_{opposite}(&mut data,{offset},{binding})"])
                    field[offset:offset+8]=struct.pack(oppfmt,value)
                    expected.extend(field)
                    source.extend(["for i in 0..len(data)","write_byte(data[i])","end",
                                   f"store_{kind}_{order}(&mut data,{offset},{literal})"])
                    field[offset:offset+8]=raw
                    expected.extend(field)
                    source.extend(["for i in 0..len(data)","write_byte(data[i])","end"])
        p=self.execute("\n".join(source)+"\n",sanitized=sys.platform.startswith("linux"))
        self.assertEqual(p.returncode,0,p.stderr)
        self.assertEqual(p.stdout,bytes(expected))

    def test_nonfinite_wire_patterns_trap_before_reinterpretation(self):
        for bits,order in ((0x7ff0000000000000,"be"),(0xfff0000000000000,"le"),
                           (0x7ff8000000000001,"le"),(0x7ff0000000000001,"be"),
                           (0xfff8000000000001,"be"),(0xfff0000000000001,"le")):
            endian="little" if order=="le" else "big"
            source="let data=buffer(8)\n"+"".join(f"data[{i}]=u8({b})\n" for i,b in enumerate(bits.to_bytes(8,endian)))
            source+=f"say load_f64_{order}(&data,0)\n"
            with self.subTest(bits=bits,order=order):
                p=self.execute(source)
                self.assertNotEqual(p.returncode,0)
                self.assertIn(b"non-finite binary64 field",p.stderr)
                self.assertEqual(p.stdout,b"")

    def test_wide_bounds_traps(self):
        for source in (
            BASE+"say load_i64_le(&data,9)\n",
            BASE+"say store_i64_be(&mut data,-1,1)\n",
            BASE+"say store_f64_be(&mut data,9223372036854775807,1.0)\n",
            BASE+"say store_f64_le(view(&mut data,3,10),0,1.0)\n",
            BASE+"say load_f64_le(view(&data,3,3),0)\n",
        ):
            with self.subTest(source=source):
                p=self.execute(source)
                self.assertNotEqual(p.returncode,0)
                self.assertIn(b"binary field out of bounds",p.stderr)

    @unittest.skipUnless(sys.platform.startswith("linux"),"Linux sanitizer trap fixture")
    def test_wide_failure_does_not_write_any_bytes(self):
        generated,_=emit_library("fn answer():i64=42\n",["answer"])
        # Runtime helper fixture only: public executable traps stay fatal.
        fixture=r'''
static uint8_t sentinel[]={1,2,3,4,5,6,7,8};
int main(void) {
    static const uint8_t expected[]={1,2,3,4,5,6,7,8};
    jmp_buf trap;
    rv_trap_target=&trap;
    if (setjmp(trap)==0) {
        rv_binary_store(sentinel,8,1,8,true,UINT64_MAX,1);
        return 1;
    }
    if (memcmp(sentinel,expected,8)!=0) return 2;
    if (setjmp(trap)==0) {
        rv_binary_store(sentinel,8,0,8,false,rv_binary_f64_bits(INFINITY,2),2);
        return 3;
    }
    rv_trap_target=NULL;
    if (memcmp(sentinel,expected,8)!=0) return 4;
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

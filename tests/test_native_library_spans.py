"""Checked native library exports from actual C ABI hosts."""
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

from rivet.errors import RivetError
from rivet.native import build_library,emit_library,library_suffix

CC=next((c for c in ("clang","gcc","cc") if shutil.which(c)),None)
SOURCE="""fn total(values:&Slice[i64]):i64
let sum=0
for i in 0..len(values)
sum+=values[i]
end
return sum
end
fn pair(a:&Slice[i64],b:&Slice[i64]):i64=total(&a)+total(&b)
fn update(dst:&mut Slice[i64],src:&Slice[i64]):i64
requires len(dst)==len(src)
for i in 0..len(dst)
dst[i]+=src[i]
end
return len(dst)
end
fn two(a:&mut Slice[i64],b:&mut Slice[i64]):i64
a[0]=21
b[0]=42
return a[0]+b[0]
end
fn scale(values:&mut Slice[f64],factor:f64):i64
for i in 0..len(values)
values[i]*=factor
end
return len(values)
end
fn mixed(a:&mut Slice[i64],b:&Slice[f64]):i64
a[0]=99
return len(b)
end
fn partial(a:&mut Slice[i64]):i64
a[0]=41
return a[1]
end
fn split_sum(a:&mut Slice[i64]):i64
let left,right=split_at(&mut a,1)
left[0]=20
right[0]=22
return left[0]+right[0]
end
fn narrow(a:&mut Slice[u16]):i64
a[0]=u16(65535)
return i64(a[0])
end
fn bad_flag(a:&mut Slice[i64],b:bool):bool
a[0]=1
return b
end
"""
EXPORTS=["total","pair","update","two","scale","mixed","partial","split_sum","narrow","bad_flag"]

class ExportChecks(unittest.TestCase):
    def test_header_and_numeric_layouts(self):
        for rv,ctype in (("u8","uint8_t"),("u16","uint16_t"),("i16","int16_t"),("u32","uint32_t"),("i32","int32_t"),("i64","int64_t"),("f64","double")):
            src=f"fn f(a:&Slice[{rv}],b:&mut Slice[{rv}]):i64=len(a)+len(b)\n"
            _,header=emit_library(src,["f"])
            self.assertIn(f"int32_t rivet_f(const {ctype} *a0, int64_t n0, {ctype} *a1, int64_t n1, int64_t *out);",header)
        _,header=emit_library(SOURCE,EXPORTS)
        self.assertIn("int32_t rivet_scale(double *a0, int64_t n0, double a1, int64_t *out);",header)
        self.assertIn("int32_t rivet_bad_flag(int64_t *a0, int64_t n0, uint8_t a1, uint8_t *out);",header)

    def test_no_ownership_escape_or_effects(self):
        for src in (
            "fn f(a:&Slice[bool]):i64=len(a)\n",
            "fn f(a:&Vec[i64]):i64=len(a)\n",
            "fn f(a:&mut bytes):i64=len(a)\n",
            "fn f(a:&Slice[i64]):&Slice[i64] from a\nreturn view(&a,0,len(a))\nend\n",
            "fn f(a:&Slice[i64]):i64\nlet v:Vec[i64]=vec()\nreturn len(v)\nend\n",
            "fn f(a:&Slice[i64]):i64\nsay len(a)\nreturn 1\nend\n",
            "fn f(a:&Slice[i64]):i64\na[0]=5\nreturn 1\nend\n",
            "fn g(x:i64):i64=x\nfn f(a:&Slice[i64]):i64=parallel_pair(g,1,g,2)[0]\n",
            "fn f(a:&Slice[i64]):i64=worker_lane()\n",
            "fn f(a:&Slice[i64]):i64\nlet h=socket_handle()\nreturn 1\nend\n",
        ):
            with self.subTest(src=src),self.assertRaises(RivetError):
                emit_library(src,["f"])
        with self.assertRaises(RivetError):
            emit_library("struct R\nfield x:i64\nend\nfn f(a:&Slice[R]):i64=len(a)\n",["f"])

@unittest.skipUnless(CC,"C compiler required")
class ExportExecution(unittest.TestCase):
    def run_host(self,script,level="2",source=SOURCE,exports=EXPORTS):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);p=root/("test"+library_suffix())
            build_library(source,p,exports,compiler=CC,opt_level=level)
            result=subprocess.run([sys.executable,"-c",script,str(p)],capture_output=True,timeout=30)
            self.assertEqual(result.returncode,0,result.stderr.decode(errors="replace"))
            self.assertEqual(result.stderr,b"")

    def test_real_shared_library_statuses_and_overlap(self):
        script=r"""import ctypes as c,sys
lib=c.CDLL(sys.argv[1])
I=c.c_int64;D=c.c_double;U=c.c_uint8;P=c.POINTER
def fn(name,*types):
 f=getattr(lib,'rivet_'+name);f.argtypes=list(types);f.restype=c.c_int32;return f
total=fn('total',P(I),I,P(I))
pair=fn('pair',P(I),I,P(I),I,P(I))
update=fn('update',P(I),I,P(I),I,P(I))
two=fn('two',P(I),I,P(I),I,P(I))
split=fn('split_sum',P(I),I,P(I))
flag=fn('bad_flag',P(I),I,U,P(U))
out=I(777)
a=(I*4)(20,22,1,2)
b=(I*2)(1,2)
assert total(a,2,c.byref(out))==0 and out.value==42
assert total(None,0,c.byref(out))==0 and out.value==0
assert total(a,0,c.byref(out))==0 and out.value==0
assert pair(a,2,a,2,c.byref(out))==0 and out.value==84
old=list(a)
assert update(a,2,a,2,c.byref(out))==1 and list(a)==old and out.value==84
mid=c.cast(c.byref(a,8),P(I))
assert update(a,2,mid,2,c.byref(out))==1 and list(a)==old
assert update(a,2,b,2,c.byref(out))==0 and list(a)==[21,24,1,2] and out.value==2
assert update(a,2,b,1,c.byref(out))==2 and list(a)==[21,24,1,2] and out.value==2
assert two(a,1,mid,1,c.byref(out))==0 and list(a)==[21,42,1,2] and out.value==63
assert two(a,2,mid,1,c.byref(out))==1 and out.value==63
assert split(a,2,c.byref(out))==0 and list(a)==[20,22,1,2] and out.value==42
# Scalar result pointer may not alias any input range, even a shared span.
assert total(a,2,c.cast(a,P(I)))==1 and list(a)==[20,22,1,2]
assert total(a,-1,c.byref(out))==1 and out.value==42
assert total(None,1,c.byref(out))==1
assert total(a,2097153,c.byref(out))==1
assert total(a,2,None)==1
misaligned=c.cast(c.addressof(a)+1,P(I))
assert total(misaligned,1,c.byref(out))==1
assert total(a,2,misaligned)==1
near_max=c.cast((1 << (8*c.sizeof(c.c_void_p)))-8,P(I))
assert total(near_max,2,c.byref(out))==1
old=list(a);flagout=U(99)
assert flag(a,2,2,c.byref(flagout))==1 and list(a)==old and flagout.value==99
assert flag(a,2,1,c.byref(flagout))==0 and a[0]==1 and flagout.value==1
"""
        for level in ("0","2","3","s"):
            self.run_host(script,level=level)

    def test_checked_traps_finite_inputs_no_rollback_and_recovery(self):
        script=r"""import ctypes as c,sys,math
lib=c.CDLL(sys.argv[1]);I=c.c_int64;D=c.c_double;P=c.POINTER
def fn(n,*args):
 f=getattr(lib,'rivet_'+n);f.argtypes=list(args);f.restype=c.c_int32;return f
scale=fn('scale',P(D),I,D,P(I));partial=fn('partial',P(I),I,P(I))
mixed=fn('mixed',P(I),I,P(D),I,P(I));total=fn('total',P(I),I,P(I))
out=I(77);a=(I*2)(1,2);x=(D*2)(1.5,3.5)
assert scale(x,2,float('inf'),c.byref(out))==1 and list(x)==[1.5,3.5] and out.value==77
for invalid in (float('nan'),float('inf'),float('-inf')):
 bad=(D*2)(1,invalid)
 assert mixed(a,2,bad,2,c.byref(out))==1 and list(a)==[1,2] and out.value==77
 assert scale(bad,2,1.0,c.byref(out))==1 and bad[0]==1 and out.value==77
assert scale(x,2,2.0,c.byref(out))==0 and list(x)==[3.0,7.0] and out.value==2
big=(D*2)(1,1e308);out.value=99
assert scale(big,2,2.0,c.byref(out))==2 and list(big)==[2.0,1e308] and out.value==99
assert partial(a,1,c.byref(out))==2 and a[0]==41 and out.value==99
assert total(a,2,c.byref(out))==0 and out.value==43
assert scale(None,0,3.0,c.byref(out))==0 and out.value==0
"""
        self.run_host(script)

    def test_concurrent_independent_host_calls(self):
        script=r"""import ctypes as c,sys
from concurrent.futures import ThreadPoolExecutor
lib=c.CDLL(sys.argv[1]);I=c.c_int64;P=c.POINTER(I)
total=lib.rivet_total;total.argtypes=[P,I,P];total.restype=c.c_int32
partial=lib.rivet_partial;partial.argtypes=[P,I,P];partial.restype=c.c_int32
def work(n):
 a=(I*2)(n,1);out=I(n)
 for i in range(60):
  assert partial(a,1,c.byref(out))==2 and out.value==n and a[0]==41
  a[0]=n
  assert total(a,2,c.byref(out))==0 and out.value==n+1
  out.value=n
 return n
with ThreadPoolExecutor(max_workers=4) as e:assert list(e.map(work,range(16)))==list(range(16))
"""
        self.run_host(script)

    def test_generated_header_compiles_with_actual_c_host_and_ubsan(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);c,header=emit_library(SOURCE,EXPORTS)
            (root/"library.c").write_text(c,encoding="utf-8")
            (root/"rivet_api.h").write_text(header,encoding="utf-8")
            (root/"host.c").write_text(r'''#include "rivet_api.h"
#include <stdio.h>
int main(void){
 int64_t v[2]={20,22},out=0;
 if(rivet_total(v,2,&out)!=RIVET_ABI_OK||out!=42)return 1;
 if(rivet_total(v,2,v)!=RIVET_ABI_INVALID||v[0]!=20)return 2;
 uint16_t a[1]={0};
 if(rivet_narrow(a,1,&out)!=RIVET_ABI_OK||out!=65535||a[0]!=65535)return 3;
 if(rivet_partial(v,1,&out)!=RIVET_ABI_TRAP||v[0]!=41||out!=65535)return 4;
 puts("checked native slice ABI");return 0;
}
''',encoding="utf-8")
            exe=root/("host.exe" if os.name=="nt" else "host")
            flags=[]
            if os.name!="nt" and os.uname().sysname=="Linux":
                flags=["-fsanitize=undefined","-fno-sanitize-recover=all"]
            subprocess.run([CC,"-std=c11","-O2",*flags,str(root/"library.c"),str(root/"host.c"),"-o",str(exe)],check=True,timeout=45)
            p=subprocess.run([str(exe)],capture_output=True,timeout=10)
            self.assertEqual((p.returncode,p.stdout.splitlines(),p.stderr),(0,[b"checked native slice ABI"],b""))

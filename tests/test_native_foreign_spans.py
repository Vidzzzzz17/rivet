"""Actual typed zero-copy C adapters with finite mutable f64 validation."""
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

from rivet.errors import RivetError
from rivet.native import build_native,emit_c,emit_library

CC=next((x for x in ("clang","gcc","cc") if shutil.which(x)),None)
DECLS="""extern fn sum(data:&Vec[i64]):i64 as rivet_ffi_sum
extern fn set(data:&mut Slice[i64],value:i64):i64 as rivet_ffi_set
extern fn copy(src:&Slice[i64],dst:&mut Slice[i64]):i64 as rivet_ffi_copy
extern fn scale(data:&mut Vec[f64],factor:f64):bool as rivet_ffi_scale
extern fn dot(data:&Slice[f64],other:&Slice[f64]):f64 as rivet_ffi_dot
extern fn narrow(data:&mut Vec[i16]):i64 as rivet_ffi_narrow
extern fn small(data:&mut Slice[u8]):i64 as rivet_ffi_small
extern fn mixed(a:&mut Slice[f64],b:&mut Slice[f64]):i64 as rivet_ffi_mixed
"""
ADAPTER=r"""#include <stdint.h>
#include <stddef.h>
#include <math.h>
int64_t rivet_ffi_sum(const int64_t *p,int64_t n) {
 if(!n)return p==NULL?0:-1;
 int64_t sum=0;for(int64_t i=0;i<n;i++)sum+=p[i];return sum;
}
int64_t rivet_ffi_set(int64_t *p,int64_t n,int64_t value){
 if(!n)return p==NULL?0:-1;
 for(int64_t i=0;i<n;i++)p[i]=value;return n;
}
int64_t rivet_ffi_copy(const int64_t *src,int64_t n,int64_t *dst,int64_t m){
 if(n>m)return -1;for(int64_t i=0;i<n;i++)dst[i]=src[i];return n;
}
uint8_t rivet_ffi_scale(double *p,int64_t n,double factor){
 if(!n)return p==NULL;
 for(int64_t i=0;i<n;i++)p[i]*=factor;return 1;
}
double rivet_ffi_dot(const double *a,int64_t n,const double *b,int64_t m){
 if(n!=m)return -1;double sum=0;
 for(int64_t i=0;i<n;i++)sum+=a[i]*b[i];return sum;
}
int64_t rivet_ffi_narrow(int16_t *p,int64_t n){
 for(int64_t i=0;i<n;i++)p[i]=(int16_t)(-14-i);return n;
}
int64_t rivet_ffi_small(uint8_t *p,int64_t n){
 for(int64_t i=0;i<n;i++)p[i]=255;return n;
}
int64_t rivet_ffi_mixed(double *a,int64_t n,double *b,int64_t m){
 if(n)a[0]=5.0;if(m)b[m-1]=7.0;return n+m;
}
"""

class SpanChecks(unittest.TestCase):
    def test_exact_abi_prototypes_all_fixed_width_types(self):
        mapping={"u8":"uint8_t","i16":"int16_t","u16":"uint16_t","i32":"int32_t",
                 "u32":"uint32_t","i64":"int64_t","f64":"double"}
        for rivet,c in mapping.items():
            src=f"extern fn f(a:&Vec[{rivet}],b:&mut Slice[{rivet}]):i64 as rivet_ffi_f\n"
            with self.subTest(rivet=rivet):
                self.assertIn(f"extern int64_t rivet_ffi_f(const {c} *, int64_t, {c} *, int64_t);",emit_c(src))
        self.assertIn("extern double rivet_ffi_dot(const double *, int64_t, const double *, int64_t);",emit_c(DECLS))

    def test_reject_unsupported_layouts_and_returns(self):
        for annotation in ("&Vec[bool]","&mut Slice[bool]","&Vec[bytes]","&Vec[Vec[i64]]","&Slice[str]","&[i64;4]","&mut f64","Vec[i64]","&Vec[FileHandle]"):
            with self.subTest(annotation=annotation),self.assertRaises(RivetError):
                emit_c(f"extern fn f(x:{annotation}):i64 as rivet_ffi_f\n")
        with self.assertRaises(RivetError):
            emit_c("struct Record\nfield item:i64\nend\nextern fn f(x:&Slice[Record]):i64 as rivet_ffi_f\n")
        for result in ("Vec[i64]","&Vec[i64]","&Slice[f64]","f32"):
            with self.subTest(result=result),self.assertRaises(RivetError):
                emit_c(f"extern fn f(x:&Vec[i64]):{result} as rivet_ffi_f\n")

    def test_alias_mutability_and_later_argument_effects(self):
        base=DECLS+"let v:Vec[i64]=vec()\nlet f:Vec[f64]=vec()\n"
        for call in ("say sum(v)","say sum(&mut v)","say sum(&f)",
                     "say copy(view(&v,0,0),view(&mut v,0,0))",
                     "say set(view(&v,0,0),1)",
                     "say set(view(&mut v,0,0),push(&mut v,1))",
                     "let b=view(&v,0,0)\nsay set(&mut b,1)",
                     "let b=view(&mut v,0,0)\nsay sum(&v)",
                     "say mixed(view(&mut f,0,0),view(&mut f,0,0))"):
            with self.subTest(call=call),self.assertRaises(RivetError):
                emit_c(base+call+"\n")
        with self.assertRaises(RivetError):
            emit_c(DECLS+"fn worker(x:i64):i64\nlet v:Vec[i64]=vec()\nreturn sum(&v)\nend\nsay parallel_pair(worker,1,worker,2)[0]\n")
        with self.assertRaises(RivetError):
            emit_library(DECLS+"fn f(x:i64):i64=x\n",["f"])

@unittest.skipUnless(CC,"C compiler required")
class SpanExecution(unittest.TestCase):
    def run_source(self,source,adapter=ADAPTER,level="2",sanitized=False,root=None):
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp);c=path/"adapter.c";c.write_text(adapter,encoding="utf-8")
            exe=path/("run.exe" if os.name=="nt" else "run")
            filename=str(root/"main.rvt") if root else "<native>"
            if sanitized:
                generated=path/"generated.c"
                generated.write_text(emit_c(source,filename=filename,module_root=root),encoding="utf-8")
                subprocess.run([CC,"-std=c11","-O"+level,"-DRIVET_TRACK_HEAP","-fsanitize=undefined","-fno-sanitize-recover=all",str(generated),str(c),"-o",str(exe)],check=True,timeout=45)
            else:
                build_native(source,exe,compiler=CC,opt_level=level,link_c=[c],filename=filename,module_root=root)
            return subprocess.run([str(exe)],capture_output=True,timeout=20)

    def output(self,src,expected,**kwargs):
        p=self.run_source(src,**kwargs)
        self.assertEqual((p.returncode,p.stdout.splitlines(),p.stderr),(0,expected,b""))

    def test_actual_numeric_storage_and_empty_spans(self):
        src=DECLS+"""let v:Vec[i64]=vec()
say sum(&v)
for i in 0..5
push(&mut v,i)
end
say sum(&v)
say set(view(&mut v,1,4),14)
say sum(&v)
say set(view(&mut v,5,5),99)
let a:Vec[f64]=vec()
say scale(&mut a,2.0)
push(&mut a,0.5)
push(&mut a,1.5)
say scale(&mut a,2.0)
say dot(view(&a,0,2),view(&a,0,2))
say a[0]
say a[1]
let b:Vec[i16]=vec()
push(&mut b,i16(0))
push(&mut b,i16(0))
say narrow(&mut b)
say i64(b[0])
say i64(b[1])
let c:Vec[u8]=vec()
push(&mut c,u8(0))
say small(view(&mut c,0,1))
say i64(c[0])
"""
        expected=[b"0",b"10",b"3",b"46",b"0",b"true",b"true",b"10",b"1",b"3",b"2",b"-14",b"-15",b"1",b"255"]
        for level in ("0","1","2","3","s"):
            self.output(src,expected,level=level)
        if os.name!="nt" and os.uname().sysname=="Linux":
            self.output(src,expected,sanitized=True)

    def test_real_integer_width_extrema(self):
        for rv,ctype,minimum,maximum in (
            ("i16","int16_t",-32768,32767),("u16","uint16_t",0,65535),
            ("i32","int32_t",-2147483648,2147483647),("u32","uint32_t",0,4294967295),
            ("i64","int64_t",-9223372036854775808,9223372036854775807)):
            src=f"""extern fn extrema(v:&mut Vec[{rv}]):i64 as rivet_ffi_extrema
let v:Vec[{rv}]=vec()
push(&mut v,{rv}(0))
push(&mut v,{rv}(0))
say extrema(&mut v)
say i64(v[0])
say i64(v[1])
"""
            lo=f"(-INT64_C({abs(minimum)-1})-1)" if minimum<0 else "0"
            adapter=f"#include <stdint.h>\nint64_t rivet_ffi_extrema({ctype} *v,int64_t n){{if(n!=2)return -1;v[0]=({ctype}){lo};v[1]=({ctype})INT64_C({maximum});return n;}}\n"
            with self.subTest(rv=rv):
                self.output(src,[b"2",str(minimum).encode(),str(maximum).encode()],adapter=adapter)
                if os.name!="nt" and os.uname().sysname=="Linux":
                    self.output(src,[b"2",str(minimum).encode(),str(maximum).encode()],adapter=adapter,sanitized=True)

    def test_projected_owner_disjoint_partitions_and_copy(self):
        src="""struct Pair
field a:Vec[i64]
field b:Vec[i64]
end
"""+DECLS+"""let a:Vec[i64]=vec()
let b:Vec[i64]=vec()
for i in 0..4
push(&mut a,i+1)
push(&mut b,0)
end
let pair=Pair(move(a),move(b))
say copy(view(&pair.a,0,4),view(&mut pair.b,0,4))
say sum(&pair.b)
let f:Vec[f64]=vec()
for i in 0..4
push(&mut f,f64(i))
end
if true
let left,right=split_at(&mut f,2)
say mixed(&mut left,&mut right)
say left[0]
say right[1]
end
say f[0]
say f[3]
let fixed:[i64;3]=[0,0,0]
say set(view(&mut fixed,0,3),14)
say fixed[2]
"""
        self.output(src,[b"4",b"10",b"4",b"5",b"7",b"5",b"7",b"3",b"14"])
        if os.name!="nt" and os.uname().sysname=="Linux":
            self.output(src,[b"4",b"10",b"4",b"5",b"7",b"5",b"7",b"3",b"14"],sanitized=True)

    def test_nonfinite_mutation_checked_even_when_result_ignored(self):
        for value in ("NAN","INFINITY","-INFINITY"):
            src="""extern fn poison(data:&mut Slice[f64]):i64 as rivet_ffi_poison
let v:Vec[f64]=vec()
push(&mut v,1.0)
push(&mut v,2.0)
poison(view(&mut v,1,2))
say 42
"""
            adapter=f"#include <stdint.h>\n#include <math.h>\nint64_t rivet_ffi_poison(double *a,int64_t n){{if(n)a[n-1]={value};return 0;}}\n"
            p=self.run_source(src,adapter)
            self.assertEqual(p.returncode,1)
            self.assertIn(b"non-finite foreign f64 span element",p.stderr)
            self.assertEqual(p.stdout,b"")

    def test_one_foreign_invocation_and_every_mutable_float_span_checked(self):
        adapter=ADAPTER+"""\nuint8_t rivet_ffi_once(double *a,int64_t n,double *b,int64_t m){
 static unsigned calls=0;
 if(n)a[0]=2.0;
 if(m)b[0]=(double)++calls;
 return 1;
}
"""
        src="""extern fn once(a:&mut Vec[f64],b:&mut Vec[f64]):bool as rivet_ffi_once
let a:Vec[f64]=vec()
let b:Vec[f64]=vec()
push(&mut a,0.0)
push(&mut b,0.0)
say once(&mut a,&mut b)
say a[0]
say b[0]
"""
        self.output(src,[b"true",b"2",b"1"],adapter=adapter)
        bad=adapter.replace("b[0]=(double)++calls","b[0]=NAN")
        p=self.run_source(src,bad)
        self.assertEqual(p.returncode,1)
        self.assertIn(b"non-finite foreign f64 span element",p.stderr)

    def test_module_linked_generic_wrapper(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            (root/"api.rvt").write_text(DECLS+"fn wrapper[T](v:&mut Slice[T],value:T):i64=set(&mut v,value)\n",encoding="utf-8")
            src="""import "api.rvt" as api
let v:Vec[i64]=vec()
push(&mut v,20)
push(&mut v,21)
say api.wrapper[i64](view(&mut v,0,2),21)
say api.sum(&v)
"""
            self.output(src,[b"2",b"42"],root=root)

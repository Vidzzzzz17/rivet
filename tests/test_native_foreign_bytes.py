"""Trusted byte-span C adapters with actual borrowed memory and fixed ABI."""
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

from rivet.errors import RivetError
from rivet.native import build_native, emit_c, emit_library

CC=next((c for c in ("clang","gcc","cc") if shutil.which(c)),None)
DECLS="""extern fn total(data:&bytes):i64 as rivet_ffi_total
extern fn fill(data:&mut bytes,value:u8):i64 as rivet_ffi_fill
extern fn sum_view(data:&Slice[u8]):i64 as rivet_ffi_sum_view
extern fn paint(data:&mut Slice[u8],value:u8):i64 as rivet_ffi_paint
extern fn copy_bytes(src:&bytes,dst:&mut bytes):i64 as rivet_ffi_copy
"""
ADAPTER="""#include <stdint.h>
#include <stddef.h>
int64_t rivet_ffi_total(const uint8_t *p,int64_t n) {
    if (n==0) return p==NULL ? 0 : -1;
    int64_t total=0;
    for(int64_t i=0;i<n;++i) total+=p[i];
    return total;
}
int64_t rivet_ffi_fill(uint8_t *p,int64_t n,uint8_t v) {
    if (n==0) return p==NULL ? 0 : -1;
    for(int64_t i=0;i<n;++i) p[i]=v;
    return n;
}
int64_t rivet_ffi_sum_view(const uint8_t *p,int64_t n) {
    return rivet_ffi_total(p,n);
}
int64_t rivet_ffi_paint(uint8_t *p,int64_t n,uint8_t v) {
    return rivet_ffi_fill(p,n,v);
}
int64_t rivet_ffi_copy(const uint8_t *src,int64_t count,uint8_t *dst,int64_t capacity) {
    if (count>capacity) return -1;
    for(int64_t i=0;i<count;++i) dst[i]=src[i];
    return count;
}
"""


class ByteAdapterChecks(unittest.TestCase):
    def test_signature_and_static_rejections(self):
        self.assertIn("extern int64_t rivet_ffi_copy(const uint8_t *, int64_t, uint8_t *, int64_t);",emit_c(DECLS))
        self.assertIn("extern int64_t rivet_ffi_paint(uint8_t *, int64_t, uint8_t);",emit_c(DECLS))
        for annotation in ("bytes","&i64","&mut bool","&Vec[bool]","&Slice[bool]","&mut Slice[bool]","&FileHandle","&SocketHandle","&ListenerHandle","str","&str","[u8;4]"):
            with self.subTest(annotation=annotation),self.assertRaises(RivetError):
                emit_c(f"extern fn f(x:{annotation}):i64 as rivet_ffi_f\n")
        for result in ("bytes","&bytes","&mut Slice[u8]","str","FileHandle"):
            with self.subTest(result=result),self.assertRaises(RivetError):
                emit_c(f"extern fn f(x:&bytes):{result} as rivet_ffi_f\n")

    def test_mutability_alias_and_later_argument_loans(self):
        for call in (
            "say total(b)",
            "say total(&mut b)",
            "say fill(&b,u8(1))",
            "say copy_bytes(&b,&mut b)",
            "say paint(view(&b,0,2),u8(1))",
            "let view1=view(&mut b,0,3)\nsay fill(&mut b,u8(1))",
            "say fill(&mut b,u8(resize(&mut b,5)))",
            "say paint(view(&mut b,0,3),u8(resize(&mut b,5)))",
        ):
            with self.subTest(call=call),self.assertRaises(RivetError):
                emit_c(DECLS+"let b=buffer(4)\n"+call+"\n")
        with self.assertRaises(RivetError):
            emit_c(DECLS+"fn wrap(x:&bytes):i64=fill(&mut x,u8(1))\n")
        with self.assertRaises(RivetError):
            emit_c(DECLS+"fn wrap(x:&Slice[u8]):i64=paint(&mut x,u8(1))\n")

    def test_effects_and_recoverable_result_boundary(self):
        for body in (
            "fn f(x:&bytes):i64\nrequires total(&x)>0\nreturn 1\nend\n",
            "fn worker(x:i64):i64\nlet b=buffer(2)\nreturn total(&b)\nend\nsay parallel_pair(worker,1,worker,2)[0]\n",
            "fn handler(req:&bytes,reply:&mut bytes):bool\nreturn copy_bytes(&req,&mut reply)>0\nend\nlet host=bytes_from(\"127.0.0.1\")\nsay tcp_serve(&host,12345,handler,1,8,8,100)==ServerStatus.Ok\n",
        ):
            with self.subTest(body=body),self.assertRaises(RivetError):
                emit_c(DECLS+body)
        with self.assertRaises(RivetError):
            emit_library(DECLS+"fn f(n:i64):i64=n\n",["f"])
        from rivet.lsp import analyze
        diagnostics,_=analyze(DECLS,"native","file:///byte-adapter.rvt")
        self.assertEqual(diagnostics,[])


@unittest.skipUnless(CC,"C compiler required")
class ByteAdapterExecution(unittest.TestCase):
    def run_source(self,source,adapter=ADAPTER,level="2",sanitized=False):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            c=root/"adapter.c";c.write_text(adapter,encoding="utf-8")
            exe=root/("app.exe" if os.name=="nt" else "app")
            if sanitized:
                generated=root/"generated.c";generated.write_text(emit_c(source),encoding="utf-8")
                flags=["-DRIVET_TRACK_HEAP","-fsanitize=undefined","-fno-sanitize-recover=all"]
                subprocess.run([CC,"-std=c11","-O"+level,*flags,str(generated),str(c),"-o",str(exe)],check=True,timeout=40)
            else:
                build_native(source,exe,compiler=CC,opt_level=level,link_c=[c])
            return subprocess.run([str(exe)],capture_output=True,timeout=15)

    def test_actual_zero_copy_whole_bytes_slices_and_exact_empty_abi(self):
        source=DECLS+"""let a=buffer(4)
say fill(&mut a,u8(7))
say total(&a)
say paint(view(&mut a,1,3),u8(255))
say a[0]
say a[1]
say a[2]
say a[3]
say sum_view(view(&a,1,3))
let b=buffer(4)
say copy_bytes(&a,&mut b)
say total(&b)
let empty=buffer(0)
say total(&empty)
say fill(&mut empty,u8(42))
say sum_view(view(&a,0,0))
say paint(view(&mut a,4,4),u8(99))
say total(&a)
say len(a)
"""
        expected=[b"4",b"28",b"2",b"7",b"255",b"255",b"7",b"510",b"4",b"524",b"0",b"0",b"0",b"0",b"524",b"4"]
        for level in ("0","1","2","3","s"):
            with self.subTest(level=level):
                p=self.run_source(source,level=level)
                self.assertEqual((p.returncode,p.stdout.splitlines(),p.stderr),(0,expected,b""))
        if os.name!="nt" and os.uname().sysname=="Linux":
            p=self.run_source(source,sanitized=True)
            self.assertEqual((p.returncode,p.stdout.splitlines(),p.stderr),(0,expected,b""))

    def test_disjoint_owned_fields_named_view_and_generic_wrapper(self):
        source="""struct Buffers
field left:bytes
field right:bytes
end
"""+DECLS+"""fn wrap[T](x:&mut Slice[T],value:T):i64=paint(&mut x,value)
fn from_buffer(x:&mut bytes):&mut bytes from x
return &mut x
end
let a=buffer(4)
let b=buffer(4)
let pair=Buffers(move(a),move(b))
say fill(&mut pair.left,u8(5))
say copy_bytes(&pair.left,&mut pair.right)
say total(&pair.right)
if true
let v=view(&mut pair.right,1,3)
say wrap[u8](&mut v,u8(21))
end
if true
let alias=from_buffer(&mut pair.right)
say total(&alias)
end
"""
        p=self.run_source(source)
        self.assertEqual((p.returncode,p.stdout.splitlines(),p.stderr),(0,[b"4",b"4",b"20",b"2",b"52"],b""))

    def test_real_multibuffer_capacity_failure_and_boolean_result(self):
        src=DECLS+"""extern fn check(x:&bytes):bool as rivet_ffi_check
let a=buffer(3)
let b=buffer(1)
say fill(&mut b,u8(9))
say copy_bytes(&a,&mut b)
say b[0]
say check(&a)
"""
        p=self.run_source(src,ADAPTER+"\nuint8_t rivet_ffi_check(const uint8_t *p,int64_t n){return (uint8_t)(p!=NULL&&n==3);}\n")
        self.assertEqual((p.returncode,p.stdout.splitlines(),p.stderr),(0,[b"1",b"-1",b"9",b"true"],b""))
        p=self.run_source("extern fn check(x:&bytes):bool as rivet_ffi_check\nlet b=buffer(1)\nsay check(&b)\n",
                          "#include <stdint.h>\nuint8_t rivet_ffi_check(const uint8_t *p,int64_t n){return 2;}\n")
        self.assertEqual(p.returncode,1)
        self.assertIn(b"invalid foreign boolean result",p.stderr)

    def test_actual_module_linked_adapter(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            (root/"api.rvt").write_text(DECLS,encoding="utf-8")
            src='import "api.rvt" as api\nlet b=buffer(2)\nsay api.fill(&mut b,u8(21))\nsay api.sum_view(view(&b,0,2))\n'
            c=root/"adapter.c";c.write_text(ADAPTER,encoding="utf-8")
            exe=root/("app.exe" if os.name=="nt" else "app")
            build_native(src,exe,filename=str(root/"main.rvt"),module_root=root,compiler=CC,link_c=[c])
            p=subprocess.run([str(exe)],capture_output=True,timeout=15)
            self.assertEqual((p.returncode,p.stdout.splitlines(),p.stderr),(0,[b"2",b"42"],b""))

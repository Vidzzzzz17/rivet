"""Explicit scalar C adapter imports: ABI, link consent and effect boundaries."""
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

from rivet.errors import RivetError
from rivet.native import build_native, emit_c, emit_library
from rivet.formatter import format_source

CC=next((c for c in ("clang","gcc","cc") if shutil.which(c)),None)
EXTERN="extern fn calc(a:i64,b:i64):i64 as rivet_ffi_calc\n"
SOURCE=EXTERN+"say calc(19,23)\n"
C_SOURCE="#include <stdint.h>\nint64_t rivet_ffi_calc(int64_t a,int64_t b){return a+b;}\n"

class ForeignTypes(unittest.TestCase):
    def reject(self,cases):
        for src in cases:
            with self.subTest(src=src),self.assertRaises(RivetError):
                emit_c(src)

    def test_scalar_only_explicit_signature(self):
        self.reject([
            "extern fn f(a):i64 as rivet_ffi_f\n",
            "extern fn f(a:i64) as rivet_ffi_f\n",
            "extern fn f(x:&i64):i64 as rivet_ffi_f\n",
            "extern fn f(a:bytes):i64 as rivet_ffi_f\n",
            "extern fn f():str as rivet_ffi_f\n",
            "extern fn f(a:[u8;4]):i64 as rivet_ffi_f\n",
            "extern fn f(a:Vec[i64]):i64 as rivet_ffi_f\n",
            "extern fn f(x:i64=1):i64 as rivet_ffi_f\n",
            "extern fn f(*x:i64):i64 as rivet_ffi_f\n",
            "extern fn f[T](x:T):T as rivet_ffi_f\n",
            "extern fn f(x:i64,x:i64):i64 as rivet_ffi_f\n",
            "extern fn f(x:bool):&Slice[u8] as rivet_ffi_f\n",
            EXTERN+"say calc(1,true)\n",
            EXTERN+"say calc(1)\n",
        ])

    def test_foreign_symbol_namespace_and_duplicate(self):
        self.reject([
            "extern fn f(x:i64):i64 as main\n",
            "extern fn f(x:i64):i64 as rv_fail\n",
            "extern fn f(x:i64):i64 as printf\n",
            'extern fn f(x:i64):i64 as "rivet_ffi_f";\n',
            "extern fn f(x:i64):i64 as rivet_ffi_\n",
            EXTERN+"extern fn alias(a:i64,b:i64):i64 as rivet_ffi_calc\n",
            EXTERN+"fn calc(a:i64,b:i64):i64 = a+b\n",
            "say 1\n"+EXTERN,
            "fn local(x:i64):i64\n"+EXTERN+"return x\nend\n",
        ])

    def test_no_foreign_call_in_contract_worker_server_or_library(self):
        self.reject([
            EXTERN+"fn f(x:i64):i64\nrequires calc(x,1)>0\nreturn x\nend\n",
            EXTERN+"fn w(x:i64):i64 = calc(x,1)\nlet p=parallel_pair(w,1,w,2)\n",
            EXTERN+"fn inner(x:i64):i64 = calc(x,1)\nfn worker(x:i64):i64 = inner(x)\nlet p=parallel_pair(worker,1,worker,2)\n",
            EXTERN+"""fn handler(req:&bytes,reply:&mut bytes):bool
    return calc(len(req),len(reply))>0
end
let host=bytes_from("127.0.0.1")
say tcp_serve(&host,12345,handler,1,8,8,100)==ServerStatus.Ok
""",
        ])
        with self.assertRaises(RivetError):
            emit_library(EXTERN+"fn wrap(x:i64):i64 = calc(x,1)\n",["wrap"])

    def test_generated_prototype_and_flag_and_formatter(self):
        code=emit_c(SOURCE)
        self.assertIn("#define RIVET_FOREIGN 1\n",code)
        self.assertIn("extern int64_t rivet_ffi_calc(int64_t, int64_t);",code)
        self.assertNotIn("#define RIVET_FOREIGN 1\n",emit_c("say 42\n"))
        src="extern fn f():bool as rivet_ffi_f\nsay f()\n"
        self.assertEqual(format_source(src),src)
        self.assertIn("extern uint8_t rivet_ffi_f(void);",emit_c(src))
        from rivet.lsp import analyze
        diagnostics, symbols = analyze(src,"native","file:///ffi.rvt")
        self.assertEqual(diagnostics,[])
        self.assertTrue(any(s["name"]=="f" for s in symbols))
        from rivet import run_source
        with self.assertRaises(RivetError):run_source(src)

    def test_explicit_link_required_and_non_foreign_input_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);out=root/"output";adapter=root/"adapter.c";adapter.write_text(C_SOURCE)
            for src,links in [(SOURCE,()),("say 1\n",[adapter]),(SOURCE,[root/"missing.c"]),(SOURCE,[adapter,adapter]),(SOURCE,[root/"--flag"]) ,(SOURCE,adapter)]:
                with self.subTest(src=src,links=links),self.assertRaises(RivetError):
                    build_native(src,out,link_c=links)
                self.assertFalse(out.exists())

@unittest.skipUnless(CC,"C compiler required")
class ForeignExecution(unittest.TestCase):
    def native(self,src,c_src,expected=None,error=None,level="2"):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);adapter=root/"adapter with spaces.c";adapter.write_text(c_src,encoding="utf-8")
            exe=root/("program.exe" if os.name=="nt" else "program")
            build_native(src,exe,compiler=CC,opt_level=level,link_c=[adapter])
            p=subprocess.run([str(exe)],capture_output=True,text=True,timeout=10)
            if error:
                self.assertEqual(p.returncode,1,p.stderr)
                self.assertEqual(p.stdout,"")
                self.assertIn(error,p.stderr)
            else:
                self.assertEqual(p.returncode,0,p.stderr)
                self.assertEqual(p.stdout.splitlines(),expected)
                self.assertEqual(p.stderr,"")

    def test_demo_all_optimizer_levels(self):
        src=Path("examples/systems/foreign_scalar.rvt").read_text()
        c=Path("examples/systems/foreign_scalar.c").read_text()
        for level in ("0","1","2","3","s"):
            with self.subTest(level=level):self.native(src,c,["42","5","true","7"],level=level)

    def test_boolean_and_floating_boundary_checks(self):
        for ret,c_type,value,error in (
            ("bool","uint8_t","2","invalid foreign boolean result"),
            ("bool","uint8_t","255","invalid foreign boolean result"),
            ("f64","double","INFINITY","non-finite floating-point result"),
            ("f64","double","NAN","non-finite floating-point result"),
        ):
            with self.subTest(value=value):
                self.native(f"extern fn f():{ret} as rivet_ffi_f\nsay f()\n",
                            f"#include <stdint.h>\n#include <math.h>\n{c_type} rivet_ffi_f(void){{return {value};}}\n",error=error,level="3")

    def test_checked_scalar_widths_and_boolean_arguments(self):
        src="""extern fn signed16(x:i16):i16 as rivet_ffi_s16
extern fn unsigned32(x:u32):u32 as rivet_ffi_u32
extern fn truth(a:bool,b:bool):bool as rivet_ffi_truth
extern fn wide(x:i64):i64 as rivet_ffi_wide
extern fn binary(x:f64):f64 as rivet_ffi_double
say signed16(i16(-32768))
say unsigned32(u32(4294967295))
say truth(true,false)
say truth(true,true)
say wide(-9223372036854775808)
say binary(3.25)
"""
        c="""#include <stdint.h>
int16_t rivet_ffi_s16(int16_t x){return x;}
uint32_t rivet_ffi_u32(uint32_t x){return x;}
uint8_t rivet_ffi_truth(uint8_t a,uint8_t b){return (uint8_t)(a && b);}
int64_t rivet_ffi_wide(int64_t x){return x;}
double rivet_ffi_double(double x){return x*2.0;}
"""
        self.native(src,c,["-32768","4294967295","false","true","-9223372036854775808","6.5"])

    def test_module_and_generic_call_with_multiple_c_inputs(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            (root/"adapter.rvt").write_text(EXTERN+"fn twice[T](x:T):T = calc(x,x)\n",encoding="utf-8")
            src='import "adapter.rvt" as api\nsay api.twice[i64](21)\nsay api.calc(4,5)\n'
            entry=root/"main.rvt";entry.write_text(src,encoding="utf-8")
            a=root/"a.c";b=root/"b.c"
            a.write_text("#include <stdint.h>\nextern int64_t adapter_helper(int64_t,int64_t);\nint64_t rivet_ffi_calc(int64_t a,int64_t b){return adapter_helper(a,b);}")
            b.write_text("#include <stdint.h>\nint64_t adapter_helper(int64_t a,int64_t b){return a+b;}")
            out=root/("program.exe" if os.name=="nt" else "program")
            build_native(src,out,filename=str(entry),module_root=root,compiler=CC,link_c=[a,b])
            p=subprocess.run([str(out)],capture_output=True,text=True,timeout=10)
            self.assertEqual((p.returncode,p.stdout.splitlines()),(0,["42","9"]),p.stderr)

    def test_cli_explicit_adapter_and_missing_symbol_no_output(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);source=root/"program.rvt";source.write_text(SOURCE)
            adapter=root/"adapter.c";adapter.write_text(C_SOURCE)
            out=root/("program.exe" if os.name=="nt" else "program")
            def cli(*args):return subprocess.run([sys.executable,"-m","rivet",*map(str,args)],capture_output=True,text=True,timeout=30)
            self.assertEqual(cli("native-check",source).returncode,0)
            denied=cli("build",source,"-o",out)
            self.assertEqual(denied.returncode,1,denied.stdout)
            self.assertIn("--link-c",denied.stderr)
            self.assertFalse(out.exists())
            wrong=root/"wrong.c";wrong.write_text("int dummy(void){return 0;}\n")
            bad=cli("build",source,"--link-c",wrong,"-o",out)
            self.assertEqual(bad.returncode,1,bad.stdout)
            self.assertIn("C compiler failed",bad.stderr)
            self.assertFalse(out.exists())
            ok=cli("build",source,"--link-c",adapter,"-o",out)
            self.assertEqual(ok.returncode,0,ok.stderr)
            self.assertEqual(subprocess.check_output([str(out)],text=True).strip(),"42")
            collision=cli("build",source,"--link-c",adapter,"-o",out)
            self.assertEqual(collision.returncode,1)
            self.assertEqual(subprocess.check_output([str(out)],text=True).strip(),"42")

    def test_object_file_adapter(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);source=root/"adapter.c";source.write_text(C_SOURCE)
            obj=root/("adapter.obj" if os.name=="nt" else "adapter.o")
            subprocess.run([CC,"-std=c11","-c",str(source),"-o",str(obj)],check=True,timeout=30)
            out=root/("test.exe" if os.name=="nt" else "test")
            build_native(SOURCE,out,compiler=CC,link_c=[obj])
            self.assertEqual(subprocess.check_output([str(out)],text=True).strip(),"42")

if __name__=="__main__":unittest.main()

"""Alpha 13: real scalar C ABI, contained checked traps, native safety parity."""
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

from rivet.errors import RivetError
from rivet.native import build_library, emit_library, emit_c, library_suffix,build_native

CC=next((x for x in ("clang","gcc","cc") if shutil.which(x)),None)
SOURCE="""fn square(n:i64):i64
requires n>=0
return n*n
end
fn inside(value:i64):bool
return value>=0 and value<=10
end
fn truth(flag:bool):bool
return not flag
end
fn narrow(n:i64):u8
return u8(n)
end
fn descend(n:i64):i64
if n==0
return 0
end
return descend(n-1)
end
"""

class ABITypeTests(unittest.TestCase):
    def test_declarations_only_pure_graph_and_explicit_scalar_exports(self):
        cases=[
            (SOURCE+"say 1\n",["square"]),
            (SOURCE,[]),
            (SOURCE,["square","square"]),
            (SOURCE,["absent"]),
            ('fn f(x:&bytes):i64\nreturn len(x)\nend\n',["f"]),
            ('fn f():bytes\nreturn buffer(1)\nend\n',["f"]),
            ('fn f():i64\nlet p=bytes_from("abc")\nreturn len(p)\nend\n',["f"]),
            ('fn g():i64\nsay 1\nreturn 1\nend\nfn f():i64\nreturn g()\nend\n',["f"]),
            ('fn g():i64\nreturn arg_count()\nend\n',["g"]),
            ('fn g():i64\nreturn worker_lane()\nend\n',["g"]),
            ('struct Pair\nfield x:i64\nend\nfn pair(x:i64):Pair\nreturn Pair(x)\nend\n',["pair"]),
        ]
        for source,exports in cases:
            with self.subTest(exports=exports),self.assertRaises(RivetError):
                emit_library(source,exports)

    def test_header_uses_fixed_width_scalars_and_only_selected_exports(self):
        c,header=emit_library(SOURCE,["square","truth"])
        self.assertIn("int32_t rivet_square(int64_t a0, int64_t *out);",header)
        self.assertIn("int32_t rivet_truth(uint8_t a0, uint8_t *out);",header)
        self.assertNotIn("rivet_narrow(",header)
        self.assertNotIn("int main(",c)
        self.assertEqual(header,emit_library(SOURCE,["square","truth"])[1])

@unittest.skipUnless(CC,"C compiler required")
class ABIExecutionTests(unittest.TestCase):
    def test_native_host_calls_library_and_traps_do_not_exit_host(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            binary=root/("checked"+library_suffix())
            exports=["square","inside","truth","narrow","descend"]
            build_library(SOURCE,binary,exports,compiler=CC)
            _,header=emit_library(SOURCE,exports)
            (root/"rivet_api.h").write_text(header,encoding="utf-8")
            host=root/"host.c"
            host.write_text(r'''#include "rivet_api.h"
#include <stdio.h>
#ifdef _WIN32
#include <windows.h>
#define RAW_LIB HMODULE
#define OPEN_LIB(path) LoadLibraryA(path)
#define SYMBOL(lib,name) GetProcAddress(lib,name)
#define CLOSE_LIB(lib) FreeLibrary(lib)
#else
#include <dlfcn.h>
#define RAW_LIB void *
#define OPEN_LIB(path) dlopen(path,RTLD_NOW|RTLD_LOCAL)
#define SYMBOL(lib,name) dlsym(lib,name)
#define CLOSE_LIB(lib) dlclose(lib)
#endif
typedef int32_t (*unary_i64)(int64_t,int64_t*);
typedef int32_t (*truth_type)(uint8_t,uint8_t*);
typedef int32_t (*small_type)(int64_t,uint8_t*);
int main(int argc,char**argv){
    if(argc!=2)return 10;
    RAW_LIB lib=OPEN_LIB(argv[1]);if(!lib)return 11;
    unary_i64 square=(unary_i64)SYMBOL(lib,"rivet_square");
    unary_i64 descend=(unary_i64)SYMBOL(lib,"rivet_descend");
    truth_type truth=(truth_type)SYMBOL(lib,"rivet_truth");
    small_type narrow=(small_type)SYMBOL(lib,"rivet_narrow");
    small_type inside=(small_type)SYMBOL(lib,"rivet_inside");
    if(!square||!descend||!truth||!narrow||!inside)return 12;
    int64_t out=17;
    if(square(12,&out)!=RIVET_ABI_OK||out!=144)return 13;
    if(square(-1,&out)!=RIVET_ABI_TRAP||out!=144)return 14;
    if(square(INT64_MAX,&out)!=RIVET_ABI_TRAP||out!=144)return 15;
    if(descend(100,&out)!=RIVET_ABI_TRAP||out!=144)return 16;
    if(square(8,&out)!=RIVET_ABI_OK||out!=64)return 17;
    if(square(1,NULL)!=RIVET_ABI_INVALID)return 18;
    uint8_t scalar_output=99;
    if(truth(2,&scalar_output)!=RIVET_ABI_INVALID||scalar_output!=99)return 19;
    if(truth(1,&scalar_output)!=RIVET_ABI_OK||scalar_output!=0)return 20;
    if(inside(10,&scalar_output)!=RIVET_ABI_OK||scalar_output!=1)return 21;
    if(narrow(256,&scalar_output)!=RIVET_ABI_TRAP||scalar_output!=1)return 22;
    if(narrow(255,&scalar_output)!=RIVET_ABI_OK||scalar_output!=255)return 23;
    CLOSE_LIB(lib);puts("native ABI host passed");return 0;
}
''',encoding="utf-8")
            exe=root/("host.exe" if os.name=="nt" else "host")
            libraries=["-ldl"] if sys.platform.startswith("linux") else []
            subprocess.run([CC,"-std=c11","-O2",str(host),"-o",str(exe),*libraries],check=True,timeout=60)
            result=subprocess.run([str(exe),str(binary)],capture_output=True,timeout=10)
            self.assertEqual(result.returncode,0,result.stderr)
            self.assertEqual(result.stdout.splitlines(),[b"native ABI host passed"])
            with self.assertRaises(RivetError):
                build_library(SOURCE,binary,exports,compiler=CC)

    def test_explicit_optimization_level_keeps_checked_output(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            for level in ("0","3","s"):
                output=root/("optimized-"+level+(".exe" if os.name=="nt" else ""))
                build_native("say 12*12\n",output,compiler=CC,opt_level=level)
                result=subprocess.run([str(output)],capture_output=True,timeout=10)
                self.assertEqual(result.stdout.splitlines(),[b"144"])
                self.assertEqual(result.returncode,0)
            with self.assertRaises(RivetError):
                build_native("say 1\n",root/"bad",compiler=CC,opt_level="not-a-flag")

    def test_threads_keep_trap_context_isolated(self):
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/("checked"+library_suffix())
            build_library(SOURCE,path,["square"],compiler=CC)
            script=r"""import ctypes as c,sys
from concurrent.futures import ThreadPoolExecutor
lib=c.CDLL(sys.argv[1])
square=lib.rivet_square
square.argtypes=[c.c_int64,c.POINTER(c.c_int64)]
square.restype=c.c_int32
def work(i):
    out=c.c_int64(i)
    for _ in range(80):
        assert square(-1,c.byref(out))==2 and out.value==i
        assert square(i,c.byref(out))==0 and out.value==i*i
        out.value=i
    return i
with ThreadPoolExecutor(max_workers=4) as pool: assert list(pool.map(work,range(1,9)))==list(range(1,9))
"""
            result=subprocess.run([sys.executable,"-c",script,str(path)],capture_output=True,timeout=10)
            self.assertEqual(result.returncode,0,result.stderr)

    def test_overflow_modes_agree_at_signed_boundaries(self):
        formulas=("9223372036854775807+1","-9223372036854775808-1",
                  "-9223372036854775808*-1","9223372036854775807*2",
                  "-9223372036854775808*-2","9223372036854775807-(-1)")
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            for i,formula in enumerate(formulas):
                for intrinsic in (False,True):
                    output=root/(str(i)+"-"+str(intrinsic)+(".exe" if os.name=="nt" else ""))
                    build_native("say "+formula+"\n",output,compiler=CC,opt_level="3",intrinsic_checks=intrinsic)
                    result=subprocess.run([str(output)],capture_output=True,timeout=10)
                    self.assertEqual(result.returncode,1)
                    self.assertEqual(result.stdout,b"")
                    self.assertIn(b"integer overflow",result.stderr)

    def test_portable_and_intrinsic_checked_arithmetic_identical(self):
        source="""let x=9223372036854775807
say x-1
say -9223372036854775808+1
say -1234567*98765
say 0*-9223372036854775808
say x+1
"""
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            c=root/"arithmetic.c";c.write_text(emit_c(source),encoding="utf-8")
            for name,flags in [("intrinsic",["-DRIVET_INTRINSIC_CHECKS"]),("portable",["-DRIVET_PORTABLE_CHECKS"])]:
                exe=root/(name+(".exe" if os.name=="nt" else ""))
                subprocess.run([CC,"-std=c11","-O2",*flags,str(c),"-o",str(exe)],check=True,timeout=60)
                result=subprocess.run([str(exe)],capture_output=True,timeout=10)
                self.assertEqual(result.returncode,1)
                self.assertEqual(result.stdout.splitlines(),[b"9223372036854775806",b"-9223372036854775807",str(-1234567*98765).encode(),b"0"])
                self.assertIn(b"integer overflow",result.stderr)

if __name__=="__main__":
    unittest.main()

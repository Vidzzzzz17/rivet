"""Alpha 31: checked generic parameter families on functions and value data."""
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

from rivet.errors import RivetError
from rivet.native import build_native, emit_c
from rivet.formatter import format_source

CC = next((c for c in ("clang", "gcc", "cc") if shutil.which(c)), None)
ID = "fn identity[T: Scalar](x:T):T = x\n"

class BoundTests(unittest.TestCase):
    def test_all_primitive_families(self):
        for bound, accepted in (
            ("Signed", {"i16","i32","i64"}),
            ("Unsigned", {"u8","u16","u32"}),
            ("Integer", {"i16","i32","i64","u8","u16","u32"}),
            ("Number", {"i16","i32","i64","u8","u16","u32","f64"}),
            ("Scalar", {"i16","i32","i64","u8","u16","u32","f64","bool"}),
        ):
            for typ, value in (("i16","i16(3)"),("i32","i32(3)"),("i64","3"),
                               ("u8","u8(3)"),("u16","u16(3)"),("u32","u32(3)"),
                               ("f64","3.0"),("bool","true")):
                src=f"fn f[T: {bound}](x:T):T = x\nsay f[{typ}]({value})\n"
                with self.subTest(bound=bound,typ=typ):
                    if typ in accepted:
                        emit_c(src)
                    else:
                        with self.assertRaisesRegex(RivetError,"does not satisfy bound"):
                            emit_c(src)

    def test_unused_unknown_bounds_are_rejected(self):
        for source in ("fn f[T: Typo](x:T):T = x\n",
                       "struct Box[T: Typo]\nfield value:T\nend\n",
                       "enum Opt[T: Typo]\nSome(T)\nNone\nend\n"):
            with self.subTest(source=source), self.assertRaisesRegex(RivetError,"Unknown native generic bound"):
                emit_c(source)

    def test_owned_values_are_not_scalar(self):
        with self.assertRaisesRegex(RivetError,"does not satisfy bound"):
            emit_c(ID+"let b=buffer(4)\nlet a=identity[bytes](move(b))\n")
        with self.assertRaisesRegex(RivetError,"does not satisfy bound"):
            emit_c("struct Box[T]\nfield value:T\nend\n"+ID+
                   "let b=Box[i64](7)\nlet a=identity[Box[i64]](b)\n")

    def test_multiple_bounds_and_unconstrained_parameters(self):
        src="fn combine[A: Signed, B, C: Unsigned](x:A,y:B,z:C):B = y\n"
        emit_c(src+"say combine[i64,bool,u8](1,true,u8(3))\n")
        for call in ("combine[bool,bool,u8](true,true,u8(3))",
                     "combine[i64,bool,i32](1,true,i32(3))"):
            with self.assertRaisesRegex(RivetError,"does not satisfy bound"):
                emit_c(src+"say "+call+"\n")

    def test_bounds_checked_at_every_nested_specialization(self):
        src="fn inner[T: Integer](x:T):T = x\nfn outer[T: Scalar](x:T):T = inner[T](x)\n"
        emit_c(src+"say outer[i64](42)\n")
        with self.assertRaisesRegex(RivetError,"does not satisfy bound"):
            emit_c(src+"say outer[bool](true)\n")

    def test_generic_records_enums_and_nested_annotations(self):
        src=("struct Box[T: Integer]\nfield item:T\nend\n"
             "enum Maybe[T: Number]\nSome(T)\nAbsent\nend\n")
        emit_c(src+"let b:Box[i64]=Box[i64](42)\nsay b.item\n")
        for body in ("let b:Box[bool]=Box[bool](true)\n",
                     "let b=Box[bool](true)\n",
                     "let m=Maybe[bool].Some(true)\n",
                     "let m:Maybe[bool]=Maybe[bool].Absent\n",
                     "fn f(x:Box[bool]):bool = true\n"):
            with self.subTest(body=body), self.assertRaisesRegex(RivetError,"does not satisfy bound"):
                emit_c(src+body)
        nested=src+"struct Holder[T: Scalar]\nfield box:Box[T]\nend\n"
        with self.assertRaisesRegex(RivetError,"does not satisfy bound"):
            emit_c(nested+"let h:Holder[bool]=Holder[bool](Box[bool](true))\n")

    def test_bounds_do_not_disable_normal_type_or_borrow_checks(self):
        with self.assertRaises(RivetError):
            emit_c(ID+"say identity[i64](true)\n")
        with self.assertRaises(RivetError):
            emit_c("fn f[T: Scalar](x:T):T = x+x\nsay f[bool](true)\n")
        with self.assertRaisesRegex(RivetError,"Conflicting loans"):
            emit_c("fn f[T: Number](a:&mut T,b:&T):T = b\nlet x=1\nsay f[i64](&mut x,&x)\n")

    def test_invalid_concrete_bound_in_unused_data_template(self):
        src="struct Box[T: Integer]\nfield value:T\nend\nstruct Broken[U]\nfield item:Box[bool]\nend\n"
        with self.assertRaisesRegex(RivetError,"does not satisfy bound"):
            emit_c(src)

    def test_no_runtime_dispatch_overhead(self):
        src="fn double[T: Number](x:T):T = x+x\nsay double[i64](21)\nsay double[f64](2.5)\n"
        self.assertEqual(emit_c(src),emit_c(src.replace("T: Number","T")))

    def test_formatter_preserves_expression_body(self):
        src="fn double[T: Number](x:T):T = x+x\nsay double[i64](21)\n"
        self.assertEqual(format_source(src),src)

    def test_module_import_does_not_rewrite_built_in_bound(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            (root/"lib.rvt").write_text("fn Number(x:i64):i64 = x\n"+ID,encoding="utf-8")
            kwargs=dict(filename=str(root/"main.rvt"),module_root=root)
            emit_c('import "lib.rvt" as lib\nsay lib.identity[i64](3)\n',**kwargs)
            with self.assertRaisesRegex(RivetError,"does not satisfy bound"):
                emit_c('import "lib.rvt" as lib\nlet b=buffer(1)\nlet c=lib.identity[bytes](move(b))\n',**kwargs)

@unittest.skipUnless(CC,"C compiler required")
class BoundExecution(unittest.TestCase):
    def test_native_executable(self):
        src=Path("examples/systems/generic_bounds.rvt").read_text(encoding="utf-8")
        with tempfile.TemporaryDirectory() as tmp:
            exe=Path(tmp)/("demo.exe" if os.name=="nt" else "demo")
            build_native(src,exe,compiler=CC)
            result=subprocess.run([str(exe)],capture_output=True,timeout=10)
        self.assertEqual(result.returncode,0,result.stderr)
        self.assertEqual(result.stdout.splitlines(),[b"42",b"5",b"true",b"7",b"9"])

if __name__=="__main__":
    unittest.main()

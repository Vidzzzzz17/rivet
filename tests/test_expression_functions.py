"""Named expression functions use normal return semantics in every engine."""
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
from rivet import run_source
from rivet.errors import RivetError
from rivet.formatter import format_source
from rivet.native import build_native,emit_c

CC=next((c for c in ("clang","gcc","cc") if shutil.which(c)),None)

class ShortFunctionTests(unittest.TestCase):
    def test_vm_and_interpreter_defaults_nested_calls(self):
        source='fn plus(x,y=2)=x+y\nfn square(x)=x*x\nsay plus(square(6),6)\nsay plus(40)\n'
        for engine in ("vm","interp"):
            with self.subTest(engine=engine):
                output=[];run_source(source,engine=engine,output=output.append)
                self.assertEqual(output,["42","42"])

    def test_formatter_does_not_indent_after_expression_function(self):
        source='fn plus(x,y=2) = x+y\nfn normal(x=1)\nreturn x\nend\nsay plus(normal())\n'
        self.assertEqual(format_source(source),'fn plus(x,y=2) = x+y\nfn normal(x=1)\n    return x\nend\nsay plus(normal())\n')
        self.assertEqual(format_source('fn identity[T](x:T):T = x\nsay identity[i64](42)\n'),'fn identity[T](x:T):T = x\nsay identity[i64](42)\n')

    def test_malformed_short_function_and_native_type_mismatch(self):
        for source in ('fn square(x)=\n','fn square(x)=x*x\nend\n'):
            with self.assertRaises(RivetError):
                run_source(source)
        with self.assertRaises(RivetError):
            emit_c('fn square(x:i64):bool=x*x\nsay square(2)\n')

    @unittest.skipUnless(CC,"C compiler required")
    def test_native_short_function_generic_and_type_inference(self):
        source='fn square(x)=x*x\nfn identity[T](x:T):T=x\nsay square(12)\nsay identity[bool](true)\n'
        with tempfile.TemporaryDirectory() as tmp:
            out=Path(tmp)/("test.exe" if os.name=="nt" else "test")
            build_native(source,out,compiler=CC)
            p=subprocess.run([str(out)],capture_output=True,timeout=10)
            self.assertEqual(p.returncode,0,p.stderr)
            self.assertEqual(p.stdout.splitlines(),[b"144",b"true"])

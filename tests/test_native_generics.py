"""Bounded native specialization, concrete ownership and module identities."""
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import unittest

from rivet.errors import RivetError
from rivet.native import build_native, emit_c

CC = next((c for c in ("clang", "gcc", "cc") if shutil.which(c)), None)
IDENTITY = "fn identity[T](x:T):T\n return x\nend\n"


class GenericTypeTests(unittest.TestCase):
    def test_bad_signatures_and_applications(self):
        cases = [
            "fn f[i64](x:i64):i64\nreturn x\nend\n",
            "fn f[T,T](x:T):T\nreturn x\nend\n",
            "fn f[A,B,C,D,E](x:A):A\nreturn x\nend\n",
            "fn f[T](x):T\nreturn x\nend\n",
            "fn f[T](x:T)\nreturn x\nend\n",
            "fn f[T](x:Unknown):T\nreturn x\nend\n",
            "fn f[T](x:T):&T\nreturn x\nend\n",
            IDENTITY + "say identity(1)\n",
            IDENTITY + "say identity[i64,bool](1)\n",
            IDENTITY + "say identity[Misspelled](1)\n",
            IDENTITY + "say identity[1](1)\n",
            IDENTITY + "say identity[i64](true)\n",
            IDENTITY + "let identity=1\n",
            IDENTITY + "let a=identity[i64]\n",
            "fn f[T](x:T):T\nreturn f[T](x)\nend\nsay f[i64](1)\n",
            "fn use():i64\nreturn identity[i64](1)\nend\n" + IDENTITY,
            "fn f[T](x:T):i64\nreturn later()\nend\nfn later():i64\nreturn 1\nend\nsay f[i64](1)\n",
            "fn f[T](x:T):T\nreturn x\nend\nfn f(x:i64):i64\nreturn x\nend\n",
            "fn f[T](x:T):T\nlet T=x\nreturn T\nend\nsay f[i64](1)\n",
        ]
        for src in cases:
            with self.subTest(src=src), self.assertRaises(RivetError):
                emit_c(src)

    def test_concrete_types_rechecked(self):
        generic = "fn add[T](x:T,y:T):T\nreturn x+y\nend\n"
        emit_c(generic+"say add[i64](1,2)\n")
        with self.assertRaises(RivetError):
            emit_c(generic+"say add[bool](true,false)\n")
        with self.assertRaises(RivetError):
            emit_c(IDENTITY+"let b=buffer(1)\nlet c=identity[bytes](move(b))\n")

    def test_ownership_and_reference_rules_survive_specialization(self):
        transfer = "fn transfer[T](x:T):T\nreturn move(x)\nend\n"
        with self.assertRaisesRegex(RivetError, "move"):
            emit_c(transfer+"let b=buffer(1)\nlet c=transfer[bytes](b)\n")
        with self.assertRaisesRegex(RivetError, "moved"):
            emit_c(transfer+"let b=buffer(1)\nlet c=transfer[bytes](move(b))\nsay len(b)\n")
        src = "fn change[T](x:&T,y:T):T\nx=y\nreturn x\nend\nlet x=1\nsay change[i64](&x,2)\n"
        with self.assertRaisesRegex(RivetError, "shared reference"):
            emit_c(src)
        src = "fn change[T](x:&mut T,y:&T):T\nx=y\nreturn x\nend\nlet x=1\nsay change[i64](&mut x,&x)\n"
        with self.assertRaisesRegex(RivetError, "Conflicting loans"):
            emit_c(src)

    def test_deduplicated_specialization(self):
        c=emit_c(IDENTITY+"say identity[i64](1)\nsay identity[i64](2)\nsay identity[u8](u8(3))\n")
        self.assertEqual(len(re.findall(r"static (?:int64_t|uint8_t) rv_v\d+\([^;{}]*\) \{",c)),2)

    def test_specialization_limit(self):
        # 4^4 possible combinations, cap at 128; no C compilation required.
        from itertools import product
        src="fn f[A,B,C,D](x:A,y:B,z:C,w:D):i64\nreturn 0\nend\n"
        # Use four copyable types; three primitive types plus an enum.
        src="enum M\n A\nend\n"+src
        vals={"i64":"1","u8":"u8(1)","bool":"true","M":"M.A"}
        for args in list(product(vals,repeat=4))[:129]:
            src+="say f["+",".join(args)+"]("+",".join(vals[x] for x in args)+")\n"
        with self.assertRaisesRegex(RivetError, "specialization limit"):
            emit_c(src)


@unittest.skipUnless(CC,"C compiler required")
class GenericExecutionTests(unittest.TestCase):
    def run_src(self,src,root,**kwargs):
        path=root/("test.exe" if os.name=="nt" else "test")
        build_native(src,path,compiler=CC,**kwargs)
        return subprocess.run([str(path)],cwd=root,capture_output=True,timeout=10)

    def test_example(self):
        src=Path("examples/systems/generics.rvt").read_text(encoding="utf-8")
        with tempfile.TemporaryDirectory() as tmp:
            result=self.run_src(src,Path(tmp))
        self.assertEqual(result.returncode,0,result.stderr)
        self.assertEqual(result.stdout.splitlines(),[b"42",b"true",b"255",b"12",b"true",b"7",b"9",b"9",b"9",b"11",b"3"])

    def test_nested_generic_calls_contracts_and_ordinary_calls(self):
        src=IDENTITY+"""fn via[T](value:T):T
    ensures result == old(value)
    return identity[T](value)
end
fn seven():i64
    return via[i64](7)
end
say seven()
say via[u8](u8(9))
"""
        with tempfile.TemporaryDirectory() as tmp:
            result=self.run_src(src,Path(tmp))
        self.assertEqual(result.returncode,0,result.stderr)
        self.assertEqual(result.stdout.splitlines(),[b"7",b"9"])

    def test_contract_is_not_erased(self):
        src="fn positive[T](x:T):T\nrequires x>0\nreturn x\nend\nsay positive[i64](-1)\n"
        with tempfile.TemporaryDirectory() as tmp:
            result=self.run_src(src,Path(tmp))
        self.assertNotEqual(result.returncode,0)
        self.assertIn(b"requires contract failed",result.stderr)

    def test_module_functions_types_and_aliases(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            (root/"types.rvt").write_text("struct Header\nfield size:i64\nend\n",encoding="utf-8")
            (root/"generic.rvt").write_text(IDENTITY+"fn via[T](x:T):T\nreturn identity[T](x)\nend\n",encoding="utf-8")
            src="""import "types.rvt" as t
import "generic.rvt" as g
from "generic.rvt" import identity as keep
let a=g.via[t.Header](t.Header(8))
say a.size
say keep[bool](true)
"""
            result=self.run_src(src,root,filename=str(root/"main.rvt"),module_root=root)
            self.assertEqual(result.returncode,0,result.stderr)
            self.assertEqual(result.stdout.splitlines(),[b"8",b"true"])


if __name__=="__main__":
    unittest.main()

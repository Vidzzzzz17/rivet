"""Lexical input-derived native reference results, including origin failures."""
from pathlib import Path
import os
import shutil
import subprocess
import tempfile
import unittest

from rivet.errors import RivetError
from rivet.native import build_native,emit_c

CC=next((c for c in ("clang","gcc","cc") if shutil.which(c)),None)
PAIR="struct Pair\nfield left:i64\nfield right:i64\nend\n"
LEFT="fn left(p:&mut Pair):&mut i64 from p\nreturn &mut p.left\nend\n"
INIT="let p=Pair(20,9)\n"
BUMP="fn bump(x:&mut i64):i64\nx+=1\nreturn x\nend\n"
IDENTITY="fn get[T](x:&T):&T from x\nreturn &x\nend\n"
SET="fn set[T](x:&mut T):&mut T from x\nreturn &mut x\nend\n"

class ReferenceChecks(unittest.TestCase):
    def test_explicit_origin_and_mutability(self):
        cases=(
            "fn f(x:&i64):&i64\nreturn &x\nend\n",
            "fn f(x:i64):&i64 from x\nreturn &x\nend\n",
            "fn f(x:&i64):&i64 from missing\nreturn &x\nend\n",
            "fn f(x:&i64):&mut i64 from x\nreturn &mut x\nend\n",
            "fn f(x:&mut i64):&i64 from x\nreturn &mut x\nend\n",
        )
        for src in cases:
            with self.subTest(src=src),self.assertRaises(RivetError):
                emit_c(src)

    def test_escape_local_or_unrelated_input_rejected(self):
        for src in (
            "fn f(x:&i64):&i64 from x\nlet a=1\nreturn &a\nend\n",
            "fn f(x:&i64,y:&i64):&i64 from x\nreturn &y\nend\n",
            "fn f(x:&i64,y:bool):&i64 from x\nif y\nreturn &x\nelse\nlet a=1\nreturn &a\nend\nend\n",
            IDENTITY+"fn f(x:&i64):&i64 from x\nlet a=1\nlet b=get[i64](&a)\nreturn &b\nend\n",
        ):
            with self.subTest(src=src),self.assertRaisesRegex(RivetError,"designated borrowed input"):
                emit_c(src)

    def test_lexical_alias_prevents_root_access_and_move(self):
        for stmt in ("say p.left","p.left=2","let c=left(&mut p)"):
            with self.subTest(stmt=stmt),self.assertRaises(RivetError):
                emit_c(PAIR+LEFT+INIT+"let a=left(&mut p)\n"+stmt+"\n")
        with self.assertRaises(RivetError):
            emit_c("fn item(v:&mut Vec[i64]):&mut i64 from v\nreturn &mut v[0]\nend\n"
                   "let v:Vec[i64]=vec()\npush(&mut v,1)\nlet a=item(&mut v)\nlet other=move(v)\n")

    def test_shared_alias_write_rejected(self):
        with self.assertRaisesRegex(RivetError,"shared reference"):
            emit_c(IDENTITY+"let v=1\nlet alias=get[i64](&v)\nalias=2\n")

    def test_bounds_and_persistent_alias_storage_still_rejected(self):
        for src in (
            "struct Bad\nfield ref:&i64\nend\n",
            IDENTITY+"let v=1\nlet alias:&i64=get[i64](&v)\n",
            IDENTITY+"let v=1\nsay get[i64](&v)\n",
            "fn bad[T](x:T):&T from x\nreturn &x\nend\n",
        ):
            with self.subTest(src=src),self.assertRaises(RivetError):
                emit_c(src)

    def test_retained_source_only_not_unrelated_field(self):
        src=PAIR+"fn keep(a:&mut i64,b:&mut i64):&mut i64 from a\nb+=1\nreturn &mut a\nend\n"+BUMP+INIT+"let alias=keep(&mut p.left,&mut p.right)\n"
        emit_c(src+"say bump(&mut p.right)\nsay bump(&mut alias)\n")
        with self.assertRaisesRegex(RivetError,"Conflicting loans"):
            emit_c(src+"say bump(&mut p.left)\n")

    def test_reborrowing_borrowed_alias_has_lexical_lifetime(self):
        src=SET+"let x=1\nlet a=set[i64](&mut x)\n"
        emit_c(src+"if true\nlet b=set[i64](&mut a)\nb=2\nend\na=3\n")
        with self.assertRaises(RivetError):
            emit_c(src+"let b=set[i64](&mut a)\na=3\n")

    def test_reference_result_unavailable_as_first_class_contract_value(self):
        with self.assertRaises(RivetError):
            emit_c("fn f(x:&i64):&i64 from x\nensures result==1\nreturn &x\nend\n")

@unittest.skipUnless(CC,"C compiler required")
class ReferenceExecution(unittest.TestCase):
    def run_src(self,src,root=None):
        with tempfile.TemporaryDirectory() as tmp:
            d=Path(tmp)
            exe=d/("test.exe" if os.name=="nt" else "test")
            options=dict(compiler=CC,intrinsic_checks=True)
            if root is not None:
                options.update(filename=str(root/"main.rvt"),module_root=root)
            build_native(src,exe,**options)
            return subprocess.run([str(exe)],capture_output=True,timeout=10)

    def test_native_demo(self):
        p=self.run_src(Path("examples/systems/reference_returns.rvt").read_text(encoding="utf-8"))
        self.assertEqual(p.returncode,0,p.stderr)
        self.assertEqual(p.stdout.splitlines(),[b"42",b"42",b"9"])

    def test_nested_calls_copy_scalar_not_pointer(self):
        src=SET+BUMP+"""let x=7
if true
    let alias=set[i64](&mut x)
    if true
        let r=set[i64](&mut alias)
        r+=2
    end
    say bump(set[i64](&mut alias))
    let value=alias
    value+=10
    say alias
    say value
end
say x
"""
        p=self.run_src(src)
        self.assertEqual(p.returncode,0,p.stderr)
        self.assertEqual(p.stdout.splitlines(),[b"10",b"10",b"20",b"10"])

    def test_return_from_slice_and_owned_record_field(self):
        src="""struct Packet
field data:bytes
end
fn data(p:&mut Packet):&mut bytes from p
return &mut p.data
end
fn byte_at(s:&mut Slice[u8],i:i64):&mut u8 from s
return &mut s[i]
end
let initial=bytes_from("abc")
let pkt=Packet(move(initial))
if true
let payload=data(&mut pkt)
let add=bytes_from("!")
append_bytes(&mut payload,&add)
if true
let v=view(&mut payload,0,4)
let b=byte_at(&mut v,0)
b=u8(90)
end
end
"""
        p=self.run_src(src+"say_utf8(&pkt.data)\n")
        self.assertEqual(p.returncode,0,p.stderr)
        self.assertEqual(p.stdout.splitlines(),[b"Zbc!"])

    def test_return_projection_bounds_trap_before_escape(self):
        src="fn at(x:&mut [i64;2],i:i64):&mut i64 from x\nreturn &mut x[i]\nend\nlet a=[1,2]\nlet alias=at(&mut a,2)\nsay alias\n"
        p=self.run_src(src)
        self.assertNotEqual(p.returncode,0,p.stderr)
        self.assertIn(b"index out of bounds",p.stderr)
        self.assertEqual(p.stdout,b"")

    def test_returns_preserve_contract_traps(self):
        src="fn positive(x:&i64):&i64 from x\nrequires x>0\nreturn &x\nend\nlet a=0\nlet alias=positive(&a)\nsay alias\n"
        p=self.run_src(src)
        self.assertNotEqual(p.returncode,0,p.stderr)
        self.assertIn(b"requires contract failed",p.stderr)

    def test_module_and_recursive_origin(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            (root/"lib.rvt").write_text(
                "fn recurse(x:&mut i64,n:i64):&mut i64 from x\nif n==0\nreturn &mut x\nelse\nreturn recurse(&mut x,n-1)\nend\nend\n",
                encoding="utf-8")
            p=self.run_src('import "lib.rvt" as lib\nlet x=20\nif true\nlet ref=lib.recurse(&mut x,3)\nref+=2\nend\nsay x\n',root)
        self.assertEqual(p.returncode,0,p.stderr)
        self.assertEqual(p.stdout.splitlines(),[b"22"])

    def test_scope_reuses_name_without_stale_mutability(self):
        p=self.run_src(IDENTITY+"let x=1\nif true\nlet value=get[i64](&x)\nsay value\nend\nlet value=2\nvalue+=1\nsay value\n")
        self.assertEqual(p.returncode,0,p.stderr)
        self.assertEqual(p.stdout.splitlines(),[b"1",b"3"])

if __name__=="__main__":
    unittest.main()

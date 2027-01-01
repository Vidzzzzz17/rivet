"""Sound path-based disjoint loans and exact retained loan identity."""
from pathlib import Path
import os
import shutil
import subprocess
import tempfile
import unittest

from rivet.errors import RivetError
from rivet.native import build_native,emit_c,_disjoint_places

CC=next((c for c in ("clang","gcc","cc") if shutil.which(c)),None)
PAIR="struct Pair\nfield left:[i64;2]\nfield right:[i64;2]\nend\n"
UPDATE="fn update(a:&mut i64,b:&mut i64):i64\na+=1\nb+=2\nreturn a+b\nend\n"
INIT="let pair=Pair([1,2],[3,4])\n"
KEEP="fn keep(a:&mut Slice[i64],b:&mut i64):&mut Slice[i64] from a\nb+=1\nreturn view(&mut a,0,1)\nend\n"
REVERSED="fn keep_late(b:&mut i64,a:&mut Slice[i64]):&mut Slice[i64] from a\nb+=1\nreturn view(&mut a,0,1)\nend\n"

class DisjointChecks(unittest.TestCase):
    def test_path_proof_only_distinct_known_selectors(self):
        left=(("field","a"),)
        right=(("field","b"),)
        self.assertTrue(_disjoint_places(left,right))
        self.assertTrue(_disjoint_places((("index",0),),(("index",1),)))
        self.assertFalse(_disjoint_places((),left))
        self.assertFalse(_disjoint_places(left,left+(("index",0),)))
        self.assertFalse(_disjoint_places((("index",None),),(("index",1),)))
        self.assertFalse(_disjoint_places((("field","a"),),(("index",0),)))
        self.assertFalse(_disjoint_places((("index",None),("field","a")),(("index",None),("field","b"))))

    def test_same_root_disjoint_nested_paths(self):
        emit_c(PAIR+UPDATE+INIT+"say update(&mut pair.left[0],&mut pair.left[1])\nsay update(&mut pair.left[0],&mut pair.right[0])\n")

    def test_same_element_and_dynamic_unknown_rejected(self):
        for expr in ("update(&mut pair.left[0],&mut pair.left[0])",
                     "update(&mut pair.left[i],&mut pair.left[1])",
                     "update(&mut pair.left[i],&mut pair.left[j])"):
            with self.subTest(expr=expr),self.assertRaisesRegex(RivetError,"Conflicting loans"):
                emit_c(PAIR+UPDATE+INIT+"let i=0\nlet j=1\nsay "+expr+"\n")

    def test_prefix_whole_and_resize_conflicts(self):
        for source in (
            PAIR+"fn f(a:&mut i64,b:&mut Pair):i64=a\n"+INIT+"say f(&mut pair.left[0],&mut pair)\n",
            PAIR+"fn f(a:&mut i64,b:&mut [i64;2]):i64=a\n"+INIT+"say f(&mut pair.left[0],&mut pair.left)\n",
            UPDATE+"let v:Vec[i64]=vec()\npush(&mut v,1)\nlet a=view(&mut v,0,1)\nclear(&mut v)\n",
            "fn f(a:&i64,b:Vec[i64]):i64=a\nlet v:Vec[i64]=vec()\npush(&mut v,1)\nsay f(&v[0],move(v))\n",
        ):
            with self.subTest(source=source),self.assertRaises(RivetError):
                emit_c(source)

    def test_whole_root_read_remains_conservative(self):
        with self.assertRaises(RivetError):
            emit_c(PAIR+INIT+"let v=view(&mut pair.left,0,1)\nsay pair.right[0]\n")

    def test_exact_retained_loan_blocks_its_origin_not_sibling(self):
        for definition,call in ((KEEP,"keep(view(&mut pair.left,0,2),&mut pair.right[0])"),
                                (REVERSED,"keep_late(&mut pair.right[0],view(&mut pair.left,0,2))")):
            src=PAIR+UPDATE+definition+INIT+"let a="+call+"\n"
            # The unrelated right field's loan is released.
            emit_c(src+"say update(&mut a[0],&mut pair.right[0])\n")
            # But the actual left field is still exclusively borrowed.
            with self.assertRaisesRegex(RivetError,"Conflicting loans"):
                emit_c(src+"say update(&mut pair.left[0],&mut pair.right[0])\n")

    def test_shared_mutable_disjoint_and_overlap(self):
        base=PAIR+"fn f(a:&mut i64,b:&i64):i64\na=b\nreturn a\nend\n"+INIT
        emit_c(base+"say f(&mut pair.left[0],&pair.right[0])\n")
        with self.assertRaisesRegex(RivetError,"Conflicting loans"):
            emit_c(base+"say f(&mut pair.left[0],&pair.left[0])\n")

@unittest.skipUnless(CC,"C compiler required")
class DisjointExecution(unittest.TestCase):
    def run_src(self,src):
        with tempfile.TemporaryDirectory() as tmp:
            exe=Path(tmp)/("test.exe" if os.name=="nt" else "test")
            build_native(src,exe,compiler=CC,intrinsic_checks=True)
            return subprocess.run([str(exe)],capture_output=True,timeout=10)

    def test_native_demo(self):
        p=self.run_src(Path("examples/systems/disjoint_borrows.rvt").read_text(encoding="utf-8"))
        self.assertEqual(p.returncode,0,p.stderr)
        self.assertEqual(p.stdout.splitlines(),[b"34",b"43",b"56",b"31",b"25"])

    def test_owned_nested_vector_elements_are_disjoint(self):
        source=UPDATE+"""let v:Vec[Vec[i64]]=vec()
let first:Vec[i64]=vec()
let second:Vec[i64]=vec()
push(&mut first,10)
push(&mut second,20)
push(&mut v,move(first))
push(&mut v,move(second))
say update(&mut v[0][0],&mut v[1][0])
say sum_range(&v[0],0,1)
say sum_range(&v[1],0,1)
"""
        p=self.run_src(source)
        self.assertEqual(p.returncode,0,p.stderr)
        self.assertEqual(p.stdout.splitlines(),[b"33",b"11",b"22"])

    def test_disjoint_lexical_views_and_scope_release(self):
        src=PAIR+UPDATE+INIT+"""if true
let a=view(&mut pair.left,0,2)
let b=view(&mut pair.right,0,2)
say update(&mut a[0],&mut b[0])
end
say pair.left[0]
say pair.right[0]
"""
        p=self.run_src(src)
        self.assertEqual(p.returncode,0,p.stderr)
        self.assertEqual(p.stdout.splitlines(),[b"7",b"2",b"5"])

    def test_checked_index_traps_before_call(self):
        src=UPDATE+"let a=[1,2]\nsay update(&mut a[0],&mut a[9])\n"
        p=self.run_src(src)
        self.assertNotEqual(p.returncode,0,p.stderr)
        self.assertIn(b"index out of bounds",p.stderr)
        self.assertEqual(p.stdout,b"")

if __name__=="__main__":
    unittest.main()

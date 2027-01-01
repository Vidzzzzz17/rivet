"""Nested static ownership paths and overlapping branch-state joins."""
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

from rivet.errors import RivetError
from rivet.native import build_native, emit_c

CC=next((c for c in ("clang","gcc","cc") if shutil.which(c)),None)
DECL="""struct Leaf
field data:bytes
field sibling:bytes
field id:i64
end
struct Branch
field leaf:Leaf
field note:bytes
end
struct Root
field branch:Branch
field label:bytes
end
"""
INIT="""let a=bytes_from("a")
let b=bytes_from("b")
let leaf=Leaf(move(a),move(b),7)
let memo=bytes_from("note")
let branch=Branch(move(leaf),move(memo))
let name=bytes_from("root")
let root=Root(move(branch),move(name))
"""
ROOT=DECL+INIT
CUT="let extracted=take_member(&mut root.branch.leaf.data)\n"
NEW_LEAF="""let next_data=bytes_from("new")
let next_sibling=bytes_from("new-sibling")
let next_leaf=Leaf(move(next_data),move(next_sibling),42)
"""


class NestedPartialChecks(unittest.TestCase):
    def test_nested_ancestors_and_descendants_rejected(self):
        for tail in (
            CUT+"let x=take_member(&mut root.branch.leaf.data)\n",
            CUT+"let x=take_member(&mut root.branch.leaf)\n",
            CUT+"let x=take_member(&mut root.branch)\n",
            CUT+"let x=move(root)\n",
            CUT+"say_utf8(&root.branch.leaf.data)\n",
            CUT+"say root.branch.leaf.data[0]\n",
            CUT+"let v=view(&root.branch.leaf.data,0,0)\n",
            CUT+"let x=replace_owned(&mut root.branch.leaf,move(leaf))\n",
            "let x=take_member(&mut root.branch.leaf)\nrestore_member(&mut root.branch.leaf.data,bytes_from(\"bad\"))\n",
            "let x=take_member(&mut root.branch)\nrestore_member(&mut root.branch.leaf,move(leaf))\n",
            "let x=take_member(&mut root.branch)\nsay root.branch.leaf.id\n",
            "let x=take_member(&mut root.branch.leaf.data[0])\n",
            "if true\nlet parent=take_member(&mut root.branch.leaf)\nelse\n"+CUT+
                 "end\nrestore_member(&mut root.branch.leaf.data,bytes_from(\"bad\"))\n",
            "let v=view(&root.branch.leaf.data,0,1)\n"+CUT,
            CUT+"for i in 0..2\nrestore_member(&mut root.branch.leaf.data,bytes_from(\"bad\"))\nend\n",
        ):
            with self.subTest(tail=tail),self.assertRaises(RivetError):
                emit_c(ROOT+tail)

    def test_join_path_oracle(self):
        paths=("branch","branch.leaf","branch.leaf.data","branch.leaf.sibling","label")
        # Each branch moves a single field. The oracle rejects every access
        # that intersects either missing path by a true ancestor prefix.
        for left in paths:
            for right in paths:
                entry=ROOT+f"if true\nlet left=take_member(&mut root.{left})\nelse\nlet right=take_member(&mut root.{right})\nend\n"
                for dest in paths:
                    parts=dest.split(".")
                    overlaps=any(parts[:len(m.split("."))]==m.split(".") or m.split(".")[:len(parts)]==parts for m in (left,right))
                    source=entry+f"let outcome=take_member(&mut root.{dest})\n"
                    with self.subTest(left=left,right=right,dest=dest):
                        if overlaps:
                            with self.assertRaises(RivetError): emit_c(source)
                        else: emit_c(source)


@unittest.skipUnless(CC,"C compiler required")
class NestedPartialExecution(unittest.TestCase):
    def run_native(self,source,expected,*,sanitized=False):
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder)
            exe=root/("nested.exe" if os.name=="nt" else "nested")
            if sanitized:
                c=root/"nested.c"
                c.write_text(emit_c(source),encoding="utf-8")
                subprocess.run([CC,"-std=c11","-O2","-DRIVET_TRACK_HEAP","-fsanitize=undefined","-fno-sanitize-recover=all",str(c),"-o",str(exe)],check=True,timeout=45)
            else:
                build_native(source,exe,compiler=CC)
            p=subprocess.run([str(exe)],capture_output=True,timeout=10)
            self.assertEqual((p.returncode,p.stdout.splitlines(),p.stderr),(0,[x.encode() for x in expected],b""))

    def test_deep_siblings_writes_restore_and_whole_transfer(self):
        source=ROOT+CUT+"""say_utf8(&extracted)
say_utf8(&root.branch.leaf.sibling)
say_utf8(&root.branch.note)
say_utf8(&root.label)
root.branch.leaf.id+=5
say root.branch.leaf.id
if true
    let v=view(&root.branch.leaf.sibling,0,1)
    say i64(v[0])
end
restore_member(&mut root.branch.leaf.data,move(extracted))
let all=move(root)
say_utf8(&all.branch.leaf.data)
"""
        self.run_native(source,["a","b","note","root","12","98","a"])
        if sys.platform.startswith("linux"):
            self.run_native(source,["a","b","note","root","12","98","a"],sanitized=True)

    def test_ancestor_restoration_drops_intact_child_and_missing_child(self):
        source=ROOT+CUT+NEW_LEAF+"""let second=take_member(&mut root.branch.leaf.sibling)
restore_member(&mut root.branch.leaf,move(next_leaf))
say_utf8(&extracted)
say_utf8(&second)
say_utf8(&root.branch.leaf.data)
say_utf8(&root.branch.leaf.sibling)
say root.branch.leaf.id
let whole=move(root)
say_utf8(&whole.label)
"""
        self.run_native(source,["a","b","new","new-sibling","42","root"])
        if sys.platform.startswith("linux"):
            self.run_native(source,["a","b","new","new-sibling","42","root"],sanitized=True)

    def test_overlapping_branch_states_restore_ancestor_on_either_path(self):
        source=DECL+"""fn work(flag:bool):i64
"""+INIT+"""if flag
    let child=take_member(&mut root.branch.leaf)
    say_utf8(&child.sibling)
else
    let removed=take_member(&mut root.branch.leaf.data)
    say_utf8(&removed)
end
"""+NEW_LEAF+"""restore_member(&mut root.branch.leaf,move(next_leaf))
let full=move(root)
say_utf8(&full.branch.note)
say_utf8(&full.branch.leaf.data)
return full.branch.leaf.id
end
say work(true)
say work(false)
"""
        expected=["b","note","new","42","a","note","new","42"]
        self.run_native(source,expected)
        if sys.platform.startswith("linux"):
            self.run_native(source,expected,sanitized=True)

    def test_disjoint_partial_paths_and_cleanup_on_return(self):
        source=DECL+"""fn extract(root:Root):bytes
let p=take_member(&mut root.branch.leaf.data)
let l=take_member(&mut root.label)
say_utf8(&l)
say_utf8(&root.branch.note)
return move(p)
end
"""+INIT+"""let outcome=extract(move(root))
say_utf8(&outcome)
"""
        expected=["root","note","a"]
        self.run_native(source,expected)
        if sys.platform.startswith("linux"):
            self.run_native(source,expected,sanitized=True)

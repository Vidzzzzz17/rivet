"""Loop-edge ownership invariants for temporary partial record moves."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from rivet.errors import RivetError
from rivet.native import build_native, emit_c
from test_native_nested_partial import CC, DECL, INIT, ROOT

CUT = "let detached=take_member(&mut root.branch.leaf.data)\n"
PUT = "restore_member(&mut root.branch.leaf.data,move(detached))\n"

class LoopPartialChecks(unittest.TestCase):
    def test_unrestored_loop_edges(self):
        for body in (
            CUT,
            CUT+"break\n"+PUT,
            CUT+"continue\n"+PUT,
            CUT+"if i==1\n"+PUT+"end\n",
            CUT+"for j in 0..2\nrestore_member(&mut root.branch.leaf.data,bytes_from(\"x\"))\nend\n"+PUT,
        ):
            with self.subTest(body=body), self.assertRaises(RivetError):
                emit_c(ROOT+"for i in 0..3\n"+body+"end\n")
        for body in (CUT, CUT+"break\n"+PUT, CUT+"continue\n"+PUT):
            with self.subTest(body=body), self.assertRaises(RivetError):
                emit_c(ROOT+"while true\n"+body+"end\n")

    def test_while_condition_cannot_consume_outer_member(self):
        source=DECL+"""fn consumes(body:bytes):bool
return false
end
"""+INIT+"""while consumes(take_member(&mut root.branch.leaf.data))
end
"""
        with self.assertRaises(RivetError):
            emit_c(source)

    def test_loop_edge_oracle(self):
        # Each path overlaps only its own target; every explicit edge must
        # restore precisely the same entry state, regardless of reachability.
        paths=("branch.leaf.data","branch.leaf.sibling","branch.note","label")
        for path in paths:
            cut=f"let taken=take_member(&mut root.{path})\n"
            put=f"restore_member(&mut root.{path},move(taken))\n"
            for edge in ("", "break\n", "continue\n"):
                for restored in (False, True):
                    body=cut+(put if restored else "")+edge
                    with self.subTest(path=path, edge=edge, restored=restored):
                        source=ROOT+"for i in 0..2\n"+body+"end\n"
                        if restored: emit_c(source)
                        else:
                            with self.assertRaisesRegex(RivetError, "match loop entry"):
                                emit_c(source)

    def test_neutral_loop_and_conservative_join(self):
        for body in (
            CUT+PUT,
            CUT+"if i==1\n"+PUT+"continue\nelse\n"+PUT+"end\n",
            CUT+"if i==1\n"+PUT+"break\nelse\n"+PUT+"end\n",
            "if i==1\n"+CUT+PUT+"end\n",
            "for j in 0..2\n"+CUT+PUT+"end\n",
        ):
            with self.subTest(body=body):
                emit_c(ROOT+"for i in 0..3\n"+body+"end\nlet whole=move(root)\n")
        # The input already has a missing path. Restore+retake leaves the
        # same conservative invariant; the zero-iteration path stays valid.
        emit_c(ROOT+CUT+"for i in 0..3\nrestore_member(&mut root.branch.leaf.data,bytes_from(\"b\"))\nlet again=take_member(&mut root.branch.leaf.data)\nend\n"+PUT)

@unittest.skipUnless(CC, "C compiler required")
class LoopPartialExecution(unittest.TestCase):
    def run_case(self, source, expected, sanitized=False):
        with tempfile.TemporaryDirectory() as raw:
            root=Path(raw)
            exe=root/("loop.exe" if os.name=="nt" else "loop")
            if sanitized:
                c=root/"loop.c"
                c.write_text(emit_c(source),encoding="utf-8")
                subprocess.run([CC,"-std=c11","-O2","-DRIVET_TRACK_HEAP","-fsanitize=undefined","-fno-sanitize-recover=all",str(c),"-o",str(exe)],check=True,timeout=45)
            else:
                build_native(source,exe,compiler=CC)
            result=subprocess.run([str(exe)],capture_output=True,timeout=10)
            self.assertEqual((result.returncode,result.stdout.splitlines(),result.stderr),(0,[x.encode() for x in expected],b""))

    def test_for_break_continue_and_nested_cleanup(self):
        source=ROOT+"""for i in 0..5
let detached=take_member(&mut root.branch.leaf.data)
say_utf8(&detached)
if i==1
    restore_member(&mut root.branch.leaf.data,move(detached))
    continue
elif i==3
    restore_member(&mut root.branch.leaf.data,move(detached))
    break
else
    restore_member(&mut root.branch.leaf.data,move(detached))
end
for j in 0..2
    let other=take_member(&mut root.branch.leaf.sibling)
    restore_member(&mut root.branch.leaf.sibling,move(other))
end
end
let whole=move(root)
say_utf8(&whole.branch.leaf.sibling)
"""
        for sanitized in (False,True) if sys.platform.startswith("linux") else (False,):
            self.run_case(source,["a","a","a","a","b"],sanitized)

    def test_while_and_missing_entry(self):
        source=ROOT+CUT+"""let n=0
while n<4
    restore_member(&mut root.branch.leaf.data,bytes_from("new"))
    let again=take_member(&mut root.branch.leaf.data)
    say_utf8(&again)
    n+=1
end
""" + PUT + """let whole=move(root)
say_utf8(&whole.branch.leaf.data)
"""
        for sanitized in (False,True) if sys.platform.startswith("linux") else (False,):
            self.run_case(source,["new"]*4+["a"],sanitized)

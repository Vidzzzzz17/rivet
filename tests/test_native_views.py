"""Lexical native views: no copying, escaping or invalidating the owner."""
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

from rivet.errors import RivetError
from rivet.native import build_native, emit_c

CC = next((x for x in ("clang", "gcc", "cc") if shutil.which(x)), None)
VECTOR = "let v:Vec[i64]=vec()\npush(&mut v,1)\npush(&mut v,2)\n"

class ViewChecks(unittest.TestCase):
    def test_reject_persistent_loan_conflicts(self):
        cases = [
            VECTOR + "let s=view(&v,0,1)\npush(&mut v,3)\n",
            VECTOR + "let s=view(&v,0,1)\nv[0]=9\n",
            VECTOR + "let s=view(&v,0,1)\nv[0]+=1\n",
            VECTOR + "let s=view(&mut v,0,1)\nsay v[0]\n",
            VECTOR + "let s=view(&mut v,0,1)\nlet t=view(&v,0,1)\n",
            VECTOR + "let s=view(&v,0,1)\nlet t=view(&mut v,1,2)\n",
            VECTOR + "let s=view(&v,0,1)\nlet moved=move(v)\n",
            VECTOR + "let s=view(&v,0,1)\ns[0]=1\n",
            "let a=[1,2]\nlet s=view(&a,0,1)\na=[3,4]\n",
            "let a=buffer(2)\nlet s=view(&a,0,2)\nresize(&mut a,9)\n",
            "fn grow(a:&mut bytes):i64\n return resize(&mut a,2)\nend\nlet a=buffer(1)\nlet s=view(&a,0,grow(&mut a))\n",
            "fn g(a:&bytes):i64\n let s=view(&mut a,0,1)\n return len(s)\nend\n",
        ]
        for source in cases:
            with self.subTest(source=source), self.assertRaises(RivetError):
                emit_c(source)

    def test_reject_view_escape_or_copy(self):
        cases = [
            VECTOR + "let s=view(&v,0,1)\nlet copy=s\n",
            VECTOR + "let s=view(&v,0,1)\nlet t=view(&mut s,0,1)\n",
            VECTOR + "say view(&v,0,1)\n",
            VECTOR + "let s:i64=view(&v,0,1)\n",
            "fn f(a:&bytes):i64\n let s=view(&a,0,1)\n return s\nend\n",
            "fn take(a:&bytes):i64\n return len(a)\nend\nlet a=buffer(1)\nlet s=view(&a,0,1)\nsay take(&s)\n",
            "let a=[1,2]\nif true\n let s=view(&a,0,1)\nend\nsay s[0]\n",
        ]
        for source in cases:
            with self.subTest(source=source), self.assertRaises(RivetError):
                emit_c(source)

    def test_zero_copy_descriptor(self):
        code = emit_c("let a=[10,20]\nlet s=view(&a,0,1)\nsay s[0]\n")
        main = code.split("int main(int argc, char **argv)",1)[1]
        self.assertIn("rv_slice",main)
        self.assertNotIn("rv_allocate(",main)
        self.assertNotIn("memcpy(",main)

@unittest.skipUnless(CC,"C compiler required")
class ViewExecution(unittest.TestCase):
    def build_run(self, source, expected=None, error=None):
        with tempfile.TemporaryDirectory() as tmp:
            out=Path(tmp)/("view.exe" if os.name=="nt" else "view")
            build_native(source,out,compiler=CC)
            result=subprocess.run([str(out)],capture_output=True,text=True,timeout=10)
            if error is not None:
                self.assertNotEqual(result.returncode,0)
                self.assertIn(error,result.stderr)
            else:
                self.assertEqual(result.returncode,0,result.stderr)
                self.assertEqual(result.stdout.splitlines(),expected)

    def test_vector_bytes_fixed_array(self):
        self.build_run(Path("examples/systems/views.rvt").read_text(encoding="utf-8"),
                       ["2","20","10","27","27","42","4","aZc","8"])

    def test_mutable_reborrow_and_scope_release(self):
        self.build_run("""fn edit(a:&mut Vec[i64]):i64
    if true
        let s=view(&mut a,0,1)
        s[0]=25
    end
    push(&mut a,30)
    return len(a)
end
""" + VECTOR + """say edit(&mut v)
say v[0]
if true
    let s=view(&v,0,1)
    say s[0]
end
let moved=move(v)
say len(moved)
""", ["3","25","25","3"])

    def test_empty_and_bounds(self):
        self.build_run("let v:Vec[i64]=vec()\nlet s=view(&v,0,0)\nsay len(s)\n",["0"])
        for interval in ("-1,1","1,0","0,3"):
            self.build_run(VECTOR+"let s=view(&v,"+interval+")\nsay len(s)\n",
                           error="slice range out of bounds")
        self.build_run(VECTOR+"let s=view(&v,0,1)\nsay s[1]\n",
                       error="array index out of bounds")

    def test_view_released_in_each_loop_iteration(self):
        self.build_run(VECTOR + """for i in 0..3
    if i==0
        let s=view(&mut v,0,1)
        s[0]+=1
        continue
    end
    if i==1
        let s=view(&v,0,1)
        say s[0]
        continue
    end
    let s=view(&mut v,0,1)
    s[0]+=1
    break
end
push(&mut v,3)
say v[0]
say len(v)
""", ["2","3","3"])

if __name__=="__main__":
    unittest.main()

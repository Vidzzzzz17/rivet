"""Scoped owned heap buffers: no copies, escape or use after scope."""
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

from rivet.errors import RivetError
from rivet.native import build_native, emit_c

CC = next((x for x in ("clang", "gcc", "cc") if shutil.which(x)), None)


class HeapTypeTests(unittest.TestCase):
    def test_reject_copy_escape_reassign_and_shared_writes(self):
        snippets = [
            "let a=buffer(4)\nlet b=a\n",
            "let a=buffer(4)\na=buffer(9)\n",
            "let a=[1]\na=buffer(2)\n",
            "say buffer(5)\n",
            "let a: i64 = buffer(1)\n",
            "let a: bytes = 1\n",
            "fn f(b: bytes): i64\n return 0\nend\nlet b=buffer(1)\nsay f(b)\n",
            "fn f(): bytes\n let a=buffer(1)\n return a\nend\n",
            "struct R\n field data: bytes\nend\n",
            "let a: [bytes;2] = [1,2]\n",
            "fn f(b: &bytes): i64\n b[0] = u8(1)\n return 0\nend\n",
            "fn f(b: &bytes): i64\n ensures len(old(b)) == 1\n return 0\nend\n",
            "if true\n let a=buffer(1)\nend\nsay len(a)\n",
            "let a=buffer(3)\nlet b=[a]\n",
            "fn m(a: &mut bytes,b: &bytes): i64\n return len(a)+len(b)\nend\nlet b=buffer(1)\nsay m(&mut b,&b)\n",
        ]
        for src in snippets:
            with self.subTest(source=src), self.assertRaises(RivetError):
                emit_c(src)


@unittest.skipUnless(CC, "C compiler required")
class HeapExecutionTests(unittest.TestCase):
    def run_buffer(self, src, tracking=False):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            exe = root / ("heap.exe" if os.name == "nt" else "heap")
            if tracking:
                c = root / "heap.c"
                c.write_text(emit_c(src), encoding="utf-8")
                subprocess.run([CC, "-std=c11", "-O2", "-DRIVET_TRACK_HEAP",
                                str(c), "-o", str(exe)], check=True, timeout=120)
            else:
                build_native(src, exe, compiler=CC)
            return subprocess.run([str(exe)], capture_output=True, text=True, timeout=15)

    def test_heap_sample_and_scope_cleanup(self):
        src = Path("examples/systems/heap.rvt").read_text(encoding="utf-8")
        result = self.run_buffer(src, tracking=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.splitlines(), ["130","0","65536","8355840"])

    def test_zero_initialization_reborrow_and_normal_while_cleanup(self):
        src = """fn set_first(b: &mut bytes): i64
    b[0]=u8(9)
    return len(b)
end
fn delegate(b: &mut bytes): i64
    return set_first(&mut b)
end
let a = buffer(2)
say a[0]
say delegate(&mut a)
say a[0]
let i=0
while i < 200
    let b=buffer(1024)
    i+=1
    if i == 4
        continue
    end
    b[1023]=u8(5)
end
say i
"""
        result = self.run_buffer(src, tracking=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.splitlines(), ["0","2","9","200"])

    def test_nested_loop_cleanup_does_not_drop_outer_owner(self):
        src = """let outer=buffer(1)
outer[0]=u8(7)
for i in 0..3
    let mid=buffer(1)
    mid[0]=u8(9)
    for j in 0..5
        let inner=buffer(10)
        if j == 0
            continue
        end
        break
    end
    say mid[0]
end
say outer[0]
"""
        result = self.run_buffer(src, tracking=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.splitlines(), ["9","9","9","7"])

    def test_safe_rejection_at_runtime(self):
        cases = [
            ("let b=buffer(-1)\n", "buffer length out of range"),
            ("let b=buffer(16777217)\n", "buffer length out of range"),
            ("let b=buffer(0)\nsay b[0]\n", "array index out of bounds"),
            ("let b=buffer(1)\nb[1]=u8(9)\n", "array index out of bounds"),
            ("let b=buffer(1)\nb[-1]+=u8(9)\n", "array index out of bounds"),
        ]
        for src, msg in cases:
            with self.subTest(src=src):
                result = self.run_buffer(src)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn(msg, result.stderr)


if __name__ == "__main__":
    unittest.main()

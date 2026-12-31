"""Call-scoped loans: no escaping pointers or overlapping mutable access."""
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

from rivet import run_source
from rivet.errors import RivetError
from rivet.native import build_native, emit_c

CC = next((x for x in ("clang", "gcc", "cc") if shutil.which(x)), None)

MUT = """fn mutate(x: &mut i64): i64
    x += 1
    return x
end
"""
PAIR = """fn pair(x: &mut i64, y: &i64): i64
    x += y
    return x
end
"""
VALUE = """fn mix(x: &mut i64, y: i64): i64
    x += y
    return x
end
"""
SHARED_VALUE = """fn shared_value(x: &i64, y: i64): i64
    return x + y
end
"""


class NativeBorrowTypeTests(unittest.TestCase):
    def test_reject_aliases_and_conflicting_nested_calls(self):
        cases = [
            PAIR + "let a = 1\nsay pair(&mut a, &a)\n",
            "fn both(x: &mut i64,y: &mut i64): i64\n return x+y\nend\nlet a=1\nsay both(&mut a,&mut a)\n",
            VALUE + "let a=1\nsay mix(&mut a,a)\n",
            MUT + VALUE + "let a=1\nsay mix(&mut a,mutate(&mut a))\n",
            MUT + SHARED_VALUE + "let a=1\nsay shared_value(&a,mutate(&mut a))\n",
            PAIR + "fn g(a: &mut i64): i64\n return pair(&mut a, &a)\nend\n",
        ]
        for src in cases:
            with self.subTest(source=src), self.assertRaises(RivetError):
                emit_c(src)

    def test_reject_mutating_shared_parameter(self):
        cases = [
            "fn f(x: &i64): i64\n x = 1\n return x\nend\n",
            "fn f(x: &i64): i64\n x += 1\n return x\nend\n",
            "fn f(x: &[i64;2]): i64\n x[0] = 1\n return x[0]\nend\n",
            "struct R\n field value: i64\nend\nfn f(x: &R): i64\n x.value = 1\n return x.value\nend\n",
            MUT + "fn f(x: &i64): i64\n return mutate(&mut x)\nend\n",
        ]
        for src in cases:
            with self.subTest(source=src), self.assertRaises(RivetError):
                emit_c(src)

    def test_reject_reference_escape_and_type_mismatches(self):
        cases = [
            "let a=1\nlet b=&a\n",
            "let a=1\nlet b: &i64 = a\n",
            "fn f(x: &i64): &i64\n return x\nend\n",
            "fn f(x: i64): i64\n return &x\nend\n",
            "fn f(x: &&i64): i64\n return x\nend\n",
            MUT + "let a=1\nsay mutate(a)\n",
            MUT + "let a=1\nsay mutate(&a)\n",
            MUT + "let a=u8(1)\nsay mutate(&mut a)\n",
            MUT + "let mut=1\nsay mutate(&mut mut)\n",
            MUT + "let a=[1,2]\nsay mutate(&mut a[0])\n",
            "struct R\n field x: &i64\nend\n",
            "fn f(x: &i64): i64\n requires x == 1\n return x\nend\nsay f(&missing)\n",
        ]
        for src in cases:
            with self.subTest(source=src), self.assertRaises(RivetError):
                emit_c(src)

    def test_legacy_vm_rejects_borrows(self):
        with self.assertRaises(RivetError):
            run_source("let x = 1\nlet y = &x\n")


@unittest.skipUnless(CC, "C compiler required")
class NativeBorrowExecutionTests(unittest.TestCase):
    def verify(self, source, expected):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / ("borrow.exe" if os.name == "nt" else "borrow")
            build_native(source, out, compiler=CC)
            result = subprocess.run([str(out)], capture_output=True, text=True, timeout=10)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(result.stdout.splitlines(), expected)

    def test_record_reborrow_contracts_and_shared_aliases(self):
        self.verify(Path("examples/systems/borrows.rvt").read_text(encoding="utf-8"),
                    ["100", "true", "99", "189", "99"])

    def test_mutating_disjoint_roots_and_sequential_loans(self):
        self.verify("""fn swap(a: &mut i64, b: &mut i64): i64
    ensures a == old(b)
    ensures b == old(a)
    let temp = a
    a = b
    b = temp
    return a + b
end
""" + MUT.replace("fn mutate", "fn advance") + """let a=4
let b=9
say swap(&mut a,&mut b)
say a
say b
say advance(&mut a)
say advance(&mut a)
""", ["13","9","4","10","11"])

    def test_shared_read_copies_and_no_alias_escape(self):
        self.verify("""fn copy(a: &[i64;2]): [i64;2]
    return a
end
let a=[1,2]
let b=copy(&a)
b[0]=9
say a[0]
say b[0]
""", ["1","9"])

    def test_copy_before_mutable_borrow_and_distinct_nested_calls(self):
        self.verify(MUT + SHARED_VALUE + """fn before(value: i64, x: &mut i64): i64
    x += value
    return x
end
let a=2
let b=3
say before(a,&mut a)
say shared_value(&a, mutate(&mut b))
say a
say b
""", ["4","8","4","4"])


if __name__ == "__main__":
    unittest.main()

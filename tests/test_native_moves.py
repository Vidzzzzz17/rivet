"""Affine heap values: explicit transfer and static use-after-move checks."""
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

from rivet.errors import RivetError
from rivet.native import emit_c

CC = next((c for c in ("clang", "gcc", "cc") if shutil.which(c)), None)
CONSUME = """fn consume(x: bytes): i64
    return len(x)
end
"""


class MoveTypeTests(unittest.TestCase):
    def test_reject_consumed_and_possible_moves(self):
        cases = [
            "let a=buffer(1)\nlet b=move(a)\nsay len(a)\n",
            "let a=buffer(1)\nlet b=move(a)\nlet c=move(a)\n",
            "let a=buffer(1)\nif true\n let b=move(a)\nend\nsay len(a)\n",
            CONSUME + "let a=buffer(1)\nsay false and (consume(move(a))==1)\nsay len(a)\n",
            "let a=buffer(1)\nfor i in 0..2\n let b=move(a)\nend\n",
            CONSUME + "let a=buffer(1)\nwhile consume(move(a)) > 0\n break\nend\n",
            "fn f(x: &mut bytes): bytes\n return move(x)\nend\n",
            "fn f(x: bytes): bytes\n return x\nend\n",
            CONSUME + "let a=buffer(1)\nsay consume(a)\n",
            CONSUME + "let a=buffer(2)\nsay a[consume(move(a))]\n",
            CONSUME + "let a=buffer(2)\na[0]=u8(consume(move(a)))\n",
            CONSUME + "let a=buffer(2)\na[0]+=u8(consume(move(a)))\n",
            "fn pair(x: &bytes,y: bytes): i64\n return len(x)+len(y)\nend\nlet a=buffer(1)\nsay pair(&a,move(a))\n",
            "fn pair(x: bytes,y: &bytes): i64\n return len(x)+len(y)\nend\nlet a=buffer(1)\nsay pair(move(a),&a)\n",
            "fn pair(x: bytes,y: bytes): i64\n return len(x)+len(y)\nend\nlet a=buffer(1)\nsay pair(move(a),move(a))\n",
            "fn make(): bytes\n return buffer(1)\nend\nmake()\n",
            "let a=1\nlet b=move(a)\n",
        ]
        for source in cases:
            with self.subTest(source=source), self.assertRaises(RivetError):
                emit_c(source)


@unittest.skipUnless(CC, "C compiler required")
class MoveExecutionTests(unittest.TestCase):
    def verify(self, source, expected):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            c = root / "moves.c"
            binary = root / ("moves.exe" if os.name == "nt" else "moves")
            c.write_text(emit_c(source), encoding="utf-8")
            subprocess.run([CC, "-std=c11", "-O2", "-DRIVET_TRACK_HEAP",
                            str(c), "-o", str(binary)], check=True, timeout=120)
            result = subprocess.run([str(binary)], capture_output=True, text=True, timeout=10)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(result.stdout.splitlines(), expected)

    def test_transfer_between_locals_functions_and_returns(self):
        self.verify(Path("examples/systems/moves.rvt").read_text(encoding="utf-8"),
                    ["51","2","2","2"])

    def test_exclusive_alternative_branches_can_each_move(self):
        self.verify("""fn branches(flag: bool): i64
    let a=buffer(3)
    if flag
        let b=move(a)
        return len(b)
    else
        let c=move(a)
        return len(c)+1
    end
end
say branches(true)
say branches(false)
""", ["3","4"])

    def test_only_executed_short_circuit_path_drops_once(self):
        self.verify(CONSUME + """fn demo(flag: bool): bool
    let x=buffer(8)
    return flag and (consume(move(x))==8)
end
say demo(false)
say demo(true)
""", ["false","true"])

    def test_direct_allocation_return_and_owned_param_cleanup(self):
        self.verify("""fn make(): bytes
    ensures len(result)==3
    return buffer(3)
end
""" + CONSUME + """let a=make()
say consume(move(a))
""", ["3"])


if __name__ == "__main__":
    unittest.main()

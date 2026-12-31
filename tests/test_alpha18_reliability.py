"""Reproduce the Alpha 17 audit on managed engines and serialized bytecode."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from rivet import check_source, compile_source, run_source
from rivet.bytecode_io import encode_code, load_bytecode, save_bytecode, RVTC_FORMAT_VERSION
from rivet.errors import RivetError
from rivet.vm import VirtualMachine


class ReliabilityTests(unittest.TestCase):
    def outputs(self, source, expected):
        for engine, optimize in (("interp", False), ("vm", False), ("vm", True)):
            with self.subTest(engine=engine, optimize=optimize):
                output = []
                run_source(source, engine=engine, optimize=optimize, output=output.append)
                self.assertEqual(output, expected)
        with tempfile.TemporaryDirectory() as root:
            path = str(Path(root) / "test.rvtc")
            save_bytecode(compile_source(source), path)
            output = []
            VirtualMachine(output=output.append).execute_code(load_bytecode(path))
            self.assertEqual(output, expected)

    def proofs(self, source, expected):
        _, records = check_source(source, return_proofs=True)
        self.assertEqual([p.status for p in records], expected)

    def test_captured_mutation(self):
        self.proofs("""
let n = 1
fn clear()
    n = 0
end
fn nonzero(x)
    requires x != 0
    return x
end
clear()
say nonzero(n)
""", ["RUNTIME"])

    def test_argument_evaluation_order(self):
        self.proofs("""
let x = 1
fn clear()
    x = 0
    return 2
end
fn safe(a, b)
    requires a != 0
    return a
end
say safe(x, clear())
say safe(x, 2)
""", ["PROVEN", "RUNTIME"])

    def test_closure_not_declaration_time(self):
        self.proofs("""
let n = 1
fn nonzero(x)
    requires x != 0
    return x
end
fn later()
    say nonzero(n)
end
n = 0
later()
""", ["RUNTIME"])

    def test_branch_call_does_not_reintroduce_facts(self):
        self.proofs("""
let x = 1
fn clear()
    x = 0
    return true
end
fn nonzero(x)
    requires x != 0
    return x
end
if x != 0 and clear()
    say nonzero(x)
end
say nonzero(x)
""", ["RUNTIME", "RUNTIME"])

    def test_loop_call_invalidates_entry_facts(self):
        self.proofs("""
let n = 1
fn clear()
    n = 0
end
fn nonzero(x)
    requires x != 0
    return x
end
for i in 0..2
    say nonzero(n)
    clear()
end
""", ["RUNTIME"])

    def test_invariant_direct_and_method_rollback(self):
        self.outputs("""
struct Account
    invariant self.balance >= 0
    fn init()
        self.balance = 10
    end
    fn withdraw()
        self.balance = -1
    end
    fn fail()
        self.balance = 2
        throw "no"
    end
end
let account = Account()
let alias = account
try
    alias.balance = -1
catch e
    say e.kind
end
say account.balance
try
    account.withdraw()
catch e
    say e.kind
end
say alias.balance
try
    account.fail()
catch e
    say e.kind
end
say account.balance
""", ["ContractError", "10", "ContractError", "10", "ThrownError", "10"])

    def test_invariants_allow_multi_field_update(self):
        self.outputs("""
struct Pair
    invariant self.a == self.b
    fn init()
        self.a = 1
        self.b = 1
    end
    fn change()
        self.a = 2
        self.b = 2
    end
end
let p = Pair()
p.change()
say p.a
say p.b
""", ["2", "2"])

    def test_nested_alias_invariant_detected_at_read(self):
        self.outputs("""
struct Box
    invariant len(self.items) > 0
    fn init(items)
        self.items = items
    end
end
let items = [1]
let box = Box(items)
items.clear()
try
    say box.items
catch e
    say e.kind
finally
    say "cleanup"
end
""", ["ContractError", "cleanup"])

    def test_large_range_exact_and_small_slice(self):
        self.outputs("""
let huge = 0..9223372036854775808
say len(huge)
say huge[-1]
say huge[1..4]
say not huge
say len(range(10, -10, -3))
try
    say huge[0..1000001]
catch e
    say e.kind
finally
    say "cleanup"
end
""", ["9223372036854775808", "9223372036854775807", "[1, 2, 3]", "false", "7", "RuntimeError", "cleanup"])

    def test_cyclic_format_equality_and_old(self):
        self.outputs("""
let xs = []
xs.push(xs)
let ys = []
ys.push(ys)
say xs
say xs == ys
ys.push(1)
say xs == ys
fn same(items)
    ensures old(items) == items
    return 42
end
try
    say same(xs)
finally
    say "cleanup"
end
""", ["[<cycle>]", "true", "false", "42", "cleanup"])

    def test_deep_value_catch_and_finally(self):
        self.outputs("""
let x = []
for i in 0..150
    x = [x]
end
try
    say x
catch e
    say e.kind
finally
    say "cleanup"
end
""", ["RuntimeError", "cleanup"])

    def test_invalid_bytecode_diagnostics(self):
        def fixture():
            return {"magic": "RVTC", "version": RVTC_FORMAT_VERSION, "code": encode_code(compile_source("say 42"))}
        cases = []
        p = fixture(); del p["code"]; cases.append(p)
        p = fixture(); p["code"]["instructions"][0][0] = "MISSING_OP"; cases.append(p)
        p = fixture(); p["code"]["instructions"][0][1] = 9999; cases.append(p)
        p = fixture(); p["code"]["instructions"][0][1] = True; cases.append(p)
        p = fixture(); p["code"]["instructions"][0][:2] = ["JUMP", -1]; cases.append(p)
        p = fixture(); p["code"]["instructions"][0][:2] = ["LOAD_OLD", 0]; cases.append(p)
        p = fixture(); p["code"]["constants"][0] = {"t": "int", "v": "42"}; cases.append(p)
        with tempfile.TemporaryDirectory() as root:
            path = Path(root) / "bad.rvtc"
            for p in cases:
                with self.subTest(payload=p):
                    path.write_text(json.dumps(p), encoding="utf-8")
                    with self.assertRaises(RivetError):
                        load_bytecode(str(path))
                    proc = subprocess.run([sys.executable, "-m", "rivet", "run", str(path)], capture_output=True, text=True)
                    self.assertNotEqual(proc.returncode, 0)
                    self.assertNotIn("Traceback", proc.stderr)
                    self.assertIn(".rvtc", proc.stderr)


if __name__ == "__main__":
    unittest.main()

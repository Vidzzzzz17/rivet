"""Regression checks for stale and shadowed branch facts."""
import unittest
from rivet import check_source


class FlowFactTests(unittest.TestCase):
    def statuses(self, source):
        _, proofs = check_source(source, return_proofs=True)
        return [p.status for p in proofs]

    def test_assignment_invalidates_branch_overlay(self):
        source = """
fn nonzero(x)
    requires x != 0
    return x
end
fn demo(x)
    if x != 0
        x = 0
        say nonzero(x)
    end
end
"""
        self.assertEqual(self.statuses(source), ["VIOLATED"])

    def test_shadowed_parameter_does_not_inherit_outer_constant(self):
        source = """
fn nonzero(x)
    requires x != 0
    return x
end
let x = 5
fn demo(x)
    say nonzero(x)
end
"""
        self.assertEqual(self.statuses(source), ["RUNTIME"])

    def test_nested_scope_shadow_does_not_inherit_branch_fact(self):
        source = """
fn nonzero(x)
    requires x != 0
    return x
end
fn demo(x, other)
    if x != 0
        if true
            let x = other
            say nonzero(x)
        end
    end
end
"""
        self.assertEqual(self.statuses(source), ["RUNTIME"])

    def test_rebound_function_does_not_inherit_original_contract(self):
        source = """
fn nonzero(x)
    requires x != 0
    return x
end
nonzero = fn(x)
    return x
end
say nonzero(0)
"""
        self.assertEqual(self.statuses(source), [])

    def test_arithmetic_branch_does_not_crash_on_reverse_operand(self):
        issues, _ = check_source("let x = 5\nif 1 + x\n say 1\nend\n", return_proofs=True)
        self.assertEqual(issues, [])

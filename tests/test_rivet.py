"""Comprehensive test suite for the Rivet programming language."""

from __future__ import annotations

import os
import subprocess
import sys
import unittest
from typing import List

from rivet import check_source, run_source
from rivet.errors import ContractError, LexError, ParseError, RivetRuntimeError
from rivet.lexer import Lexer
from rivet.parser import Parser
from rivet.tokens import TokenType


def _exec(source: str) -> List[str]:
    out: List[str] = []
    run_source(source, filename="<test>", output=out.append)
    return out


class LexerTests(unittest.TestCase):
    def test_range_vs_float(self) -> None:
        toks = Lexer("for i in 1..5\nend\nlet x = 3.14").tokenize()
        types = [t.type for t in toks]
        self.assertIn(TokenType.DOT_DOT, types)
        self.assertIn(TokenType.FLOAT, types)
        ints = [t.literal for t in toks if t.type == TokenType.INT]
        self.assertEqual(ints, [1, 5])
        floats = [t.literal for t in toks if t.type == TokenType.FLOAT]
        self.assertEqual(floats, [3.14])

    def test_escaped_braces_in_string(self) -> None:
        toks = Lexer(r'"literal \{x\} and real {y}"').tokenize()
        self.assertEqual(toks[0].type, TokenType.STRING_START)
        self.assertEqual(toks[0].literal, "literal {x} and real ")
        self.assertEqual(toks[1].type, TokenType.INTERP_START)
        self.assertEqual(toks[2].type, TokenType.IDENT)
        self.assertEqual(toks[2].lexeme, "y")
        self.assertEqual(toks[3].type, TokenType.INTERP_END)
        self.assertEqual(toks[4].type, TokenType.STRING_END)

    def test_unterminated_string(self) -> None:
        with self.assertRaises(LexError):
            Lexer('"oops').tokenize()

    def test_unterminated_interpolation(self) -> None:
        with self.assertRaises(LexError):
            Lexer('"hi {name"').tokenize()

    def test_unknown_escape(self) -> None:
        with self.assertRaises(LexError):
            Lexer(r'"\q"').tokenize()

    def test_bang_alone_rejected(self) -> None:
        with self.assertRaises(LexError):
            Lexer("!true").tokenize()


class ParserTests(unittest.TestCase):
    def test_operator_precedence(self) -> None:
        self.assertEqual(_exec("say 1 + 2 * 3"), ["7"])
        self.assertEqual(_exec("say (1 + 2) * 3"), ["9"])
        self.assertEqual(_exec("say -2 * 3"), ["-6"])
        self.assertEqual(_exec("say not false and true"), ["true"])
        self.assertEqual(_exec("say not (false and true)"), ["true"])

    def test_missing_end_raises_parse_error(self) -> None:
        with self.assertRaises(ParseError):
            Parser(Lexer("if true\n  say 1").tokenize()).parse()

    def test_contract_outside_function_rejected(self) -> None:
        with self.assertRaises(ParseError):
            _exec("requires true")

    def test_empty_interpolation_rejected(self) -> None:
        with self.assertRaises(ParseError):
            _exec('say "{}"')

    def test_invalid_assignment_target(self) -> None:
        with self.assertRaises(ParseError):
            _exec("1 + 2 = 3")


class LanguageFeatureTests(unittest.TestCase):
    def test_variables_and_reassignment(self) -> None:
        out = _exec(
            """
            let name = "world"
            say "Hello, {name}!"
            name = "Rivet"
            say "Hello, {name}!"
            """
        )
        self.assertEqual(out, ["Hello, world!", "Hello, Rivet!"])

    def test_assign_undeclared_variable_errors(self) -> None:
        with self.assertRaises(RivetRuntimeError):
            _exec("x = 5")

    def test_read_undefined_variable_errors(self) -> None:
        with self.assertRaises(RivetRuntimeError):
            _exec("say missing")

    def test_string_interpolation_complex(self) -> None:
        out = _exec(
            """
            let user = {"name": "Ada", "score": 99}
            let x = 2
            say "Hi {user["name"]}, sum={x + 3}, nested={"ok {x * 10}"}, map={{"a": 1}}"
            say r_dummy
            """.replace("say r_dummy", r'say "Escaped: \{not_expr\}"')
        )
        self.assertEqual(
            out,
            [
                "Hi Ada, sum=5, nested=ok 20, map={'a': 1}",
                "Escaped: {not_expr}",
            ],
        )

    def test_if_elif_else(self) -> None:
        out = _exec(
            """
            fn grade(score)
                if score >= 90
                    return "A"
                elif score >= 80
                    return "B"
                elif score >= 70
                    return "C"
                else
                    return "F"
                end
            end
            say grade(95)
            say grade(82)
            say grade(70)
            say grade(50)
            """
        )
        self.assertEqual(out, ["A", "B", "C", "F"])

    def test_for_range_and_collection_break_continue(self) -> None:
        out = _exec(
            """
            let total = 0
            for i in 1..6
                total = total + i
            end
            say total

            let picked = []
            for x in [1, 2, 3, 4, 5, 6]
                if x % 2 == 0
                    continue
                end
                if x > 4
                    break
                end
                push(picked, x)
            end
            say picked
            """
        )
        self.assertEqual(out, ["15", "[1, 3]"])

    def test_for_range_with_expression_bounds(self) -> None:
        out = _exec(
            """
            let n = 3
            let out = []
            for i in 0..n + 2
                push(out, i)
            end
            say out
            """
        )
        self.assertEqual(out, ["[0, 1, 2, 3, 4]"])

    def test_while_loop_with_break_continue(self) -> None:
        out = _exec(
            """
            let i = 0
            let sum = 0
            while i < 10
                i = i + 1
                if i == 3
                    continue
                end
                if i == 6
                    break
                end
                sum = sum + i
            end
            say sum
            """
        )
        self.assertEqual(out, ["12"])  # 1 + 2 + 4 + 5

    def test_closures_and_loop_capture(self) -> None:
        out = _exec(
            """
            fn make_counter(start)
                let c = start
                return fn()
                    c = c + 1
                    return c
                end
            end
            let c1 = make_counter(0)
            let c2 = make_counter(10)
            say "{c1()},{c1()},{c2()}"

            let fns = []
            for i in 0..3
                push(fns, fn()
                    return i
                end)
            end
            say "{fns[0]()},{fns[1]()},{fns[2]()}"
            """
        )
        self.assertEqual(out, ["1,2,11", "0,1,2"])

    def test_bool_and_int_distinct(self) -> None:
        out = _exec(
            """
            say true == 1
            say false == 0
            say true != 1
            say none == false
            let m = {1: "int-one", true: "bool-true"}
            say m[1]
            say m[true]
            say len(m)
            """
        )
        self.assertEqual(
            out, ["false", "false", "true", "false", "int-one", "bool-true", "2"]
        )

    def test_arithmetic_rejects_bool(self) -> None:
        with self.assertRaises(RivetRuntimeError):
            _exec("say true + 1")

    def test_lists_maps_and_index_assignment(self) -> None:
        out = _exec(
            """
            let nums = [1, 2, 3]
            nums[0] = 5
            say nums
            let user = {"score": 10}
            user["score"] = 99
            user["name"] = "Rivet"
            say user["score"]
            say user["name"]
            """
        )
        self.assertEqual(out, ["[5, 2, 3]", "99", "Rivet"])

    def test_short_circuit_logic(self) -> None:
        out = _exec(
            """
            let b = 0
            say (b != 0 and 10 / b > 1)
            say (b == 0 or 10 / b > 1)
            """
        )
        self.assertEqual(out, ["false", "true"])

    def test_comments_and_types(self) -> None:
        out = _exec(
            """
            # Leading comment
            say type(1) # inline comment
            say type(1.5)
            say type("hi")
            say type(true)
            say type(none)
            say type([])
            say type({})
            say type(0..3)
            say type(fn() end)
            """
        )
        self.assertEqual(
            out,
            ["int", "float", "string", "bool", "none", "list", "map", "range", "fn"],
        )


class ContractTests(unittest.TestCase):
    def test_divide_contract_passes(self) -> None:
        out = _exec(
            """
            fn divide(a, b)
                requires b != 0 "cannot divide by zero"
                ensures result * b == a
                return a / b
            end
            say divide(10, 2)
            say divide(7, 2)
            """
        )
        self.assertEqual(out, ["5.0", "3.5"])

    def test_requires_violation_with_message_and_witness(self) -> None:
        src = """
fn divide(a, b)
    requires b != 0 "cannot divide by zero"
    ensures result * b == a
    return a / b
end
divide(10, 0)
"""
        with self.assertRaises(ContractError) as ctx:
            _exec(src)
        err = ctx.exception
        self.assertEqual(err.contract_kind, "requires")
        self.assertEqual(err.fn_name, "divide")
        rendered = err.format()
        self.assertIn("cannot divide by zero", rendered)
        self.assertIn("b = 0", rendered)
        self.assertIn("requires b != 0", rendered)

    def test_ensures_violation_with_result_witness(self) -> None:
        src = """
fn bad_abs(x)
    ensures result >= 0 "must be non-negative"
    return x
end
bad_abs(-5)
"""
        with self.assertRaises(ContractError) as ctx:
            _exec(src)
        err = ctx.exception
        self.assertEqual(err.contract_kind, "ensures")
        rendered = err.format()
        self.assertIn("must be non-negative", rendered)
        self.assertIn("result = -5", rendered)

    def test_implicit_none_return_checked_by_ensures(self) -> None:
        src = """
fn forgot_return(x)
    ensures result != none "forgot to return a value"
    let y = x + 1
end
forgot_return(1)
"""
        with self.assertRaises(ContractError) as ctx:
            _exec(src)
        self.assertEqual(ctx.exception.contract_kind, "ensures")
        self.assertIn("result = none", ctx.exception.format())

    def test_old_snapshot_in_ensures(self) -> None:
        out = _exec(
            """
            fn append_one(items, x)
                ensures len(items) == old(len(items)) + 1
                ensures items[0] == old(items[0])
                push(items, x)
                return items
            end
            let a = [10]
            say append_one(a, 20)
            """
        )
        self.assertEqual(out, ["[10, 20]"])

    def test_old_violation_in_ensures(self) -> None:
        src = """
fn buggy_append(items, x)
    ensures len(items) == old(len(items)) + 1 "must grow by 1"
    return items
end
buggy_append([1, 2], 3)
"""
        with self.assertRaises(ContractError) as ctx:
            _exec(src)
        self.assertEqual(ctx.exception.contract_kind, "ensures")
        rendered = ctx.exception.format()
        self.assertIn("must grow by 1", rendered)
        self.assertIn("old(len(items)) = 2", rendered)

    def test_contract_must_evaluate_to_bool(self) -> None:
        src = """
fn oops(x)
    requires x
    return x
end
oops(1)
"""
        with self.assertRaises(RivetRuntimeError):
            _exec(src)

    def test_contract_on_closure(self) -> None:
        src = """
let safe_inc = fn(x)
    requires x >= 0 "must be non-negative"
    ensures result > x
    return x + 1
end
safe_inc(-1)
"""
        with self.assertRaises(ContractError):
            _exec(src)


class StaticCheckerTests(unittest.TestCase):
    def test_clean_program_has_no_issues(self) -> None:
        src = """
fn divide(a, b)
    requires b != 0 "cannot divide by zero"
    ensures result * b == a
    return a / b
end
say divide(10, 2)
"""
        self.assertEqual(check_source(src), [])

    def test_catches_constant_contract_violation(self) -> None:
        src = """
fn divide(a, b)
    requires b != 0 "cannot divide by zero"
    return a / b
end
say divide(10, 0)
"""
        issues = check_source(src)
        self.assertEqual(len(issues), 1)
        self.assertIn("cannot divide by zero", issues[0].message)

    def test_catches_undefined_var_and_misplaced_control_flow(self) -> None:
        src = """
say unknown_var
break
continue
return 1
"""
        issues = check_source(src)
        self.assertEqual(len(issues), 4)

    def test_catches_always_false_contract(self) -> None:
        src = """
fn impossible(x)
    requires false "never"
    return x
end
"""
        issues = check_source(src)
        self.assertEqual(len(issues), 1)
        self.assertIn("always false", issues[0].message)

    def test_allows_result_and_old_in_ensures(self) -> None:
        src = """
fn grow(xs)
    ensures result >= old(len(xs))
    return len(xs) + 1
end
"""
        self.assertEqual(check_source(src), [])


class CLITests(unittest.TestCase):
    def setUp(self) -> None:
        self.root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        self.examples = os.path.join(self.root, "examples")

    def _run_cli(self, *args: str) -> subprocess.CompletedProcess:
        return subprocess.run(
            [sys.executable, "-m", "rivet", *args],
            cwd=self.root,
            capture_output=True,
            text=True,
            check=False,
        )

    def test_all_examples_run_and_check_cleanly(self) -> None:
        for name in sorted(os.listdir(self.examples)):
            if not name.endswith(".rvt"):
                continue
            path = os.path.join(self.examples, name)
            res_run = self._run_cli("run", path)
            self.assertEqual(res_run.returncode, 0, msg=f"{name} run failed:\n{res_run.stderr}")
            res_chk = self._run_cli("check", path)
            self.assertEqual(res_chk.returncode, 0, msg=f"{name} check failed:\n{res_chk.stderr}")

    def test_version_flag(self) -> None:
        res = self._run_cli("--version")
        self.assertEqual(res.returncode, 0)
        self.assertIn("Rivet", res.stdout)

    def test_ast_and_tokens_subcommands(self) -> None:
        hello = os.path.join(self.examples, "hello.rvt")
        self.assertEqual(self._run_cli("ast", hello).returncode, 0)
        self.assertEqual(self._run_cli("tokens", hello).returncode, 0)


if __name__ == "__main__":
    unittest.main()

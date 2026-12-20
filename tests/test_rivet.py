"""Comprehensive test suite for Rivet v1.0 (VM + AST differential tests)."""

from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import unittest
from typing import List

from rivet import check_source, compile_source, run_source
from rivet.bytecode import disassemble
from rivet.errors import ContractError, LexError, ParseError, RivetRuntimeError
from rivet.formatter import format_source
from rivet.lexer import Lexer
from rivet.parser import Parser
from rivet.tokens import TokenType


ENGINES = ("vm", "interp")


def _exec(source: str, engine: str = "vm", filename: str = "<test>") -> List[str]:
    out: List[str] = []
    run_source(source, filename=filename, output=out.append, engine=engine)
    return out


class DifferentialMixin(unittest.TestCase):
    """Run a program on BOTH the bytecode VM and AST interpreter and compare."""

    def assertSameOutput(self, source: str, expected: List[str]) -> None:
        for eng in ENGINES:
            with self.subTest(engine=eng):
                self.assertEqual(_exec(source, engine=eng), expected)

    def assertBothRaise(self, source: str, exc_type: type) -> None:
        for eng in ENGINES:
            with self.subTest(engine=eng):
                with self.assertRaises(exc_type):
                    _exec(source, engine=eng)


class LexerTests(unittest.TestCase):
    def test_range_vs_float_vs_dot(self) -> None:
        toks = Lexer("for i in 1..5\nend\nlet x = 3.14\nobj.field += 2").tokenize()
        types = [t.type for t in toks]
        self.assertIn(TokenType.DOT_DOT, types)
        self.assertIn(TokenType.FLOAT, types)
        self.assertIn(TokenType.DOT, types)
        self.assertIn(TokenType.PLUS_EQUAL, types)

    def test_escaped_braces_in_string(self) -> None:
        toks = Lexer(r'"literal \{x\} and real {y}"').tokenize()
        self.assertEqual(toks[0].type, TokenType.STRING_START)
        self.assertEqual(toks[0].literal, "literal {x} and real ")
        self.assertEqual(toks[1].type, TokenType.INTERP_START)
        self.assertEqual(toks[2].lexeme, "y")
        self.assertEqual(toks[3].type, TokenType.INTERP_END)
        self.assertEqual(toks[4].type, TokenType.STRING_END)

    def test_errors(self) -> None:
        for bad in ('"oops', '"hi {name"', r'"\q"', "!true"):
            with self.assertRaises(LexError):
                Lexer(bad).tokenize()


class ParserTests(unittest.TestCase):
    def test_missing_end_and_bad_syntax(self) -> None:
        for bad in (
            "if true\n  say 1",
            "requires true",
            "invariant true",
            'say "{}"',
            "1 + 2 = 3",
            "try\n  say 1\nend",
            "fn bad(a = 1, b)\nend",
            "fn bad(*a, b)\nend",
        ):
            with self.assertRaises(ParseError):
                Parser(Lexer(bad).tokenize()).parse()


class CoreLanguageTests(DifferentialMixin):
    def test_variables_interpolation_and_precedence(self) -> None:
        self.assertSameOutput(
            r"""
            let name = "world"
            say "Hello, {name}!"
            name = "Rivet"
            let u = {"name": "Ada", "score": 99}
            say "Hi {u["name"]}, calc={1 + 2 * 3}, esc=\{ok\}, nested={"inner {name}"}"
            say -2 * 3
            say not false and true
            """,
            [
                "Hello, world!",
                "Hi Ada, calc=7, esc={ok}, nested=inner Rivet",
                "-6",
                "true",
            ],
        )

    def test_undeclared_assignment_and_read(self) -> None:
        self.assertBothRaise("x = 5", RivetRuntimeError)
        self.assertBothRaise("say missing", RivetRuntimeError)

    def test_if_elif_else_and_loops(self) -> None:
        self.assertSameOutput(
            """
            let total = 0
            for i in 1..6
                total += i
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
                picked.push(x)
            end
            say picked

            let i = 0
            let s = 0
            while i < 10
                i += 1
                if i == 3
                    continue
                elif i == 6
                    break
                end
                s += i
            end
            say s
            """,
            ["15", "[1, 3]", "12"],
        )

    def test_compound_assignment_evaluates_target_once(self) -> None:
        self.assertSameOutput(
            """
            let calls = 0
            let arr = [10, 20]
            fn idx()
                calls += 1
                return 1
            end
            arr[idx()] += 5
            say arr[1]
            say calls
            """,
            ["25", "1"],
        )

    def test_closures_and_loop_capture(self) -> None:
        self.assertSameOutput(
            """
            fn make_counter(start)
                let c = start
                return fn()
                    c += 1
                    return c
                end
            end
            let c1 = make_counter(0)
            let c2 = make_counter(10)
            say "{c1()},{c1()},{c2()}"

            let fns = []
            for i in 0..3
                fns.push(fn()
                    return i
                end)
            end
            say "{fns[0]()},{fns[1]()},{fns[2]()}"
            """,
            ["1,2,11", "0,1,2"],
        )

    def test_default_and_variadic_params(self) -> None:
        self.assertSameOutput(
            """
            fn greet(name, greeting = "Hello")
                return "{greeting}, {name}!"
            end
            say greet("Ada")
            say greet("Ada", "Hi")

            fn sum_all(first, *rest)
                let total = first
                for n in rest
                    total += n
                end
                return total
            end
            say sum_all(1)
            say sum_all(1, 2, 3, 4)
            """,
            ["Hello, Ada!", "Hi, Ada!", "1", "10"],
        )

    def test_bool_int_strict_and_short_circuit(self) -> None:
        self.assertSameOutput(
            """
            say true == 1
            say false == 0
            say true != 1
            say none == false
            let m = {1: "one", true: "yes"}
            say "{m[1]},{m[true]},{m.len()}"
            let b = 0
            say (b != 0 and 10 / b > 1)
            say (b == 0 or 10 / b > 1)
            """,
            ["false", "false", "true", "false", "one,yes,2", "false", "true"],
        )
        self.assertBothRaise("say true + 1", RivetRuntimeError)

    def test_builtin_methods_chaining(self) -> None:
        self.assertSameOutput(
            """
            let s = "  Hello, Rivet!  "
            say s.trim().upper()
            say s.trim().split(",").join(" |")
            let nums = [5, 2, 4, 1, 3]
            say nums.sort().reverse()
            say nums.filter(fn(x) return x % 2 == 1 end).map(fn(x) return x * 10 end)
            say nums.reduce(0, fn(acc, x) return acc + x end)
            let user = {"name": "Ada", "score": 90}
            user.score += 9
            say "{user.name}:{user.score}:{user.get("missing", 0)}"
            """,
            [
                "HELLO, RIVET!",
                "Hello | Rivet!",
                "[5, 4, 3, 2, 1]",
                "[50, 10, 30]",
                "15",
                "Ada:99:0",
            ],
        )


class ContractAndStructTests(DifferentialMixin):
    def test_function_contracts_and_old(self) -> None:
        self.assertSameOutput(
            """
            fn divide(a, b)
                requires b != 0 "cannot divide by zero"
                ensures result * b == a
                return a / b
            end
            say divide(10, 2)
            say divide(7, 2)

            fn append_one(items, x)
                ensures len(items) == old(len(items)) + 1
                ensures items[0] == old(items[0])
                items.push(x)
                return items
            end
            say append_one([10], 20)
            """,
            ["5.0", "3.5", "[10, 20]"],
        )

    def test_contract_error_diagnostics(self) -> None:
        for eng in ENGINES:
            with self.subTest(engine=eng):
                with self.assertRaises(ContractError) as ctx:
                    _exec(
                        'fn divide(a, b)\n    requires b != 0 "no zero"\n    return a / b\nend\ndivide(10, 0)\n',
                        engine=eng,
                    )
                rendered = ctx.exception.format()
                self.assertIn("no zero", rendered)
                self.assertIn("b = 0", rendered)

    def test_old_witness_label(self) -> None:
        for eng in ENGINES:
            with self.subTest(engine=eng):
                with self.assertRaises(ContractError) as ctx:
                    _exec(
                        'fn bad(items)\n    ensures len(items) == old(len(items)) + 1 "grow"\n    return items\nend\nbad([1, 2])\n',
                        engine=eng,
                    )
                self.assertIn("old(len(items)) = 2", ctx.exception.format())

    def test_struct_methods_and_invariant(self) -> None:
        self.assertSameOutput(
            """
            struct BankAccount
                invariant self.balance >= 0 "negative balance"
                fn init(owner, balance = 0)
                    requires balance >= 0 "start non-negative"
                    self.owner = owner
                    self.balance = balance
                end
                fn deposit(amount)
                    requires amount > 0 "positive deposit"
                    ensures self.balance == old(self.balance) + amount
                    self.balance += amount
                end
                fn withdraw(amount)
                    requires amount > 0 "positive withdrawal"
                    self.balance -= amount
                    return self.balance
                end
            end

            let acc = BankAccount("Ada", 100)
            acc.deposit(50)
            say "{acc.owner}:{acc.balance}"
            say acc.withdraw(30)
            """,
            ["Ada:150", "120"],
        )

    def test_struct_invariant_violation_caught(self) -> None:
        src = """
struct BankAccount
    invariant self.balance >= 0 "balance cannot be negative"
    fn init(balance)
        self.balance = balance
    end
    fn force_withdraw(amount)
        self.balance -= amount
    end
end
let acc = BankAccount(20)
acc.force_withdraw(50)
"""
        for eng in ENGINES:
            with self.subTest(engine=eng):
                with self.assertRaises(ContractError) as ctx:
                    _exec(src, engine=eng)
                self.assertEqual(ctx.exception.contract_kind, "invariant")
                self.assertIn("balance cannot be negative", ctx.exception.format())


class ExceptionAndModuleTests(DifferentialMixin):
    def test_try_catch_finally_and_throw(self) -> None:
        self.assertSameOutput(
            """
            let log = []
            try
                log.push("try")
                throw "boom"
                log.push("never")
            catch err
                log.push("{err.kind}:{err.message}")
            finally
                log.push("finally")
            end
            say log
            """,
            ["['try', 'ThrownError:boom', 'finally']"],
        )

    def test_catch_contract_error(self) -> None:
        self.assertSameOutput(
            """
            fn divide(a, b)
                requires b != 0 "no div zero"
                return a / b
            end
            try
                divide(1, 0)
            catch e
                say e.kind
                say e.message.contains("no div zero")
            end
            """,
            ["ContractError", "true"],
        )

    def test_finally_runs_when_catch_rethrows(self) -> None:
        self.assertSameOutput(
            """
            let done = false
            try
                try
                    throw "inner"
                catch e
                    throw "rethrow"
                finally
                    done = true
                end
            catch outer
                say "{outer.message}:{done}"
            end
            """,
            ["rethrow:true"],
        )

    def test_stdlib_modules(self) -> None:
        self.assertSameOutput(
            """
            import "math"
            from "json" import parse, stringify
            import "re"
            import "random"
            say math.gcd(12, 18)
            say math.clamp(15, 0, 10)
            let obj = parse(stringify({"k": [1, 2, 3]}))
            say obj.k
            say re.find_all("[0-9]+", "a1 b22 c333")
            random.seed(42)
            let r1 = random.int(1, 100)
            random.seed(42)
            say r1 == random.int(1, 100)
            """,
            ["6", "10", "[1, 2, 3]", "['1', '22', '333']", "true"],
        )

    def test_custom_rvt_module_and_fs(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            helper = os.path.join(tmp, "helpers.rvt")
            with open(helper, "w", encoding="utf-8") as fh:
                fh.write("let _secret = 99\nfn double(x)\n    return x * 2\nend\n")
            data_file = os.path.join(tmp, "note.txt")
            main_rvt = os.path.join(tmp, "main.rvt")
            escaped = data_file.replace("\\", "\\\\")
            code = f"""
import "helpers.rvt" as h
import "fs"
say h.double(21)
fs.write("{escaped}", "hello rivet")
say fs.read("{escaped}")
"""
            for eng in ENGINES:
                with self.subTest(engine=eng):
                    out = _exec(code, engine=eng, filename=main_rvt)
                    self.assertEqual(out, ["42", "hello rivet"])


class CheckerAndToolingTests(unittest.TestCase):
    def test_dataflow_constant_contract_proving(self) -> None:
        src = """
fn divide(a, b)
    requires b != 0 "cannot divide by zero"
    return a / b
end
let zero = 10 - 10
say divide(5, zero)
"""
        issues = check_source(src)
        self.assertEqual(len(issues), 1)
        self.assertIn("cannot divide by zero", issues[0].message)

    def test_checker_accepts_structs_try_imports_defaults(self) -> None:
        src = """
import "math"
struct Box
    invariant self.v >= 0
    fn init(v = 0)
        self.v = v
    end
end
try
    let b = Box(math.abs(-3))
    say b.v
catch e
    say e.message
end
"""
        self.assertEqual(check_source(src), [])

    def test_disassembler_and_formatter(self) -> None:
        code = compile_source('fn add(a, b)\n    return a + b\nend\nsay add(2, 3)\n')
        text = disassemble(code)
        self.assertIn("MAKE_FUNCTION", text)
        self.assertIn("BINARY_OP", text)
        self.assertIn("CALL", text)

        messy = "fn hi(x)\nif x > 0\nsay x\nelse\nsay 0\nend\nend\n"
        self.assertEqual(
            format_source(messy),
            "fn hi(x)\n    if x > 0\n        say x\n    else\n        say 0\n    end\nend\n",
        )

    def test_cli_commands_and_examples(self) -> None:
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        examples = os.path.join(root, "examples")
        for name in sorted(os.listdir(examples)):
            if not name.endswith(".rvt"):
                continue
            path = os.path.join(examples, name)
            for eng in ENGINES:
                res = subprocess.run(
                    [sys.executable, "-m", "rivet", "run", "--engine", eng, path],
                    cwd=root,
                    capture_output=True,
                    text=True,
                    check=False,
                )
                self.assertEqual(res.returncode, 0, f"{name} ({eng}) failed:\n{res.stderr}")
            chk = subprocess.run(
                [sys.executable, "-m", "rivet", "check", path],
                cwd=root,
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(chk.returncode, 0, f"{name} check failed:\n{chk.stderr}")

        # Verify `rivet test` runs test_*.rvt files cleanly on both engines.
        for eng in ENGINES:
            t_res = subprocess.run(
                [sys.executable, "-m", "rivet", "test", "--engine", eng, examples],
                cwd=root,
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(t_res.returncode, 0, t_res.stderr + t_res.stdout)
            self.assertIn("2 passed", t_res.stdout)


class V11FeatureTests(DifferentialMixin):
    def test_range_slicing_on_lists_and_strings(self) -> None:
        self.assertSameOutput(
            """
            let nums = [10, 20, 30, 40, 50]
            say nums[1..4]
            say nums[0..2]
            let s = "Hello, Rivet!"
            say s[0..5]
            say s[7..12]
            say (10..20)[2..5]
            """,
            ["[20, 30, 40]", "[10, 20]", "Hello", "Rivet", "[12, 13, 14]"],
        )

    def test_return_inside_try_finally(self) -> None:
        self.assertSameOutput(
            """
            let trace = []
            fn f()
                try
                    trace.push("try")
                    return 42
                finally
                    trace.push("finally")
                end
            end
            say f()
            say trace
            """,
            ["42", "['try', 'finally']"],
        )

    def test_fuzzy_did_you_mean_hints(self) -> None:
        for eng in ENGINES:
            with self.subTest(engine=eng):
                with self.assertRaises(RivetRuntimeError) as ctx:
                    _exec("let balance = 100\nsay balnce\n", engine=eng)
                self.assertIn("Did you mean `balance`?", ctx.exception.format())

                with self.assertRaises(RivetRuntimeError) as ctx2:
                    _exec(
                        'struct Point\n    fn init(x)\n        self.x = x\n    end\n    fn length()\n        return self.x\n    end\nend\nlet p = Point(3)\np.lenght()\n',
                        engine=eng,
                    )
                self.assertIn("Did you mean `length`?", ctx2.exception.format())

    def test_peephole_optimizer_constant_folding(self) -> None:
        unopt = compile_source("say 1 + 2 * 3 + 4\n", optimize=False)
        opt = compile_source("say 1 + 2 * 3 + 4\n", optimize=True)
        self.assertLess(len(opt.instructions), len(unopt.instructions))
        self.assertIn(11, opt.constants)
        self.assertEqual(_exec("say 1 + 2 * 3 + 4\n", engine="vm"), ["11"])

    def test_rvtc_compile_and_execute_roundtrip(self) -> None:
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        structs_rvt = os.path.join(root, "examples", "structs.rvt")
        with tempfile.TemporaryDirectory() as tmp:
            rvtc = os.path.join(tmp, "structs.rvtc")
            c_res = subprocess.run(
                [sys.executable, "-m", "rivet", "compile", structs_rvt, "-o", rvtc],
                cwd=root,
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(c_res.returncode, 0, c_res.stderr)
            self.assertTrue(os.path.isfile(rvtc))

            r_res = subprocess.run(
                [sys.executable, "-m", "rivet", "run", "--time", rvtc],
                cwd=root,
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(r_res.returncode, 0, r_res.stderr)
            self.assertEqual(r_res.stdout.strip(), "Ada: $115")
            self.assertIn("load:", r_res.stderr)

    def test_branch_sensitive_contract_proofs(self) -> None:
        src = """
fn divide(a, b)
    requires b != 0 "no zero"
    return a / b
end
fn safe_sqrt(x)
    requires x >= 0 "non-negative"
    return sqrt(x)
end
fn demo(a, b, x)
    if b != 0
        say divide(a, b)
    end
    if b == 0
        say 0
    else
        say divide(a, b)
    end
    if x >= 0
        say safe_sqrt(x)
    end
    say divide(a, b)
end
"""
        issues, proofs = check_source(src, return_proofs=True)
        self.assertEqual(issues, [])
        statuses = [p.status for p in proofs]
        self.assertEqual(statuses, ["PROVEN", "PROVEN", "PROVEN", "RUNTIME"])

    def test_checker_catches_stdlib_export_typo(self) -> None:
        issues = check_source('import "math"\nsay math.sqtr(9)\n')
        self.assertEqual(len(issues), 1)
        self.assertIn("Did you mean `sqrt`?", issues[0].format())


if __name__ == "__main__":
    unittest.main()

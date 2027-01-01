"""Rivet — "Easier than Python, fastened by proof."

A complete, zero-dependency programming language with built-in
``requires`` / ``ensures`` / ``invariant`` contracts, structs, modules,
exceptions, an optimizing bytecode compiler + ``.rvtc`` serializer + stack VM,
and a branch-sensitive static contract checker.
"""

from __future__ import annotations

__version__ = "1.2.0a42"
__all__ = ["__version__", "run_source", "compile_source", "check_source"]

from typing import Any, Callable, List, Optional, Tuple

from .bytecode import CodeObject
from .compiler import Compiler
from .errors import RivetError
from .interpreter import Interpreter
from .lexer import Lexer
from .optimizer import optimize_code
from .parser import Parser
from .vm import VirtualMachine


def compile_source(
    source: str,
    *,
    filename: str = "<stdin>",
    optimize: bool = True,
) -> CodeObject:
    """Lex, parse, compile, and optionally peephole-optimize Rivet source."""
    tokens = Lexer(source, filename).tokenize()
    program = Parser(tokens, source, filename).parse()
    code = Compiler(source=source, filename=filename).compile_program(program)
    if optimize:
        optimize_code(code)
    return code


def run_source(
    source: str,
    *,
    filename: str = "<stdin>",
    output: Optional[Callable[[str], None]] = None,
    engine: str = "vm",
    optimize: bool = True,
    interpreter: Optional[Any] = None,
) -> Tuple[Any, Any]:
    """Execute Rivet source code on either the bytecode ``vm`` or AST ``interp``."""
    tokens = Lexer(source, filename).tokenize()
    program = Parser(tokens, source, filename).parse()

    if engine == "interp":
        interp = interpreter if isinstance(interpreter, Interpreter) else Interpreter(output=output)
        val = interp.execute(program, source=source, filename=filename)
        return val, interp

    if engine != "vm":
        raise ValueError(f"Unknown engine {engine!r}; expected 'vm' or 'interp'")

    code = Compiler(source=source, filename=filename).compile_program(program)
    if optimize:
        optimize_code(code)
    vm = interpreter if isinstance(interpreter, VirtualMachine) else VirtualMachine(output=output)
    val = vm.execute_code(code)
    return val, vm


def check_source(
    source: str,
    *,
    filename: str = "<stdin>",
    return_proofs: bool = False,
) -> Any:
    """Run static analysis and branch-sensitive contract proving."""
    from .checker import StaticChecker

    try:
        tokens = Lexer(source, filename).tokenize()
        program = Parser(tokens, source, filename).parse()
    except RivetError as exc:
        return ([exc], []) if return_proofs else [exc]
    checker = StaticChecker(source=source, filename=filename)
    issues = checker.check(program)
    if return_proofs:
        return issues, checker.proofs
    return issues

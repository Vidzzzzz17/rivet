"""Rivet — "Easier than Python, fastened by proof."

A complete, zero-dependency programming language with built-in
``requires`` / ``ensures`` / ``invariant`` contracts, structs, modules,
exceptions, a bytecode compiler + stack VM, and a static contract checker.
"""

from __future__ import annotations

__version__ = "1.0.0"
__all__ = ["__version__", "run_source", "compile_source", "check_source"]

from typing import Any, Callable, List, Optional, Tuple

from .bytecode import CodeObject
from .compiler import Compiler
from .errors import RivetError
from .interpreter import Interpreter
from .lexer import Lexer
from .parser import Parser
from .vm import VirtualMachine


def compile_source(source: str, *, filename: str = "<stdin>") -> CodeObject:
    """Lex, parse, and compile Rivet source code into a :class:`CodeObject`."""
    tokens = Lexer(source, filename).tokenize()
    program = Parser(tokens, source, filename).parse()
    return Compiler(source=source, filename=filename).compile_program(program)


def run_source(
    source: str,
    *,
    filename: str = "<stdin>",
    output: Optional[Callable[[str], None]] = None,
    engine: str = "vm",
    interpreter: Optional[Any] = None,
) -> Tuple[Any, Any]:
    """Execute Rivet source code on either the bytecode ``vm`` or AST ``interp``.

    Returns ``(last_value, runtime_instance)``. For backwards compatibility with
    v0.1 callers that only care about the runtime, ``interpreter`` can be
    passed to reuse state across calls (e.g. in a REPL).
    """
    tokens = Lexer(source, filename).tokenize()
    program = Parser(tokens, source, filename).parse()

    if engine == "interp":
        interp = interpreter if isinstance(interpreter, Interpreter) else Interpreter(output=output)
        val = interp.execute(program, source=source, filename=filename)
        return val, interp

    if engine != "vm":
        raise ValueError(f"Unknown engine {engine!r}; expected 'vm' or 'interp'")

    code = Compiler(source=source, filename=filename).compile_program(program)
    vm = interpreter if isinstance(interpreter, VirtualMachine) else VirtualMachine(output=output)
    val = vm.execute_code(code)
    return val, vm


def check_source(source: str, *, filename: str = "<stdin>") -> List[RivetError]:
    """Run static analysis and dataflow contract checks on Rivet source."""
    from .checker import StaticChecker

    try:
        tokens = Lexer(source, filename).tokenize()
        program = Parser(tokens, source, filename).parse()
    except RivetError as exc:
        return [exc]
    return StaticChecker(source=source, filename=filename).check(program)

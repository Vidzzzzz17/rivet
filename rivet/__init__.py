"""Rivet — "Easier than Python, fastened by proof."

A clean, zero-dependency programming language with built-in
``requires`` and ``ensures`` function contracts.
"""

from __future__ import annotations

__version__ = "0.1.0"
__all__ = ["__version__", "run_source", "check_source"]

from typing import Callable, List, Optional

from .errors import RivetError
from .interpreter import Interpreter
from .lexer import Lexer
from .parser import Parser


def run_source(
    source: str,
    *,
    filename: str = "<stdin>",
    output: Optional[Callable[[str], None]] = None,
    interpreter: Optional[Interpreter] = None,
) -> Interpreter:
    """Lex, parse, and execute Rivet source code.

    Returns the :class:`Interpreter` instance so callers (e.g. a REPL) can
    inspect or reuse its environment.
    """
    tokens = Lexer(source, filename).tokenize()
    program = Parser(tokens, source, filename).parse()
    interp = interpreter or Interpreter(output=output)
    interp.execute(program, source=source, filename=filename)
    return interp


def check_source(source: str, *, filename: str = "<stdin>") -> List[RivetError]:
    """Run static analysis and constant-contract checks on Rivet source."""
    from .checker import StaticChecker

    try:
        tokens = Lexer(source, filename).tokenize()
        program = Parser(tokens, source, filename).parse()
    except RivetError as exc:
        return [exc]
    return StaticChecker(source=source, filename=filename).check(program)

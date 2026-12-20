"""AST node definitions for Rivet."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import List, Optional, Tuple

from .errors import SourceSpan


# ---------------------------------------------------------------------------
# Base classes
# ---------------------------------------------------------------------------


class Node:
    """Base class for all AST nodes."""

    span: SourceSpan


class Expr(Node):
    """Base class for expressions."""


class Stmt(Node):
    """Base class for statements."""


# ---------------------------------------------------------------------------
# Contracts
# ---------------------------------------------------------------------------


@dataclass
class ContractClause:
    kind: str  # "requires" or "ensures"
    condition: Expr
    expr_text: str
    message: Optional[str]
    span: SourceSpan


# ---------------------------------------------------------------------------
# Expressions
# ---------------------------------------------------------------------------


@dataclass
class LiteralExpr(Expr):
    value: object  # int, float, str, bool, None
    span: SourceSpan


@dataclass
class IdentExpr(Expr):
    name: str
    span: SourceSpan


@dataclass
class InterpStringExpr(Expr):
    """String containing interpolated expressions: parts alternate str and Expr."""

    parts: List[Expr]  # Each element is either LiteralExpr(str) or arbitrary Expr
    span: SourceSpan


@dataclass
class ListExpr(Expr):
    elements: List[Expr]
    span: SourceSpan


@dataclass
class MapExpr(Expr):
    entries: List[Tuple[Expr, Expr]]
    span: SourceSpan


@dataclass
class UnaryExpr(Expr):
    op: str  # "-", "+", "not"
    operand: Expr
    span: SourceSpan


@dataclass
class BinaryExpr(Expr):
    left: Expr
    op: str  # "+", "-", "*", "/", "%", "==", "!=", "<", "<=", ">", ">=", "and", "or", ".."
    right: Expr
    span: SourceSpan


@dataclass
class CallExpr(Expr):
    callee: Expr
    args: List[Expr]
    span: SourceSpan


@dataclass
class IndexExpr(Expr):
    target: Expr
    index: Expr
    span: SourceSpan


@dataclass
class FnExpr(Expr):
    params: List[str]
    contracts: List[ContractClause]
    body: List[Stmt]
    span: SourceSpan


# ---------------------------------------------------------------------------
# Statements
# ---------------------------------------------------------------------------


@dataclass
class LetStmt(Stmt):
    name: str
    value: Expr
    span: SourceSpan


@dataclass
class AssignStmt(Stmt):
    name: str
    value: Expr
    span: SourceSpan


@dataclass
class IndexAssignStmt(Stmt):
    target: Expr
    index: Expr
    value: Expr
    span: SourceSpan


@dataclass
class SayStmt(Stmt):
    value: Expr
    span: SourceSpan


@dataclass
class ExprStmt(Stmt):
    expr: Expr
    span: SourceSpan


@dataclass
class ReturnStmt(Stmt):
    value: Optional[Expr]
    span: SourceSpan


@dataclass
class BreakStmt(Stmt):
    span: SourceSpan


@dataclass
class ContinueStmt(Stmt):
    span: SourceSpan


@dataclass
class IfStmt(Stmt):
    branches: List[Tuple[Expr, List[Stmt]]]  # (condition, body)
    else_body: Optional[List[Stmt]]
    span: SourceSpan


@dataclass
class WhileStmt(Stmt):
    condition: Expr
    body: List[Stmt]
    span: SourceSpan


@dataclass
class ForStmt(Stmt):
    var_name: str
    iterable: Expr
    body: List[Stmt]
    span: SourceSpan


@dataclass
class FnStmt(Stmt):
    name: str
    params: List[str]
    contracts: List[ContractClause]
    body: List[Stmt]
    span: SourceSpan


@dataclass
class Program:
    statements: List[Stmt] = field(default_factory=list)

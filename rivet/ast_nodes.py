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
# Contracts & Parameters
# ---------------------------------------------------------------------------


@dataclass
class ContractClause:
    kind: str  # "requires", "ensures", or "invariant"
    condition: Expr
    expr_text: str
    message: Optional[str]
    span: SourceSpan


@dataclass
class Param:
    name: str
    default: Optional[Expr] = None
    is_rest: bool = False
    span: SourceSpan = field(default_factory=SourceSpan)
    type_annotation: Optional[str] = None  # native-only syntax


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

    parts: List[Expr]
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
class BorrowExpr(Expr):
    """Native-only borrow rooted in a local binding, with optional projections."""
    name: str
    mutable: bool
    span: SourceSpan
    projections: Tuple[str | Expr, ...] = ()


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
class TypeApplyExpr(Expr):
    target: Expr
    arguments: List[Expr]
    span: SourceSpan


@dataclass
class IndexExpr(Expr):
    target: Expr
    index: Expr
    span: SourceSpan


@dataclass
class GetAttrExpr(Expr):
    target: Expr
    name: str
    span: SourceSpan


@dataclass
class FnExpr(Expr):
    params: List[Param]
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
    type_annotation: Optional[str] = None


@dataclass
class SplitLetStmt(Stmt):
    left: str
    right: str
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
class SetAttrStmt(Stmt):
    target: Expr
    name: str
    value: Expr
    span: SourceSpan


@dataclass
class CompoundAssignStmt(Stmt):
    target: Expr  # IdentExpr, IndexExpr, or GetAttrExpr
    op: str  # "+", "-", "*", "/", "%"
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
    branches: List[Tuple[Expr, List[Stmt]]]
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
    params: List[Param]
    contracts: List[ContractClause]
    body: List[Stmt]
    span: SourceSpan
    return_type: Optional[str] = None
    type_params: List[str] = field(default_factory=list)
    return_from: Optional[str] = None  # explicit native borrowed-result origin
    foreign_symbol: Optional[str] = None  # native-only trusted C adapter declaration
    type_bounds: List[Tuple[str, str]] = field(default_factory=list)


@dataclass
class TraitMethod(Node):
    name: str
    params: List[Param]
    return_type: str
    span: SourceSpan


@dataclass
class TraitStmt(Stmt):
    name: str
    methods: List[TraitMethod]
    span: SourceSpan


@dataclass
class ImplStmt(Stmt):
    trait: str
    target: str
    bindings: List[Tuple[str, str]]
    span: SourceSpan


@dataclass
class EnumStmt(Stmt):
    name: str
    variants: List[str]
    span: SourceSpan
    payload_annotations: List[Optional[str]] = field(default_factory=list)
    type_params: List[str] = field(default_factory=list)
    type_bounds: List[Tuple[str, str]] = field(default_factory=list)


@dataclass
class MatchStmt(Stmt):
    value: Expr
    arms: List[Tuple[Expr, List[Stmt]]]
    span: SourceSpan


@dataclass
class NativeField:
    name: str
    type_annotation: str
    span: SourceSpan


@dataclass
class StructStmt(Stmt):
    name: str
    invariants: List[ContractClause]
    methods: List[FnStmt]
    span: SourceSpan
    native_fields: List[NativeField] = field(default_factory=list)
    type_params: List[str] = field(default_factory=list)
    type_bounds: List[Tuple[str, str]] = field(default_factory=list)


@dataclass
class TryStmt(Stmt):
    body: List[Stmt]
    catch_var: Optional[str]
    catch_body: Optional[List[Stmt]]
    finally_body: Optional[List[Stmt]]
    span: SourceSpan


@dataclass
class ThrowStmt(Stmt):
    value: Expr
    span: SourceSpan


@dataclass
class ImportStmt(Stmt):
    module: str
    alias: Optional[str]
    span: SourceSpan


@dataclass
class FromImportStmt(Stmt):
    module: str
    names: List[Tuple[str, Optional[str]]]  # (orig_name, alias_or_none)
    span: SourceSpan


@dataclass
class Program:
    statements: List[Stmt] = field(default_factory=list)

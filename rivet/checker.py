"""Lightweight static analyzer and constant-contract checker for Rivet."""

from __future__ import annotations

from typing import Any, Dict, List, Optional, Set, Tuple

from .ast_nodes import (
    AssignStmt,
    BinaryExpr,
    BreakStmt,
    CallExpr,
    ContinueStmt,
    ContractClause,
    Expr,
    ExprStmt,
    FnExpr,
    FnStmt,
    ForStmt,
    IdentExpr,
    IfStmt,
    IndexAssignStmt,
    IndexExpr,
    InterpStringExpr,
    LetStmt,
    ListExpr,
    LiteralExpr,
    MapExpr,
    Program,
    ReturnStmt,
    SayStmt,
    Stmt,
    UnaryExpr,
    WhileStmt,
)
from .builtins import create_builtins
from .errors import RivetError, SourceSpan, StaticCheckError
from .runtime import is_number, is_truthy, values_equal


_UNRESOLVED = object()


class StaticChecker:
    """Perform sound static checks without false positives.

    Checks performed:
    - ``break`` / ``continue`` outside loops
    - ``return`` outside functions
    - References and assignments to undeclared variables
    - Constant-unsatisfiable ``requires`` / ``ensures`` clauses
    - Arity mismatches on calls to statically known functions
    - Constant-argument ``requires`` violations at call sites (e.g. ``divide(10, 0)``)
    """

    def __init__(self, source: str = "", filename: str = "<stdin>") -> None:
        self.source = source
        self.filename = filename
        self.errors: List[RivetError] = []
        self._scopes: List[Set[str]] = [set(create_builtins().keys())]
        self._fn_defs: List[Dict[str, FnStmt]] = [{}]
        self._loop_depth = 0
        self._fn_depth = 0

    def check(self, program: Program) -> List[RivetError]:
        for stmt in program.statements:
            self._check_stmt(stmt)
        return self.errors

    # ------------------------------------------------------------------
    # Scope helpers
    # ------------------------------------------------------------------

    def _push_scope(self) -> None:
        self._scopes.append(set())
        self._fn_defs.append({})

    def _pop_scope(self) -> None:
        self._scopes.pop()
        self._fn_defs.pop()

    def _define(self, name: str) -> None:
        self._scopes[-1].add(name)

    def _is_defined(self, name: str) -> bool:
        for scope in reversed(self._scopes):
            if name in scope:
                return True
        return False

    def _lookup_fn(self, name: str) -> Optional[FnStmt]:
        for scope_fns in reversed(self._fn_defs):
            if name in scope_fns:
                return scope_fns[name]
        return None

    def _error(self, message: str, span: SourceSpan, hint: Optional[str] = None) -> None:
        self.errors.append(
            StaticCheckError(message, span=span, source=self.source, hint=hint)
        )

    # ------------------------------------------------------------------
    # Statement checking
    # ------------------------------------------------------------------

    def _check_stmt(self, stmt: Stmt) -> None:
        if isinstance(stmt, LetStmt):
            self._check_expr(stmt.value)
            self._define(stmt.name)
            return

        if isinstance(stmt, AssignStmt):
            if not self._is_defined(stmt.name):
                self._error(
                    f"Cannot assign to undeclared variable `{stmt.name}`",
                    stmt.span,
                    hint=f"Declare `{stmt.name}` first with `let {stmt.name} = ...`.",
                )
            self._check_expr(stmt.value)
            return

        if isinstance(stmt, IndexAssignStmt):
            self._check_expr(stmt.target)
            self._check_expr(stmt.index)
            self._check_expr(stmt.value)
            return

        if isinstance(stmt, SayStmt):
            self._check_expr(stmt.value)
            return

        if isinstance(stmt, ExprStmt):
            self._check_expr(stmt.expr)
            return

        if isinstance(stmt, ReturnStmt):
            if self._fn_depth == 0:
                self._error("`return` used outside of a function", stmt.span)
            if stmt.value is not None:
                self._check_expr(stmt.value)
            return

        if isinstance(stmt, BreakStmt):
            if self._loop_depth == 0:
                self._error("`break` used outside of a loop", stmt.span)
            return

        if isinstance(stmt, ContinueStmt):
            if self._loop_depth == 0:
                self._error("`continue` used outside of a loop", stmt.span)
            return

        if isinstance(stmt, IfStmt):
            for cond, body in stmt.branches:
                self._check_expr(cond)
                self._push_scope()
                for s in body:
                    self._check_stmt(s)
                self._pop_scope()
            if stmt.else_body is not None:
                self._push_scope()
                for s in stmt.else_body:
                    self._check_stmt(s)
                self._pop_scope()
            return

        if isinstance(stmt, WhileStmt):
            self._check_expr(stmt.condition)
            self._loop_depth += 1
            self._push_scope()
            for s in stmt.body:
                self._check_stmt(s)
            self._pop_scope()
            self._loop_depth -= 1
            return

        if isinstance(stmt, ForStmt):
            self._check_expr(stmt.iterable)
            self._loop_depth += 1
            self._push_scope()
            self._define(stmt.var_name)
            for s in stmt.body:
                self._check_stmt(s)
            self._pop_scope()
            self._loop_depth -= 1
            return

        if isinstance(stmt, FnStmt):
            self._define(stmt.name)
            self._fn_defs[-1][stmt.name] = stmt
            self._check_function(stmt.name, stmt.params, stmt.contracts, stmt.body)
            return

    def _check_function(
        self,
        name: str,
        params: List[str],
        contracts: List[ContractClause],
        body: List[Stmt],
    ) -> None:
        self._push_scope()
        for p in params:
            self._define(p)

        prev_loop = self._loop_depth
        self._loop_depth = 0
        self._fn_depth += 1

        for clause in contracts:
            if clause.kind == "requires":
                self._check_expr(clause.condition)
                val = self._const_eval(clause.condition, {})
                if val is False:
                    self._error(
                        f"`requires` contract in `{name}` is always false",
                        clause.span,
                        hint=f"Condition `{clause.expr_text}` can never succeed.",
                    )

        for s in body:
            self._check_stmt(s)

        for clause in contracts:
            if clause.kind == "ensures":
                self._push_scope()
                self._define("result")
                self._check_expr(clause.condition, in_ensures=True)
                self._pop_scope()
                val = self._const_eval(clause.condition, {})
                if val is False:
                    self._error(
                        f"`ensures` contract in `{name}` is always false",
                        clause.span,
                        hint=f"Condition `{clause.expr_text}` can never succeed.",
                    )

        self._fn_depth -= 1
        self._loop_depth = prev_loop
        self._pop_scope()

    # ------------------------------------------------------------------
    # Expression checking
    # ------------------------------------------------------------------

    def _check_expr(self, expr: Expr, *, in_ensures: bool = False) -> None:
        if isinstance(expr, LiteralExpr):
            return

        if isinstance(expr, IdentExpr):
            if not self._is_defined(expr.name):
                self._error(
                    f"Undefined variable `{expr.name}`",
                    expr.span,
                    hint=f"Declare `{expr.name}` first with `let {expr.name} = ...`.",
                )
            return

        if isinstance(expr, InterpStringExpr):
            for part in expr.parts:
                self._check_expr(part, in_ensures=in_ensures)
            return

        if isinstance(expr, ListExpr):
            for el in expr.elements:
                self._check_expr(el, in_ensures=in_ensures)
            return

        if isinstance(expr, MapExpr):
            for k, v in expr.entries:
                self._check_expr(k, in_ensures=in_ensures)
                self._check_expr(v, in_ensures=in_ensures)
            return

        if isinstance(expr, UnaryExpr):
            self._check_expr(expr.operand, in_ensures=in_ensures)
            return

        if isinstance(expr, BinaryExpr):
            self._check_expr(expr.left, in_ensures=in_ensures)
            self._check_expr(expr.right, in_ensures=in_ensures)
            return

        if isinstance(expr, IndexExpr):
            self._check_expr(expr.target, in_ensures=in_ensures)
            self._check_expr(expr.index, in_ensures=in_ensures)
            return

        if isinstance(expr, CallExpr):
            if in_ensures and isinstance(expr.callee, IdentExpr) and expr.callee.name == "old":
                if len(expr.args) != 1:
                    self._error(
                        f"`old()` expects exactly 1 argument, got {len(expr.args)}",
                        expr.span,
                    )
                for arg in expr.args:
                    self._check_expr(arg, in_ensures=False)
                return

            self._check_expr(expr.callee, in_ensures=in_ensures)
            for arg in expr.args:
                self._check_expr(arg, in_ensures=in_ensures)

            if isinstance(expr.callee, IdentExpr):
                fn_def = self._lookup_fn(expr.callee.name)
                if fn_def is not None:
                    self._check_call_against_fn(fn_def, expr)
            return

        if isinstance(expr, FnExpr):
            self._check_function("<anonymous>", expr.params, expr.contracts, expr.body)
            return

    def _check_call_against_fn(self, fn_def: FnStmt, call: CallExpr) -> None:
        if len(call.args) != len(fn_def.params):
            self._error(
                f"`{fn_def.name}()` expects {len(fn_def.params)} argument(s), got {len(call.args)}",
                call.span,
            )
            return

        # Attempt pure constant evaluation of each `requires` clause.
        const_env: Dict[str, Any] = {}
        for param, arg in zip(fn_def.params, call.args):
            val = self._const_eval(arg, {})
            if val is not _UNRESOLVED:
                const_env[param] = val

        for clause in fn_def.contracts:
            if clause.kind != "requires":
                continue
            outcome = self._const_eval(clause.condition, const_env)
            if outcome is False:
                msg = f": {clause.message}" if clause.message else ""
                self._error(
                    f"Call to `{fn_def.name}()` violates `requires {clause.expr_text}`{msg}",
                    call.span,
                    hint="Arguments provably violate the function's precondition.",
                )

    def _const_eval(self, expr: Expr, env: Dict[str, Any]) -> Any:
        """Purely evaluate constant expressions; return ``_UNRESOLVED`` if unknown."""
        if isinstance(expr, LiteralExpr):
            return expr.value

        if isinstance(expr, IdentExpr):
            return env.get(expr.name, _UNRESOLVED)

        if isinstance(expr, UnaryExpr):
            val = self._const_eval(expr.operand, env)
            if val is _UNRESOLVED:
                return _UNRESOLVED
            if expr.op == "not":
                return not is_truthy(val)
            if expr.op == "-" and is_number(val):
                return -val
            if expr.op == "+" and is_number(val):
                return +val
            return _UNRESOLVED

        if isinstance(expr, BinaryExpr):
            if expr.op == "and":
                left = self._const_eval(expr.left, env)
                if left is _UNRESOLVED:
                    return _UNRESOLVED
                return self._const_eval(expr.right, env) if is_truthy(left) else left
            if expr.op == "or":
                left = self._const_eval(expr.left, env)
                if left is _UNRESOLVED:
                    return _UNRESOLVED
                return left if is_truthy(left) else self._const_eval(expr.right, env)

            left = self._const_eval(expr.left, env)
            right = self._const_eval(expr.right, env)
            if left is _UNRESOLVED or right is _UNRESOLVED:
                return _UNRESOLVED

            op = expr.op
            if op == "==":
                return values_equal(left, right)
            if op == "!=":
                return not values_equal(left, right)
            if op in ("+", "-", "*", "/", "%") and is_number(left) and is_number(right):
                if op == "+":
                    return left + right
                if op == "-":
                    return left - right
                if op == "*":
                    return left * right
                if op == "/" and right != 0:
                    return left / right
                if op == "%" and right != 0:
                    return left % right
                return _UNRESOLVED
            if op == "+" and isinstance(left, str) and isinstance(right, str):
                return left + right
            if op in ("<", "<=", ">", ">=") and (
                (is_number(left) and is_number(right))
                or (isinstance(left, str) and isinstance(right, str))
            ):
                if op == "<":
                    return left < right
                if op == "<=":
                    return left <= right
                if op == ">":
                    return left > right
                return left >= right
            return _UNRESOLVED

        return _UNRESOLVED

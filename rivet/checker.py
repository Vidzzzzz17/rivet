"""Static analyzer and dataflow contract prover for Rivet v1.0."""

from __future__ import annotations

import os
from typing import Any, Dict, List, Optional, Set

from .ast_nodes import (
    AssignStmt,
    BinaryExpr,
    BreakStmt,
    CallExpr,
    CompoundAssignStmt,
    ContinueStmt,
    ContractClause,
    Expr,
    ExprStmt,
    FnExpr,
    FnStmt,
    ForStmt,
    FromImportStmt,
    GetAttrExpr,
    IdentExpr,
    IfStmt,
    ImportStmt,
    IndexAssignStmt,
    IndexExpr,
    InterpStringExpr,
    LetStmt,
    ListExpr,
    LiteralExpr,
    MapExpr,
    Param,
    Program,
    ReturnStmt,
    SayStmt,
    SetAttrStmt,
    Stmt,
    StructStmt,
    ThrowStmt,
    TryStmt,
    UnaryExpr,
    WhileStmt,
)
from .builtins import create_builtins
from .errors import RivetError, SourceSpan, StaticCheckError
from .runtime import is_number, is_truthy, values_equal


_UNRESOLVED = object()


class StaticChecker:
    """Perform sound static analysis and lightweight contract proving.

    Checks performed:
    - ``break`` / ``continue`` outside loops, ``return`` outside functions
    - References and assignments to undeclared variables
    - Constant-unsatisfiable ``requires`` / ``ensures`` / ``invariant`` clauses
    - Arity mismatches (including default and variadic ``*rest`` parameters)
    - Dataflow constant propagation into ``requires`` clauses at call sites
      (e.g., ``let z = 0; divide(10, z)`` is caught statically!)
    - Simple branch-path fact tracking (e.g., ``if b != 0 ... divide(a, b) end``)
    """

    def __init__(self, source: str = "", filename: str = "<stdin>") -> None:
        self.source = source
        self.filename = filename
        self.errors: List[RivetError] = []
        self._scopes: List[Set[str]] = [set(create_builtins().keys())]
        self._fn_defs: List[Dict[str, FnStmt]] = [{}]
        self._const_env: List[Dict[str, Any]] = [{}]
        self._loop_depth = 0
        self._fn_depth = 0

    def check(self, program: Program) -> List[RivetError]:
        for stmt in program.statements:
            self._check_stmt(stmt)
        return self.errors

    # ------------------------------------------------------------------
    # Scope & constant-env helpers
    # ------------------------------------------------------------------

    def _push_scope(self) -> None:
        self._scopes.append(set())
        self._fn_defs.append({})
        self._const_env.append({})

    def _pop_scope(self) -> None:
        self._scopes.pop()
        self._fn_defs.pop()
        self._const_env.pop()

    def _define(self, name: str, const_val: Any = _UNRESOLVED) -> None:
        self._scopes[-1].add(name)
        if const_val is not _UNRESOLVED:
            self._const_env[-1][name] = const_val
        else:
            self._const_env[-1].pop(name, None)

    def _update_const(self, name: str, const_val: Any = _UNRESOLVED) -> None:
        for scope, cenv in zip(reversed(self._scopes), reversed(self._const_env)):
            if name in scope:
                if const_val is not _UNRESOLVED:
                    cenv[name] = const_val
                else:
                    cenv.pop(name, None)
                return

    def _invalidate_all_consts(self) -> None:
        for cenv in self._const_env:
            cenv.clear()

    def _get_const(self, name: str) -> Any:
        for cenv in reversed(self._const_env):
            if name in cenv:
                return cenv[name]
        return _UNRESOLVED

    def _flat_consts(self) -> Dict[str, Any]:
        merged: Dict[str, Any] = {}
        for cenv in self._const_env:
            merged.update(cenv)
        return merged

    def _is_defined(self, name: str) -> bool:
        return any(name in scope for scope in reversed(self._scopes))

    def _lookup_fn(self, name: str) -> Optional[FnStmt]:
        for scope_fns in reversed(self._fn_defs):
            if name in scope_fns:
                return scope_fns[name]
        return None

    def _error(self, message: str, span: SourceSpan, hint: Optional[str] = None) -> None:
        self.errors.append(StaticCheckError(message, span=span, source=self.source, hint=hint))

    # ------------------------------------------------------------------
    # Statements
    # ------------------------------------------------------------------

    def _check_stmt(self, stmt: Stmt) -> None:
        if isinstance(stmt, LetStmt):
            self._check_expr(stmt.value)
            val = self._const_eval(stmt.value, self._flat_consts())
            self._define(stmt.name, val)
            return

        if isinstance(stmt, AssignStmt):
            if not self._is_defined(stmt.name):
                self._error(
                    f"Cannot assign to undeclared variable `{stmt.name}`",
                    stmt.span,
                    hint=f"Declare `{stmt.name}` first with `let {stmt.name} = ...`.",
                )
            self._check_expr(stmt.value)
            val = self._const_eval(stmt.value, self._flat_consts())
            self._update_const(stmt.name, val)
            return

        if isinstance(stmt, IndexAssignStmt):
            self._check_expr(stmt.target)
            self._check_expr(stmt.index)
            self._check_expr(stmt.value)
            return

        if isinstance(stmt, SetAttrStmt):
            self._check_expr(stmt.target)
            self._check_expr(stmt.value)
            return

        if isinstance(stmt, CompoundAssignStmt):
            self._check_expr(stmt.target)
            self._check_expr(stmt.value)
            if isinstance(stmt.target, IdentExpr):
                cur = self._get_const(stmt.target.name)
                rhs = self._const_eval(stmt.value, self._flat_consts())
                new_val = self._const_binary(stmt.op, cur, rhs) if (cur is not _UNRESOLVED and rhs is not _UNRESOLVED) else _UNRESOLVED
                self._update_const(stmt.target.name, new_val)
            return

        if isinstance(stmt, SayStmt):
            self._check_expr(stmt.value)
            return

        if isinstance(stmt, ThrowStmt):
            self._check_expr(stmt.value)
            return

        if isinstance(stmt, ExprStmt):
            self._check_expr(stmt.expr)
            return

        if isinstance(stmt, ImportStmt):
            if stmt.alias:
                name = stmt.alias
            else:
                name = os.path.splitext(os.path.basename(stmt.module))[0]
            self._define(name)
            return

        if isinstance(stmt, FromImportStmt):
            for orig, alias in stmt.names:
                self._define(alias or orig)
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
            saved = [dict(c) for c in self._const_env]
            for cond, body in stmt.branches:
                self._check_expr(cond)
                self._push_scope()
                for s in body:
                    self._check_stmt(s)
                self._pop_scope()
                # After branches diverge, restore conservative state.
                self._const_env = [dict(c) for c in saved]
            if stmt.else_body is not None:
                self._push_scope()
                for s in stmt.else_body:
                    self._check_stmt(s)
                self._pop_scope()
            # Conservatively invalidate variables possibly mutated in branches.
            self._invalidate_mutated_in(stmt)
            return

        if isinstance(stmt, WhileStmt):
            self._invalidate_mutated_in(stmt)
            self._check_expr(stmt.condition)
            self._loop_depth += 1
            self._push_scope()
            for s in stmt.body:
                self._check_stmt(s)
            self._pop_scope()
            self._loop_depth -= 1
            self._invalidate_mutated_in(stmt)
            return

        if isinstance(stmt, ForStmt):
            self._check_expr(stmt.iterable)
            self._invalidate_mutated_in(stmt)
            self._loop_depth += 1
            self._push_scope()
            self._define(stmt.var_name)
            for s in stmt.body:
                self._check_stmt(s)
            self._pop_scope()
            self._loop_depth -= 1
            self._invalidate_mutated_in(stmt)
            return

        if isinstance(stmt, TryStmt):
            self._push_scope()
            for s in stmt.body:
                self._check_stmt(s)
            self._pop_scope()
            self._invalidate_mutated_in(stmt)
            if stmt.catch_body is not None:
                self._push_scope()
                if stmt.catch_var is not None:
                    self._define(stmt.catch_var)
                for s in stmt.catch_body:
                    self._check_stmt(s)
                self._pop_scope()
            if stmt.finally_body is not None:
                self._push_scope()
                for s in stmt.finally_body:
                    self._check_stmt(s)
                self._pop_scope()
            self._invalidate_mutated_in(stmt)
            return

        if isinstance(stmt, FnStmt):
            self._define(stmt.name)
            self._fn_defs[-1][stmt.name] = stmt
            self._check_function(stmt.name, stmt.params, stmt.contracts, stmt.body)
            return

        if isinstance(stmt, StructStmt):
            self._define(stmt.name)
            self._push_scope()
            self._define("self")
            for inv in stmt.invariants:
                self._check_expr(inv.condition)
                val = self._const_eval(inv.condition, {})
                if val is False:
                    self._error(
                        f"`invariant` in `{stmt.name}` is always false",
                        inv.span,
                        hint=f"Condition `{inv.expr_text}` can never succeed.",
                    )
            for m in stmt.methods:
                self._check_function(f"{stmt.name}.{m.name}", m.params, m.contracts, m.body, has_self=True)
            self._pop_scope()
            return

    def _invalidate_mutated_in(self, node: Stmt) -> None:
        mutated: Set[str] = set()
        self._collect_assigned(node, mutated)
        for name in mutated:
            self._update_const(name, _UNRESOLVED)

    def _collect_assigned(self, stmt: Stmt, out: Set[str]) -> None:
        if isinstance(stmt, AssignStmt):
            out.add(stmt.name)
        elif isinstance(stmt, CompoundAssignStmt) and isinstance(stmt.target, IdentExpr):
            out.add(stmt.target.name)
        elif isinstance(stmt, IfStmt):
            for _, body in stmt.branches:
                for s in body:
                    self._collect_assigned(s, out)
            if stmt.else_body:
                for s in stmt.else_body:
                    self._collect_assigned(s, out)
        elif isinstance(stmt, (WhileStmt, ForStmt)):
            for s in stmt.body:
                self._collect_assigned(s, out)
        elif isinstance(stmt, TryStmt):
            for s in stmt.body:
                self._collect_assigned(s, out)
            if stmt.catch_body:
                for s in stmt.catch_body:
                    self._collect_assigned(s, out)
            if stmt.finally_body:
                for s in stmt.finally_body:
                    self._collect_assigned(s, out)

    def _check_function(
        self,
        name: str,
        params: List[Param],
        contracts: List[ContractClause],
        body: List[Stmt],
        *,
        has_self: bool = False,
    ) -> None:
        for p in params:
            if p.default is not None:
                self._check_expr(p.default)

        saved_consts = [dict(c) for c in self._const_env]
        self._push_scope()
        if has_self:
            self._define("self")
        for p in params:
            self._define(p.name)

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
        self._const_env = saved_consts

    # ------------------------------------------------------------------
    # Expressions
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

        if isinstance(expr, GetAttrExpr):
            self._check_expr(expr.target, in_ensures=in_ensures)
            return

        if isinstance(expr, CallExpr):
            if in_ensures and isinstance(expr.callee, IdentExpr) and expr.callee.name == "old":
                if len(expr.args) != 1:
                    self._error(f"`old()` expects exactly 1 argument, got {len(expr.args)}", expr.span)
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
        params = fn_def.params
        has_rest = bool(params and params[-1].is_rest)
        fixed = params[:-1] if has_rest else params
        min_args = sum(1 for p in fixed if p.default is None)
        max_args = len(fixed)

        if len(call.args) < min_args or (not has_rest and len(call.args) > max_args):
            if min_args == max_args and not has_rest:
                expected = f"{min_args}"
            elif has_rest:
                expected = f"at least {min_args}"
            else:
                expected = f"{min_args}..{max_args}"
            self._error(
                f"`{fn_def.name}()` expects {expected} argument(s), got {len(call.args)}",
                call.span,
            )
            return

        outer_consts = self._flat_consts()
        fn_consts: Dict[str, Any] = {}
        for i, param in enumerate(fixed):
            if i < len(call.args):
                val = self._const_eval(call.args[i], outer_consts)
            elif param.default is not None:
                val = self._const_eval(param.default, {})
            else:
                val = _UNRESOLVED
            if val is not _UNRESOLVED:
                fn_consts[param.name] = val

        for clause in fn_def.contracts:
            if clause.kind != "requires":
                continue
            outcome = self._const_eval(clause.condition, fn_consts)
            if outcome is False:
                msg = f": {clause.message}" if clause.message else ""
                self._error(
                    f"Call to `{fn_def.name}()` violates `requires {clause.expr_text}`{msg}",
                    call.span,
                    hint="Arguments provably violate the function's precondition.",
                )

    def _const_eval(self, expr: Expr, env: Dict[str, Any]) -> Any:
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
            return self._const_binary(expr.op, left, right)

        return _UNRESOLVED

    def _const_binary(self, op: str, left: Any, right: Any) -> Any:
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

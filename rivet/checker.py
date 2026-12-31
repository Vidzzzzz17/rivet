"""Static analyzer with branch-sensitive interval & contract proving for Rivet."""

from __future__ import annotations

from dataclasses import dataclass
import difflib
import os
from typing import Any, Dict, List, Optional, Set, Tuple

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
    Node,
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
from .stdlib import load_stdlib_module


_UNRESOLVED = object()


@dataclass(frozen=True)
class ProofRecord:
    status: str  # "PROVEN", "RUNTIME", or "VIOLATED"
    fn_name: str
    contract: str
    span: SourceSpan


@dataclass
class _NumFact:
    """Sound numeric/equality facts for a single variable on the current path."""

    non_zero: bool = False
    ge_val: Optional[float] = None
    gt_val: Optional[float] = None
    le_val: Optional[float] = None
    lt_val: Optional[float] = None

    def copy(self) -> "_NumFact":
        return _NumFact(self.non_zero, self.ge_val, self.gt_val, self.le_val, self.lt_val)

    def merge_ge(self, v: float) -> None:
        self.ge_val = v if self.ge_val is None else max(self.ge_val, v)
        if v > 0:
            self.non_zero = True

    def merge_gt(self, v: float) -> None:
        self.gt_val = v if self.gt_val is None else max(self.gt_val, v)
        if v >= 0:
            self.non_zero = True

    def merge_le(self, v: float) -> None:
        self.le_val = v if self.le_val is None else min(self.le_val, v)
        if v < 0:
            self.non_zero = True

    def merge_lt(self, v: float) -> None:
        self.lt_val = v if self.lt_val is None else min(self.lt_val, v)
        if v <= 0:
            self.non_zero = True

    def satisfies_ne(self, v: float) -> bool:
        if v == 0 and self.non_zero:
            return True
        if self.gt_val is not None and v <= self.gt_val:
            return True
        if self.ge_val is not None and v < self.ge_val:
            return True
        if self.lt_val is not None and v >= self.lt_val:
            return True
        if self.le_val is not None and v > self.le_val:
            return True
        return False

    def satisfies_ge(self, v: float) -> bool:
        if self.ge_val is not None and self.ge_val >= v:
            return True
        if self.gt_val is not None and self.gt_val >= v:
            return True
        return False

    def satisfies_gt(self, v: float) -> bool:
        if self.gt_val is not None and self.gt_val >= v:
            return True
        if self.ge_val is not None and self.ge_val > v:
            return True
        return False

    def satisfies_le(self, v: float) -> bool:
        if self.le_val is not None and self.le_val <= v:
            return True
        if self.lt_val is not None and self.lt_val <= v:
            return True
        return False

    def satisfies_lt(self, v: float) -> bool:
        if self.lt_val is not None and self.lt_val <= v:
            return True
        if self.le_val is not None and self.le_val < v:
            return True
        return False


class StaticChecker:
    """Static analyzer with advisory constant and branch fact reports."""

    def __init__(self, source: str = "", filename: str = "<stdin>") -> None:
        self.source = source
        self.filename = filename
        self.errors: List[RivetError] = []
        self.proofs: List[ProofRecord] = []
        self._scopes: List[Set[str]] = [set(create_builtins().keys())]
        self._fn_defs: List[Dict[str, FnStmt]] = [{}]
        self._const_env: List[Dict[str, Any]] = [{}]
        self._fact_env: List[Dict[str, _NumFact]] = [{}]
        self._stdlib_exports: List[Dict[str, Set[str]]] = [{}]
        self._loop_depth = 0
        self._fn_depth = 0

    def check(self, program: Program) -> List[RivetError]:
        # Any lexical closure can write a captured binding. Over-approximate
        # writes by name (including nested functions) instead of guessing purity.
        self._possible_writes: Set[str] = set()
        declarations: Dict[str, int] = {}
        for node in self._walk(program):
            if isinstance(node, AssignStmt):
                self._possible_writes.add(node.name)
            elif isinstance(node, CompoundAssignStmt) and isinstance(node.target, IdentExpr):
                self._possible_writes.add(node.target.name)
            elif isinstance(node, (LetStmt, FnStmt, StructStmt)):
                declarations[node.name] = declarations.get(node.name, 0) + 1
            elif isinstance(node, ImportStmt):
                alias = node.alias or os.path.splitext(os.path.basename(node.module))[0]
                declarations[alias] = declarations.get(alias, 0) + 1
            elif isinstance(node, FromImportStmt):
                for original, alias in node.names:
                    name = alias or original
                    declarations[name] = declarations.get(name, 0) + 1
        self._possible_rebindings = self._possible_writes | {n for n, count in declarations.items() if count > 1}
        for stmt in program.statements:
            self._check_stmt(stmt)
        return self.errors

    # ------------------------------------------------------------------
    # Scope & fact helpers
    # ------------------------------------------------------------------

    @staticmethod
    def _walk(value: Any):
        if isinstance(value, (Node, Program, ContractClause, Param)):
            yield value
            for child in vars(value).values():
                yield from StaticChecker._walk(child)
        elif isinstance(value, (list, tuple)):
            for child in value:
                yield from StaticChecker._walk(child)

    def _has_call(self, node: Any) -> bool:
        return any(isinstance(n, CallExpr) for n in self._walk(node))

    def _forget_call_effects(self) -> None:
        # Assignment is lexical. Unknown callbacks can reach any of these
        # names, including an outer binding hidden by a local shadow.
        for consts, facts, funcs, modules in zip(self._const_env, self._fact_env, self._fn_defs, self._stdlib_exports):
            for name in self._possible_rebindings:
                consts.pop(name, None)
                facts.pop(name, None)
                funcs.pop(name, None)
                modules.pop(name, None)

    def _push_scope(self) -> None:
        self._scopes.append(set())
        self._fn_defs.append({})
        self._const_env.append({})
        self._fact_env.append({})
        self._stdlib_exports.append({})

    def _pop_scope(self) -> None:
        self._scopes.pop()
        self._fn_defs.pop()
        self._const_env.pop()
        self._fact_env.pop()
        self._stdlib_exports.pop()

    def _define(self, name: str, const_val: Any = _UNRESOLVED) -> None:
        self._scopes[-1].add(name)
        self._fn_defs[-1].pop(name, None)
        self._stdlib_exports[-1].pop(name, None)
        if const_val is not _UNRESOLVED:
            self._const_env[-1][name] = const_val
        else:
            self._const_env[-1].pop(name, None)
        self._fact_env[-1].pop(name, None)

    def _update_const(self, name: str, const_val: Any = _UNRESOLVED) -> None:
        for i in range(len(self._scopes) - 1, -1, -1):
            # Branch refinements may live in scopes that do not own the
            # variable. A write must invalidate every such overlay.
            self._const_env[i].pop(name, None)
            self._fact_env[i].pop(name, None)
            if name in self._scopes[i]:
                if const_val is not _UNRESOLVED:
                    self._const_env[i][name] = const_val
                self._fn_defs[i].pop(name, None)
                self._stdlib_exports[i].pop(name, None)
                return

    def _add_fact(self, name: str, fn_apply: Any) -> None:
        existing = self._get_fact(name)
        fact = existing.copy() if existing is not None else _NumFact()
        fn_apply(fact)
        self._fact_env[-1][name] = fact

    def _get_fact(self, name: str) -> Optional[_NumFact]:
        for scope, fenv in zip(reversed(self._scopes), reversed(self._fact_env)):
            if name in fenv:
                return fenv[name]
            if name in scope:
                break
        return None

    def _flat_consts(self) -> Dict[str, Any]:
        merged: Dict[str, Any] = {}
        for scope, cenv in zip(self._scopes, self._const_env):
            for name in scope:
                merged.pop(name, None)
            merged.update(cenv)
        return merged

    def _flat_facts(self) -> Dict[str, _NumFact]:
        merged: Dict[str, _NumFact] = {}
        for scope, fenv in zip(self._scopes, self._fact_env):
            for name in scope:
                merged.pop(name, None)
            for k, v in fenv.items():
                merged[k] = v.copy()
        return merged

    def _is_defined(self, name: str) -> bool:
        return any(name in scope for scope in reversed(self._scopes))

    def _suggest_var(self, name: str) -> Optional[str]:
        candidates: List[str] = []
        for scope in self._scopes:
            candidates.extend(scope)
        matches = difflib.get_close_matches(name, candidates, n=1, cutoff=0.6)
        return matches[0] if matches else None

    def _lookup_fn(self, name: str) -> Optional[FnStmt]:
        for scope, scope_fns in zip(reversed(self._scopes), reversed(self._fn_defs)):
            if name in scope_fns:
                return scope_fns[name]
            if name in scope:
                break
        return None

    def _lookup_stdlib(self, name: str) -> Optional[Set[str]]:
        for scope, smap in zip(reversed(self._scopes), reversed(self._stdlib_exports)):
            if name in smap:
                return smap[name]
            if name in scope:
                break
        return None

    def _error(self, message: str, span: SourceSpan, hint: Optional[str] = None) -> None:
        self.errors.append(StaticCheckError(message, span=span, source=self.source, hint=hint))

    # ------------------------------------------------------------------
    # Branch condition refinement (path sensitivity!)
    # ------------------------------------------------------------------

    def _apply_branch_facts(self, expr: Expr, *, negated: bool = False) -> None:
        if self._has_call(expr):
            return
        if isinstance(expr, UnaryExpr) and expr.op == "not":
            self._apply_branch_facts(expr.operand, negated=not negated)
            return

        if isinstance(expr, BinaryExpr) and expr.op == "and" and not negated:
            self._apply_branch_facts(expr.left, negated=False)
            self._apply_branch_facts(expr.right, negated=False)
            return

        if isinstance(expr, BinaryExpr) and expr.op == "or" and negated:
            self._apply_branch_facts(expr.left, negated=True)
            self._apply_branch_facts(expr.right, negated=True)
            return

        if not isinstance(expr, BinaryExpr):
            return

        op = expr.op
        if op not in ("==", "!=", "<", "<=", ">", ">="):
            return
        if negated:
            flip = {
                "==": "!=",
                "!=": "==",
                "<": ">=",
                "<=": ">",
                ">": "<=",
                ">=": "<",
            }
            op = flip.get(op, "")
            if not op:
                return

        # Normalize `ident op const` (or `const op ident`).
        ident_name: Optional[str] = None
        const_val: Any = _UNRESOLVED
        if isinstance(expr.left, IdentExpr):
            c = self._const_eval(expr.right, self._flat_consts())
            if c is not _UNRESOLVED and is_number(c):
                ident_name = expr.left.name
                const_val = c
        elif isinstance(expr.right, IdentExpr):
            c = self._const_eval(expr.left, self._flat_consts())
            if c is not _UNRESOLVED and is_number(c):
                ident_name = expr.right.name
                const_val = c
                swap = {"<": ">", "<=": ">=", ">": "<", ">=": "<=", "==": "==", "!=": "!="}
                op = swap[op]

        if ident_name is None:
            return

        if op == "==":
            self._const_env[-1][ident_name] = const_val
            self._add_fact(ident_name, lambda f: (f.merge_ge(const_val), f.merge_le(const_val)))
        elif op == "!=" and const_val == 0:
            self._add_fact(ident_name, lambda f: setattr(f, "non_zero", True))
        elif op == ">":
            self._add_fact(ident_name, lambda f: f.merge_gt(const_val))
        elif op == ">=":
            self._add_fact(ident_name, lambda f: f.merge_ge(const_val))
        elif op == "<":
            self._add_fact(ident_name, lambda f: f.merge_lt(const_val))
        elif op == "<=":
            self._add_fact(ident_name, lambda f: f.merge_le(const_val))

    def _check_condition_with_facts(
        self, expr: Expr, consts: Dict[str, Any], facts: Dict[str, _NumFact]
    ) -> Any:
        """Return ``True`` (proven), ``False`` (violated), or ``_UNRESOLVED`` (runtime)."""
        val = self._const_eval(expr, consts)
        if val is not _UNRESOLVED:
            return bool(val) if isinstance(val, bool) else _UNRESOLVED

        if isinstance(expr, BinaryExpr):
            if expr.op == "and":
                l = self._check_condition_with_facts(expr.left, consts, facts)
                r = self._check_condition_with_facts(expr.right, consts, facts)
                if l is False or r is False:
                    return False
                if l is True and r is True:
                    return True
                return _UNRESOLVED
            if expr.op == "or":
                l = self._check_condition_with_facts(expr.left, consts, facts)
                r = self._check_condition_with_facts(expr.right, consts, facts)
                if l is True or r is True:
                    return True
                if l is False and r is False:
                    return False
                return _UNRESOLVED

            if isinstance(expr.left, IdentExpr) and expr.left.name in facts:
                rhs = self._const_eval(expr.right, consts)
                if rhs is not _UNRESOLVED and is_number(rhs):
                    fact = facts[expr.left.name]
                    if expr.op == "!=":
                        if fact.satisfies_ne(rhs):
                            return True
                    elif expr.op == ">=":
                        if fact.satisfies_ge(rhs):
                            return True
                        if fact.lt_val is not None and fact.lt_val <= rhs:
                            return False
                    elif expr.op == ">":
                        if fact.satisfies_gt(rhs):
                            return True
                        if fact.le_val is not None and fact.le_val <= rhs:
                            return False
                    elif expr.op == "<=":
                        if fact.satisfies_le(rhs):
                            return True
                        if fact.gt_val is not None and fact.gt_val >= rhs:
                            return False
                    elif expr.op == "<":
                        if fact.satisfies_lt(rhs):
                            return True
                        if fact.ge_val is not None and fact.ge_val >= rhs:
                            return False
        return _UNRESOLVED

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
                sug = self._suggest_var(stmt.name)
                hint = (
                    f"Did you mean `{sug}`? (Or declare `{stmt.name}` with `let {stmt.name} = ...`.)"
                    if sug
                    else f"Declare `{stmt.name}` first with `let {stmt.name} = ...`."
                )
                self._error(f"Cannot assign to undeclared variable `{stmt.name}`", stmt.span, hint=hint)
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
            cur = self._flat_consts().get(stmt.target.name, _UNRESOLVED) if isinstance(stmt.target, IdentExpr) else _UNRESOLVED
            self._check_expr(stmt.value)
            if isinstance(stmt.target, IdentExpr):
                rhs = self._const_eval(stmt.value, self._flat_consts())
                new_val = (
                    self._const_binary(stmt.op, cur, rhs)
                    if (cur is not _UNRESOLVED and rhs is not _UNRESOLVED)
                    else _UNRESOLVED
                )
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
            name = stmt.alias or os.path.splitext(os.path.basename(stmt.module))[0]
            self._define(name)
            stdlib_mod = load_stdlib_module(stmt.module)
            if stdlib_mod is not None:
                self._stdlib_exports[-1][name] = set(stdlib_mod.exports.keys())
            return

        if isinstance(stmt, FromImportStmt):
            stdlib_mod = load_stdlib_module(stmt.module)
            for orig, alias in stmt.names:
                if stdlib_mod is not None and orig not in stdlib_mod.exports:
                    matches = difflib.get_close_matches(orig, list(stdlib_mod.exports.keys()), n=1, cutoff=0.6)
                    hint = f"Did you mean `{matches[0]}`?" if matches else None
                    self._error(f"Module `{stmt.module}` has no export `{orig}`", stmt.span, hint=hint)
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
            saved_consts = [dict(c) for c in self._const_env]
            saved_facts = [{k: v.copy() for k, v in f.items()} for f in self._fact_env]
            prior_conds: List[Expr] = []
            refine = not any(self._has_call(cond) for cond, _ in stmt.branches)

            for cond, body in stmt.branches:
                self._check_expr(cond)
                self._push_scope()
                if refine:
                    for pc in prior_conds:
                        self._apply_branch_facts(pc, negated=True)
                    self._apply_branch_facts(cond, negated=False)
                else:
                    self._forget_call_effects()
                for s in body:
                    self._check_stmt(s)
                self._pop_scope()
                self._const_env = [dict(c) for c in saved_consts]
                self._fact_env = [{k: v.copy() for k, v in f.items()} for f in saved_facts]
                prior_conds.append(cond)

            if stmt.else_body is not None:
                self._push_scope()
                if refine:
                    for pc in prior_conds:
                        self._apply_branch_facts(pc, negated=True)
                else:
                    self._forget_call_effects()
                for s in stmt.else_body:
                    self._check_stmt(s)
                self._pop_scope()
                self._const_env = [dict(c) for c in saved_consts]
                self._fact_env = [{k: v.copy() for k, v in f.items()} for f in saved_facts]

            self._invalidate_mutated_in(stmt)
            return

        if isinstance(stmt, WhileStmt):
            self._invalidate_mutated_in(stmt)
            self._check_expr(stmt.condition)
            self._loop_depth += 1
            self._push_scope()
            self._apply_branch_facts(stmt.condition, negated=False)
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
                self._invalidate_mutated_in(stmt)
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
        if self._has_call(node):
            self._forget_call_effects()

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
        saved_facts = [{k: v.copy() for k, v in f.items()} for f in self._fact_env]
        saved_fns = [dict(f) for f in self._fn_defs]
        saved_modules = [dict(m) for m in self._stdlib_exports]
        # A function can execute long after its declaration. Captured values
        # may have changed even if no call appears before this definition.
        self._forget_call_effects()
        self._push_scope()
        if has_self:
            self._define("self")
        for p in params:
            self._define(p.name)

        prev_loop = self._loop_depth
        self._loop_depth = 0
        self._fn_depth += 1

        # Treat function's own `requires` clauses as assumed facts inside its body!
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
                self._apply_branch_facts(clause.condition, negated=False)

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
        self._fact_env = saved_facts
        self._fn_defs = saved_fns
        self._stdlib_exports = saved_modules

    # ------------------------------------------------------------------
    # Expressions
    # ------------------------------------------------------------------

    def _check_expr(self, expr: Expr, *, in_ensures: bool = False) -> None:
        if isinstance(expr, LiteralExpr):
            return

        if isinstance(expr, IdentExpr):
            if not self._is_defined(expr.name):
                sug = self._suggest_var(expr.name)
                hint = (
                    f"Did you mean `{sug}`?"
                    if sug
                    else f"Declare `{expr.name}` first with `let {expr.name} = ...`."
                )
                self._error(f"Undefined variable `{expr.name}`", expr.span, hint=hint)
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
            if isinstance(expr.target, IdentExpr):
                exports = self._lookup_stdlib(expr.target.name)
                if exports is not None and expr.name not in exports:
                    matches = difflib.get_close_matches(expr.name, list(exports), n=1, cutoff=0.6)
                    hint = f"Did you mean `{matches[0]}`?" if matches else None
                    self._error(
                        f"Module `{expr.target.name}` has no export `{expr.name}`",
                        expr.span,
                        hint=hint,
                    )
            return

        if isinstance(expr, CallExpr):
            if in_ensures and isinstance(expr.callee, IdentExpr) and expr.callee.name == "old":
                if len(expr.args) != 1:
                    self._error(f"`old()` expects exactly 1 argument, got {len(expr.args)}", expr.span)
                for arg in expr.args:
                    self._check_expr(arg, in_ensures=False)
                return

            self._check_expr(expr.callee, in_ensures=in_ensures)
            # The callee and each argument are evaluated left to right.
            # Snapshot only scalar facts at the precise argument boundary.
            fn_def = self._lookup_fn(expr.callee.name) if isinstance(expr.callee, IdentExpr) else None
            arg_values = []
            for arg in expr.args:
                self._check_expr(arg, in_ensures=in_ensures)
                val = self._const_eval(arg, self._flat_consts())
                fact = self._get_fact(arg.name) if isinstance(arg, IdentExpr) else None
                arg_values.append((val, fact.copy() if fact else None))
            if fn_def is not None:
                self._check_call_against_fn(fn_def, expr, arg_values)
            self._forget_call_effects()
            return

        if isinstance(expr, FnExpr):
            self._check_function("<anonymous>", expr.params, expr.contracts, expr.body)
            return

    def _check_call_against_fn(self, fn_def: FnStmt, call: CallExpr, arg_values: list) -> None:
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

        fn_consts: Dict[str, Any] = {}
        fn_facts: Dict[str, _NumFact] = {}

        for i, param in enumerate(fixed):
            if i < len(call.args):
                val, fact = arg_values[i]
                if val is not _UNRESOLVED:
                    fn_consts[param.name] = val
                elif fact is not None:
                    fn_facts[param.name] = fact
            elif param.default is not None:
                val = self._const_eval(param.default, {})
                if val is not _UNRESOLVED:
                    fn_consts[param.name] = val

        for clause in fn_def.contracts:
            if clause.kind != "requires":
                continue
            outcome = _UNRESOLVED if self._has_call(clause.condition) else self._check_condition_with_facts(clause.condition, fn_consts, fn_facts)
            if outcome is True:
                self.proofs.append(ProofRecord("PROVEN", fn_def.name, clause.expr_text, call.span))
            elif outcome is False:
                self.proofs.append(ProofRecord("VIOLATED", fn_def.name, clause.expr_text, call.span))
                msg = f": {clause.message}" if clause.message else ""
                self._error(
                    f"Call to `{fn_def.name}()` violates `requires {clause.expr_text}`{msg}",
                    call.span,
                    hint="Arguments provably violate the function's precondition.",
                )
            else:
                self.proofs.append(ProofRecord("RUNTIME", fn_def.name, clause.expr_text, call.span))

    def _const_eval(self, expr: Expr, env: Dict[str, Any]) -> Any:
        if self._has_call(expr):
            return _UNRESOLVED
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

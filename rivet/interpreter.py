"""Tree-walking interpreter for Rivet with formal-style contract enforcement."""

from __future__ import annotations

from typing import Any, Callable, Dict, List, Optional, Tuple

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
from .errors import ContractError, RivetRuntimeError, SourceSpan
from .runtime import (
    BreakSignal,
    ContinueSignal,
    Environment,
    ReturnSignal,
    RivetBuiltin,
    RivetFunction,
    RivetMap,
    RivetRange,
    format_value,
    is_number,
    is_truthy,
    snapshot_value,
    type_name,
    values_equal,
)


def _collect_old_calls(expr: Expr, out: List[CallExpr]) -> None:
    """Recursively find all ``old(...)`` calls inside a contract expression."""
    if isinstance(expr, CallExpr):
        if isinstance(expr.callee, IdentExpr) and expr.callee.name == "old":
            out.append(expr)
            return
        _collect_old_calls(expr.callee, out)
        for arg in expr.args:
            _collect_old_calls(arg, out)
    elif isinstance(expr, BinaryExpr):
        _collect_old_calls(expr.left, out)
        _collect_old_calls(expr.right, out)
    elif isinstance(expr, UnaryExpr):
        _collect_old_calls(expr.operand, out)
    elif isinstance(expr, IndexExpr):
        _collect_old_calls(expr.target, out)
        _collect_old_calls(expr.index, out)
    elif isinstance(expr, ListExpr):
        for el in expr.elements:
            _collect_old_calls(el, out)
    elif isinstance(expr, MapExpr):
        for k, v in expr.entries:
            _collect_old_calls(k, out)
            _collect_old_calls(v, out)
    elif isinstance(expr, InterpStringExpr):
        for part in expr.parts:
            _collect_old_calls(part, out)


def _collect_identifiers(expr: Expr, seen: List[str]) -> None:
    """Collect identifier names referenced in a contract expression (in order)."""
    if isinstance(expr, IdentExpr):
        if expr.name not in seen:
            seen.append(expr.name)
    elif isinstance(expr, BinaryExpr):
        _collect_identifiers(expr.left, seen)
        _collect_identifiers(expr.right, seen)
    elif isinstance(expr, UnaryExpr):
        _collect_identifiers(expr.operand, seen)
    elif isinstance(expr, CallExpr):
        if isinstance(expr.callee, IdentExpr) and expr.callee.name == "old":
            return
        # Skip callee identifier so witness lists focus on data values.
        if not isinstance(expr.callee, IdentExpr):
            _collect_identifiers(expr.callee, seen)
        for arg in expr.args:
            _collect_identifiers(arg, seen)
    elif isinstance(expr, IndexExpr):
        _collect_identifiers(expr.target, seen)
        _collect_identifiers(expr.index, seen)
    elif isinstance(expr, ListExpr):
        for el in expr.elements:
            _collect_identifiers(el, seen)
    elif isinstance(expr, MapExpr):
        for k, v in expr.entries:
            _collect_identifiers(k, seen)
            _collect_identifiers(v, seen)
    elif isinstance(expr, InterpStringExpr):
        for part in expr.parts:
            _collect_identifiers(part, seen)


class Interpreter:
    """Execute Rivet AST nodes with lexical scoping and runtime contracts."""

    def __init__(self, output: Optional[Callable[[str], None]] = None) -> None:
        self._output = output or print
        self.globals = Environment()
        for name, builtin in create_builtins().items():
            self.globals.define(name, builtin)
        self.source: str = ""
        self.filename: str = "<stdin>"
        self.call_stack: List[Tuple[str, SourceSpan]] = []
        self._last_value: Any = None
        # Stack of dicts mapping id(CallExpr) -> snapshotted value for `old(...)`
        self._old_stack: List[Dict[int, Any]] = []

    def execute(
        self,
        program: Program,
        *,
        source: str = "",
        filename: str = "<stdin>",
    ) -> Any:
        prev_source = self.source
        prev_filename = self.filename
        self.source = source
        self.filename = filename
        self._last_value = None
        try:
            for stmt in program.statements:
                self._exec_stmt(stmt, self.globals)
        except BreakSignal as sig:
            raise RivetRuntimeError(
                "`break` used outside of a loop",
                span=sig.span,
                source=self.source,
            )
        except ContinueSignal as sig:
            raise RivetRuntimeError(
                "`continue` used outside of a loop",
                span=sig.span,
                source=self.source,
            )
        except ReturnSignal as sig:
            raise RivetRuntimeError(
                "`return` used outside of a function",
                span=sig.span,
                source=self.source,
            )
        except RecursionError:
            raise RivetRuntimeError(
                "Maximum recursion depth exceeded",
                call_stack=list(reversed(self.call_stack[-12:])),
                source=self.source,
            )
        finally:
            self.source = prev_source
            self.filename = prev_filename
        return self._last_value

    # ------------------------------------------------------------------
    # Statements
    # ------------------------------------------------------------------

    def _exec_stmt(self, stmt: Stmt, env: Environment) -> None:
        if isinstance(stmt, LetStmt):
            value = self._eval_expr(stmt.value, env)
            env.define(stmt.name, value)
            self._last_value = None
            return

        if isinstance(stmt, AssignStmt):
            value = self._eval_expr(stmt.value, env)
            env.assign(stmt.name, value, span=stmt.span, source=self.source)
            self._last_value = None
            return

        if isinstance(stmt, IndexAssignStmt):
            target = self._eval_expr(stmt.target, env)
            index = self._eval_expr(stmt.index, env)
            value = self._eval_expr(stmt.value, env)
            self._assign_index(target, index, value, stmt.span)
            self._last_value = None
            return

        if isinstance(stmt, SayStmt):
            value = self._eval_expr(stmt.value, env)
            self._output(format_value(value))
            self._last_value = None
            return

        if isinstance(stmt, ExprStmt):
            self._last_value = self._eval_expr(stmt.expr, env)
            return

        if isinstance(stmt, ReturnStmt):
            value = self._eval_expr(stmt.value, env) if stmt.value is not None else None
            raise ReturnSignal(value, stmt.span)

        if isinstance(stmt, BreakStmt):
            raise BreakSignal(stmt.span)

        if isinstance(stmt, ContinueStmt):
            raise ContinueSignal(stmt.span)

        if isinstance(stmt, IfStmt):
            for cond, body in stmt.branches:
                if is_truthy(self._eval_expr(cond, env)):
                    self._exec_block(body, Environment(env))
                    return
            if stmt.else_body is not None:
                self._exec_block(stmt.else_body, Environment(env))
            return

        if isinstance(stmt, WhileStmt):
            while is_truthy(self._eval_expr(stmt.condition, env)):
                try:
                    self._exec_block(stmt.body, Environment(env))
                except BreakSignal:
                    break
                except ContinueSignal:
                    continue
            return

        if isinstance(stmt, ForStmt):
            iterable = self._eval_expr(stmt.iterable, env)
            if isinstance(iterable, (list, RivetRange, str)):
                items = iterable
            elif isinstance(iterable, RivetMap):
                items = iterable.keys()
            else:
                raise RivetRuntimeError(
                    f"Cannot iterate over value of type `{type_name(iterable)}`",
                    span=stmt.iterable.span,
                    source=self.source,
                    hint="Use a range (a..b), list, map, or string.",
                )
            for item in items:
                iter_env = Environment(env)
                iter_env.define(stmt.var_name, item)
                try:
                    self._exec_block(stmt.body, iter_env)
                except BreakSignal:
                    break
                except ContinueSignal:
                    continue
            return

        if isinstance(stmt, FnStmt):
            fn = RivetFunction(
                name=stmt.name,
                params=stmt.params,
                contracts=stmt.contracts,
                body=stmt.body,
                closure=env,
                span=stmt.span,
                source=self.source,
            )
            env.define(stmt.name, fn)
            self._last_value = None
            return

        raise RivetRuntimeError(f"Unsupported statement node: {type(stmt).__name__}", source=self.source)

    def _exec_block(self, stmts: List[Stmt], env: Environment) -> None:
        for stmt in stmts:
            self._exec_stmt(stmt, env)

    # ------------------------------------------------------------------
    # Expressions
    # ------------------------------------------------------------------

    def _eval_expr(self, expr: Expr, env: Environment) -> Any:
        if isinstance(expr, LiteralExpr):
            return expr.value

        if isinstance(expr, IdentExpr):
            return env.get(expr.name, span=expr.span, source=self.source)

        if isinstance(expr, InterpStringExpr):
            chunks: List[str] = []
            for part in expr.parts:
                val = self._eval_expr(part, env)
                chunks.append(format_value(val))
            return "".join(chunks)

        if isinstance(expr, ListExpr):
            return [self._eval_expr(el, env) for el in expr.elements]

        if isinstance(expr, MapExpr):
            m = RivetMap()
            for k_expr, v_expr in expr.entries:
                key = self._eval_expr(k_expr, env)
                val = self._eval_expr(v_expr, env)
                m.set(key, val, span=k_expr.span, source=self.source)
            return m

        if isinstance(expr, UnaryExpr):
            val = self._eval_expr(expr.operand, env)
            if expr.op == "not":
                return not is_truthy(val)
            if expr.op == "-":
                if not is_number(val):
                    raise RivetRuntimeError(
                        f"Unary `-` expects a number, got `{type_name(val)}`",
                        span=expr.span,
                        source=self.source,
                    )
                return -val
            if expr.op == "+":
                if not is_number(val):
                    raise RivetRuntimeError(
                        f"Unary `+` expects a number, got `{type_name(val)}`",
                        span=expr.span,
                        source=self.source,
                    )
                return +val
            raise RivetRuntimeError(f"Unknown unary operator `{expr.op}`", span=expr.span, source=self.source)

        if isinstance(expr, BinaryExpr):
            if expr.op == "and":
                left = self._eval_expr(expr.left, env)
                return self._eval_expr(expr.right, env) if is_truthy(left) else left
            if expr.op == "or":
                left = self._eval_expr(expr.left, env)
                return left if is_truthy(left) else self._eval_expr(expr.right, env)

            left = self._eval_expr(expr.left, env)
            right = self._eval_expr(expr.right, env)
            return self._eval_binary(expr.op, left, right, expr.span)

        if isinstance(expr, IndexExpr):
            target = self._eval_expr(expr.target, env)
            index = self._eval_expr(expr.index, env)
            return self._eval_index(target, index, expr.span)

        if isinstance(expr, CallExpr):
            # Inside an `ensures` clause, resolve `old(arg)` from entry snapshot.
            if (
                self._old_stack
                and isinstance(expr.callee, IdentExpr)
                and expr.callee.name == "old"
                and id(expr) in self._old_stack[-1]
            ):
                return self._old_stack[-1][id(expr)]
            callee = self._eval_expr(expr.callee, env)
            args = [self._eval_expr(arg, env) for arg in expr.args]
            return self._call(callee, args, expr.span)

        if isinstance(expr, FnExpr):
            return RivetFunction(
                name="<anonymous>",
                params=expr.params,
                contracts=expr.contracts,
                body=expr.body,
                closure=env,
                span=expr.span,
                source=self.source,
            )

        raise RivetRuntimeError(f"Unsupported expression node: {type(expr).__name__}", source=self.source)

    def _eval_binary(self, op: str, left: Any, right: Any, span: SourceSpan) -> Any:
        if op == "==":
            return values_equal(left, right)
        if op == "!=":
            return not values_equal(left, right)

        if op == "..":
            if not (
                isinstance(left, int)
                and not isinstance(left, bool)
                and isinstance(right, int)
                and not isinstance(right, bool)
            ):
                raise RivetRuntimeError(
                    f"Range `..` requires two ints, got `{type_name(left)}` and `{type_name(right)}`",
                    span=span,
                    source=self.source,
                )
            return RivetRange(left, right)

        if op == "+":
            if is_number(left) and is_number(right):
                return left + right
            if isinstance(left, str) and isinstance(right, str):
                return left + right
            if isinstance(left, list) and isinstance(right, list):
                return left + right
            raise RivetRuntimeError(
                f"Operator `+` cannot combine `{type_name(left)}` and `{type_name(right)}`",
                span=span,
                source=self.source,
                hint='Use string interpolation like "{a}{b}" to mix types in a string.',
            )

        if op in ("-", "*", "/", "%"):
            if not (is_number(left) and is_number(right)):
                raise RivetRuntimeError(
                    f"Operator `{op}` expects numbers, got `{type_name(left)}` and `{type_name(right)}`",
                    span=span,
                    source=self.source,
                )
            if op == "-":
                return left - right
            if op == "*":
                return left * right
            if op == "/":
                if right == 0:
                    raise RivetRuntimeError(
                        "Division by zero",
                        span=span,
                        source=self.source,
                        hint='Guard this function with `requires b != 0 "cannot divide by zero"`.',
                    )
                return left / right
            if op == "%":
                if right == 0:
                    raise RivetRuntimeError(
                        "Modulo by zero",
                        span=span,
                        source=self.source,
                    )
                return left % right

        if op in ("<", "<=", ">", ">="):
            if (is_number(left) and is_number(right)) or (
                isinstance(left, str) and isinstance(right, str)
            ):
                if op == "<":
                    return left < right
                if op == "<=":
                    return left <= right
                if op == ">":
                    return left > right
                return left >= right
            raise RivetRuntimeError(
                f"Operator `{op}` cannot compare `{type_name(left)}` and `{type_name(right)}`",
                span=span,
                source=self.source,
            )

        raise RivetRuntimeError(f"Unknown binary operator `{op}`", span=span, source=self.source)

    def _eval_index(self, target: Any, index: Any, span: SourceSpan) -> Any:
        if isinstance(target, RivetMap):
            return target.get(index, span=span, source=self.source)
        if isinstance(target, (list, str, RivetRange)):
            if not (isinstance(index, int) and not isinstance(index, bool)):
                raise RivetRuntimeError(
                    f"Index for `{type_name(target)}` must be an int, got `{type_name(index)}`",
                    span=span,
                    source=self.source,
                )
            if index < -len(target) or index >= len(target):
                raise RivetRuntimeError(
                    f"Index {index} out of bounds for `{type_name(target)}` of length {len(target)}",
                    span=span,
                    source=self.source,
                )
            return target[index]
        raise RivetRuntimeError(
            f"Type `{type_name(target)}` does not support indexing",
            span=span,
            source=self.source,
        )

    def _assign_index(self, target: Any, index: Any, value: Any, span: SourceSpan) -> None:
        if isinstance(target, RivetMap):
            target.set(index, value, span=span, source=self.source)
            return
        if isinstance(target, list):
            if not (isinstance(index, int) and not isinstance(index, bool)):
                raise RivetRuntimeError(
                    f"List index must be an int, got `{type_name(index)}`",
                    span=span,
                    source=self.source,
                )
            if index < -len(target) or index >= len(target):
                raise RivetRuntimeError(
                    f"List index {index} out of bounds for length {len(target)}",
                    span=span,
                    source=self.source,
                )
            target[index] = value
            return
        raise RivetRuntimeError(
            f"Cannot assign by index on type `{type_name(target)}`",
            span=span,
            source=self.source,
            hint="Only lists and maps support index assignment.",
        )

    # ------------------------------------------------------------------
    # Calls & Contracts
    # ------------------------------------------------------------------

    def _call(self, callee: Any, args: List[Any], call_span: SourceSpan) -> Any:
        if isinstance(callee, RivetBuiltin):
            try:
                return callee.func(args, call_span, self.source)
            except RivetRuntimeError as exc:
                if not exc.call_stack:
                    exc.call_stack = list(reversed(self.call_stack[-12:]))
                raise

        if not isinstance(callee, RivetFunction):
            raise RivetRuntimeError(
                f"Cannot call value of type `{type_name(callee)}`",
                span=call_span,
                source=self.source,
            )

        if len(args) != len(callee.params):
            raise RivetRuntimeError(
                f"`{callee.name}()` expects {len(callee.params)} argument(s), got {len(args)}",
                span=call_span,
                source=self.source,
            )

        fn_env = Environment(callee.closure)
        for name, val in zip(callee.params, args):
            fn_env.define(name, val)

        requires_clauses = [c for c in callee.contracts if c.kind == "requires"]
        ensures_clauses = [c for c in callee.contracts if c.kind == "ensures"]

        self.call_stack.append((callee.name, call_span))
        prev_source = self.source
        self.source = callee.source
        try:
            # 1. Check preconditions (`requires`)
            for clause in requires_clauses:
                self._check_contract(callee, clause, fn_env, old_values=None)

            # 2. Capture `old(...)` snapshots for postconditions (`ensures`)
            old_values: Dict[int, Any] = {}
            old_expr_labels: List[Tuple[str, Any]] = []
            for clause in ensures_clauses:
                old_calls: List[CallExpr] = []
                _collect_old_calls(clause.condition, old_calls)
                for old_call in old_calls:
                    if len(old_call.args) != 1:
                        raise RivetRuntimeError(
                            f"`old()` expects exactly 1 argument, got {len(old_call.args)}",
                            span=old_call.span,
                            source=callee.source,
                        )
                    captured = snapshot_value(self._eval_expr(old_call.args[0], fn_env))
                    old_values[id(old_call)] = captured
                    label = self._format_old_label(old_call, callee.source)
                    old_expr_labels.append((label, captured))

            # 3. Execute function body
            result: Any = None
            try:
                self._exec_block(callee.body, fn_env)
            except ReturnSignal as ret:
                result = ret.value
            except BreakSignal as sig:
                raise RivetRuntimeError(
                    "`break` used outside of a loop",
                    span=sig.span,
                    source=callee.source,
                )
            except ContinueSignal as sig:
                raise RivetRuntimeError(
                    "`continue` used outside of a loop",
                    span=sig.span,
                    source=callee.source,
                )

            # 4. Check postconditions (`ensures`)
            if ensures_clauses:
                post_env = Environment(fn_env)
                post_env.define("result", result)
                for clause in ensures_clauses:
                    self._check_contract(
                        callee,
                        clause,
                        post_env,
                        old_values=old_values,
                        old_labels=old_expr_labels,
                    )

            return result
        except RivetRuntimeError as exc:
            if not exc.call_stack:
                exc.call_stack = list(reversed(self.call_stack[-12:]))
            raise
        finally:
            self.source = prev_source
            self.call_stack.pop()

    def _check_contract(
        self,
        callee: RivetFunction,
        clause: ContractClause,
        env: Environment,
        *,
        old_values: Optional[Dict[int, Any]],
        old_labels: Optional[List[Tuple[str, Any]]] = None,
    ) -> None:
        if old_values is not None:
            self._old_stack.append(old_values)
        try:
            outcome = self._eval_expr(clause.condition, env)
        finally:
            if old_values is not None:
                self._old_stack.pop()

        if not isinstance(outcome, bool):
            raise RivetRuntimeError(
                f"`{clause.kind}` contract in `{callee.name}` must evaluate to bool, got `{type_name(outcome)}`",
                span=clause.span,
                source=callee.source,
                call_stack=list(reversed(self.call_stack[-12:])),
            )

        if not outcome:
            names: List[str] = []
            _collect_identifiers(clause.condition, names)
            witness: List[Tuple[str, str]] = []
            for name in names:
                if env.exists(name):
                    val = env.get(name)
                    if not isinstance(val, (RivetFunction, RivetBuiltin)):
                        witness.append((name, format_value(val, repr_strings=True)))
            if old_labels:
                for label, val in old_labels:
                    witness.append((label, format_value(val, repr_strings=True)))
            raise ContractError(
                clause.kind,
                callee.name,
                clause.expr_text,
                clause.message,
                witness=witness,
                span=clause.span,
                source=callee.source,
                call_stack=list(reversed(self.call_stack[-12:])),
            )

    def _format_old_label(self, old_call: CallExpr, source: str) -> str:
        lines = source.splitlines()
        arg = old_call.args[0]
        if isinstance(arg, IdentExpr):
            return f"old({arg.name})"
        if lines and 1 <= old_call.span.line <= len(lines):
            line = lines[old_call.span.line - 1]
            # old_call.span points at '(' of `old(...)`.
            open_idx = old_call.span.col - 1
            depth = 0
            for i in range(open_idx, len(line)):
                if line[i] == "(":
                    depth += 1
                elif line[i] == ")":
                    depth -= 1
                    if depth == 0:
                        return f"old{line[open_idx : i + 1]}"
        return "old(...)"

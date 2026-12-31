"""Tree-walking reference interpreter for Rivet v1.0."""

from __future__ import annotations

import os
from typing import Any, Callable, Dict, List, Optional, Tuple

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
from .errors import ContractError, RivetError, RivetRuntimeError, SourceSpan, UserThrownError
from .lexer import Lexer
from .methods import get_attribute, set_attribute
from .parser import Parser
from .runtime import (
    BreakSignal,
    ContinueSignal,
    Environment,
    ReturnSignal,
    RivetBoundMethod,
    RivetBuiltin,
    RivetFunction,
    RivetInstance,
    RivetMap,
    RivetModule,
    RivetRange,
    RivetStruct,
    assign_index,
    eval_binary_op,
    eval_index,
    eval_unary_op,
    format_value,
    is_truthy,
    make_error_map,
    snapshot_value,
    type_name,
)
from .stdlib import load_stdlib_module


def _collect_old_calls(expr: Expr, out: List[CallExpr]) -> None:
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
    elif isinstance(expr, GetAttrExpr):
        _collect_old_calls(expr.target, out)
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
        if not isinstance(expr.callee, IdentExpr):
            _collect_identifiers(expr.callee, seen)
        for arg in expr.args:
            _collect_identifiers(arg, seen)
    elif isinstance(expr, IndexExpr):
        _collect_identifiers(expr.target, seen)
        _collect_identifiers(expr.index, seen)
    elif isinstance(expr, GetAttrExpr):
        _collect_identifiers(expr.target, seen)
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


def bind_params(
    fn_name: str,
    params: List[Param],
    args: List[Any],
    eval_default: Callable[[Expr], Any],
    call_span: SourceSpan,
    source: str,
) -> Dict[str, Any]:
    """Bind positional, default, and variadic ``*rest`` parameters."""
    has_rest = bool(params and params[-1].is_rest)
    fixed = params[:-1] if has_rest else params
    min_args = sum(1 for p in fixed if p.default is None)
    max_args = len(fixed)

    if len(args) < min_args:
        raise RivetRuntimeError(
            f"`{fn_name}()` expects at least {min_args} argument(s), got {len(args)}",
            span=call_span,
            source=source,
        )
    if not has_rest and len(args) > max_args:
        raise RivetRuntimeError(
            f"`{fn_name}()` expects at most {max_args} argument(s), got {len(args)}",
            span=call_span,
            source=source,
        )

    bindings: Dict[str, Any] = {}
    for i, param in enumerate(fixed):
        if i < len(args):
            bindings[param.name] = args[i]
        else:
            assert param.default is not None
            bindings[param.name] = eval_default(param.default)

    if has_rest:
        rest_param = params[-1]
        bindings[rest_param.name] = list(args[len(fixed) :])

    return bindings


class Interpreter:
    """Execute Rivet AST nodes with lexical scoping, contracts, structs, and modules."""

    def __init__(
        self,
        output: Optional[Callable[[str], None]] = None,
        module_cache: Optional[Dict[str, RivetModule]] = None,
        loading_modules: Optional[set] = None,
    ) -> None:
        self._output = output or print
        self.globals = Environment()
        for name, builtin in create_builtins().items():
            self.globals.define(name, builtin)
        self.source: str = ""
        self.filename: str = "<stdin>"
        self.call_stack: List[Tuple[str, SourceSpan]] = []
        self._last_value: Any = None
        self._old_stack: List[Dict[int, Any]] = []
        self._module_cache: Dict[str, RivetModule] = module_cache if module_cache is not None else {}
        self._loading_modules: set = loading_modules if loading_modules is not None else set()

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
            raise RivetRuntimeError("`break` used outside of a loop", span=sig.span, source=self.source)
        except ContinueSignal as sig:
            raise RivetRuntimeError("`continue` used outside of a loop", span=sig.span, source=self.source)
        except ReturnSignal as sig:
            raise RivetRuntimeError("`return` used outside of a function", span=sig.span, source=self.source)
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
    # Module loading
    # ------------------------------------------------------------------

    def _resolve_module_path(self, mod_name: str, span: SourceSpan) -> str:
        candidates: List[str] = []
        base_dir = os.path.dirname(os.path.abspath(self.filename)) if self.filename and self.filename not in ("<stdin>", "<repl>", "<test>") else os.getcwd()

        names = [mod_name] if mod_name.endswith(".rvt") else [mod_name + ".rvt", mod_name]
        for n in names:
            candidates.append(os.path.join(base_dir, n))
            candidates.append(os.path.join(os.getcwd(), n))

        for path in candidates:
            if os.path.isfile(path):
                return os.path.abspath(path)
        raise RivetRuntimeError(
            f"Module `{mod_name}` not found",
            span=span,
            source=self.source,
            hint="Use a stdlib module (math, fs, json, time, random, sys, re, http) or a valid .rvt path.",
        )

    def _load_module(self, mod_name: str, span: SourceSpan) -> RivetModule:
        stdlib_mod = load_stdlib_module(mod_name)
        if stdlib_mod is not None:
            return stdlib_mod

        path = self._resolve_module_path(mod_name, span)
        if path in self._module_cache:
            return self._module_cache[path]
        if path in self._loading_modules:
            raise RivetRuntimeError(f"Circular import detected for `{path}`", span=span, source=self.source)

        self._loading_modules.add(path)
        try:
            with open(path, "r", encoding="utf-8") as fh:
                mod_source = fh.read()
            tokens = Lexer(mod_source, path).tokenize()
            program = Parser(tokens, mod_source, path).parse()

            sub = Interpreter(
                output=self._output,
                module_cache=self._module_cache,
                loading_modules=self._loading_modules,
            )
            builtin_names = set(sub.globals.values.keys())
            sub.execute(program, source=mod_source, filename=path)

            exports = {
                k: v
                for k, v in sub.globals.values.items()
                if k not in builtin_names and not k.startswith("_")
            }
            mod_display = os.path.splitext(os.path.basename(path))[0]
            module = RivetModule(name=mod_display, exports=exports, path=path)
            self._module_cache[path] = module
            return module
        except OSError as exc:
            raise RivetRuntimeError(f"Failed to read module `{mod_name}`: {exc}", span=span, source=self.source)
        except RivetError:
            raise
        finally:
            self._loading_modules.discard(path)

    # ------------------------------------------------------------------
    # Statements
    # ------------------------------------------------------------------

    def _exec_stmt(self, stmt: Stmt, env: Environment) -> None:
        if isinstance(stmt, LetStmt):
            env.define(stmt.name, self._eval_expr(stmt.value, env))
            self._last_value = None
            return

        if isinstance(stmt, AssignStmt):
            env.assign(stmt.name, self._eval_expr(stmt.value, env), span=stmt.span, source=self.source)
            self._last_value = None
            return

        if isinstance(stmt, IndexAssignStmt):
            target = self._eval_expr(stmt.target, env)
            index = self._eval_expr(stmt.index, env)
            value = self._eval_expr(stmt.value, env)
            assign_index(target, index, value, span=stmt.span, source=self.source)
            self._last_value = None
            return

        if isinstance(stmt, SetAttrStmt):
            target = self._eval_expr(stmt.target, env)
            value = self._eval_expr(stmt.value, env)
            set_attribute(target, stmt.name, value, span=stmt.span, source=self.source)
            self._last_value = None
            return

        if isinstance(stmt, CompoundAssignStmt):
            target = stmt.target
            if isinstance(target, IdentExpr):
                cur = env.get(target.name, span=target.span, source=self.source)
                rhs = self._eval_expr(stmt.value, env)
                env.assign(target.name, eval_binary_op(stmt.op, cur, rhs, stmt.span, self.source), span=target.span, source=self.source)
            elif isinstance(target, IndexExpr):
                container = self._eval_expr(target.target, env)
                idx = self._eval_expr(target.index, env)
                cur = eval_index(container, idx, target.span, self.source)
                rhs = self._eval_expr(stmt.value, env)
                assign_index(container, idx, eval_binary_op(stmt.op, cur, rhs, stmt.span, self.source), target.span, self.source)
            elif isinstance(target, GetAttrExpr):
                obj = self._eval_expr(target.target, env)
                cur = get_attribute(obj, target.name, self._call, target.span, self.source)
                rhs = self._eval_expr(stmt.value, env)
                set_attribute(obj, target.name, eval_binary_op(stmt.op, cur, rhs, stmt.span, self.source), target.span, self.source)
            self._last_value = None
            return

        if isinstance(stmt, SayStmt):
            self._output(format_value(self._eval_expr(stmt.value, env)))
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

        if isinstance(stmt, ThrowStmt):
            val = self._eval_expr(stmt.value, env)
            raise UserThrownError(val, format_value(val), span=stmt.span, source=self.source)

        if isinstance(stmt, TryStmt):
            pending_exc: Optional[BaseException] = None
            try:
                self._exec_block(stmt.body, Environment(env))
            except RivetRuntimeError as exc:
                if stmt.catch_body is not None:
                    catch_env = Environment(env)
                    if stmt.catch_var is not None:
                        catch_env.define(stmt.catch_var, make_error_map(exc))
                    try:
                        self._exec_block(stmt.catch_body, catch_env)
                    except BaseException as catch_exc:
                        pending_exc = catch_exc
                else:
                    pending_exc = exc
            except BaseException as exc:
                pending_exc = exc

            if stmt.finally_body is not None:
                self._exec_block(stmt.finally_body, Environment(env))
            if pending_exc is not None:
                raise pending_exc
            self._last_value = None
            return

        if isinstance(stmt, ImportStmt):
            mod = self._load_module(stmt.module, stmt.span)
            bind_name = stmt.alias or mod.name
            env.define(bind_name, mod)
            self._last_value = None
            return

        if isinstance(stmt, FromImportStmt):
            mod = self._load_module(stmt.module, stmt.span)
            for orig_name, alias in stmt.names:
                if orig_name not in mod.exports:
                    raise RivetRuntimeError(
                        f"Module `{mod.name}` has no export `{orig_name}`",
                        span=stmt.span,
                        source=self.source,
                    )
                env.define(alias or orig_name, mod.exports[orig_name])
            self._last_value = None
            return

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

        if isinstance(stmt, StructStmt):
            methods: Dict[str, RivetFunction] = {}
            for m in stmt.methods:
                methods[m.name] = RivetFunction(
                    name=f"{stmt.name}.{m.name}",
                    params=m.params,
                    contracts=m.contracts,
                    body=m.body,
                    closure=env,
                    span=m.span,
                    source=self.source,
                )
            struct = RivetStruct(
                name=stmt.name,
                invariants=stmt.invariants,
                methods=methods,
                span=stmt.span,
                source=self.source,
            )
            env.define(stmt.name, struct)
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
            return "".join(format_value(self._eval_expr(part, env)) for part in expr.parts)

        if isinstance(expr, ListExpr):
            return [self._eval_expr(el, env) for el in expr.elements]

        if isinstance(expr, MapExpr):
            m = RivetMap()
            for k_expr, v_expr in expr.entries:
                m.set(self._eval_expr(k_expr, env), self._eval_expr(v_expr, env), span=k_expr.span, source=self.source)
            return m

        if isinstance(expr, UnaryExpr):
            return eval_unary_op(expr.op, self._eval_expr(expr.operand, env), span=expr.span, source=self.source)

        if isinstance(expr, BinaryExpr):
            if expr.op == "and":
                left = self._eval_expr(expr.left, env)
                return self._eval_expr(expr.right, env) if is_truthy(left) else left
            if expr.op == "or":
                left = self._eval_expr(expr.left, env)
                return left if is_truthy(left) else self._eval_expr(expr.right, env)
            left = self._eval_expr(expr.left, env)
            right = self._eval_expr(expr.right, env)
            return eval_binary_op(expr.op, left, right, span=expr.span, source=self.source)

        if isinstance(expr, IndexExpr):
            return eval_index(self._eval_expr(expr.target, env), self._eval_expr(expr.index, env), span=expr.span, source=self.source)

        if isinstance(expr, GetAttrExpr):
            target = self._eval_expr(expr.target, env)
            return get_attribute(target, expr.name, self._call, expr.span, self.source)

        if isinstance(expr, CallExpr):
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

    # ------------------------------------------------------------------
    # Calls, Structs & Contracts
    # ------------------------------------------------------------------

    def _call(self, callee: Any, args: List[Any], call_span: SourceSpan) -> Any:
        if isinstance(callee, RivetBuiltin):
            try:
                return callee.func(args, call_span, self.source)
            except RivetRuntimeError as exc:
                if not exc.call_stack:
                    exc.call_stack = list(reversed(self.call_stack[-12:]))
                raise

        if isinstance(callee, RivetStruct):
            inst = RivetInstance(struct=callee,
                                 _validator=self._check_invariants if callee.invariants else None)
            with inst.mutation(constructing=True):
                init_fn = callee.methods.get("init")
                if init_fn is not None:
                    self._call_function(init_fn, args, call_span, self_instance=inst)
                elif args:
                    raise RivetRuntimeError(
                        f"`{callee.name}()` expects 0 argument(s), got {len(args)}",
                        span=call_span,
                        source=self.source,
                    )
            return inst

        if isinstance(callee, RivetBoundMethod):
            # Read-only helpers may be used by invariant expressions; writes
            # from those helpers are still rejected by set_attribute.
            if callee.instance._checking:
                return self._call_function(callee.method, args, call_span, self_instance=callee.instance)
            with callee.instance.mutation():
                return self._call_function(callee.method, args, call_span, self_instance=callee.instance)

        if isinstance(callee, RivetFunction):
            return self._call_function(callee, args, call_span)

        raise RivetRuntimeError(
            f"Cannot call value of type `{type_name(callee)}`",
            span=call_span,
            source=self.source,
        )

    def _check_invariants(self, inst: RivetInstance) -> None:
        if not inst.struct.invariants:
            return
        inv_env = Environment(self.globals)
        inv_env.define("self", inst)
        prev_source = self.source
        self.source = inst.struct.source
        try:
            for clause in inst.struct.invariants:
                outcome = self._eval_expr(clause.condition, inv_env)
                if not isinstance(outcome, bool):
                    raise RivetRuntimeError(
                        f"`invariant` in `{inst.struct.name}` must evaluate to bool, got `{type_name(outcome)}`",
                        span=clause.span,
                        source=inst.struct.source,
                    )
                if not outcome:
                    witness = [("self", format_value(inst, repr_strings=True))]
                    raise ContractError(
                        "invariant",
                        inst.struct.name,
                        clause.expr_text,
                        clause.message,
                        witness=witness,
                        span=clause.span,
                        source=inst.struct.source,
                        call_stack=list(reversed(self.call_stack[-12:])),
                    )
        finally:
            self.source = prev_source

    def _call_function(
        self,
        callee: RivetFunction,
        args: List[Any],
        call_span: SourceSpan,
        *,
        self_instance: Optional[RivetInstance] = None,
    ) -> Any:
        fn_env = Environment(callee.closure)
        if self_instance is not None:
            fn_env.define("self", self_instance)

        bindings = bind_params(
            callee.name,
            callee.params,
            args,
            lambda default_expr: self._eval_expr(default_expr, callee.closure),
            call_span,
            self.source,
        )
        for name, val in bindings.items():
            fn_env.define(name, val)

        requires_clauses = [c for c in callee.contracts if c.kind == "requires"]
        ensures_clauses = [c for c in callee.contracts if c.kind == "ensures"]

        self.call_stack.append((callee.name, call_span))
        prev_source = self.source
        self.source = callee.source
        try:
            for clause in requires_clauses:
                self._check_contract(callee, clause, fn_env, old_values=None)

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

            result: Any = None
            try:
                self._exec_block(callee.body, fn_env)
            except ReturnSignal as ret:
                result = ret.value
            except BreakSignal as sig:
                raise RivetRuntimeError("`break` used outside of a loop", span=sig.span, source=callee.source)
            except ContinueSignal as sig:
                raise RivetRuntimeError("`continue` used outside of a loop", span=sig.span, source=callee.source)

            if ensures_clauses:
                post_env = Environment(fn_env)
                post_env.define("result", result)
                for clause in ensures_clauses:
                    self._check_contract(callee, clause, post_env, old_values=old_values, old_labels=old_expr_labels)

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
                    if not isinstance(val, (RivetFunction, RivetBuiltin, RivetModule)):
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

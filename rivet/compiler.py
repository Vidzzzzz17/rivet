"""Bytecode compiler translating Rivet AST nodes into :class:`CodeObject`."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple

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
from .bytecode import (
    CodeObject,
    CompiledContract,
    CompiledParam,
    CompiledStructDef,
    Instruction,
    OpCode,
)
from .errors import SourceSpan, StaticCheckError


@dataclass
class _LoopCtx:
    continue_target: Optional[int] = None  # known immediately for while
    continue_jumps: List[int] = field(default_factory=list)  # patched for for
    break_jumps: List[int] = field(default_factory=list)
    scope_depth: int = 0
    try_depth: int = 0
    finally_depth: int = 0


def _collect_idents(expr: Expr, seen: List[str]) -> None:
    if isinstance(expr, IdentExpr):
        if expr.name not in seen:
            seen.append(expr.name)
    elif isinstance(expr, BinaryExpr):
        _collect_idents(expr.left, seen)
        _collect_idents(expr.right, seen)
    elif isinstance(expr, UnaryExpr):
        _collect_idents(expr.operand, seen)
    elif isinstance(expr, CallExpr):
        if isinstance(expr.callee, IdentExpr) and expr.callee.name == "old":
            return
        if not isinstance(expr.callee, IdentExpr):
            _collect_idents(expr.callee, seen)
        for a in expr.args:
            _collect_idents(a, seen)
    elif isinstance(expr, IndexExpr):
        _collect_idents(expr.target, seen)
        _collect_idents(expr.index, seen)
    elif isinstance(expr, GetAttrExpr):
        _collect_idents(expr.target, seen)
    elif isinstance(expr, ListExpr):
        for el in expr.elements:
            _collect_idents(el, seen)
    elif isinstance(expr, MapExpr):
        for k, v in expr.entries:
            _collect_idents(k, seen)
            _collect_idents(v, seen)
    elif isinstance(expr, InterpStringExpr):
        for p in expr.parts:
            _collect_idents(p, seen)


class Compiler:
    """Compile a Rivet :class:`Program` AST into bytecode."""

    def __init__(self, source: str = "", filename: str = "<stdin>") -> None:
        self.source = source
        self.filename = filename
        self.code = CodeObject(name="<module>", source=source, filename=filename)
        self._loops: List[_LoopCtx] = []
        self._scope_depth = 0
        self._try_depth = 0
        self._finally_depth = 0
        self._function_body = False
        self._active_old_exprs: Optional[List[Tuple[str, CodeObject]]] = None

    def compile_program(self, program: Program) -> CodeObject:
        for i, stmt in enumerate(program.statements):
            is_last = i == len(program.statements) - 1
            if is_last and isinstance(stmt, ExprStmt):
                # Keep top-level final expression value for REPL convenience.
                self._emit_expr(stmt.expr)
                self._emit(OpCode.RETURN, None, stmt.span)
                return self.code
            self._emit_stmt(stmt)
        self._emit(OpCode.LOAD_CONST, self._add_const(None), SourceSpan(self.filename, 1, 1, 1))
        self._emit(OpCode.RETURN, None, SourceSpan(self.filename, 1, 1, 1))
        return self.code

    def _compile_expr_code(
        self,
        name: str,
        expr: Expr,
        *,
        old_exprs: Optional[List[Tuple[str, CodeObject]]] = None,
    ) -> CodeObject:
        sub = Compiler(source=self.source, filename=self.filename)
        sub.code.name = name
        sub._active_old_exprs = old_exprs
        sub._emit_expr(expr)
        sub._emit(OpCode.RETURN, None, expr.span)
        return sub.code

    def _compile_function(
        self,
        name: str,
        params: List[Param],
        contracts: List[ContractClause],
        body: List[Stmt],
        span: SourceSpan,
    ) -> CodeObject:
        sub = Compiler(source=self.source, filename=self.filename)
        sub.code.name = name
        sub._function_body = True

        compiled_params: List[CompiledParam] = []
        for p in params:
            def_code = sub._compile_expr_code(f"{name}<default:{p.name}>", p.default) if p.default is not None else None
            compiled_params.append(CompiledParam(name=p.name, default_code=def_code, is_rest=p.is_rest))
        sub.code.params = compiled_params

        compiled_contracts: List[CompiledContract] = []
        for clause in contracts:
            old_exprs: List[Tuple[str, CodeObject]] = []
            cond_code = sub._compile_expr_code(
                f"{name}<{clause.kind}>",
                clause.condition,
                old_exprs=old_exprs if clause.kind == "ensures" else None,
            )
            idents: List[str] = []
            _collect_idents(clause.condition, idents)
            compiled_contracts.append(
                CompiledContract(
                    kind=clause.kind,
                    expr_text=clause.expr_text,
                    message=clause.message,
                    cond_code=cond_code,
                    old_exprs=old_exprs,
                    ident_names=idents,
                    span=clause.span,
                )
            )
        sub.code.contracts = compiled_contracts

        for s in body:
            sub._emit_stmt(s)
        sub._emit(OpCode.LOAD_CONST, sub._add_const(None), span)
        sub._emit(OpCode.RETURN, None, span)
        return sub.code

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------

    def _emit(self, op: OpCode, arg: Any, span: SourceSpan) -> int:
        idx = len(self.code.instructions)
        self.code.instructions.append(Instruction(op=op, arg=arg, span=span))
        return idx

    def _patch(self, idx: int, target: Optional[int] = None) -> None:
        if target is None:
            target = len(self.code.instructions)
        ins = self.code.instructions[idx]
        arg = (target, *ins.arg[1:]) if ins.op == OpCode.UNWIND_JUMP else target
        self.code.instructions[idx] = Instruction(op=ins.op, arg=arg, span=ins.span)

    def _emit_loop_jump(self, loop: _LoopCtx, target: int, span: SourceSpan) -> int:
        # Normal hot loops keep their direct jump. Crossing a try or an
        # executing finally needs a structured completion, not POP_TRY.
        if self._try_depth != loop.try_depth or self._finally_depth != loop.finally_depth:
            return self._emit(OpCode.UNWIND_JUMP,
                              (target, loop.scope_depth, loop.try_depth, loop.finally_depth), span)
        for _ in range(self._scope_depth - loop.scope_depth):
            self._emit(OpCode.POP_SCOPE, None, span)
        return self._emit(OpCode.JUMP, target, span)

    def _add_const(self, val: Any) -> int:
        # Only deduplicate simple immutable primitives (not CodeObject / bool vs int).
        if val is None or isinstance(val, str):
            for i, existing in enumerate(self.code.constants):
                if type(existing) is type(val) and existing == val:
                    return i
        elif isinstance(val, bool):
            for i, existing in enumerate(self.code.constants):
                if type(existing) is bool and existing == val:
                    return i
        elif isinstance(val, (int, float)):
            for i, existing in enumerate(self.code.constants):
                if type(existing) is type(val) and existing == val:
                    return i
        self.code.constants.append(val)
        return len(self.code.constants) - 1

    def _format_old_label(self, old_call: CallExpr) -> str:
        lines = self.source.splitlines()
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

    # ------------------------------------------------------------------
    # Statements
    # ------------------------------------------------------------------

    def _emit_stmt(self, stmt: Stmt) -> None:
        if isinstance(stmt, LetStmt):
            self._emit_expr(stmt.value)
            self._emit(OpCode.DEFINE_VAR, stmt.name, stmt.span)
            return

        if isinstance(stmt, AssignStmt):
            self._emit_expr(stmt.value)
            self._emit(OpCode.STORE_VAR, stmt.name, stmt.span)
            return

        if isinstance(stmt, IndexAssignStmt):
            self._emit_expr(stmt.target)
            self._emit_expr(stmt.index)
            self._emit_expr(stmt.value)
            self._emit(OpCode.SET_INDEX, None, stmt.span)
            return

        if isinstance(stmt, SetAttrStmt):
            self._emit_expr(stmt.target)
            self._emit_expr(stmt.value)
            self._emit(OpCode.SET_ATTR, stmt.name, stmt.span)
            return

        if isinstance(stmt, CompoundAssignStmt):
            target = stmt.target
            if isinstance(target, IdentExpr):
                self._emit(OpCode.LOAD_VAR, target.name, target.span)
                self._emit_expr(stmt.value)
                self._emit(OpCode.BINARY_OP, stmt.op, stmt.span)
                self._emit(OpCode.STORE_VAR, target.name, target.span)
            elif isinstance(target, IndexExpr):
                self._emit_expr(target.target)
                self._emit_expr(target.index)
                self._emit(OpCode.DUP_TWO, None, stmt.span)
                self._emit(OpCode.GET_INDEX, None, target.span)
                self._emit_expr(stmt.value)
                self._emit(OpCode.BINARY_OP, stmt.op, stmt.span)
                self._emit(OpCode.SET_INDEX, None, stmt.span)
            elif isinstance(target, GetAttrExpr):
                self._emit_expr(target.target)
                self._emit(OpCode.DUP, None, stmt.span)
                self._emit(OpCode.GET_ATTR, target.name, target.span)
                self._emit_expr(stmt.value)
                self._emit(OpCode.BINARY_OP, stmt.op, stmt.span)
                self._emit(OpCode.SET_ATTR, target.name, stmt.span)
            return

        if isinstance(stmt, SayStmt):
            self._emit_expr(stmt.value)
            self._emit(OpCode.SAY, None, stmt.span)
            return

        if isinstance(stmt, ExprStmt):
            self._emit_expr(stmt.expr)
            self._emit(OpCode.POP, None, stmt.span)
            return

        if isinstance(stmt, ReturnStmt):
            if not self._function_body:
                raise StaticCheckError("`return` used outside of a function", span=stmt.span, source=self.source)
            if stmt.value is not None:
                self._emit_expr(stmt.value)
            else:
                self._emit(OpCode.LOAD_CONST, self._add_const(None), stmt.span)
            self._emit(OpCode.RETURN, None, stmt.span)
            return

        if isinstance(stmt, ThrowStmt):
            self._emit_expr(stmt.value)
            self._emit(OpCode.THROW, None, stmt.span)
            return

        if isinstance(stmt, BreakStmt):
            if not self._loops:
                raise StaticCheckError("`break` used outside of a loop", span=stmt.span, source=self.source)
            loop = self._loops[-1]
            j = self._emit_loop_jump(loop, 0, stmt.span)
            loop.break_jumps.append(j)
            return

        if isinstance(stmt, ContinueStmt):
            if not self._loops:
                raise StaticCheckError("`continue` used outside of a loop", span=stmt.span, source=self.source)
            loop = self._loops[-1]
            j = self._emit_loop_jump(loop, loop.continue_target or 0, stmt.span)
            if loop.continue_target is None:
                loop.continue_jumps.append(j)
            return

        if isinstance(stmt, IfStmt):
            end_jumps: List[int] = []
            for cond, body in stmt.branches:
                self._emit_expr(cond)
                jf = self._emit(OpCode.JUMP_IF_FALSE, 0, cond.span)
                self._emit_block(body, stmt.span)
                end_jumps.append(self._emit(OpCode.JUMP, 0, stmt.span))
                self._patch(jf)
            if stmt.else_body is not None:
                self._emit_block(stmt.else_body, stmt.span)
            for j in end_jumps:
                self._patch(j)
            return

        if isinstance(stmt, WhileStmt):
            loop_start = len(self.code.instructions)
            ctx = _LoopCtx(
                continue_target=loop_start,
                scope_depth=self._scope_depth,
                try_depth=self._try_depth,
                finally_depth=self._finally_depth,
            )
            self._loops.append(ctx)
            self._emit_expr(stmt.condition)
            exit_jump = self._emit(OpCode.JUMP_IF_FALSE, 0, stmt.condition.span)
            self._emit_block(stmt.body, stmt.span)
            self._emit(OpCode.JUMP, loop_start, stmt.span)
            self._patch(exit_jump)
            for j in ctx.break_jumps:
                self._patch(j)
            self._loops.pop()
            return

        if isinstance(stmt, ForStmt):
            self._emit_expr(stmt.iterable)
            self._emit(OpCode.MAKE_ITER, None, stmt.iterable.span)
            loop_start = len(self.code.instructions)
            for_iter_idx = self._emit(OpCode.FOR_ITER, 0, stmt.span)
            ctx = _LoopCtx(
                continue_target=loop_start,
                scope_depth=self._scope_depth,
                try_depth=self._try_depth,
                finally_depth=self._finally_depth,
            )
            self._loops.append(ctx)
            self._emit(OpCode.PUSH_SCOPE, None, stmt.span)
            self._scope_depth += 1
            self._emit(OpCode.DEFINE_VAR, stmt.var_name, stmt.span)
            for s in stmt.body:
                self._emit_stmt(s)
            self._emit(OpCode.POP_SCOPE, None, stmt.span)
            self._scope_depth -= 1
            self._emit(OpCode.JUMP, loop_start, stmt.span)
            loop_end = len(self.code.instructions)
            self._patch(for_iter_idx, loop_end)
            # Break exits before FOR_ITER finishes; pop the iterator only on break.
            if ctx.break_jumps:
                skip_break = self._emit(OpCode.JUMP, 0, stmt.span)
                break_land = self._emit(OpCode.POP, None, stmt.span)
                for j in ctx.break_jumps:
                    self._patch(j, break_land)
                self._patch(skip_break)
            self._loops.pop()
            return

        if isinstance(stmt, TryStmt):
            setup_idx = self._emit(OpCode.SETUP_TRY, (0, 0, stmt.catch_var), stmt.span)
            self._try_depth += 1
            self._emit_block(stmt.body, stmt.span)
            self._try_depth -= 1
            self._emit(OpCode.POP_TRY, None, stmt.span)

            if stmt.finally_body is not None:
                skip_to_finally = self._emit(OpCode.JUMP, 0, stmt.span)
            else:
                skip_to_end = self._emit(OpCode.JUMP, 0, stmt.span)

            catch_ip = -1
            if stmt.catch_body is not None:
                catch_ip = len(self.code.instructions)
                if stmt.finally_body is not None:
                    catch_try = self._emit(OpCode.SETUP_TRY, (-1, 0, None), stmt.span)
                    self._try_depth += 1
                self._emit(OpCode.PUSH_SCOPE, None, stmt.span)
                self._scope_depth += 1
                if stmt.catch_var is not None:
                    self._emit(OpCode.DEFINE_VAR, stmt.catch_var, stmt.span)
                else:
                    self._emit(OpCode.POP, None, stmt.span)
                for s in stmt.catch_body:
                    self._emit_stmt(s)
                self._emit(OpCode.POP_SCOPE, None, stmt.span)
                self._scope_depth -= 1
                if stmt.finally_body is not None:
                    self._try_depth -= 1
                    self._emit(OpCode.POP_TRY, None, stmt.span)

            finally_ip = -1
            if stmt.finally_body is not None:
                finally_ip = len(self.code.instructions)
                self._patch(skip_to_finally, finally_ip)
                if stmt.catch_body is not None:
                    self.code.instructions[catch_try] = Instruction(
                        op=OpCode.SETUP_TRY,
                        arg=(-1, finally_ip, None),
                        span=stmt.span,
                    )
                self._emit(OpCode.BEGIN_FINALLY, None, stmt.span)
                self._finally_depth += 1
                self._emit_block(stmt.finally_body, stmt.span)
                self._finally_depth -= 1
                self._emit(OpCode.END_FINALLY, None, stmt.span)
            else:
                self._patch(skip_to_end)

            self.code.instructions[setup_idx] = Instruction(
                op=OpCode.SETUP_TRY,
                arg=(catch_ip, finally_ip, stmt.catch_var),
                span=stmt.span,
            )
            return

        if isinstance(stmt, ImportStmt):
            self._emit(OpCode.LOAD_CONST, self._add_const(stmt.module), stmt.span)
            self._emit(OpCode.IMPORT, stmt.alias, stmt.span)
            return

        if isinstance(stmt, FromImportStmt):
            self._emit(OpCode.LOAD_CONST, self._add_const(stmt.module), stmt.span)
            self._emit(OpCode.FROM_IMPORT, tuple(stmt.names), stmt.span)
            return

        if isinstance(stmt, FnStmt):
            fn_code = self._compile_function(stmt.name, stmt.params, stmt.contracts, stmt.body, stmt.span)
            idx = self._add_const(fn_code)
            self._emit(OpCode.MAKE_FUNCTION, idx, stmt.span)
            self._emit(OpCode.DEFINE_VAR, stmt.name, stmt.span)
            return

        if isinstance(stmt, StructStmt):
            inv_list: List[CompiledContract] = []
            for inv in stmt.invariants:
                cond_code = self._compile_expr_code(f"{stmt.name}<invariant>", inv.condition)
                idents: List[str] = []
                _collect_idents(inv.condition, idents)
                inv_list.append(
                    CompiledContract(
                        kind="invariant",
                        expr_text=inv.expr_text,
                        message=inv.message,
                        cond_code=cond_code,
                        old_exprs=[],
                        ident_names=idents,
                        span=inv.span,
                    )
                )
            methods: List[Tuple[str, CodeObject]] = []
            for m in stmt.methods:
                mcode = self._compile_function(
                    f"{stmt.name}.{m.name}", m.params, m.contracts, m.body, m.span
                )
                methods.append((m.name, mcode))
            sdef = CompiledStructDef(
                name=stmt.name,
                invariants=inv_list,
                methods=methods,
                span=stmt.span,
                source=self.source,
            )
            idx = self._add_const(sdef)
            self._emit(OpCode.MAKE_STRUCT, idx, stmt.span)
            self._emit(OpCode.DEFINE_VAR, stmt.name, stmt.span)
            return

    def _emit_block(self, stmts: List[Stmt], span: SourceSpan) -> None:
        self._emit(OpCode.PUSH_SCOPE, None, span)
        self._scope_depth += 1
        for s in stmts:
            self._emit_stmt(s)
        self._emit(OpCode.POP_SCOPE, None, span)
        self._scope_depth -= 1

    # ------------------------------------------------------------------
    # Expressions
    # ------------------------------------------------------------------

    def _emit_expr(self, expr: Expr) -> None:
        if isinstance(expr, LiteralExpr):
            self._emit(OpCode.LOAD_CONST, self._add_const(expr.value), expr.span)
            return

        if isinstance(expr, IdentExpr):
            self._emit(OpCode.LOAD_VAR, expr.name, expr.span)
            return

        if isinstance(expr, InterpStringExpr):
            for part in expr.parts:
                self._emit_expr(part)
            self._emit(OpCode.BUILD_INTERP, len(expr.parts), expr.span)
            return

        if isinstance(expr, ListExpr):
            for el in expr.elements:
                self._emit_expr(el)
            self._emit(OpCode.BUILD_LIST, len(expr.elements), expr.span)
            return

        if isinstance(expr, MapExpr):
            for k, v in expr.entries:
                self._emit_expr(k)
                self._emit_expr(v)
            self._emit(OpCode.BUILD_MAP, len(expr.entries), expr.span)
            return

        if isinstance(expr, UnaryExpr):
            self._emit_expr(expr.operand)
            self._emit(OpCode.UNARY_OP, expr.op, expr.span)
            return

        if isinstance(expr, BinaryExpr):
            if expr.op == "and":
                self._emit_expr(expr.left)
                j = self._emit(OpCode.JUMP_IF_FALSE_OR_POP, 0, expr.span)
                self._emit_expr(expr.right)
                self._patch(j)
                return
            if expr.op == "or":
                self._emit_expr(expr.left)
                j = self._emit(OpCode.JUMP_IF_TRUE_OR_POP, 0, expr.span)
                self._emit_expr(expr.right)
                self._patch(j)
                return
            self._emit_expr(expr.left)
            self._emit_expr(expr.right)
            self._emit(OpCode.BINARY_OP, expr.op, expr.span)
            return

        if isinstance(expr, IndexExpr):
            self._emit_expr(expr.target)
            self._emit_expr(expr.index)
            self._emit(OpCode.GET_INDEX, None, expr.span)
            return

        if isinstance(expr, GetAttrExpr):
            self._emit_expr(expr.target)
            self._emit(OpCode.GET_ATTR, expr.name, expr.span)
            return

        if isinstance(expr, CallExpr):
            if (
                self._active_old_exprs is not None
                and isinstance(expr.callee, IdentExpr)
                and expr.callee.name == "old"
                and len(expr.args) == 1
            ):
                label = self._format_old_label(expr)
                ocode = self._compile_expr_code(f"{self.code.name}<{label}>", expr.args[0])
                idx = len(self._active_old_exprs)
                self._active_old_exprs.append((label, ocode))
                self._emit(OpCode.LOAD_OLD, idx, expr.span)
                return

            self._emit_expr(expr.callee)
            for arg in expr.args:
                self._emit_expr(arg)
            self._emit(OpCode.CALL, len(expr.args), expr.span)
            return

        if isinstance(expr, FnExpr):
            fn_code = self._compile_function("<anonymous>", expr.params, expr.contracts, expr.body, expr.span)
            idx = self._add_const(fn_code)
            self._emit(OpCode.MAKE_FUNCTION, idx, expr.span)
            return

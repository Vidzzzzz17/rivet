"""Stack-based bytecode Virtual Machine for Rivet v1.0."""

from __future__ import annotations

from dataclasses import dataclass, field
import os
from typing import Any, Callable, Dict, Iterator, List, Optional, Tuple

from .builtins import create_builtins
from .bytecode import CodeObject, CompiledContract, CompiledStructDef, Instruction, OpCode
from .compiler import Compiler
from .errors import ContractError, RivetError, RivetRuntimeError, SourceSpan, UserThrownError
from .lexer import Lexer
from .methods import get_attribute, set_attribute
from .parser import Parser
from .runtime import (
    Environment,
    RivetBoundMethod,
    RivetBuiltin,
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


@dataclass
class CompiledFunction:
    code: CodeObject
    closure: Environment


@dataclass
class _TryHandler:
    catch_ip: int
    finally_ip: int
    catch_var: Optional[str]
    stack_depth: int
    scope_depth: int
    finally_depth: int


@dataclass(frozen=True)
class _Completion:
    # A suspended abrupt exit belongs to one executing finally block.
    kind: str  # "return", "jump", "exception"
    value: Any = None
    target_ip: int = 0
    scope_depth: int = 0
    try_depth: int = 0
    finally_depth: int = 0


@dataclass
class _CallFrame:
    code: CodeObject
    env: Environment
    ip: int = 0
    try_handlers: List[_TryHandler] = field(default_factory=list)
    scope_depth: int = 0
    finalizers: List[Optional[_Completion]] = field(default_factory=list)
    entering_finally: Optional[_Completion] = None
    old_values: List[Any] = field(default_factory=list)
    call_span: Optional[SourceSpan] = None


class _TracingInstructions:
    """Opt-in dispatch proxy; the normal interpreter still indexes its list."""

    def __init__(self, instructions, frame, hook):
        self._instructions = instructions
        self._frame = frame
        self._hook = hook

    def __getitem__(self, index):
        instruction = self._instructions[index]
        # Observe before executing the opcode, outside Rivet's exception
        # handler, so a debugger abort cannot be caught by user code.
        self._hook(self._frame, instruction)
        return instruction


class VirtualMachine:
    """Execute compiled Rivet bytecode with closures, contracts, structs, and exceptions."""

    def __init__(
        self,
        output: Optional[Callable[[str], None]] = None,
        module_cache: Optional[Dict[str, RivetModule]] = None,
        loading_modules: Optional[set] = None,
        *,
        trace_hook: Optional[Callable[[_CallFrame, Instruction], None]] = None,
    ) -> None:
        self._output = output or print
        self._trace_hook = trace_hook
        self.globals = Environment()
        for name, builtin in create_builtins().items():
            self.globals.define(name, builtin)
        self._module_cache: Dict[str, RivetModule] = module_cache if module_cache is not None else {}
        self._loading_modules: set = loading_modules if loading_modules is not None else set()
        self.call_stack: List[Tuple[str, SourceSpan]] = []
        self.source: str = ""
        self.filename: str = "<stdin>"

    def execute_code(self, code: CodeObject) -> Any:
        prev_source, prev_filename = self.source, self.filename
        self.source = code.source
        self.filename = code.filename
        try:
            return self._run_frame(
                _CallFrame(code=code, env=self.globals),
                initial_stack=[],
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

    # ------------------------------------------------------------------
    # Module loader
    # ------------------------------------------------------------------

    def _resolve_module_path(self, mod_name: str, span: SourceSpan) -> str:
        base_dir = (
            os.path.dirname(os.path.abspath(self.filename))
            if self.filename and self.filename not in ("<stdin>", "<repl>", "<test>")
            else os.getcwd()
        )
        names = [mod_name] if mod_name.endswith(".rvt") else [mod_name + ".rvt", mod_name]
        for n in names:
            for root in (base_dir, os.getcwd()):
                candidate = os.path.join(root, n)
                if os.path.isfile(candidate):
                    return os.path.abspath(candidate)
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
            mod_code = Compiler(source=mod_source, filename=path).compile_program(program)

            sub_vm = VirtualMachine(
                output=self._output,
                module_cache=self._module_cache,
                loading_modules=self._loading_modules,
                trace_hook=self._trace_hook,
            )
            builtin_names = set(sub_vm.globals.values.keys())
            sub_vm.execute_code(mod_code)

            exports = {
                k: v
                for k, v in sub_vm.globals.values.items()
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
                    self._call_compiled(init_fn, args, call_span, self_instance=inst)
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
                return self._call_compiled(callee.method, args, call_span, self_instance=callee.instance)
            with callee.instance.mutation():
                return self._call_compiled(callee.method, args, call_span, self_instance=callee.instance)

        if isinstance(callee, CompiledFunction):
            return self._call_compiled(callee, args, call_span)

        raise RivetRuntimeError(
            f"Cannot call value of type `{type_name(callee)}`",
            span=call_span,
            source=self.source,
        )

    def _call_compiled(
        self,
        fn: CompiledFunction,
        args: List[Any],
        call_span: SourceSpan,
        *,
        self_instance: Optional[RivetInstance] = None,
    ) -> Any:
        code = fn.code
        params = code.params
        has_rest = bool(params and params[-1].is_rest)
        fixed = params[:-1] if has_rest else params
        min_args = sum(1 for p in fixed if p.default_code is None)
        max_args = len(fixed)

        if len(args) < min_args:
            raise RivetRuntimeError(
                f"`{code.name}()` expects at least {min_args} argument(s), got {len(args)}",
                span=call_span,
                source=self.source,
            )
        if not has_rest and len(args) > max_args:
            raise RivetRuntimeError(
                f"`{code.name}()` expects at most {max_args} argument(s), got {len(args)}",
                span=call_span,
                source=self.source,
            )

        fn_env = Environment(fn.closure)
        if self_instance is not None:
            fn_env.define("self", self_instance)

        for i, p in enumerate(fixed):
            if i < len(args):
                fn_env.define(p.name, args[i])
            else:
                assert p.default_code is not None
                val = self._run_frame(_CallFrame(code=p.default_code, env=fn.closure), [])
                fn_env.define(p.name, val)

        if has_rest:
            fn_env.define(params[-1].name, list(args[len(fixed) :]))

        prev_source, prev_filename = self.source, self.filename
        self.source = code.source
        self.filename = code.filename
        self.call_stack.append((code.name, call_span))
        try:
            requires_clauses = [c for c in code.contracts if c.kind == "requires"]
            ensures_clauses = [c for c in code.contracts if c.kind == "ensures"]

            for clause in requires_clauses:
                self._check_contract(code.name, clause, fn_env, old_vals=[], old_labels=[])

            # Snapshot `old(...)` expressions before executing body.
            contract_old: List[Tuple[List[Any], List[Tuple[str, Any]]]] = []
            for clause in ensures_clauses:
                vals: List[Any] = []
                labels: List[Tuple[str, Any]] = []
                for label, ocode in clause.old_exprs:
                    captured = snapshot_value(self._run_frame(_CallFrame(code=ocode, env=fn_env), []))
                    vals.append(captured)
                    labels.append((label, captured))
                contract_old.append((vals, labels))

            result = self._run_frame(_CallFrame(code=code, env=fn_env, call_span=call_span), [])

            if ensures_clauses:
                post_env = Environment(fn_env)
                post_env.define("result", result)
                for clause, (vals, labels) in zip(ensures_clauses, contract_old):
                    self._check_contract(code.name, clause, post_env, old_vals=vals, old_labels=labels)

            return result
        except RivetRuntimeError as exc:
            if not exc.call_stack:
                exc.call_stack = list(reversed(self.call_stack[-12:]))
            raise
        finally:
            self.call_stack.pop()
            self.source = prev_source
            self.filename = prev_filename

    def _check_contract(
        self,
        fn_name: str,
        clause: CompiledContract,
        env: Environment,
        *,
        old_vals: List[Any],
        old_labels: List[Tuple[str, Any]],
    ) -> None:
        outcome = self._run_frame(
            _CallFrame(code=clause.cond_code, env=env, old_values=old_vals),
            [],
        )
        if not isinstance(outcome, bool):
            raise RivetRuntimeError(
                f"`{clause.kind}` contract in `{fn_name}` must evaluate to bool, got `{type_name(outcome)}`",
                span=clause.span,
                source=self.source,
                call_stack=list(reversed(self.call_stack[-12:])),
            )
        if not outcome:
            witness: List[Tuple[str, str]] = []
            for name in clause.ident_names:
                if env.exists(name):
                    val = env.get(name)
                    if not isinstance(val, (CompiledFunction, RivetBuiltin, RivetModule)):
                        witness.append((name, format_value(val, repr_strings=True)))
            for label, val in old_labels:
                witness.append((label, format_value(val, repr_strings=True)))
            raise ContractError(
                clause.kind,
                fn_name,
                clause.expr_text,
                clause.message,
                witness=witness,
                span=clause.span,
                source=self.source,
                call_stack=list(reversed(self.call_stack[-12:])),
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
                outcome = self._run_frame(_CallFrame(code=clause.cond_code, env=inv_env), [])
                if not isinstance(outcome, bool):
                    raise RivetRuntimeError(
                        f"`invariant` in `{inst.struct.name}` must evaluate to bool, got `{type_name(outcome)}`",
                        span=clause.span,
                        source=inst.struct.source,
                    )
                if not outcome:
                    raise ContractError(
                        "invariant",
                        inst.struct.name,
                        clause.expr_text,
                        clause.message,
                        witness=[("self", format_value(inst, repr_strings=True))],
                        span=clause.span,
                        source=inst.struct.source,
                        call_stack=list(reversed(self.call_stack[-12:])),
                    )
        finally:
            self.source = prev_source

    # ------------------------------------------------------------------
    # Bytecode execution loop
    # ------------------------------------------------------------------

    @staticmethod
    def _restore_scope(frame: _CallFrame, depth: int) -> None:
        while frame.scope_depth > depth:
            if frame.env.parent is not None:
                frame.env = frame.env.parent
            frame.scope_depth -= 1

    def _restore_handler(self, frame: _CallFrame, stack: List[Any], handler: _TryHandler) -> None:
        del stack[handler.stack_depth:]
        self._restore_scope(frame, handler.scope_depth)
        # An abrupt exit abandons any currently executing finally blocks
        # outside the target handler's lexical context, but preserves an
        # enclosing pending completion when the handler is inside that finally.
        del frame.finalizers[handler.finally_depth:]

    def _unwind(self, frame: _CallFrame, stack: List[Any], completion: _Completion) -> tuple:
        """Resume a return or structured jump, entering each intervening finally.

        Return (True, value) only when the whole function has completed.
        A jump target retains its own loop iterator; the compiler's break
        landing pad removes that iterator exactly once.
        """
        while len(frame.try_handlers) > completion.try_depth:
            handler = frame.try_handlers.pop()
            if handler.finally_ip >= 0:
                self._restore_handler(frame, stack, handler)
                frame.entering_finally = completion
                frame.ip = handler.finally_ip
                return False, None
        del frame.finalizers[completion.finally_depth:]
        if completion.kind == "return":
            return True, completion.value
        self._restore_scope(frame, completion.scope_depth)
        frame.ip = completion.target_ip
        return False, None

    def _run_frame(self, frame: _CallFrame, initial_stack: List[Any]) -> Any:
        stack = initial_stack
        ins_list = frame.code.instructions
        consts = frame.code.constants
        n = len(ins_list)
        if self._trace_hook is not None:
            ins_list = _TracingInstructions(ins_list, frame, self._trace_hook)

        while frame.ip < n:
            ins = ins_list[frame.ip]
            op = ins.op
            arg = ins.arg
            span = ins.span
            frame.ip += 1

            try:
                if op == OpCode.LOAD_CONST:
                    stack.append(consts[arg])
                elif op == OpCode.LOAD_VAR:
                    stack.append(frame.env.get(arg, span=span, source=frame.code.source))
                elif op == OpCode.DEFINE_VAR:
                    frame.env.define(arg, stack.pop())
                elif op == OpCode.STORE_VAR:
                    frame.env.assign(arg, stack.pop(), span=span, source=frame.code.source)
                elif op == OpCode.LOAD_OLD:
                    stack.append(frame.old_values[arg])
                elif op == OpCode.POP:
                    stack.pop()
                elif op == OpCode.DUP:
                    stack.append(stack[-1])
                elif op == OpCode.DUP_TWO:
                    a, b = stack[-2], stack[-1]
                    stack.append(a)
                    stack.append(b)
                elif op == OpCode.SWAP:
                    stack[-1], stack[-2] = stack[-2], stack[-1]
                elif op == OpCode.BUILD_LIST:
                    if arg == 0:
                        stack.append([])
                    else:
                        items = stack[-arg:]
                        del stack[-arg:]
                        stack.append(items)
                elif op == OpCode.BUILD_MAP:
                    m = RivetMap()
                    if arg > 0:
                        pairs = stack[-2 * arg :]
                        del stack[-2 * arg :]
                        for i in range(0, len(pairs), 2):
                            m.set(pairs[i], pairs[i + 1], span=span, source=frame.code.source)
                    stack.append(m)
                elif op == OpCode.BUILD_INTERP:
                    if arg == 0:
                        stack.append("")
                    else:
                        parts = stack[-arg:]
                        del stack[-arg:]
                        stack.append("".join(format_value(p) for p in parts))
                elif op == OpCode.BINARY_OP:
                    right = stack.pop()
                    left = stack.pop()
                    stack.append(eval_binary_op(arg, left, right, span=span, source=frame.code.source))
                elif op == OpCode.UNARY_OP:
                    stack.append(eval_unary_op(arg, stack.pop(), span=span, source=frame.code.source))
                elif op == OpCode.GET_INDEX:
                    idx = stack.pop()
                    target = stack.pop()
                    stack.append(eval_index(target, idx, span=span, source=frame.code.source))
                elif op == OpCode.SET_INDEX:
                    val = stack.pop()
                    idx = stack.pop()
                    target = stack.pop()
                    assign_index(target, idx, val, span=span, source=frame.code.source)
                elif op == OpCode.GET_ATTR:
                    target = stack.pop()
                    stack.append(get_attribute(target, arg, self._call, span, frame.code.source))
                elif op == OpCode.SET_ATTR:
                    val = stack.pop()
                    target = stack.pop()
                    set_attribute(target, arg, val, span, frame.code.source)
                elif op == OpCode.SAY:
                    self._output(format_value(stack.pop()))
                elif op == OpCode.JUMP:
                    frame.ip = arg
                elif op == OpCode.UNWIND_JUMP:
                    if not isinstance(arg, tuple) or len(arg)!=4 or any(type(x) is not int for x in arg):
                        raise RivetRuntimeError("Invalid structured jump operand", span=span, source=frame.code.source)
                    target, scope_depth, try_depth, finally_depth = arg
                    if not (0 <= target < n and 0 <= scope_depth <= frame.scope_depth
                            and 0 <= try_depth <= len(frame.try_handlers)
                            and 0 <= finally_depth <= len(frame.finalizers)):
                        raise RivetRuntimeError("Invalid structured jump target or depth", span=span, source=frame.code.source)
                    self._unwind(frame, stack, _Completion(
                        "jump", target_ip=target, scope_depth=scope_depth,
                        try_depth=try_depth, finally_depth=finally_depth))
                elif op == OpCode.JUMP_IF_FALSE:
                    if not is_truthy(stack.pop()):
                        frame.ip = arg
                elif op == OpCode.JUMP_IF_FALSE_OR_POP:
                    if not is_truthy(stack[-1]):
                        frame.ip = arg
                    else:
                        stack.pop()
                elif op == OpCode.JUMP_IF_TRUE_OR_POP:
                    if is_truthy(stack[-1]):
                        frame.ip = arg
                    else:
                        stack.pop()
                elif op == OpCode.PUSH_SCOPE:
                    frame.env = Environment(frame.env)
                    frame.scope_depth += 1
                elif op == OpCode.POP_SCOPE:
                    if frame.env.parent is not None:
                        frame.env = frame.env.parent
                    frame.scope_depth = max(0, frame.scope_depth - 1)
                elif op == OpCode.MAKE_ITER:
                    iterable = stack.pop()
                    if isinstance(iterable, (list, RivetRange, str)):
                        stack.append(iter(iterable))
                    elif isinstance(iterable, RivetMap):
                        stack.append(iter(iterable.keys()))
                    else:
                        raise RivetRuntimeError(
                            f"Cannot iterate over value of type `{type_name(iterable)}`",
                            span=span,
                            source=frame.code.source,
                            hint="Use a range (a..b), list, map, or string.",
                        )
                elif op == OpCode.FOR_ITER:
                    it: Iterator[Any] = stack[-1]
                    try:
                        stack.append(next(it))
                    except StopIteration:
                        stack.pop()
                        frame.ip = arg
                elif op == OpCode.MAKE_FUNCTION:
                    fn_code: CodeObject = consts[arg]
                    stack.append(CompiledFunction(code=fn_code, closure=frame.env))
                elif op == OpCode.MAKE_STRUCT:
                    sdef: CompiledStructDef = consts[arg]
                    methods = {
                        mname: CompiledFunction(code=mcode, closure=frame.env)
                        for mname, mcode in sdef.methods
                    }
                    stack.append(
                        RivetStruct(
                            name=sdef.name,
                            invariants=sdef.invariants,
                            methods=methods,
                            span=sdef.span,
                            source=sdef.source,
                        )
                    )
                elif op == OpCode.CALL:
                    if arg == 0:
                        args: List[Any] = []
                    else:
                        args = stack[-arg:]
                        del stack[-arg:]
                    callee = stack.pop()
                    stack.append(self._call(callee, args, span))
                elif op == OpCode.RETURN:
                    done, value = self._unwind(frame, stack, _Completion("return", stack.pop()))
                    if done:
                        return value
                elif op == OpCode.THROW:
                    val = stack.pop()
                    raise UserThrownError(val, format_value(val), span=span, source=frame.code.source)
                elif op == OpCode.SETUP_TRY:
                    catch_ip, finally_ip, catch_var = arg
                    frame.try_handlers.append(
                        _TryHandler(
                            catch_ip=catch_ip,
                            finally_ip=finally_ip,
                            catch_var=catch_var,
                            stack_depth=len(stack),
                            scope_depth=frame.scope_depth,
                            finally_depth=len(frame.finalizers),
                        )
                    )
                elif op == OpCode.POP_TRY:
                    if frame.try_handlers:
                        frame.try_handlers.pop()
                elif op == OpCode.BEGIN_FINALLY:
                    frame.finalizers.append(frame.entering_finally)
                    frame.entering_finally = None
                elif op == OpCode.END_FINALLY:
                    if not frame.finalizers:
                        raise RivetRuntimeError("Finally stack is empty", span=span, source=frame.code.source)
                    completion = frame.finalizers.pop()
                    if completion is not None:
                        if completion.kind == "exception":
                            raise completion.value
                        done, value = self._unwind(frame, stack, completion)
                        if done:
                            return value
                elif op == OpCode.IMPORT:
                    mod_name = stack.pop()
                    mod = self._load_module(mod_name, span)
                    frame.env.define(arg or mod.name, mod)
                elif op == OpCode.FROM_IMPORT:
                    mod_name = stack.pop()
                    mod = self._load_module(mod_name, span)
                    for orig_name, alias in arg:
                        if orig_name not in mod.exports:
                            raise RivetRuntimeError(
                                f"Module `{mod.name}` has no export `{orig_name}`",
                                span=span,
                                source=frame.code.source,
                            )
                        frame.env.define(alias or orig_name, mod.exports[orig_name])
                elif op == OpCode.NOP:
                    pass
            except RivetRuntimeError as exc:
                if not frame.try_handlers:
                    raise
                handler = frame.try_handlers.pop()
                # A catch inside a finally must retain that finally's
                # suspended return/jump/error; an outer catch replaces it.
                self._restore_handler(frame, stack, handler)
                if handler.catch_ip >= 0:
                    stack.append(make_error_map(exc))
                    frame.ip = handler.catch_ip
                elif handler.finally_ip >= 0:
                    frame.entering_finally = _Completion("exception", exc)
                    frame.ip = handler.finally_ip
                else:
                    raise

        return None

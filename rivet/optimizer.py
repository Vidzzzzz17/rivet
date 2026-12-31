"""Peephole bytecode optimizer for the Rivet VM."""

from __future__ import annotations

from typing import Any, Dict, List, Set

from .bytecode import CodeObject, CompiledStructDef, Instruction, OpCode
from .runtime import is_number, is_truthy, values_equal


_JUMP_OPS = {
    OpCode.JUMP,
    OpCode.JUMP_IF_FALSE,
    OpCode.JUMP_IF_FALSE_OR_POP,
    OpCode.JUMP_IF_TRUE_OR_POP,
    OpCode.FOR_ITER,
}


def _fold_binary(op: str, left: Any, right: Any) -> tuple:
    """Return ``(True, value)`` if foldable, else ``(False, None)``."""
    if op == "==":
        return True, values_equal(left, right)
    if op == "!=":
        return True, not values_equal(left, right)
    if op == "+" and isinstance(left, str) and isinstance(right, str):
        return True, left + right
    if op in ("+", "-", "*", "/", "%") and is_number(left) and is_number(right):
        if op == "+":
            return True, left + right
        if op == "-":
            return True, left - right
        if op == "*":
            return True, left * right
        if op == "/" and right != 0:
            return True, left / right
        if op == "%" and right != 0:
            return True, left % right
        return False, None
    if op in ("<", "<=", ">", ">=") and (
        (is_number(left) and is_number(right))
        or (isinstance(left, str) and isinstance(right, str))
    ):
        if op == "<":
            return True, left < right
        if op == "<=":
            return True, left <= right
        if op == ">":
            return True, left > right
        return True, left >= right
    return False, None


def _fold_unary(op: str, val: Any) -> tuple:
    if op == "not":
        return True, not is_truthy(val)
    if op == "-" and is_number(val):
        return True, -val
    if op == "+" and is_number(val):
        return True, +val
    return False, None


def _collect_jump_targets(instructions: List[Instruction]) -> Set[int]:
    targets: Set[int] = set()
    for ins in instructions:
        if ins.op in _JUMP_OPS and isinstance(ins.arg, int):
            targets.add(ins.arg)
        elif ins.op == OpCode.UNWIND_JUMP and isinstance(ins.arg, tuple):
            targets.add(ins.arg[0])
        elif ins.op == OpCode.SETUP_TRY and isinstance(ins.arg, tuple):
            catch_ip, finally_ip, _ = ins.arg
            if catch_ip >= 0:
                targets.add(catch_ip)
            if finally_ip >= 0:
                targets.add(finally_ip)
    return targets


def _add_const(consts: List[Any], val: Any) -> int:
    for i, existing in enumerate(consts):
        if type(existing) is type(val) and existing == val:
            return i
    consts.append(val)
    return len(consts) - 1


def _peephole_pass(code: CodeObject) -> bool:
    """Run one safe peephole pass; return True if any instruction changed."""
    ins_list = code.instructions
    consts = code.constants
    targets = _collect_jump_targets(ins_list)
    new_ins: List[Instruction] = []
    # Map old IP -> new IP for exact jump target remapping.
    ip_map: Dict[int, int] = {}
    changed = False
    i = 0
    n = len(ins_list)

    while i < n:
        ip_map[i] = len(new_ins)

        # 1. Constant folding: LOAD_CONST a; LOAD_CONST b; BINARY_OP op
        if (
            i + 2 < n
            and (i + 1) not in targets
            and (i + 2) not in targets
            and ins_list[i].op == OpCode.LOAD_CONST
            and ins_list[i + 1].op == OpCode.LOAD_CONST
            and ins_list[i + 2].op == OpCode.BINARY_OP
        ):
            a = consts[ins_list[i].arg]
            b = consts[ins_list[i + 1].arg]
            ok, val = _fold_binary(ins_list[i + 2].arg, a, b)
            if ok:
                ip_map[i + 1] = len(new_ins)
                ip_map[i + 2] = len(new_ins)
                new_ins.append(
                    Instruction(OpCode.LOAD_CONST, _add_const(consts, val), ins_list[i + 2].span)
                )
                i += 3
                changed = True
                continue

        # 2. Constant folding: LOAD_CONST a; UNARY_OP op
        if (
            i + 1 < n
            and (i + 1) not in targets
            and ins_list[i].op == OpCode.LOAD_CONST
            and ins_list[i + 1].op == OpCode.UNARY_OP
        ):
            a = consts[ins_list[i].arg]
            ok, val = _fold_unary(ins_list[i + 1].arg, a)
            if ok:
                ip_map[i + 1] = len(new_ins)
                new_ins.append(
                    Instruction(OpCode.LOAD_CONST, _add_const(consts, val), ins_list[i + 1].span)
                )
                i += 2
                changed = True
                continue

        # 3. Dead literal expression: LOAD_CONST c; POP (only for pure primitives)
        if (
            i + 1 < n
            and (i + 1) not in targets
            and ins_list[i].op == OpCode.LOAD_CONST
            and ins_list[i + 1].op == OpCode.POP
        ):
            ip_map[i + 1] = len(new_ins)
            i += 2
            changed = True
            continue

        # 4. Redundant jump to the very next instruction
        if ins_list[i].op == OpCode.JUMP and ins_list[i].arg == i + 1:
            i += 1
            changed = True
            continue

        new_ins.append(ins_list[i])
        i += 1

    ip_map[n] = len(new_ins)

    if not changed:
        return False

    # Remap all jump targets.
    remapped: List[Instruction] = []
    for ins in new_ins:
        if ins.op in _JUMP_OPS and isinstance(ins.arg, int):
            remapped.append(Instruction(ins.op, ip_map.get(ins.arg, ins.arg), ins.span))
        elif ins.op == OpCode.UNWIND_JUMP and isinstance(ins.arg, tuple):
            target, *depths = ins.arg
            remapped.append(Instruction(ins.op, (ip_map.get(target, target), *depths), ins.span))
        elif ins.op == OpCode.SETUP_TRY and isinstance(ins.arg, tuple):
            catch_ip, finally_ip, catch_var = ins.arg
            new_c = ip_map.get(catch_ip, catch_ip) if catch_ip >= 0 else -1
            new_f = ip_map.get(finally_ip, finally_ip) if finally_ip >= 0 else -1
            remapped.append(Instruction(ins.op, (new_c, new_f, catch_var), ins.span))
        else:
            remapped.append(ins)

    code.instructions = remapped
    return True


def optimize_code(code: CodeObject, *, max_passes: int = 8) -> CodeObject:
    """Optimize a :class:`CodeObject` and all nested code objects in place."""
    for _ in range(max_passes):
        if not _peephole_pass(code):
            break

    for p in code.params:
        if p.default_code is not None:
            optimize_code(p.default_code, max_passes=max_passes)

    for c in code.contracts:
        optimize_code(c.cond_code, max_passes=max_passes)
        for _, ocode in c.old_exprs:
            optimize_code(ocode, max_passes=max_passes)

    for const in code.constants:
        if isinstance(const, CodeObject):
            optimize_code(const, max_passes=max_passes)
        elif isinstance(const, CompiledStructDef):
            for inv in const.invariants:
                optimize_code(inv.cond_code, max_passes=max_passes)
            for _, mcode in const.methods:
                optimize_code(mcode, max_passes=max_passes)

    return code

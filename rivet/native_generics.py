"""Bounded ahead-of-time native function specialization.

Generic templates are syntax, not runtime values. Every concrete instance is
rechecked by the ordinary native emitter (including borrowing and contracts).
"""
from __future__ import annotations

from dataclasses import fields, replace

from . import ast_nodes as a
from .errors import RivetError


class NativeGenericError(RivetError):
    kind = "NativeGenericError"


class _Specializer:
    def __init__(self, program, sources, reserved):
        self.program = program
        self.sources = sources
        self.reserved = reserved
        self.types = {"i64", "u8", "bool", "bytes", "str", "FileStatus", "NetStatus", "i16", "u16", "i32", "u32"}
        self.templates = {}
        self.declared = set()
        self.instances = {}
        self.instantiating = set()
        self.output = []
        self.nodes = 0
        self.generic_names = {
            s.name for s in program.statements if isinstance(s, a.FnStmt) and s.type_params
        }
        self.function_names = {s.name for s in program.statements if isinstance(s, a.FnStmt)}
        self.user_names = {
            s.name for s in program.statements if isinstance(s, (a.FnStmt, a.EnumStmt, a.StructStmt))
        }

    def fail(self, node, message):
        raise NativeGenericError(message, span=node.span,
                                 source=self.sources.get(node.span.filename),
                                 hint="See docs/native-generics.md.")

    def annotation(self, node, value, substitutions):
        if value is None:
            return value
        if value.startswith("&mut "):
            return "&mut " + self.annotation(node, value[5:], substitutions)
        if value.startswith("&"):
            return "&" + self.annotation(node, value[1:], substitutions)
        if value.startswith("["):
            item, count = value[1:-1].split(";")
            return "[" + substitutions.get(item, item) + ";" + count + "]"
        return substitutions.get(value, value)

    def type_argument(self, node, substitutions):
        if not isinstance(node, a.IdentExpr):
            self.fail(node, "Native generic arguments must be concrete named types")
        value = substitutions.get(node.name, node.name)
        if value not in self.types:
            self.fail(node, f"Unknown native generic type {value!r}")
        return value

    def instance(self, node, name, args, visible_templates):
        if name not in visible_templates:
            self.fail(node, f"Unknown, forward or recursive generic function {name!r}")
        template, visibility, functions = self.templates[name]
        if len(args) != len(template.type_params):
            self.fail(node, f"{name} expects {len(template.type_params)} type arguments")
        key = (name, tuple(args))
        if key in self.instantiating:
            self.fail(node, "Recursive generic specialization is not supported")
        if key in self.instances:
            return self.instances[key]
        if len(self.instances) >= 128 or len(self.instantiating) >= 24:
            self.fail(node, "Native generic specialization limit exceeded")
        self.instantiating.add(key)
        symbol = f"@specialized{len(self.instances)}"
        self.instances[key] = symbol
        substitutions = dict(zip(template.type_params, args))
        try:
            clone = replace(template, name=symbol, type_params=[])
            clone = self.rewrite(clone, substitutions, visibility, functions)
            self.output.append(clone)
        finally:
            self.instantiating.remove(key)
        return symbol

    def rewrite(self, node, substitutions, visible_templates, visible_functions):
        self.nodes += 1
        if self.nodes > 250_000:
            # node is not always an AST node (lists, scalar fields); use program span.
            origin = node if hasattr(node, "span") else self.program.statements[0]
            self.fail(origin, "Native generic expansion exceeds the node budget")
        def rw(value):
            return self.rewrite(value, substitutions, visible_templates, visible_functions)
        if isinstance(node, list):
            return [rw(x) for x in node]
        if isinstance(node, tuple):
            return tuple(rw(x) for x in node)
        if not isinstance(node, (a.Node, a.Param, a.ContractClause, a.NativeField)):
            return node
        if isinstance(node, a.MatchStmt):
            for pattern, _ in node.arms:
                if isinstance(pattern, a.CallExpr):
                    for arg in pattern.args:
                        if isinstance(arg, a.IdentExpr) and (arg.name in self.generic_names or arg.name in substitutions):
                            self.fail(arg, f"Native pattern binding cannot shadow generic symbol {arg.name!r}")
        if isinstance(node, (a.Param, a.LetStmt, a.ForStmt)):
            name = node.var_name if isinstance(node, a.ForStmt) else node.name
            if name in self.generic_names or name in substitutions:
                self.fail(node, f"Native local cannot shadow generic symbol {name!r}")
        if isinstance(node, a.CallExpr):
            callee = node.callee
            if isinstance(callee, (a.IndexExpr, a.TypeApplyExpr)):
                target = callee.target
                if not isinstance(target, a.IdentExpr) or target.name not in self.generic_names:
                    self.fail(callee, "Native type application requires a declared generic function")
                type_nodes = [callee.index] if isinstance(callee, a.IndexExpr) else callee.arguments
                args = [self.type_argument(arg, substitutions) for arg in type_nodes]
                symbol = self.instance(callee, target.name, args, visible_templates)
                return replace(node, callee=a.IdentExpr(symbol, target.span), args=rw(node.args))
            if isinstance(callee, a.IdentExpr):
                if callee.name in self.generic_names:
                    self.fail(callee, "Generic function calls require explicit type arguments")
                if callee.name in self.function_names and callee.name not in visible_functions:
                    self.fail(callee, f"Unknown or forward native function {callee.name!r}")
        if isinstance(node, a.TypeApplyExpr):
            self.fail(node, "Native type application must be immediately called")
        if isinstance(node, a.GetAttrExpr) and isinstance(node.target, a.IdentExpr):
            if node.target.name in substitutions:
                return replace(node, target=replace(node.target, name=substitutions[node.target.name]))
        changes = {}
        for field in fields(node):
            value = getattr(node, field.name)
            if field.name in ("type_annotation", "return_type"):
                changes[field.name] = self.annotation(node, value, substitutions)
            elif field.name != "span":
                changes[field.name] = rw(value)
        return replace(node, **changes)

    def validate_template(self, node):
        params = node.type_params
        if not 1 <= len(params) <= 4 or len(set(params)) != len(params):
            self.fail(node, "Native generic functions require 1..4 distinct type parameters")
        if any(p in self.reserved or p in self.user_names for p in params):
            self.fail(node, "Generic type parameters cannot shadow existing types or symbols")
        if node.return_type is None or any(p.type_annotation is None for p in node.params):
            self.fail(node, "Generic functions require explicit parameter and return types")
        def known_type(origin, typ, *, allow_ref=False):
            if typ.startswith("&"):
                if not allow_ref:
                    self.fail(origin, "References are allowed only as native parameters")
                target = typ[5:] if typ.startswith("&mut ") else typ[1:]
                return known_type(origin, target)
            if typ.startswith("["):
                item, count = typ[1:-1].split(";")
                if not 1 <= int(count) <= 1024 or item not in set(params) | {"i64", "u8", "bool", "i16", "u16", "i32", "u32"}:
                    self.fail(origin, "Invalid generic fixed array annotation")
                return
            if typ not in set(params) | self.types:
                self.fail(origin, f"Unknown native type {typ!r}")
        known_type(node, node.return_type)
        for p in node.params:
            known_type(p, p.type_annotation, allow_ref=True)
            if p.default is not None or p.is_rest:
                self.fail(p, "Native generics do not support default or variadic parameters")
        if self.contains_nested_template(node.body):
            self.fail(node, "Nested generic declarations are not supported")

    def contains_nested_template(self, node):
        if isinstance(node, list) or isinstance(node, tuple):
            return any(self.contains_nested_template(x) for x in node)
        if isinstance(node, a.FnStmt):
            return True
        if not isinstance(node, (a.Node, a.Param, a.ContractClause, a.NativeField)):
            return False
        return any(self.contains_nested_template(getattr(node, f.name)) for f in fields(node) if f.name != "span")

    def run(self):
        phase = 0
        main = []
        # Definitions and instantiation order preserve the original no-forward-call rule.
        for stmt in self.program.statements:
            if isinstance(stmt, (a.StructStmt, a.EnumStmt, a.FnStmt)):
                if stmt.name in self.declared or stmt.name in self.reserved:
                    self.fail(stmt, "Duplicate or reserved native declaration")
                if isinstance(stmt, (a.StructStmt, a.EnumStmt)):
                    if phase != 0:
                        self.fail(stmt, "Native type declarations must precede functions and statements")
                    self.types.add(stmt.name)
                    self.output.append(stmt)
                else:
                    if phase == 2:
                        self.fail(stmt, "Native functions must precede executable statements")
                    phase = 1
                    visible_templates = frozenset(self.templates)
                    functions = frozenset(self.declared & self.function_names - self.generic_names)
                    if stmt.type_params:
                        self.validate_template(stmt)
                        self.templates[stmt.name] = (stmt, visible_templates, functions)
                    else:
                        self.output.append(self.rewrite(stmt, {}, visible_templates, frozenset(self.function_names - self.generic_names)))
                self.declared.add(stmt.name)
            else:
                phase = 2
                main.append(self.rewrite(stmt, {}, frozenset(self.templates),
                                         frozenset(self.declared & self.function_names - self.generic_names)))
        return a.Program([*self.output, *main])


def specialize_program(program, sources, reserved):
    # Unchanged path for ordinary native programs.
    if not any(isinstance(s, a.FnStmt) and s.type_params for s in program.statements):
        return program
    return _Specializer(program, sources, reserved).run()

"""Bounded ahead-of-time native function and value-data specialization.

Generic templates are syntax, not runtime values. Every concrete instance is
rechecked by the ordinary native emitter (including borrowing and contracts).
"""
from __future__ import annotations

from dataclasses import fields, replace

from . import ast_nodes as a
from .errors import RivetError
from .native_type_syntax import split_application


_SIGNED = frozenset({"i16", "i32", "i64"})
_UNSIGNED = frozenset({"u8", "u16", "u32"})
_INTEGER = _SIGNED | _UNSIGNED
_NUMBER = _INTEGER | {"f64"}
TYPE_BOUNDS = {
    "Signed": _SIGNED,
    "Unsigned": _UNSIGNED,
    "Integer": _INTEGER,
    "Number": _NUMBER,
    "Scalar": _NUMBER | {"bool"},
}


class NativeGenericError(RivetError):
    kind = "NativeGenericError"


class _Specializer:
    def __init__(self, program, sources, reserved):
        self.program = program
        self.sources = sources
        self.reserved = reserved
        self.types = {"i64", "u8", "bool", "f64", "bytes", "str", "FileStatus", "HandleStatus", "FilePositionStatus", "FileHandle", "SocketHandle", "SocketStatus", "ListenerHandle", "ListenerStatus", "AtomicI64", "ChannelI64", "ChannelStatus", "NetStatus", "ResolveStatus", "EnvStatus", "RandomStatus", "Utf8Status", "IntParseStatus", "ProcessStatus", "ProcessHandle", "ProcessState", "PathStatus", "DirStatus", "i16", "u16", "i32", "u32"}
        self.templates = {}
        self.declared = set()
        self.instances = {}
        self.instantiating = set()
        self.output = []
        self.type_output = []
        self.data_templates = {}
        self.data_instances = {}
        self.data_instantiating = set()
        self.nodes = 0
        self.traits = {}
        self.impls = {}
        self.generic_names = {
            s.name for s in program.statements if isinstance(s, a.FnStmt) and s.type_params
        }
        self.data_names = {s.name for s in program.statements if isinstance(s, (a.StructStmt,a.EnumStmt)) and s.type_params}
        self.function_names = {s.name for s in program.statements if isinstance(s, a.FnStmt)}
        self.user_names = {
            s.name for s in program.statements if isinstance(s, (a.FnStmt, a.EnumStmt, a.StructStmt))
        }
        self.collect_traits()

    def fail(self, node, message):
        raise NativeGenericError(message, span=node.span,
                                 source=self.sources.get(node.span.filename),
                                 hint="See docs/native-generics.md.")

    def collect_traits(self):
        """Register signatures and exact ordinary-function implementations.

        This is compile-time metadata only; ordinary native checking is still
        applied to every implementation body and every resolved call.
        """
        concrete = self.types | {s.name for s in self.program.statements
            if isinstance(s, (a.StructStmt, a.EnumStmt)) and not s.type_params}
        functions = {s.name:s for s in self.program.statements if isinstance(s,a.FnStmt)}
        scalars = TYPE_BOUNDS["Scalar"]
        for stmt in self.program.statements:
            if not isinstance(stmt, a.TraitStmt):
                continue
            if (stmt.name in self.traits or stmt.name in self.reserved or stmt.name in
                    self.user_names or stmt.name in TYPE_BOUNDS or stmt.name == "Self"):
                self.fail(stmt, f"Duplicate or reserved trait name {stmt.name!r}")
            if len(self.traits)>=32 or not 1<=len(stmt.methods)<=8:
                self.fail(stmt,"Native traits require 1..8 methods and at most 32 traits")
            methods = {}
            for method in stmt.methods:
                if method.name in methods:
                    self.fail(method, f"Duplicate trait method {method.name!r}")
                names = [p.name for p in method.params]
                types = [p.type_annotation for p in method.params]
                if len(set(names)) != len(names):
                    self.fail(method,"Duplicate trait parameter")
                receivers = {"Self", "&Self", "&mut Self"}
                if (not 1<=len(types)<=16 or not any(t in receivers for t in types)
                        or any(t not in scalars | receivers for t in types)
                        or method.return_type not in scalars | {"Self"}):
                    self.fail(method, "Trait signatures require a Self parameter, scalar/Self types and a value return")
                methods[method.name] = method
            self.traits[stmt.name] = methods
        for stmt in self.program.statements:
            if not isinstance(stmt, a.ImplStmt):
                continue
            key=(stmt.trait,stmt.target)
            if stmt.trait not in self.traits:
                self.fail(stmt,f"Unknown native trait {stmt.trait!r}")
            if stmt.target not in concrete or stmt.target == "Self":
                self.fail(stmt,"Trait implementations require a concrete named native type")
            if key in self.impls or len(self.impls)>=128:
                self.fail(stmt,"Duplicate trait implementation or 128-implementation limit")
            methods=self.traits[stmt.trait]
            bindings=dict(stmt.bindings)
            if len(bindings)!=len(stmt.bindings) or set(bindings)!=set(methods):
                self.fail(stmt,"Trait implementation must bind every method exactly once")
            for name, function in bindings.items():
                method = methods[name]
                fn = functions.get(function)
                def concrete_type(value):
                    return {"Self":stmt.target,"&Self":"&"+stmt.target,
                            "&mut Self":"&mut "+stmt.target}.get(value,value)
                if (fn is None or fn.type_params or fn.foreign_symbol or fn.return_from
                        or any(p.default is not None or p.is_rest for p in fn.params)
                        or [p.type_annotation for p in fn.params] !=
                           [concrete_type(p.type_annotation) for p in method.params]
                        or fn.return_type != concrete_type(method.return_type)):
                    self.fail(stmt, f"Trait method {name!r} implementation {function!r} has an incompatible signature")
            self.impls[key] = bindings

    def satisfies_bound(self, bound, actual):
        return (actual in TYPE_BOUNDS[bound] if bound in TYPE_BOUNDS
                else (bound, actual) in self.impls)

    def dispatch_trait(self, node, trait, method, args, substitutions, rewrite):
        if method not in self.traits[trait]:
            self.fail(node, f"Unknown trait method {trait}.{method}")
        if len(args)!=1:
            self.fail(node,"Static trait dispatch requires exactly one concrete type argument")
        actual=self.type_argument(args[0], substitutions)
        bindings=self.impls.get((trait,actual))
        if bindings is None:
            self.fail(node, f"Type {actual!r} does not satisfy trait {trait}")
        return replace(node,callee=a.IdentExpr(bindings[method],node.callee.span),args=rewrite(node.args))

    def validate_bounds(self, template):
        for param, bound in template.type_bounds:
            if param not in template.type_params or bound not in TYPE_BOUNDS and bound not in self.traits:
                self.fail(template, f"Unknown native generic bound {bound!r}; expected a declared trait or Signed, Unsigned, Integer, Number, Scalar")

    def check_bounds(self, node, template, args):
        substitutions = dict(zip(template.type_params, args))
        for param, bound in template.type_bounds:
            actual = substitutions[param]
            if not self.satisfies_bound(bound,actual):
                self.fail(node, f"Type {actual!r} does not satisfy bound {param}: {bound} in {template.name}")

    def validate_type(self, node, typ, params, *, allow_ref=False):
        if typ.startswith("&"):
            if not allow_ref:
                self.fail(node, "References are allowed only as native parameters")
            target=typ[5:] if typ.startswith("&mut ") else typ[1:]
            applied=split_application(target)
            if applied and applied[0]=="Slice":
                args=applied[1]
                if len(args)!=1 or args[0].startswith(("[","&","Vec[","Slice[")) or args[0]=="bytes":
                    self.fail(node,"Slice requires one copyable named type")
                return self.validate_type(node,args[0],params)
            return self.validate_type(node,target,params)
        if typ.startswith("["):
            item,count=typ[1:-1].split(";")
            if not 1<=int(count)<=1024 or item not in set(params)|{"i64","u8","bool","f64","i16","u16","i32","u32"}:
                self.fail(node,"Invalid generic fixed array annotation")
            return
        applied=split_application(typ)
        if applied:
            name,args=applied
            if name == "Vec":
                if len(args) != 1 or args[0].startswith(("[", "&")):
                    self.fail(node, "Vec requires one named or owned vector element type")
                self.validate_type(node,args[0],params)
                return
            template=self.data_templates.get(name)
            if template is None:
                self.fail(node, f"Unknown or recursive generic data type {name!r}")
            if len(args)!=len(template.type_params):
                self.fail(node,f"{name} expects {len(template.type_params)} type arguments")
            for param, bound in template.type_bounds:
                actual = args[template.type_params.index(param)]
                if actual not in params and not self.satisfies_bound(bound,actual):
                    self.fail(node, f"Type {actual!r} does not satisfy bound {param}: {bound} in {template.name}")
            for arg in args:
                self.validate_type(node,arg,params)
                if arg.startswith(("[","&")):
                    self.fail(node,"Generic data type arguments require named types")
            return
        if typ not in set(params)|self.types:
            self.fail(node,f"Unknown native type {typ!r}")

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
        if value in substitutions:
            return substitutions[value]
        if value in self.types:
            return value
        applied=split_application(value)
        if applied:
            name,args=applied
            args=[self.annotation(node,arg,substitutions) for arg in args]
            if name in ("Vec","Slice"):
                return name+"["+",".join(args)+"]"
            return self.data_instance(node,name,args)
        if value in self.data_names:
            self.fail(node,"Generic data types require explicit type arguments")
        return value

    def type_argument(self, node, substitutions, depth=0):
        if depth>=24:
            self.fail(node,"Native type nesting limit exceeded")
        if isinstance(node,(a.IndexExpr,a.TypeApplyExpr)):
            target=node.target
            if not isinstance(target,a.IdentExpr) or target.name not in self.data_names:
                self.fail(node,"Native type arguments require concrete named types")
            items=[node.index] if isinstance(node,a.IndexExpr) else node.arguments
            return self.data_instance(node,target.name,[self.type_argument(arg,substitutions,depth+1) for arg in items])
        if not isinstance(node, a.IdentExpr):
            self.fail(node, "Native generic arguments must be concrete named types")
        value = substitutions.get(node.name, node.name)
        if value not in self.types:
            self.fail(node, f"Unknown native generic type {value!r}")
        return value

    def data_instance(self,node,name,args):
        template=self.data_templates.get(name)
        if template is None:
            self.fail(node,f"Unknown or forward generic data type {name!r}")
        if len(args)!=len(template.type_params):
            self.fail(node,f"{name} expects {len(template.type_params)} type arguments")
        self.check_bounds(node, template, args)
        if any(arg not in self.types for arg in args):
            self.fail(node,"Generic data type arguments require named types")
        key=(name,tuple(args))
        if key in self.data_instantiating:
            self.fail(node,"Recursive generic data layout is not supported")
        if key in self.data_instances:
            return self.data_instances[key]
        if len(self.data_instances)+len(self.data_instantiating)>=128 or len(self.data_instantiating)>=24:
            self.fail(node,"Native data specialization limit exceeded")
        self.data_instantiating.add(key)
        symbol=name+"["+",".join(args)+"]"
        if len(symbol.encode("utf-8"))>4096:
            self.data_instantiating.remove(key)
            self.fail(node,"Concrete generic data type name exceeds 4 KiB")
        substitutions=dict(zip(template.type_params,args))
        try:
            if isinstance(template,a.StructStmt):
                fields=[replace(field,type_annotation=self.annotation(field,field.type_annotation,substitutions)) for field in template.native_fields]
                clone=replace(template,name=symbol,type_params=[],type_bounds=[],native_fields=fields)
            else:
                payloads=[self.annotation(template,payload,substitutions) for payload in template.payload_annotations]
                clone=replace(template,name=symbol,type_params=[],type_bounds=[],payload_annotations=payloads)
            self.data_instances[key]=symbol
            self.types.add(symbol)
            self.type_output.append(clone)
        finally:
            self.data_instantiating.remove(key)
        return symbol

    def validate_data_template(self,node):
        params=node.type_params
        self.validate_bounds(node)
        if not 1<=len(params)<=4 or len(set(params))!=len(params):
            self.fail(node,"Native generic data types require 1..4 distinct type parameters")
        if any(p in self.reserved or p in self.user_names or p in self.traits for p in params):
            self.fail(node,"Generic type parameters cannot shadow existing types or symbols")
        if isinstance(node,a.StructStmt):
            if node.methods or node.invariants or not 1<=len(node.native_fields)<=64:
                self.fail(node,"Native generic records require 1..64 fields without methods or invariants")
            names=[field.name for field in node.native_fields]
            if len(set(names))!=len(names):
                self.fail(node,"Duplicate field name")
            for field in node.native_fields:
                self.validate_type(field,field.type_annotation,params)
        else:
            if not 1<=len(node.variants)<=64 or len(set(node.variants))!=len(node.variants):
                self.fail(node,"Native generic enums require 1..64 distinct variants")
            for payload in node.payload_annotations:
                if payload is not None:
                    self.validate_type(node,payload,params)

    def instance(self, node, name, args, visible_templates):
        if name not in visible_templates:
            self.fail(node, f"Unknown, forward or recursive generic function {name!r}")
        template, visibility, functions = self.templates[name]
        if len(args) != len(template.type_params):
            self.fail(node, f"{name} expects {len(template.type_params)} type arguments")
        self.check_bounds(node, template, args)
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
            clone = replace(template, name=symbol, type_params=[], type_bounds=[])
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
                        if isinstance(arg, a.IdentExpr) and (arg.name in self.generic_names or arg.name in self.data_names or arg.name in self.traits or arg.name in substitutions):
                            self.fail(arg, f"Native pattern binding cannot shadow generic symbol {arg.name!r}")
        if isinstance(node, a.SplitLetStmt):
            for name in (node.left, node.right):
                if name in self.generic_names or name in self.data_names or name in self.traits or name in substitutions:
                    self.fail(node, f"Native split binding cannot shadow generic symbol {name!r}")
        if isinstance(node, (a.Param, a.LetStmt, a.ForStmt)):
            name = node.var_name if isinstance(node, a.ForStmt) else node.name
            if name in self.generic_names or name in self.data_names or name in self.traits or name in substitutions:
                self.fail(node, f"Native local cannot shadow generic symbol {name!r}")
        if isinstance(node, a.CallExpr):
            callee = node.callee
            if isinstance(callee, (a.IndexExpr, a.TypeApplyExpr)):
                target = callee.target
                if isinstance(target,a.GetAttrExpr) and isinstance(target.target,a.IdentExpr) and target.target.name in self.traits:
                    args=[callee.index] if isinstance(callee,a.IndexExpr) else callee.arguments
                    return self.dispatch_trait(node,target.target.name,target.name,args,substitutions,rw)
                if not isinstance(target, a.IdentExpr) or target.name not in self.generic_names|self.data_names:
                    self.fail(callee, "Native type application requires a declared generic function or data type")
                type_nodes = [callee.index] if isinstance(callee, a.IndexExpr) else callee.arguments
                args = [self.type_argument(arg, substitutions) for arg in type_nodes]
                symbol = (self.data_instance(callee,target.name,args) if target.name in self.data_names
                          else self.instance(callee, target.name, args, visible_templates))
                return replace(node, callee=a.IdentExpr(symbol, target.span), args=rw(node.args))
            if isinstance(callee, a.IdentExpr):
                if callee.name in self.generic_names or callee.name in self.data_names or callee.name in self.traits:
                    self.fail(callee, "Generic calls require explicit type arguments")
                if callee.name in self.function_names and callee.name not in visible_functions:
                    self.fail(callee, f"Unknown or forward native function {callee.name!r}")
        if isinstance(node,a.GetAttrExpr) and isinstance(node.target,(a.IndexExpr,a.TypeApplyExpr)):
            target=node.target.target
            if isinstance(target,a.IdentExpr) and target.name in self.data_names:
                items=[node.target.index] if isinstance(node.target,a.IndexExpr) else node.target.arguments
                symbol=self.data_instance(node,target.name,[self.type_argument(arg,substitutions) for arg in items])
                return replace(node,target=a.IdentExpr(symbol,target.span))
        if isinstance(node, a.TypeApplyExpr):
            self.fail(node, "Native type application must be immediately called or select a variant")
        if isinstance(node,a.IndexExpr) and isinstance(node.target,a.IdentExpr) and node.target.name in self.generic_names|self.data_names:
            self.fail(node,"Native type application must be immediately called or select a variant")
        if isinstance(node, a.GetAttrExpr) and isinstance(node.target, a.IdentExpr):
            if node.target.name in self.traits:
                self.fail(node,"Static trait methods require an explicit type argument and immediate call")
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
        self.validate_bounds(node)
        if not 1 <= len(params) <= 4 or len(set(params)) != len(params):
            self.fail(node, "Native generic functions require 1..4 distinct type parameters")
        if any(p in self.reserved or p in self.user_names or p in self.traits for p in params):
            self.fail(node, "Generic type parameters cannot shadow existing types or symbols")
        if node.return_type is None or any(p.type_annotation is None for p in node.params):
            self.fail(node, "Generic functions require explicit parameter and return types")
        # Concrete specializations recheck the source and every return path.
        borrow_return = node.return_type.startswith("&")
        slice_return = node.return_type.startswith(("&Slice[", "&mut Slice["))
        self.validate_type(node,node.return_type,params,allow_ref=borrow_return)
        if borrow_return:
            borrowed = [p for p in node.params if p.type_annotation.startswith("&")]
            if node.return_from is None:
                if not slice_return:
                    self.fail(node,"Borrowed reference return requires explicit 'from input'")
                if len(borrowed) != 1 or not borrowed[0].type_annotation.startswith(("&Slice[", "&mut Slice[")):
                    self.fail(node, "Ambiguous borrowed slice return requires explicit 'from input'")
                source = borrowed[0]
            else:
                source = next((p for p in borrowed if p.name == node.return_from), None)
                if source is None:
                    self.fail(node, "Borrowed return 'from' must name a borrowed input parameter")
            if node.return_type.startswith("&mut ") and not source.type_annotation.startswith("&mut "):
                self.fail(node, "Borrowed return cannot increase mutability")
        elif node.return_from is not None:
            self.fail(node, "Only borrowed returns may specify 'from input'")
        for p in node.params:
            self.validate_type(p,p.type_annotation,params,allow_ref=True)
            if p.default is not None or p.is_rest:
                self.fail(p,"Native generics do not support default or variadic parameters")
        if self.contains_nested_template(node.body):
            self.fail(node, "Nested generic declarations are not supported")

    def contains_nested_template(self, node):
        if isinstance(node, list) or isinstance(node, tuple):
            return any(self.contains_nested_template(x) for x in node)
        if isinstance(node, (a.FnStmt,a.TraitStmt,a.ImplStmt)):
            return True
        if not isinstance(node, (a.Node, a.Param, a.ContractClause, a.NativeField)):
            return False
        return any(self.contains_nested_template(getattr(node, f.name)) for f in fields(node) if f.name != "span")

    def run(self):
        phase = 0
        main = []
        # Definitions and instantiation order preserve the original no-forward-call rule.
        for stmt in self.program.statements:
            if isinstance(stmt,(a.TraitStmt,a.ImplStmt)):
                if phase==2:
                    self.fail(stmt,"Traits and implementations must precede executable statements")
                continue
            if isinstance(stmt, (a.StructStmt, a.EnumStmt, a.FnStmt)):
                if stmt.name in self.declared or stmt.name in self.reserved:
                    self.fail(stmt, "Duplicate or reserved native declaration")
                if isinstance(stmt, (a.StructStmt, a.EnumStmt)):
                    if phase != 0:
                        self.fail(stmt, "Native type declarations must precede functions and statements")
                    if stmt.type_params:
                        self.validate_data_template(stmt)
                        self.data_templates[stmt.name]=stmt
                    else:
                        if isinstance(stmt,a.StructStmt):
                            stmt=replace(stmt,native_fields=[replace(field,type_annotation=self.annotation(field,field.type_annotation,{})) for field in stmt.native_fields])
                        else:
                            stmt=replace(stmt,payload_annotations=[self.annotation(stmt,payload,{}) for payload in stmt.payload_annotations])
                        self.types.add(stmt.name)
                        self.type_output.append(stmt)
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
        return a.Program([*self.type_output,*self.output,*main])


def specialize_program(program, sources, reserved):
    # Unchanged path for ordinary native programs.
    if not any(isinstance(s,(a.TraitStmt,a.ImplStmt)) or
               (isinstance(s,(a.FnStmt,a.StructStmt,a.EnumStmt)) and s.type_params) for s in program.statements):
        return program
    return _Specializer(program, sources, reserved).run()

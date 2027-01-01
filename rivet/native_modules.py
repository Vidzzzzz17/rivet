"""Bounded project-local native module linker.

No evaluation occurs while loading modules. Only declarations are linked.
Module identities are canonical local paths, with separate symbol namespaces.
"""
from __future__ import annotations

from dataclasses import fields, replace
from pathlib import Path, PureWindowsPath

from . import ast_nodes as a
from .errors import RivetError
from .lexer import Lexer
from .parser import Parser
from .native_type_syntax import split_application
from .native_generics import TYPE_BOUNDS


class NativeModuleError(RivetError):
    kind = "NativeModuleError"


class _Linker:
    def __init__(self, root, reserved):
        self.root = Path(root).resolve()
        self.reserved = reserved
        self.sources = {}
        self.loaded = {}
        self.visiting = set()
        self.records = []
        self.functions = []
        self.traits = []
        self.impls = []
        self.trait_symbols = set()
        self.serial = 0
        self.bytes_loaded = 0

    def fail(self, node, text):
        raise NativeModuleError(text, span=node.span, source=self.sources.get(node.span.filename))

    def locate(self, importer, node):
        raw = node.module
        if (not raw or "\\" in raw or ":" in raw or "\x00" in raw
                or Path(raw).is_absolute() or PureWindowsPath(raw).drive
                or Path(raw).suffix.lower() != ".rvt"):
            self.fail(node, "Native imports require a relative .rvt path using forward slashes")
        try:
            path = (importer.parent / raw).resolve(strict=True)
            path.relative_to(self.root)
            if not path.is_file():
                self.fail(node, "Native import must name a regular source file")
        except (OSError, ValueError, RuntimeError):
            self.fail(node, f"Native import unavailable or outside project root: {raw!r}")
        return path

    def read(self, path, node):
        try:
            with path.open("rb") as file:
                data = file.read(1024 * 1024 + 1)
            self.bytes_loaded += len(data)
            if len(data) > 1024 * 1024 or self.bytes_loaded > 8 * 1024 * 1024:
                self.fail(node, "Native module source size limit exceeded")
            return data.decode("utf-8")
        except (OSError, UnicodeError) as exc:
            self.fail(node, f"Cannot read native module {path.name!r}: {exc}")

    def load(self, path, node):
        if path in self.visiting:
            self.fail(node, f"Native import cycle at {path.name!r}")
        if path in self.loaded:
            return self.loaded[path]
        if len(self.loaded) + len(self.visiting) >= 64:
            self.fail(node, "Native project exceeds 64 source files")
        source = self.read(path, node)
        filename = str(path)
        self.sources[filename] = source
        program = Parser(Lexer(source, filename).tokenize(), source, filename,
                         native_types=True).parse()
        exports, _ = self.process(path, program, is_entry=False)
        return exports

    def process(self, path, program, *, is_entry):
        self.visiting.add(path)
        imports, records, funcs, traits, impls, statements = [], [], [], [], [], []
        phase = 0
        for stmt in program.statements:
            if isinstance(stmt, (a.ImportStmt, a.FromImportStmt)):
                if phase:
                    self.fail(stmt, "Native imports must precede declarations and statements")
                imports.append(stmt)
            elif isinstance(stmt, (a.TraitStmt, a.ImplStmt)):
                if phase > 2:
                    self.fail(stmt, "Native traits and implementations must precede executable statements")
                # Trait declarations do not force the type/function phase,
                # but imports must precede them like any declaration.
                phase = max(phase, 1)
                (traits if isinstance(stmt,a.TraitStmt) else impls).append(stmt)
            elif isinstance(stmt, (a.StructStmt, a.EnumStmt)):
                if phase > 1:
                    self.fail(stmt, "Native type declarations must precede functions and statements")
                phase = 1
                records.append(stmt)
            elif isinstance(stmt, a.FnStmt):
                if phase > 2:
                    self.fail(stmt, "Native functions must precede statements")
                phase = 2
                funcs.append(stmt)
            else:
                if not is_entry:
                    self.fail(stmt, "Imported native modules may contain declarations only")
                phase = 3
                statements.append(stmt)

        self.serial += 1
        prefix = f"@module{self.serial}."
        exports = {}
        for decl in [*records, *funcs, *traits]:
            if decl.name in exports or decl.name in self.reserved:
                self.fail(decl, f"Duplicate or reserved native symbol {decl.name!r}")
            if isinstance(decl,a.TraitStmt) and decl.name in set(TYPE_BOUNDS)|{"Self"}:
                self.fail(decl, f"Reserved trait name {decl.name!r}")
            exports[decl.name] = decl.name if is_entry else prefix + decl.name
            if isinstance(decl,a.TraitStmt):
                self.trait_symbols.add(exports[decl.name])

        symbols = dict(exports)
        namespaces = {}
        for stmt in imports:
            location = self.locate(path, stmt)
            imported = self.load(location, stmt)
            if isinstance(stmt, a.ImportStmt):
                alias = stmt.alias or location.stem
                if not alias.isidentifier() or alias in symbols or alias in namespaces or alias in self.reserved:
                    self.fail(stmt, f"Invalid or duplicate native module alias {alias!r}")
                namespaces[alias] = imported
            else:
                for original, alias in stmt.names:
                    name = alias or original
                    if original not in imported:
                        self.fail(stmt, f"Module {location.name!r} has no export {original!r}")
                    if name in symbols or name in namespaces or name in self.reserved:
                        self.fail(stmt, f"Duplicate or reserved imported symbol {name!r}")
                    if imported[original] in self.trait_symbols and name in set(TYPE_BOUNDS)|{"Self"}:
                        self.fail(stmt,f"Imported trait alias shadows reserved type family {name!r}")
                    symbols[name] = imported[original]

        def qualified(node, alias, name):
            if alias not in namespaces or name not in namespaces[alias]:
                self.fail(node, f"Unknown native module symbol {alias}.{name}")
            return namespaces[alias][name]

        def annotation(node, typ):
            if typ is None:
                return None
            if typ.startswith("&mut "):
                return "&mut " + annotation(node, typ[5:])
            if typ.startswith("&"):
                return "&" + annotation(node, typ[1:])
            if typ.startswith("["):
                return typ  # scalar element type; emitter validates length/type
            applied=split_application(typ)
            if applied:
                name,args=applied
                return annotation(node,name)+"["+",".join(annotation(node,arg) for arg in args)+"]"
            if "." in typ:
                alias, name = typ.split(".", 1)
                return qualified(node, alias, name)
            return symbols.get(typ, typ)

        def rewrite(node):
            if isinstance(node, list):
                return [rewrite(x) for x in node]
            if isinstance(node, tuple):
                return tuple(rewrite(x) for x in node)
            if not isinstance(node, (a.Node, a.Param, a.ContractClause, a.NativeField)):
                return node
            if isinstance(node,a.TraitStmt):
                # Trait method argument names are signature-local, and Self
                # is a contextual placeholder rather than a module symbol.
                return replace(node,name=exports[node.name])
            if isinstance(node,a.ImplStmt):
                return replace(node,trait=annotation(node,node.trait),
                               target=annotation(node,node.target),
                               bindings=[(method,annotation(node,fn)) for method,fn in node.bindings])
            if isinstance(node, a.MatchStmt):
                for pattern, _ in node.arms:
                    if isinstance(pattern, a.CallExpr):
                        for arg in pattern.args:
                            if isinstance(arg, a.IdentExpr) and (arg.name in symbols or arg.name in namespaces):
                                self.fail(arg, f"Native pattern binding cannot shadow module symbol {arg.name!r}")
            if isinstance(node, (a.FnStmt,a.StructStmt,a.EnumStmt)):
                for param in node.type_params:
                    if param in symbols or param in namespaces or param in self.reserved:
                        self.fail(node, f"Generic type parameter shadows module symbol {param!r}")
            if isinstance(node, a.SplitLetStmt):
                for name in (node.left, node.right):
                    if name in symbols or name in namespaces:
                        self.fail(node, f"Native split binding cannot shadow module symbol {name!r}")
            if isinstance(node, (a.Param, a.LetStmt, a.ForStmt)):
                name = node.var_name if isinstance(node, a.ForStmt) else node.name
                if name in symbols or name in namespaces:
                    self.fail(node, f"Native local cannot shadow module symbol {name!r}")
            if isinstance(node, (a.IndexExpr,a.TypeApplyExpr)):
                # Resolve only declared module symbols, never a local index.
                def wrapped(value):
                    if isinstance(value,a.IdentExpr) and value.name in symbols:
                        return replace(value,name=symbols[value.name])
                    return rewrite(value)
                target=wrapped(node.target)
                if isinstance(node,a.IndexExpr):
                    return replace(node,target=target,index=wrapped(node.index))
                return replace(node,target=target,arguments=[wrapped(x) for x in node.arguments])
            if isinstance(node, a.GetAttrExpr) and isinstance(node.target, a.IdentExpr):
                if node.target.name in namespaces:
                    return a.IdentExpr(qualified(node, node.target.name, node.name), node.span)
                if node.target.name in symbols:
                    return replace(node, target=replace(node.target, name=symbols[node.target.name]))
            if isinstance(node, a.CallExpr):
                callee = node.callee
                if isinstance(callee, (a.IndexExpr, a.TypeApplyExpr)):
                    target = callee.target
                    if isinstance(target, a.IdentExpr) and target.name in symbols:
                        target = replace(target, name=symbols[target.name])
                    else:
                        target = rewrite(target)
                    def generic_argument(arg):
                        if isinstance(arg, a.IdentExpr) and arg.name in symbols:
                            return replace(arg, name=symbols[arg.name])
                        return rewrite(arg)
                    if isinstance(callee, a.IndexExpr):
                        callee = replace(callee, target=target, index=generic_argument(callee.index))
                    else:
                        callee = replace(callee, target=target, arguments=[generic_argument(arg) for arg in callee.arguments])
                elif isinstance(callee, a.IdentExpr) and callee.name in symbols:
                    callee = replace(callee, name=symbols[callee.name])
                elif (isinstance(callee, a.GetAttrExpr) and isinstance(callee.target, a.IdentExpr)
                      and callee.target.name in namespaces):
                    callee = a.IdentExpr(qualified(callee, callee.target.name, callee.name), callee.span)
                else:
                    callee = rewrite(callee)
                callback_positions = {"parallel_pair": (4, (0, 2)), "atomic_pair": (5, (1, 3)),
                                      "parallel_map": (3, (1,)), "tcp_serve": (7, (2,))}
                callback = callback_positions.get(callee.name) if isinstance(callee, a.IdentExpr) else None
                if callback and len(node.args) == callback[0]:
                    operands = []
                    for index, arg in enumerate(node.args):
                        if index in callback[1] and isinstance(arg, a.IdentExpr) and arg.name in symbols:
                            operands.append(replace(arg, name=symbols[arg.name]))
                        else:
                            operands.append(rewrite(arg))
                    return replace(node, callee=callee, args=operands)
                return replace(node, callee=callee, args=rewrite(node.args))
            changes = {}
            for field in fields(node):
                value = getattr(node, field.name)
                if field.name in ("type_annotation", "return_type"):
                    changes[field.name] = annotation(node, value)
                elif field.name == "type_bounds" and isinstance(node,(a.FnStmt,a.StructStmt,a.EnumStmt)):
                    changes[field.name] = [(param,bound if bound in TYPE_BOUNDS else annotation(node,bound))
                                           for param,bound in value]
                elif field.name == "payload_annotations" and isinstance(node, a.EnumStmt):
                    changes[field.name] = [annotation(node, typ) for typ in value]
                elif field.name == "name" and isinstance(node, (a.FnStmt, a.StructStmt, a.EnumStmt)):
                    changes[field.name] = exports.get(value, value)
                elif field.name != "span":
                    changes[field.name] = rewrite(value)
            return replace(node, **changes)

        self.traits.extend(rewrite(traits))
        self.impls.extend(rewrite(impls))
        self.records.extend(rewrite(records))
        self.functions.extend(rewrite(funcs))
        rewritten = rewrite(statements)
        self.loaded[path] = exports
        self.visiting.remove(path)
        return exports, rewritten


def link_project(program, source, filename, module_root, reserved):
    """Link explicitly authorized local declarations from a bounded project root."""
    linker = _Linker(module_root, reserved)
    linker.sources[filename] = source
    try:
        entry = Path(filename).resolve()
        entry.relative_to(linker.root)
        if not linker.root.is_dir():
            raise ValueError("invalid root")
    except (OSError, ValueError, RuntimeError) as exc:
        raise NativeModuleError("Native entry file must be inside the project root") from exc
    if len(source.encode("utf-8")) > 1024 * 1024:
        raise NativeModuleError("Native entry source exceeds 1 MiB")
    linker.bytes_loaded = len(source.encode("utf-8"))
    _, statements = linker.process(entry, program, is_entry=True)
    return a.Program([*linker.traits, *linker.records, *linker.functions, *linker.impls, *statements]), linker.sources

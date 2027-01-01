"""Recursive-descent parser for Rivet v1.0."""

from __future__ import annotations

from typing import List, Optional, Tuple

from .ast_nodes import (
    AssignStmt,
    BinaryExpr,
    BreakStmt,
    BorrowExpr,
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
    TypeApplyExpr,
    InterpStringExpr,
    LetStmt,
    SplitLetStmt,
    ListExpr,
    LiteralExpr,
    MapExpr,
    NativeField,
    EnumStmt,
    MatchStmt,
    Param,
    Program,
    ReturnStmt,
    SayStmt,
    SetAttrStmt,
    Stmt,
    StructStmt,
    TraitStmt, TraitMethod, ImplStmt,
    ThrowStmt,
    TryStmt,
    UnaryExpr,
    WhileStmt,
)
from .errors import ParseError, SourceSpan
from .tokens import Token, TokenType


_COMPARISON_OPS = {
    TokenType.EQUAL_EQUAL: "==",
    TokenType.BANG_EQUAL: "!=",
    TokenType.LESS: "<",
    TokenType.LESS_EQUAL: "<=",
    TokenType.GREATER: ">",
    TokenType.GREATER_EQUAL: ">=",
}

_ADDITIVE_OPS = {
    TokenType.PLUS: "+",
    TokenType.MINUS: "-",
}

_MULTIPLICATIVE_OPS = {
    TokenType.STAR: "*",
    TokenType.SLASH: "/",
    TokenType.PERCENT: "%",
}

_COMPOUND_ASSIGN_OPS = {
    TokenType.PLUS_EQUAL: "+",
    TokenType.MINUS_EQUAL: "-",
    TokenType.STAR_EQUAL: "*",
    TokenType.SLASH_EQUAL: "/",
    TokenType.PERCENT_EQUAL: "%",
}

_BLOCK_TERMINATORS = (
    TokenType.END,
    TokenType.ELIF,
    TokenType.ELSE,
    TokenType.CATCH,
    TokenType.FINALLY,
    TokenType.EOF,
)


class Parser:
    """Parse a token stream into a Rivet :class:`Program` AST."""

    def __init__(
        self,
        tokens: List[Token],
        source: str = "",
        filename: str = "<stdin>",
        *,
        native_types: bool = False,
    ) -> None:
        self.tokens = tokens
        self.source = source
        self.source_lines = source.splitlines()
        self.filename = filename
        self.pos = 0
        self.native_types = native_types

    def parse(self) -> Program:
        statements: List[Stmt] = []
        self._skip_separators()
        while not self._at_end():
            statements.append(self._parse_statement())
            self._skip_separators()
        return Program(statements)

    # ------------------------------------------------------------------
    # Token navigation helpers
    # ------------------------------------------------------------------

    def _peek(self, offset: int = 0) -> Token:
        idx = self.pos + offset
        if idx < len(self.tokens):
            return self.tokens[idx]
        return self.tokens[-1]

    def _prev(self) -> Token:
        return self.tokens[max(0, self.pos - 1)]

    def _at_end(self) -> bool:
        return self._peek().type == TokenType.EOF

    def _advance(self) -> Token:
        tok = self._peek()
        if tok.type != TokenType.EOF:
            self.pos += 1
        return tok

    def _check(self, tok_type: TokenType) -> bool:
        return self._peek().type == tok_type

    def _match(self, *types: TokenType) -> Optional[Token]:
        if self._peek().type in types:
            return self._advance()
        return None

    def _expect(self, tok_type: TokenType, message: str, hint: Optional[str] = None) -> Token:
        if self._check(tok_type):
            return self._advance()
        tok = self._peek()
        raise ParseError(message, span=tok.span, source=self.source, hint=hint)

    def _skip_newlines(self) -> None:
        while self._match(TokenType.NEWLINE):
            pass

    def _skip_separators(self) -> None:
        while self._match(TokenType.NEWLINE, TokenType.SEMICOLON):
            pass

    def _consume_stmt_end(self) -> None:
        if self._at_end() or self._peek().type in _BLOCK_TERMINATORS:
            return
        if self._match(TokenType.NEWLINE, TokenType.SEMICOLON):
            self._skip_separators()
            return
        tok = self._peek()
        raise ParseError(
            f"Expected newline or end of statement, got {tok.lexeme!r}",
            span=tok.span,
            source=self.source,
        )

    def _slice_source(self, start_span: SourceSpan, end_span: SourceSpan) -> str:
        if not self.source_lines:
            return ""
        s_line = start_span.line - 1
        e_line = end_span.line - 1
        if s_line < 0 or e_line >= len(self.source_lines) or s_line > e_line:
            return ""
        if s_line == e_line:
            return self.source_lines[s_line][start_span.col - 1 : end_span.end_col - 1].strip()
        parts = [self.source_lines[s_line][start_span.col - 1 :]]
        for idx in range(s_line + 1, e_line):
            parts.append(self.source_lines[idx])
        parts.append(self.source_lines[e_line][: end_span.end_col - 1])
        return " ".join(p.strip() for p in parts).strip()

    # ------------------------------------------------------------------
    # Statements
    # ------------------------------------------------------------------

    def _parse_statement(self) -> Stmt:
        tok = self._peek()

        if self.native_types and tok.type == TokenType.IDENT:
            if tok.lexeme == "extern" and self._peek(1).type == TokenType.FN:
                return self._parse_native_extern()
            if tok.lexeme == "trait" and self._peek(1).type == TokenType.IDENT:
                return self._parse_native_trait()
            if tok.lexeme == "impl" and self._peek(1).type == TokenType.IDENT:
                return self._parse_native_impl()
            if tok.lexeme == "enum":
                return self._parse_native_enum()
            if tok.lexeme == "match":
                return self._parse_native_match()
        if tok.type == TokenType.LET:
            return self._parse_let()
        if tok.type == TokenType.SAY:
            return self._parse_say()
        if tok.type == TokenType.IF:
            return self._parse_if()
        if tok.type == TokenType.WHILE:
            return self._parse_while()
        if tok.type == TokenType.FOR:
            return self._parse_for()
        if tok.type == TokenType.FN and self._peek(1).type == TokenType.IDENT:
            return self._parse_fn_stmt()
        if tok.type == TokenType.STRUCT:
            return self._parse_struct()
        if tok.type == TokenType.TRY:
            return self._parse_try()
        if tok.type == TokenType.THROW:
            return self._parse_throw()
        if tok.type == TokenType.IMPORT:
            return self._parse_import()
        if tok.type == TokenType.FROM:
            return self._parse_from_import()
        if tok.type == TokenType.RETURN:
            return self._parse_return()
        if tok.type == TokenType.BREAK:
            self._advance()
            self._consume_stmt_end()
            return BreakStmt(span=tok.span)
        if tok.type == TokenType.CONTINUE:
            self._advance()
            self._consume_stmt_end()
            return ContinueStmt(span=tok.span)
        if tok.type in (TokenType.REQUIRES, TokenType.ENSURES):
            raise ParseError(
                f"`{tok.lexeme}` contracts are only allowed at the top of a function body",
                span=tok.span,
                source=self.source,
                hint="Place `requires` and `ensures` immediately after `fn name(...)`.",
            )
        if tok.type == TokenType.INVARIANT:
            raise ParseError(
                "`invariant` clauses are only allowed inside a `struct` body",
                span=tok.span,
                source=self.source,
            )
        if tok.type in (
            TokenType.END,
            TokenType.ELIF,
            TokenType.ELSE,
            TokenType.CATCH,
            TokenType.FINALLY,
        ):
            raise ParseError(
                f"Unexpected `{tok.lexeme}` outside of a block",
                span=tok.span,
                source=self.source,
            )

        return self._parse_expr_or_assign()

    def _context(self, word):
        return self._check(TokenType.IDENT) and self._peek().lexeme == word

    def _parse_native_trait(self):
        start = self._advance()
        name = self._expect(TokenType.IDENT, "Expected trait name")
        self._consume_stmt_end()
        methods = []
        while not self._at_end() and not self._check(TokenType.END):
            kw = self._expect(TokenType.FN, "Expected trait method signature")
            method = self._expect(TokenType.IDENT, "Expected trait method name")
            self._expect(TokenType.LPAREN, "Expected trait parameter list")
            params = []
            self._skip_newlines()
            if not self._check(TokenType.RPAREN):
                while True:
                    param = self._expect(TokenType.IDENT, "Expected trait parameter name")
                    self._expect(TokenType.COLON, "Trait parameter requires a type")
                    params.append(Param(name=param.lexeme, span=param.span, type_annotation=self._parse_native_type()))
                    if len(params)>16:
                        raise ParseError("Trait method exceeds 16 parameters", span=kw.span, source=self.source)
                    self._skip_newlines()
                    if not self._match(TokenType.COMMA):
                        break
                    self._skip_newlines()
                    if self._check(TokenType.RPAREN):
                        break
            self._expect(TokenType.RPAREN, "Expected ')' after trait parameters")
            self._expect(TokenType.COLON, "Trait method requires a return type")
            methods.append(TraitMethod(method.lexeme, params, self._parse_native_type(), kw.span))
            if len(methods)>8:
                raise ParseError("Trait exceeds eight methods", span=start.span, source=self.source)
            self._consume_stmt_end()
        self._expect(TokenType.END, "Expected end after trait")
        self._consume_stmt_end()
        return TraitStmt(name.lexeme, methods, start.span)

    def _parse_native_qualified_name(self, message):
        name = self._expect(TokenType.IDENT, message).lexeme
        if self._match(TokenType.DOT):
            name += "." + self._expect(TokenType.IDENT, "Expected qualified native symbol").lexeme
        return name

    def _parse_native_impl(self):
        start = self._advance()
        trait = self._parse_native_qualified_name("Expected implemented trait name")
        self._expect(TokenType.FOR, "Expected for after trait name")
        target = self._parse_native_qualified_name("Expected concrete implementation type")
        self._consume_stmt_end()
        bindings = []
        while not self._at_end() and not self._check(TokenType.END):
            method = self._expect(TokenType.IDENT, "Expected implemented method")
            self._expect(TokenType.EQUAL, "Expected '=' before native implementation function")
            function = self._parse_native_qualified_name("Expected native implementation function")
            bindings.append((method.lexeme, function))
            if len(bindings)>8:
                raise ParseError("Implementation exceeds eight methods", span=start.span, source=self.source)
            self._consume_stmt_end()
        self._expect(TokenType.END, "Expected end after trait implementation")
        self._consume_stmt_end()
        return ImplStmt(trait, target, bindings, start.span)

    def _parse_native_enum(self):
        kw = self._advance()
        name = self._expect(TokenType.IDENT, "Expected enum name")
        type_params, type_bounds = self._parse_native_type_params()
        self._consume_stmt_end()
        variants = []
        payloads = []
        while not self._at_end() and not self._check(TokenType.END):
            variants.append(self._expect(TokenType.IDENT, "Expected enum variant").lexeme)
            payload = None
            if self._match(TokenType.LPAREN):
                payload = self._parse_native_type()
                self._expect(TokenType.RPAREN, "Expected ')' after enum payload type")
            payloads.append(payload)
            self._consume_stmt_end()
        self._expect(TokenType.END, "Expected end after enum")
        self._consume_stmt_end()
        return EnumStmt(name.lexeme, variants, kw.span, payloads, type_params, type_bounds)

    def _parse_native_match(self):
        kw = self._advance()
        value = self._parse_expr()
        self._consume_stmt_end()
        arms = []
        while self._context("case"):
            self._advance()
            pattern = self._parse_expr()
            self._consume_stmt_end()
            body = []
            while not self._at_end() and not self._check(TokenType.END) and not self._context("case"):
                body.append(self._parse_statement())
                self._skip_separators()
            arms.append((pattern, body))
        self._expect(TokenType.END, "Expected case or end in native match")
        self._consume_stmt_end()
        return MatchStmt(value, arms, kw.span)

    def _parse_native_type_params(self) -> Tuple[List[str], List[Tuple[str, str]]]:
        params = []
        bounds = []
        if self.native_types and self._match(TokenType.LBRACKET):
            while True:
                name = self._expect(TokenType.IDENT, "Expected generic type parameter").lexeme
                params.append(name)
                if self._match(TokenType.COLON):
                    bound = self._parse_native_qualified_name("Expected native type bound")
                    bounds.append((name, bound))
                if len(params)>4:
                    raise ParseError("Native generics require at most four type parameters", span=self._prev().span, source=self.source)
                if not self._match(TokenType.COMMA):
                    break
            self._expect(TokenType.RBRACKET, "Expected ']' after generic parameters")
        return params, bounds

    def _parse_native_type(self, depth=0) -> str:
        """Read an explicit native-only value or call-scoped reference type."""
        if depth>=24:
            raise ParseError("Native type nesting limit exceeded", span=self._peek().span, source=self.source)
        if self._match(TokenType.AMPERSAND):
            mutable = self._check(TokenType.IDENT) and self._peek().lexeme == "mut"
            if mutable:
                self._advance()
            if self._check(TokenType.AMPERSAND):
                raise ParseError("Nested reference types are not supported", span=self._peek().span, source=self.source)
            return ("&mut " if mutable else "&") + self._parse_native_type(depth+1)
        if self._match(TokenType.LBRACKET):
            item = self._expect(TokenType.IDENT, "Expected native array element type")
            self._expect(TokenType.SEMICOLON, "Expected ';' before array length")
            size = self._expect(TokenType.INT, "Expected constant array length")
            self._expect(TokenType.RBRACKET, "Expected ']' after native array type")
            return f"[{item.lexeme};{size.literal}]"
        name = self._expect(TokenType.IDENT, "Expected native type name").lexeme
        if self._match(TokenType.DOT):
            name += "." + self._expect(TokenType.IDENT, "Expected qualified native type name").lexeme
        if self._match(TokenType.LBRACKET):
            args=[]
            while True:
                args.append(self._parse_native_type(depth+1))
                if len(args)>4:
                    raise ParseError("Native generic types require at most four arguments", span=self._prev().span, source=self.source)
                if not self._match(TokenType.COMMA):
                    break
            self._expect(TokenType.RBRACKET, "Expected ']' after generic type arguments")
            name += "[" + ",".join(args) + "]"
        return name

    def _parse_let(self) -> Stmt:
        kw = self._advance()
        name_tok = self._expect(
            TokenType.IDENT,
            "Expected variable name after `let`",
            hint="Example: let count = 0",
        )
        if self.native_types and self._match(TokenType.COMMA):
            right = self._expect(TokenType.IDENT, "Expected second split binding name")
            self._expect(TokenType.EQUAL, "Expected '=' after split binding names")
            value = self._parse_expr()
            self._consume_stmt_end()
            return SplitLetStmt(left=name_tok.lexeme, right=right.lexeme, value=value, span=kw.span)
        annotation = self._parse_native_type() if self.native_types and self._match(TokenType.COLON) else None
        self._expect(
            TokenType.EQUAL,
            f"Expected `=` after `let {name_tok.lexeme}`",
            hint=f"Example: let {name_tok.lexeme} = value",
        )
        value = self._parse_expr()
        self._consume_stmt_end()
        return LetStmt(name=name_tok.lexeme, value=value, span=kw.span, type_annotation=annotation)

    def _parse_say(self) -> SayStmt:
        kw = self._advance()
        value = self._parse_expr()
        self._consume_stmt_end()
        return SayStmt(value=value, span=kw.span)

    def _parse_throw(self) -> ThrowStmt:
        kw = self._advance()
        value = self._parse_expr()
        self._consume_stmt_end()
        return ThrowStmt(value=value, span=kw.span)

    def _parse_import(self) -> ImportStmt:
        kw = self._advance()  # 'import'
        if self._check(TokenType.STRING):
            mod_tok = self._advance()
            mod_name = str(mod_tok.literal)
        elif self._check(TokenType.IDENT):
            mod_tok = self._advance()
            mod_name = mod_tok.lexeme
        else:
            raise ParseError(
                "Expected module name or path string after `import`",
                span=self._peek().span,
                source=self.source,
                hint='Example: import "math" or import "utils.rvt" as utils',
            )

        alias: Optional[str] = None
        if self._match(TokenType.AS):
            alias_tok = self._expect(TokenType.IDENT, "Expected alias name after `as`")
            alias = alias_tok.lexeme
        self._consume_stmt_end()
        return ImportStmt(module=mod_name, alias=alias, span=kw.span)

    def _parse_from_import(self) -> FromImportStmt:
        kw = self._advance()  # 'from'
        if self._check(TokenType.STRING):
            mod_tok = self._advance()
            mod_name = str(mod_tok.literal)
        elif self._check(TokenType.IDENT):
            mod_tok = self._advance()
            mod_name = mod_tok.lexeme
        else:
            raise ParseError(
                "Expected module name or path string after `from`",
                span=self._peek().span,
                source=self.source,
                hint='Example: from "math" import sin, cos',
            )
        self._expect(TokenType.IMPORT, "Expected `import` after module name in `from` statement")

        names: List[Tuple[str, Optional[str]]] = []
        while True:
            n_tok = self._expect(TokenType.IDENT, "Expected symbol name to import")
            alias: Optional[str] = None
            if self._match(TokenType.AS):
                a_tok = self._expect(TokenType.IDENT, "Expected alias name after `as`")
                alias = a_tok.lexeme
            names.append((n_tok.lexeme, alias))
            if not self._match(TokenType.COMMA):
                break
        self._consume_stmt_end()
        return FromImportStmt(module=mod_name, names=names, span=kw.span)

    def _parse_return(self) -> ReturnStmt:
        kw = self._advance()
        if self._peek().type in (
            TokenType.NEWLINE,
            TokenType.SEMICOLON,
            TokenType.END,
            TokenType.ELIF,
            TokenType.ELSE,
            TokenType.CATCH,
            TokenType.FINALLY,
            TokenType.EOF,
        ):
            self._consume_stmt_end()
            return ReturnStmt(value=None, span=kw.span)
        value = self._parse_expr()
        self._consume_stmt_end()
        return ReturnStmt(value=value, span=kw.span)

    def _parse_if(self) -> IfStmt:
        kw = self._advance()
        branches: List[Tuple[Expr, List[Stmt]]] = []

        cond = self._parse_expr()
        self._expect_block_start()
        body = self._parse_block_body()
        branches.append((cond, body))

        while self._match(TokenType.ELIF):
            elif_cond = self._parse_expr()
            self._expect_block_start()
            elif_body = self._parse_block_body()
            branches.append((elif_cond, elif_body))

        else_body: Optional[List[Stmt]] = None
        if self._match(TokenType.ELSE):
            self._expect_block_start()
            else_body = self._parse_block_body()

        self._expect(
            TokenType.END,
            "Expected `end` to close `if` block",
            hint="Every `if` block must be closed with `end`.",
        )
        self._consume_stmt_end()
        return IfStmt(branches=branches, else_body=else_body, span=kw.span)

    def _parse_while(self) -> WhileStmt:
        kw = self._advance()
        cond = self._parse_expr()
        self._expect_block_start()
        body = self._parse_block_body()
        self._expect(
            TokenType.END,
            "Expected `end` to close `while` block",
            hint="Every `while` block must be closed with `end`.",
        )
        self._consume_stmt_end()
        return WhileStmt(condition=cond, body=body, span=kw.span)

    def _parse_for(self) -> ForStmt:
        kw = self._advance()
        var_tok = self._expect(
            TokenType.IDENT,
            "Expected loop variable name after `for`",
            hint="Example: for i in 0..10",
        )
        self._expect(
            TokenType.IN,
            f"Expected `in` after `for {var_tok.lexeme}`",
            hint=f"Example: for {var_tok.lexeme} in items",
        )
        iterable = self._parse_expr()
        self._expect_block_start()
        body = self._parse_block_body()
        self._expect(
            TokenType.END,
            "Expected `end` to close `for` block",
            hint="Every `for` block must be closed with `end`.",
        )
        self._consume_stmt_end()
        return ForStmt(var_name=var_tok.lexeme, iterable=iterable, body=body, span=kw.span)

    def _parse_try(self) -> TryStmt:
        kw = self._advance()  # 'try'
        self._expect_block_start()
        body = self._parse_block_body()

        catch_var: Optional[str] = None
        catch_body: Optional[List[Stmt]] = None
        finally_body: Optional[List[Stmt]] = None

        if self._match(TokenType.CATCH):
            if self._check(TokenType.IDENT):
                catch_var = self._advance().lexeme
            self._expect_block_start()
            catch_body = self._parse_block_body()

        if self._match(TokenType.FINALLY):
            self._expect_block_start()
            finally_body = self._parse_block_body()

        if catch_body is None and finally_body is None:
            raise ParseError(
                "`try` block must have a `catch` or `finally` clause",
                span=self._peek().span,
                source=self.source,
            )

        self._expect(
            TokenType.END,
            "Expected `end` to close `try` block",
        )
        self._consume_stmt_end()
        return TryStmt(
            body=body,
            catch_var=catch_var,
            catch_body=catch_body,
            finally_body=finally_body,
            span=kw.span,
        )

    def _parse_struct(self) -> StructStmt:
        kw = self._advance()  # 'struct'
        name_tok = self._expect(TokenType.IDENT, "Expected struct name after `struct`")
        type_params, type_bounds = self._parse_native_type_params()
        self._skip_separators()

        invariants: List[ContractClause] = []
        methods: List[FnStmt] = []
        seen_methods: set = set()
        native_fields: List[NativeField] = []

        while not self._at_end() and not self._check(TokenType.END):
            if self.native_types and self._check(TokenType.IDENT) and self._peek().lexeme == "field":
                self._advance()
                fld = self._expect(TokenType.IDENT, "Expected native field name")
                self._expect(TokenType.COLON, "Expected ':' before native field type")
                annotation = self._parse_native_type()
                self._consume_stmt_end()
                native_fields.append(NativeField(fld.lexeme, annotation, fld.span))
                self._skip_separators()
                continue
            if self._check(TokenType.INVARIANT):
                invariants.append(self._parse_contract())
                self._skip_separators()
                continue
            if self._check(TokenType.FN):
                m = self._parse_fn_stmt()
                if m.name in seen_methods:
                    raise ParseError(
                        f"Duplicate method `{m.name}` in struct `{name_tok.lexeme}`",
                        span=m.span,
                        source=self.source,
                    )
                seen_methods.add(m.name)
                methods.append(m)
                self._skip_separators()
                continue
            tok = self._peek()
            raise ParseError(
                f"Expected `invariant` or `fn` inside struct `{name_tok.lexeme}`, got {tok.lexeme!r}",
                span=tok.span,
                source=self.source,
            )

        self._expect(
            TokenType.END,
            f"Expected `end` to close struct `{name_tok.lexeme}`",
        )
        self._consume_stmt_end()
        return StructStmt(
            name=name_tok.lexeme,
            invariants=invariants,
            methods=methods,
            span=kw.span,
            native_fields=native_fields,
            type_params=type_params,
            type_bounds=type_bounds,
        )

    def _parse_native_extern(self) -> FnStmt:
        start = self._advance()  # extern
        self._expect(TokenType.FN, "Expected fn after extern")
        name = self._expect(TokenType.IDENT, "Expected foreign function name")
        self._expect(TokenType.LPAREN, "Expected foreign parameter list")
        params = []
        seen = set()
        self._skip_newlines()
        if not self._check(TokenType.RPAREN):
            while True:
                param = self._expect(TokenType.IDENT, "Expected foreign parameter name")
                if param.lexeme in seen:
                    raise ParseError("Duplicate foreign parameter", span=param.span, source=self.source)
                seen.add(param.lexeme)
                self._expect(TokenType.COLON, "Foreign parameters require explicit types")
                annotation = self._parse_native_type()
                params.append(Param(name=param.lexeme, span=param.span, type_annotation=annotation))
                self._skip_newlines()
                if not self._match(TokenType.COMMA):
                    break
                self._skip_newlines()
                if self._check(TokenType.RPAREN):
                    break
        self._expect(TokenType.RPAREN, "Expected ')' after foreign parameters")
        self._expect(TokenType.COLON, "Foreign functions require an explicit scalar return")
        result = self._parse_native_type()
        self._expect(TokenType.AS, "Expected 'as' before the C adapter symbol")
        symbol = self._expect(TokenType.IDENT, "Expected a C adapter identifier")
        self._consume_stmt_end()
        return FnStmt(name=name.lexeme, params=params, contracts=[], body=[],
                      span=start.span, return_type=result, foreign_symbol=symbol.lexeme)

    def _parse_fn_stmt(self) -> FnStmt:
        kw = self._advance()  # 'fn'
        name_tok = self._expect(TokenType.IDENT, "Expected function name after `fn`")
        type_params, type_bounds = self._parse_native_type_params()
        params, contracts, body, return_type, return_from = self._parse_fn_tail(kw.span, allow_expression_body=True)
        self._consume_stmt_end()
        return FnStmt(
            name=name_tok.lexeme,
            params=params,
            contracts=contracts,
            body=body,
            span=kw.span,
            return_type=return_type,
            type_params=type_params,
            type_bounds=type_bounds,
            return_from=return_from,
        )

    def _parse_fn_tail(
        self, start_span: SourceSpan, *, allow_expression_body: bool = False
    ) -> Tuple[List[Param], List[ContractClause], List[Stmt], Optional[str], Optional[str]]:
        self._expect(TokenType.LPAREN, "Expected `(` after function name/header")
        params: List[Param] = []
        seen_names: set = set()
        seen_default = False
        seen_rest = False

        self._skip_newlines()
        if not self._check(TokenType.RPAREN):
            while True:
                if seen_rest:
                    raise ParseError(
                        "Rest parameter `*args` must be the last parameter",
                        span=self._peek().span,
                        source=self.source,
                    )
                is_rest = bool(self._match(TokenType.STAR))
                p_tok = self._expect(TokenType.IDENT, "Expected parameter name")
                if p_tok.lexeme in seen_names:
                    raise ParseError(
                        f"Duplicate parameter name `{p_tok.lexeme}`",
                        span=p_tok.span,
                        source=self.source,
                    )
                seen_names.add(p_tok.lexeme)

                annotation = self._parse_native_type() if self.native_types and self._match(TokenType.COLON) else None
                default: Optional[Expr] = None
                if is_rest:
                    seen_rest = True
                    if self._check(TokenType.EQUAL):
                        raise ParseError(
                            "Rest parameter cannot have a default value",
                            span=self._peek().span,
                            source=self.source,
                        )
                elif self._match(TokenType.EQUAL):
                    seen_default = True
                    default = self._parse_expr()
                elif seen_default:
                    raise ParseError(
                        f"Non-default parameter `{p_tok.lexeme}` cannot follow a default parameter",
                        span=p_tok.span,
                        source=self.source,
                    )

                params.append(Param(name=p_tok.lexeme, default=default, is_rest=is_rest, span=p_tok.span, type_annotation=annotation))
                self._skip_newlines()
                if not self._match(TokenType.COMMA):
                    break
                self._skip_newlines()
                if self._check(TokenType.RPAREN):
                    break

        self._expect(TokenType.RPAREN, "Expected `)` after parameter list")
        return_type = self._parse_native_type() if self.native_types and self._match(TokenType.COLON) else None
        return_from = None
        if return_type is not None and self._match(TokenType.FROM):
            return_from = self._expect(TokenType.IDENT, "Expected borrowed input name after return 'from'").lexeme
        if allow_expression_body and self._match(TokenType.EQUAL):
            value = self._parse_expr()
            return params, [], [ReturnStmt(value=value, span=value.span)], return_type, return_from
        self._skip_separators()

        contracts: List[ContractClause] = []
        while self._peek().type in (TokenType.REQUIRES, TokenType.ENSURES):
            contracts.append(self._parse_contract())
            self._skip_separators()

        body = self._parse_block_body()
        self._expect(
            TokenType.END,
            "Expected `end` to close `fn` block",
            hint=f"Close the function started at line {start_span.line} with `end`.",
        )
        return params, contracts, body, return_type, return_from

    def _parse_contract(self) -> ContractClause:
        kw = self._advance()  # 'requires', 'ensures', or 'invariant'
        cond_start = self._peek().span
        cond = self._parse_expr()
        cond_end = self._prev().span
        expr_text = self._slice_source(cond_start, cond_end)

        message: Optional[str] = None
        if self._check(TokenType.STRING):
            msg_tok = self._advance()
            message = str(msg_tok.literal)
        elif self._check(TokenType.STRING_START):
            raise ParseError(
                "Contract message must be a plain string literal (no interpolation)",
                span=self._peek().span,
                source=self.source,
            )

        self._consume_stmt_end()
        return ContractClause(
            kind=kw.lexeme,
            condition=cond,
            expr_text=expr_text or "<expr>",
            message=message,
            span=kw.span,
        )

    def _expect_block_start(self) -> None:
        if self._peek().type in (
            TokenType.NEWLINE,
            TokenType.SEMICOLON,
            TokenType.END,
            TokenType.ELIF,
            TokenType.ELSE,
            TokenType.CATCH,
            TokenType.FINALLY,
            TokenType.EOF,
        ):
            self._skip_separators()

    def _parse_block_body(self) -> List[Stmt]:
        stmts: List[Stmt] = []
        self._skip_separators()
        while not self._at_end() and self._peek().type not in _BLOCK_TERMINATORS:
            stmts.append(self._parse_statement())
            self._skip_separators()
        return stmts

    def _parse_expr_or_assign(self) -> Stmt:
        expr = self._parse_expr()
        if self._match(TokenType.EQUAL):
            eq_tok = self._prev()
            value = self._parse_expr()
            self._consume_stmt_end()
            if isinstance(expr, IdentExpr):
                return AssignStmt(name=expr.name, value=value, span=expr.span)
            if isinstance(expr, IndexExpr):
                return IndexAssignStmt(target=expr.target, index=expr.index, value=value, span=expr.span)
            if isinstance(expr, GetAttrExpr):
                return SetAttrStmt(target=expr.target, name=expr.name, value=value, span=expr.span)
            raise ParseError(
                "Invalid assignment target",
                span=eq_tok.span,
                source=self.source,
                hint="Assign to a variable (`x = ...`), index (`a[i] = ...`), or field (`obj.x = ...`).",
            )

        if self._peek().type in _COMPOUND_ASSIGN_OPS:
            op_tok = self._advance()
            op = _COMPOUND_ASSIGN_OPS[op_tok.type]
            value = self._parse_expr()
            self._consume_stmt_end()
            if isinstance(expr, (IdentExpr, IndexExpr, GetAttrExpr)):
                return CompoundAssignStmt(target=expr, op=op, value=value, span=op_tok.span)
            raise ParseError(
                f"Invalid target for `{op_tok.lexeme}`",
                span=op_tok.span,
                source=self.source,
            )

        self._consume_stmt_end()
        return ExprStmt(expr=expr, span=expr.span)

    # ------------------------------------------------------------------
    # Expressions (lowest -> highest precedence)
    # ------------------------------------------------------------------

    def _parse_expr(self) -> Expr:
        return self._parse_or()

    def _parse_or(self) -> Expr:
        expr = self._parse_and()
        while self._match(TokenType.OR):
            op = self._prev()
            right = self._parse_and()
            expr = BinaryExpr(left=expr, op="or", right=right, span=op.span)
        return expr

    def _parse_and(self) -> Expr:
        expr = self._parse_not()
        while self._match(TokenType.AND):
            op = self._prev()
            right = self._parse_not()
            expr = BinaryExpr(left=expr, op="and", right=right, span=op.span)
        return expr

    def _parse_not(self) -> Expr:
        if self._match(TokenType.NOT):
            op = self._prev()
            operand = self._parse_not()
            return UnaryExpr(op="not", operand=operand, span=op.span)
        return self._parse_comparison()

    def _parse_comparison(self) -> Expr:
        expr = self._parse_range()
        while self._peek().type in _COMPARISON_OPS:
            op_tok = self._advance()
            op = _COMPARISON_OPS[op_tok.type]
            right = self._parse_range()
            expr = BinaryExpr(left=expr, op=op, right=right, span=op_tok.span)
        return expr

    def _parse_range(self) -> Expr:
        expr = self._parse_additive()
        if self._match(TokenType.DOT_DOT):
            op_tok = self._prev()
            right = self._parse_additive()
            return BinaryExpr(left=expr, op="..", right=right, span=op_tok.span)
        return expr

    def _parse_additive(self) -> Expr:
        expr = self._parse_multiplicative()
        while self._peek().type in _ADDITIVE_OPS:
            op_tok = self._advance()
            op = _ADDITIVE_OPS[op_tok.type]
            right = self._parse_multiplicative()
            expr = BinaryExpr(left=expr, op=op, right=right, span=op_tok.span)
        return expr

    def _parse_multiplicative(self) -> Expr:
        expr = self._parse_unary()
        while self._peek().type in _MULTIPLICATIVE_OPS:
            op_tok = self._advance()
            op = _MULTIPLICATIVE_OPS[op_tok.type]
            right = self._parse_unary()
            expr = BinaryExpr(left=expr, op=op, right=right, span=op_tok.span)
        return expr

    def _parse_unary(self) -> Expr:
        if self.native_types and self._match(TokenType.AMPERSAND):
            tok = self._prev()
            mutable = self._check(TokenType.IDENT) and self._peek().lexeme == "mut"
            if mutable:
                self._advance()
            name = self._expect(TokenType.IDENT, "Native borrow requires a local variable")
            projections = []
            while self._check(TokenType.DOT) or self._check(TokenType.LBRACKET):
                if len(projections) >= 24:
                    raise ParseError("Native borrow projection limit exceeded", span=tok.span, source=self.source)
                if self._match(TokenType.DOT):
                    projections.append(self._expect(TokenType.IDENT, "Expected borrowed field name").lexeme)
                else:
                    self._advance()
                    self._skip_newlines()
                    projections.append(self._parse_expr())
                    self._skip_newlines()
                    self._expect(TokenType.RBRACKET, "Expected ']' after borrowed index")
            return BorrowExpr(name=name.lexeme, mutable=mutable, span=tok.span, projections=tuple(projections))
        if self._peek().type in (TokenType.MINUS, TokenType.PLUS):
            op_tok = self._advance()
            operand = self._parse_unary()
            return UnaryExpr(op=op_tok.lexeme, operand=operand, span=op_tok.span)
        return self._parse_postfix()

    def _parse_postfix(self) -> Expr:
        expr = self._parse_primary()
        while True:
            if self._match(TokenType.LPAREN):
                lp = self._prev()
                args: List[Expr] = []
                self._skip_newlines()
                if not self._check(TokenType.RPAREN):
                    while True:
                        args.append(self._parse_expr())
                        self._skip_newlines()
                        if not self._match(TokenType.COMMA):
                            break
                        self._skip_newlines()
                        if self._check(TokenType.RPAREN):
                            break
                self._expect(TokenType.RPAREN, "Expected `)` after argument list")
                expr = CallExpr(callee=expr, args=args, span=lp.span)
                continue

            if self._match(TokenType.LBRACKET):
                lb = self._prev()
                self._skip_newlines()
                index = self._parse_expr()
                self._skip_newlines()
                if self.native_types and self._match(TokenType.COMMA):
                    arguments = [index]
                    while True:
                        self._skip_newlines()
                        arguments.append(self._parse_expr())
                        self._skip_newlines()
                        if not self._match(TokenType.COMMA):
                            break
                    self._expect(TokenType.RBRACKET, "Expected ']' after generic type arguments")
                    expr = TypeApplyExpr(target=expr, arguments=arguments, span=lb.span)
                else:
                    self._expect(TokenType.RBRACKET, "Expected `]` after index expression")
                    expr = IndexExpr(target=expr, index=index, span=lb.span)
                continue

            if self._match(TokenType.DOT):
                dot = self._prev()
                attr_tok = self._expect(TokenType.IDENT, "Expected field or method name after `.`")
                expr = GetAttrExpr(target=expr, name=attr_tok.lexeme, span=dot.span)
                continue

            break
        return expr

    def _parse_primary(self) -> Expr:
        tok = self._peek()

        if tok.type in (TokenType.INT, TokenType.FLOAT, TokenType.STRING):
            self._advance()
            return LiteralExpr(value=tok.literal, span=tok.span)

        if tok.type == TokenType.TRUE:
            self._advance()
            return LiteralExpr(value=True, span=tok.span)

        if tok.type == TokenType.FALSE:
            self._advance()
            return LiteralExpr(value=False, span=tok.span)

        if tok.type == TokenType.NONE:
            self._advance()
            return LiteralExpr(value=None, span=tok.span)

        if tok.type == TokenType.STRING_START:
            return self._parse_interp_string()

        if tok.type == TokenType.IDENT:
            self._advance()
            return IdentExpr(name=tok.lexeme, span=tok.span)

        if tok.type == TokenType.LPAREN:
            self._advance()
            self._skip_newlines()
            inner = self._parse_expr()
            self._skip_newlines()
            self._expect(TokenType.RPAREN, "Expected `)` to close grouped expression")
            return inner

        if tok.type == TokenType.LBRACKET:
            return self._parse_list()

        if tok.type == TokenType.LBRACE:
            return self._parse_map()

        if tok.type == TokenType.FN:
            self._advance()
            params, contracts, body, return_type, return_from = self._parse_fn_tail(tok.span)
            if return_type is not None or return_from is not None or any(p.type_annotation for p in params):
                raise ParseError('Native typed anonymous functions are not supported', span=tok.span, source=self.source)
            return FnExpr(params=params, contracts=contracts, body=body, span=tok.span)

        raise ParseError(
            f"Expected expression, got {tok.lexeme or 'end of file'!r}",
            span=tok.span,
            source=self.source,
        )

    def _parse_interp_string(self) -> InterpStringExpr:
        start = self._advance()
        parts: List[Expr] = []
        if start.literal:
            parts.append(LiteralExpr(value=str(start.literal), span=start.span))

        while True:
            self._expect(TokenType.INTERP_START, "Expected `{` in string interpolation")
            self._skip_newlines()
            if self._check(TokenType.INTERP_END):
                raise ParseError(
                    "Empty interpolation `{}` in string",
                    span=self._peek().span,
                    source=self.source,
                    hint="Put an expression inside `{...}` or escape literal braces with `\\{}`.",
                )
            expr = self._parse_expr()
            self._skip_newlines()
            parts.append(expr)
            self._expect(TokenType.INTERP_END, "Expected `}` to close string interpolation")

            nxt = self._peek()
            if nxt.type == TokenType.STRING_MID:
                self._advance()
                if nxt.literal:
                    parts.append(LiteralExpr(value=str(nxt.literal), span=nxt.span))
                continue
            if nxt.type == TokenType.STRING_END:
                self._advance()
                if nxt.literal:
                    parts.append(LiteralExpr(value=str(nxt.literal), span=nxt.span))
                break
            raise ParseError("Malformed string interpolation", span=nxt.span, source=self.source)

        return InterpStringExpr(parts=parts, span=start.span)

    def _parse_list(self) -> ListExpr:
        lb = self._advance()
        elements: List[Expr] = []
        self._skip_newlines()
        if not self._check(TokenType.RBRACKET):
            while True:
                elements.append(self._parse_expr())
                self._skip_newlines()
                if not self._match(TokenType.COMMA):
                    break
                self._skip_newlines()
                if self._check(TokenType.RBRACKET):
                    break
        self._expect(TokenType.RBRACKET, "Expected `]` to close list literal")
        return ListExpr(elements=elements, span=lb.span)

    def _parse_map(self) -> MapExpr:
        lb = self._advance()
        entries: List[Tuple[Expr, Expr]] = []
        self._skip_newlines()
        if not self._check(TokenType.RBRACE):
            while True:
                key = self._parse_expr()
                self._skip_newlines()
                self._expect(
                    TokenType.COLON,
                    "Expected `:` between map key and value",
                    hint='Example: {"key": value}',
                )
                self._skip_newlines()
                value = self._parse_expr()
                entries.append((key, value))
                self._skip_newlines()
                if not self._match(TokenType.COMMA):
                    break
                self._skip_newlines()
                if self._check(TokenType.RBRACE):
                    break
        self._expect(TokenType.RBRACE, "Expected `}` to close map literal")
        return MapExpr(entries=entries, span=lb.span)

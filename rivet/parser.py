"""Recursive-descent parser for Rivet."""

from __future__ import annotations

from typing import List, Optional, Tuple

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

_BLOCK_TERMINATORS = (TokenType.END, TokenType.ELIF, TokenType.ELSE, TokenType.EOF)


class Parser:
    """Parse a token stream into a Rivet :class:`Program` AST."""

    def __init__(
        self,
        tokens: List[Token],
        source: str = "",
        filename: str = "<stdin>",
    ) -> None:
        self.tokens = tokens
        self.source = source
        self.source_lines = source.splitlines()
        self.filename = filename
        self.pos = 0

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
        raise ParseError(
            message,
            span=tok.span,
            source=self.source,
            hint=hint,
        )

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
        """Extract original source text spanning two spans (for contract messages)."""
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
        if tok.type in (TokenType.END, TokenType.ELIF, TokenType.ELSE):
            raise ParseError(
                f"Unexpected `{tok.lexeme}` outside of a block",
                span=tok.span,
                source=self.source,
            )

        return self._parse_expr_or_assign()

    def _parse_let(self) -> LetStmt:
        kw = self._advance()  # 'let'
        name_tok = self._expect(
            TokenType.IDENT,
            "Expected variable name after `let`",
            hint="Example: let count = 0",
        )
        self._expect(
            TokenType.EQUAL,
            f"Expected `=` after `let {name_tok.lexeme}`",
            hint=f"Example: let {name_tok.lexeme} = value",
        )
        value = self._parse_expr()
        self._consume_stmt_end()
        return LetStmt(name=name_tok.lexeme, value=value, span=kw.span)

    def _parse_say(self) -> SayStmt:
        kw = self._advance()  # 'say'
        value = self._parse_expr()
        self._consume_stmt_end()
        return SayStmt(value=value, span=kw.span)

    def _parse_return(self) -> ReturnStmt:
        kw = self._advance()  # 'return'
        if self._peek().type in (
            TokenType.NEWLINE,
            TokenType.SEMICOLON,
            TokenType.END,
            TokenType.ELIF,
            TokenType.ELSE,
            TokenType.EOF,
        ):
            self._consume_stmt_end()
            return ReturnStmt(value=None, span=kw.span)
        value = self._parse_expr()
        self._consume_stmt_end()
        return ReturnStmt(value=value, span=kw.span)

    def _parse_if(self) -> IfStmt:
        kw = self._advance()  # 'if'
        branches: List[Tuple[Expr, List[Stmt]]] = []

        cond = self._parse_expr()
        self._expect_block_start("if")
        body = self._parse_block_body()
        branches.append((cond, body))

        while self._match(TokenType.ELIF):
            elif_cond = self._parse_expr()
            self._expect_block_start("elif")
            elif_body = self._parse_block_body()
            branches.append((elif_cond, elif_body))

        else_body: Optional[List[Stmt]] = None
        if self._match(TokenType.ELSE):
            self._expect_block_start("else")
            else_body = self._parse_block_body()

        self._expect(
            TokenType.END,
            "Expected `end` to close `if` block",
            hint="Every `if` block must be closed with `end`.",
        )
        self._consume_stmt_end()
        return IfStmt(branches=branches, else_body=else_body, span=kw.span)

    def _parse_while(self) -> WhileStmt:
        kw = self._advance()  # 'while'
        cond = self._parse_expr()
        self._expect_block_start("while")
        body = self._parse_block_body()
        self._expect(
            TokenType.END,
            "Expected `end` to close `while` block",
            hint="Every `while` block must be closed with `end`.",
        )
        self._consume_stmt_end()
        return WhileStmt(condition=cond, body=body, span=kw.span)

    def _parse_for(self) -> ForStmt:
        kw = self._advance()  # 'for'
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
        self._expect_block_start("for")
        body = self._parse_block_body()
        self._expect(
            TokenType.END,
            "Expected `end` to close `for` block",
            hint="Every `for` block must be closed with `end`.",
        )
        self._consume_stmt_end()
        return ForStmt(var_name=var_tok.lexeme, iterable=iterable, body=body, span=kw.span)

    def _parse_fn_stmt(self) -> FnStmt:
        kw = self._advance()  # 'fn'
        name_tok = self._expect(TokenType.IDENT, "Expected function name after `fn`")
        params, contracts, body = self._parse_fn_tail(kw.span)
        self._consume_stmt_end()
        return FnStmt(
            name=name_tok.lexeme,
            params=params,
            contracts=contracts,
            body=body,
            span=kw.span,
        )

    def _parse_fn_tail(
        self, start_span: SourceSpan
    ) -> Tuple[List[str], List[ContractClause], List[Stmt]]:
        self._expect(TokenType.LPAREN, "Expected `(` after function name/header")
        params: List[str] = []
        self._skip_newlines()
        if not self._check(TokenType.RPAREN):
            while True:
                p_tok = self._expect(TokenType.IDENT, "Expected parameter name")
                if p_tok.lexeme in params:
                    raise ParseError(
                        f"Duplicate parameter name `{p_tok.lexeme}`",
                        span=p_tok.span,
                        source=self.source,
                    )
                params.append(p_tok.lexeme)
                self._skip_newlines()
                if not self._match(TokenType.COMMA):
                    break
                self._skip_newlines()
                if self._check(TokenType.RPAREN):
                    break
        self._expect(TokenType.RPAREN, "Expected `)` after parameter list")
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
        return params, contracts, body

    def _parse_contract(self) -> ContractClause:
        kw = self._advance()  # 'requires' or 'ensures'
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

    def _expect_block_start(self, kind: str) -> None:
        if self._peek().type in (
            TokenType.NEWLINE,
            TokenType.SEMICOLON,
            TokenType.END,
            TokenType.ELIF,
            TokenType.ELSE,
            TokenType.EOF,
        ):
            self._skip_separators()
            return
        # Allow single-line bodies cleanly if desired, e.g. `if x > 0 say x end`.
        if kind in ("if", "elif", "else", "while", "for"):
            return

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
                return IndexAssignStmt(
                    target=expr.target,
                    index=expr.index,
                    value=value,
                    span=expr.span,
                )
            raise ParseError(
                "Invalid assignment target",
                span=eq_tok.span,
                source=self.source,
                hint="You can only assign to a variable (`x = ...`) or index (`a[i] = ...`).",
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
                self._expect(TokenType.RBRACKET, "Expected `]` after index expression")
                expr = IndexExpr(target=expr, index=index, span=lb.span)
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
            params, contracts, body = self._parse_fn_tail(tok.span)
            return FnExpr(params=params, contracts=contracts, body=body, span=tok.span)

        raise ParseError(
            f"Expected expression, got {tok.lexeme or 'end of file'!r}",
            span=tok.span,
            source=self.source,
        )

    def _parse_interp_string(self) -> InterpStringExpr:
        start = self._advance()  # STRING_START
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
            raise ParseError(
                "Malformed string interpolation",
                span=nxt.span,
                source=self.source,
            )

        return InterpStringExpr(parts=parts, span=start.span)

    def _parse_list(self) -> ListExpr:
        lb = self._advance()  # '['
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
        lb = self._advance()  # '{'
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

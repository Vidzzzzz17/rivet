"""Lexer for Rivet supporting {expr} string interpolation and ranges."""

from __future__ import annotations

from typing import List

from .errors import LexError, SourceSpan
from .tokens import KEYWORDS, Token, TokenType


_ESCAPES = {
    "n": "\n",
    "t": "\t",
    "r": "\r",
    "\\": "\\",
    '"': '"',
    "0": "\0",
    "{": "{",
    "}": "}",
}

_SINGLE_CHAR_TOKENS = {
    "+": TokenType.PLUS,
    "-": TokenType.MINUS,
    "*": TokenType.STAR,
    "/": TokenType.SLASH,
    "%": TokenType.PERCENT,
    "(": TokenType.LPAREN,
    ")": TokenType.RPAREN,
    "[": TokenType.LBRACKET,
    "]": TokenType.RBRACKET,
    ",": TokenType.COMMA,
    ":": TokenType.COLON,
    ";": TokenType.SEMICOLON,
}


class Lexer:
    """Convert Rivet source code into a list of tokens."""

    def __init__(self, source: str, filename: str = "<stdin>") -> None:
        self.source = source
        self.filename = filename
        self.length = len(source)
        self.pos = 0
        self.line = 1
        self.col = 1
        self.tokens: List[Token] = []
        # Stack tracking nested `{` depth inside string interpolations.
        # Each entry starts at 0 when entering `{` of an interpolation.
        self._interp_braces: List[int] = []

    def tokenize(self) -> List[Token]:
        while self.pos < self.length:
            ch = self.source[self.pos]

            # Horizontal whitespace
            if ch in (" ", "\t", "\r"):
                if ch == "\r" and self._peek(1) == "\n":
                    self._advance()
                    self._emit_newline()
                else:
                    self._advance()
                continue

            # Newline
            if ch == "\n":
                self._emit_newline()
                continue

            # Single-line comment
            if ch == "#":
                while self.pos < self.length and self.source[self.pos] != "\n":
                    self._advance()
                continue

            # String literal (possibly interpolated)
            if ch == '"':
                self._scan_string(continuation=False)
                continue

            # Braces (aware of string interpolation stack)
            if ch == "{":
                span = self._span_here(1)
                self._advance()
                if self._interp_braces:
                    self._interp_braces[-1] += 1
                self.tokens.append(Token(TokenType.LBRACE, "{", None, span))
                continue

            if ch == "}":
                span = self._span_here(1)
                self._advance()
                if self._interp_braces and self._interp_braces[-1] == 0:
                    self._interp_braces.pop()
                    self.tokens.append(Token(TokenType.INTERP_END, "}", None, span))
                    self._scan_string(continuation=True)
                else:
                    if self._interp_braces:
                        self._interp_braces[-1] -= 1
                    self.tokens.append(Token(TokenType.RBRACE, "}", None, span))
                continue

            # Numbers
            if ch.isdigit():
                self._scan_number()
                continue

            # Identifiers and keywords
            if ch.isalpha() or ch == "_":
                self._scan_ident()
                continue

            # Range operator `..`
            if ch == ".":
                if self._peek(1) == ".":
                    span = self._span_here(2)
                    self._advance()
                    self._advance()
                    self.tokens.append(Token(TokenType.DOT_DOT, "..", None, span))
                    continue
                raise LexError(
                    "Unexpected character '.'",
                    span=self._span_here(1),
                    source=self.source,
                    hint="Use '..' for exclusive ranges (e.g. 0..10).",
                )

            # Two-character comparison/equality operators
            if ch == "=":
                if self._peek(1) == "=":
                    self._emit_two(TokenType.EQUAL_EQUAL, "==")
                else:
                    self._emit_one(TokenType.EQUAL, "=")
                continue

            if ch == "!":
                if self._peek(1) == "=":
                    self._emit_two(TokenType.BANG_EQUAL, "!=")
                    continue
                raise LexError(
                    "Unexpected character '!'",
                    span=self._span_here(1),
                    source=self.source,
                    hint="Use 'not' for logical negation or '!=' for inequality.",
                )

            if ch == "<":
                if self._peek(1) == "=":
                    self._emit_two(TokenType.LESS_EQUAL, "<=")
                else:
                    self._emit_one(TokenType.LESS, "<")
                continue

            if ch == ">":
                if self._peek(1) == "=":
                    self._emit_two(TokenType.GREATER_EQUAL, ">=")
                else:
                    self._emit_one(TokenType.GREATER, ">")
                continue

            # Single-character punctuation & arithmetic operators
            tok_type = _SINGLE_CHAR_TOKENS.get(ch)
            if tok_type is not None:
                self._emit_one(tok_type, ch)
                continue

            raise LexError(
                f"Unexpected character {ch!r}",
                span=self._span_here(1),
                source=self.source,
            )

        if self._interp_braces:
            raise LexError(
                "Unterminated string interpolation '{'",
                span=SourceSpan(self.filename, self.line, self.col, self.col + 1),
                source=self.source,
                hint="Close the interpolated expression with '}' and the string with '\"'.",
            )

        eof_span = SourceSpan(self.filename, self.line, self.col, self.col + 1)
        self.tokens.append(Token(TokenType.EOF, "", None, eof_span))
        return self.tokens

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------

    def _peek(self, offset: int = 0) -> str:
        idx = self.pos + offset
        if 0 <= idx < self.length:
            return self.source[idx]
        return ""

    def _advance(self) -> str:
        ch = self.source[self.pos]
        self.pos += 1
        if ch == "\n":
            self.line += 1
            self.col = 1
        else:
            self.col += 1
        return ch

    def _span_here(self, width: int = 1) -> SourceSpan:
        return SourceSpan(self.filename, self.line, self.col, self.col + width)

    def _emit_one(self, tok_type: TokenType, lexeme: str) -> None:
        span = self._span_here(1)
        self._advance()
        self.tokens.append(Token(tok_type, lexeme, None, span))

    def _emit_two(self, tok_type: TokenType, lexeme: str) -> None:
        span = self._span_here(2)
        self._advance()
        self._advance()
        self.tokens.append(Token(tok_type, lexeme, None, span))

    def _emit_newline(self) -> None:
        span = self._span_here(1)
        self._advance()
        # Collapse consecutive newlines for cleaner parsing.
        if self.tokens and self.tokens[-1].type != TokenType.NEWLINE:
            self.tokens.append(Token(TokenType.NEWLINE, "\\n", None, span))

    def _scan_number(self) -> None:
        start_pos = self.pos
        start_line = self.line
        start_col = self.col
        is_float = False

        while self.pos < self.length and self.source[self.pos].isdigit():
            self._advance()

        # Only treat '.' as decimal point if followed by a digit (so `1..5` works!).
        if self._peek(0) == "." and self._peek(1).isdigit():
            is_float = True
            self._advance()  # consume '.'
            while self.pos < self.length and self.source[self.pos].isdigit():
                self._advance()

        lexeme = self.source[start_pos : self.pos]
        span = SourceSpan(self.filename, start_line, start_col, start_col + len(lexeme))
        if is_float:
            self.tokens.append(Token(TokenType.FLOAT, lexeme, float(lexeme), span))
        else:
            self.tokens.append(Token(TokenType.INT, lexeme, int(lexeme), span))

    def _scan_ident(self) -> None:
        start_pos = self.pos
        start_line = self.line
        start_col = self.col

        while self.pos < self.length and (
            self.source[self.pos].isalnum() or self.source[self.pos] == "_"
        ):
            self._advance()

        lexeme = self.source[start_pos : self.pos]
        span = SourceSpan(self.filename, start_line, start_col, start_col + len(lexeme))
        tok_type = KEYWORDS.get(lexeme, TokenType.IDENT)
        literal = None
        if tok_type == TokenType.TRUE:
            literal = True
        elif tok_type == TokenType.FALSE:
            literal = False
        self.tokens.append(Token(tok_type, lexeme, literal, span))

    def _scan_string(self, *, continuation: bool) -> None:
        start_line = self.line
        start_col = self.col
        raw_start = self.pos
        if not continuation:
            self._advance()  # consume opening '"'

        buf: List[str] = []
        while self.pos < self.length:
            ch = self.source[self.pos]

            if ch == '"':
                self._advance()
                text = "".join(buf)
                raw = self.source[raw_start : self.pos]
                end_col = self.col if self.line == start_line else start_col + len(raw)
                span = SourceSpan(self.filename, start_line, start_col, end_col)
                tok_type = TokenType.STRING_END if continuation else TokenType.STRING
                self.tokens.append(Token(tok_type, raw, text, span))
                return

            if ch == "{":
                text = "".join(buf)
                raw = self.source[raw_start : self.pos]
                end_col = self.col if self.line == start_line else start_col + len(raw)
                part_span = SourceSpan(self.filename, start_line, start_col, end_col)
                part_type = TokenType.STRING_MID if continuation else TokenType.STRING_START
                self.tokens.append(Token(part_type, raw, text, part_span))

                brace_span = self._span_here(1)
                self._advance()
                self._interp_braces.append(0)
                self.tokens.append(Token(TokenType.INTERP_START, "{", None, brace_span))
                return

            if ch == "\\":
                esc_span = self._span_here(2)
                self._advance()
                if self.pos >= self.length:
                    raise LexError(
                        "Unterminated escape sequence in string",
                        span=esc_span,
                        source=self.source,
                    )
                nxt = self._advance()
                mapped = _ESCAPES.get(nxt)
                if mapped is None:
                    raise LexError(
                        f"Unknown escape sequence '\\{nxt}'",
                        span=esc_span,
                        source=self.source,
                        hint="Valid escapes: \\n, \\t, \\r, \\\\, \\\", \\0, \\{, \\}.",
                    )
                buf.append(mapped)
                continue

            if ch == "\n":
                raise LexError(
                    "Unterminated string literal",
                    span=SourceSpan(self.filename, start_line, start_col, self.col),
                    source=self.source,
                    hint="Close strings on the same line or use \\n for a newline.",
                )

            buf.append(self._advance())

        raise LexError(
            "Unterminated string literal",
            span=SourceSpan(self.filename, start_line, start_col, self.col),
            source=self.source,
        )

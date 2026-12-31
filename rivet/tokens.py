"""Token definitions for the Rivet lexer."""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum, auto
from typing import Any, Dict

from .errors import SourceSpan


class TokenType(Enum):
    # Literals & identifiers
    INT = auto()
    FLOAT = auto()
    STRING = auto()
    STRING_START = auto()   # Opening piece before first {expr}
    STRING_MID = auto()     # Middle piece between } and next {
    STRING_END = auto()     # Closing piece after last }
    INTERP_START = auto()   # '{' inside interpolated string
    INTERP_END = auto()     # '}' closing interpolated expression
    IDENT = auto()

    # Keywords
    LET = auto()
    SAY = auto()
    FN = auto()
    RETURN = auto()
    END = auto()
    IF = auto()
    ELIF = auto()
    ELSE = auto()
    WHILE = auto()
    FOR = auto()
    IN = auto()
    BREAK = auto()
    CONTINUE = auto()
    AND = auto()
    OR = auto()
    NOT = auto()
    TRUE = auto()
    FALSE = auto()
    NONE = auto()
    REQUIRES = auto()
    ENSURES = auto()
    STRUCT = auto()
    INVARIANT = auto()
    TRY = auto()
    CATCH = auto()
    FINALLY = auto()
    THROW = auto()
    IMPORT = auto()
    FROM = auto()
    AS = auto()

    # Arithmetic & assignment operators
    PLUS = auto()
    MINUS = auto()
    STAR = auto()
    SLASH = auto()
    PERCENT = auto()
    EQUAL = auto()
    PLUS_EQUAL = auto()
    MINUS_EQUAL = auto()
    STAR_EQUAL = auto()
    SLASH_EQUAL = auto()
    PERCENT_EQUAL = auto()

    # Comparison operators
    EQUAL_EQUAL = auto()
    BANG_EQUAL = auto()
    LESS = auto()
    LESS_EQUAL = auto()
    GREATER = auto()
    GREATER_EQUAL = auto()

    # Range & punctuation
    DOT = auto()
    DOT_DOT = auto()
    LPAREN = auto()
    RPAREN = auto()
    LBRACKET = auto()
    RBRACKET = auto()
    LBRACE = auto()
    RBRACE = auto()
    COMMA = auto()
    COLON = auto()
    SEMICOLON = auto()
    AMPERSAND = auto()

    # Structure
    NEWLINE = auto()
    EOF = auto()


KEYWORDS: Dict[str, TokenType] = {
    "let": TokenType.LET,
    "say": TokenType.SAY,
    "fn": TokenType.FN,
    "return": TokenType.RETURN,
    "end": TokenType.END,
    "if": TokenType.IF,
    "elif": TokenType.ELIF,
    "else": TokenType.ELSE,
    "while": TokenType.WHILE,
    "for": TokenType.FOR,
    "in": TokenType.IN,
    "break": TokenType.BREAK,
    "continue": TokenType.CONTINUE,
    "and": TokenType.AND,
    "or": TokenType.OR,
    "not": TokenType.NOT,
    "true": TokenType.TRUE,
    "false": TokenType.FALSE,
    "none": TokenType.NONE,
    "requires": TokenType.REQUIRES,
    "ensures": TokenType.ENSURES,
    "struct": TokenType.STRUCT,
    "invariant": TokenType.INVARIANT,
    "try": TokenType.TRY,
    "catch": TokenType.CATCH,
    "finally": TokenType.FINALLY,
    "throw": TokenType.THROW,
    "import": TokenType.IMPORT,
    "from": TokenType.FROM,
    "as": TokenType.AS,
}


@dataclass(frozen=True)
class Token:
    type: TokenType
    lexeme: str
    literal: Any
    span: SourceSpan

    def __repr__(self) -> str:
        if self.literal is not None:
            return f"Token({self.type.name}, {self.lexeme!r}, {self.literal!r})"
        return f"Token({self.type.name}, {self.lexeme!r})"

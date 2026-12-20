"""Structured error types with rich source-span diagnostics for Rivet."""

from __future__ import annotations

from dataclasses import dataclass
from typing import List, Optional, Tuple


@dataclass(frozen=True)
class SourceSpan:
    filename: str = "<unknown>"
    line: int = 1
    col: int = 1
    end_col: int = 1


class RivetError(Exception):
    """Base exception for all Rivet errors."""

    kind: str = "Error"

    def __init__(
        self,
        message: str,
        *,
        span: Optional[SourceSpan] = None,
        source: Optional[str] = None,
        hint: Optional[str] = None,
        call_stack: Optional[List[Tuple[str, SourceSpan]]] = None,
        details: Optional[List[str]] = None,
    ) -> None:
        super().__init__(message)
        self.message = message
        self.span = span
        self.source = source
        self.hint = hint
        self.call_stack = call_stack or []
        self.details = details or []

    def format(self, source_override: Optional[str] = None) -> str:
        """Render a human-friendly diagnostic with source snippet and caret."""
        lines: List[str] = []
        src = source_override if source_override is not None else self.source

        header = f"{self.kind}: {self.message}"
        lines.append(header)

        if self.span is not None:
            lines.append(f"  --> {self.span.filename}:{self.span.line}:{self.span.col}")
            if src is not None:
                src_lines = src.splitlines()
                if 1 <= self.span.line <= len(src_lines):
                    text = src_lines[self.span.line - 1]
                    gutter = str(self.span.line)
                    pad = " " * len(gutter)
                    start = max(1, self.span.col)
                    width = max(1, self.span.end_col - start)
                    # Keep caret inside line bounds for readability.
                    if start > len(text) + 1:
                        start = len(text) + 1
                    caret = " " * (start - 1) + "^" * width
                    lines.append(f"   {pad} |")
                    lines.append(f"   {gutter} | {text}")
                    lines.append(f"   {pad} | {caret}")

        for detail in self.details:
            lines.append(f"   = {detail}")

        if self.hint:
            lines.append(f"   help: {self.hint}")

        if self.call_stack:
            lines.append("  Traceback (most recent call last):")
            for fn_name, frame_span in self.call_stack:
                lines.append(
                    f"    at {fn_name} ({frame_span.filename}:{frame_span.line}:{frame_span.col})"
                )

        return "\n".join(lines)

    def __str__(self) -> str:
        return self.format()


class LexError(RivetError):
    kind = "LexError"


class ParseError(RivetError):
    kind = "ParseError"


class RivetRuntimeError(RivetError):
    kind = "RuntimeError"


class ContractError(RivetRuntimeError):
    """Raised when a ``requires`` or ``ensures`` contract is violated."""

    kind = "ContractError"

    def __init__(
        self,
        contract_kind: str,
        fn_name: str,
        expr_text: str,
        message: Optional[str] = None,
        *,
        witness: Optional[List[Tuple[str, str]]] = None,
        span: Optional[SourceSpan] = None,
        source: Optional[str] = None,
        call_stack: Optional[List[Tuple[str, SourceSpan]]] = None,
        hint: Optional[str] = None,
    ) -> None:
        self.contract_kind = contract_kind
        self.fn_name = fn_name
        self.expr_text = expr_text
        self.witness = witness or []

        label = f"`{contract_kind}` contract failed in `{fn_name}`"
        if message:
            full_msg = f"{label}: {message}"
        else:
            full_msg = label

        details = [f"condition: {contract_kind} {expr_text}"]
        if self.witness:
            rendered = ", ".join(f"{name} = {val}" for name, val in self.witness)
            details.append(f"values:    {rendered}")

        super().__init__(
            full_msg,
            span=span,
            source=source,
            hint=hint,
            call_stack=call_stack,
            details=details,
        )


class StaticCheckError(RivetError):
    kind = "CheckError"


class UserThrownError(RivetRuntimeError):
    """Raised by Rivet's ``throw expr`` statement."""

    kind = "ThrownError"

    def __init__(
        self,
        value: object,
        message: str,
        *,
        span: Optional[SourceSpan] = None,
        source: Optional[str] = None,
        call_stack: Optional[List[Tuple[str, SourceSpan]]] = None,
    ) -> None:
        self.value = value
        super().__init__(message, span=span, source=source, call_stack=call_stack)

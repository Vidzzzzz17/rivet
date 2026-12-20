"""Source code auto-formatter for Rivet (.rvt) files."""

from __future__ import annotations

import re
from typing import List


_OPEN_RE = re.compile(r"^(fn|if|while|for|struct|try)\b")
_DEDENT_THEN_INDENT_RE = re.compile(r"^(elif|else|catch|finally)\b")
_CLOSE_RE = re.compile(r"^end\b")
_INLINE_BLOCK_END_RE = re.compile(r"\bend\s*(#.*)?$")


def _strip_comments_and_strings(line: str) -> str:
    """Return code-only portion of a line for balanced block detection."""
    out: List[str] = []
    i = 0
    in_str = False
    while i < len(line):
        ch = line[i]
        if in_str:
            if ch == "\\" and i + 1 < len(line):
                i += 2
                continue
            if ch == '"':
                in_str = False
            i += 1
            continue
        if ch == "#":
            break
        if ch == '"':
            in_str = True
            i += 1
            continue
        out.append(ch)
        i += 1
    return "".join(out)


def _net_block_delta(line: str) -> int:
    code = _strip_comments_and_strings(line)
    tokens = re.findall(r"\b(?:fn|if|while|for|struct|try|end)\b", code)
    delta = 0
    for tok in tokens:
        if tok == "end":
            delta -= 1
        else:
            delta += 1
    return delta


def format_source(source: str, *, indent_size: int = 4) -> str:
    """Normalize indentation and trailing whitespace in Rivet source code."""
    unit = " " * indent_size
    depth = 0
    result: List[str] = []
    blank_run = 0

    for raw_line in source.splitlines():
        stripped = raw_line.strip()
        if not stripped:
            blank_run += 1
            if blank_run <= 1:
                result.append("")
            continue
        blank_run = 0

        code = _strip_comments_and_strings(stripped)
        is_close = bool(_CLOSE_RE.match(code))
        is_mid = bool(_DEDENT_THEN_INDENT_RE.match(code))

        if is_close or is_mid:
            depth = max(0, depth - 1)

        result.append(f"{unit * depth}{stripped}")

        delta = _net_block_delta(stripped)
        if is_close:
            # First `end` was already subtracted above; apply remaining net change.
            depth = max(0, depth + delta + 1)
        elif is_mid:
            depth = max(0, depth + 1 + delta)
        else:
            depth = max(0, depth + delta)

    # Ensure single trailing newline.
    while result and result[-1] == "":
        result.pop()
    return "\n".join(result) + ("\n" if result else "")

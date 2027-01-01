"""Source code auto-formatter for Rivet (.rvt) files."""

from __future__ import annotations

import re
from typing import List


_OPEN_RE = re.compile(r"^(fn|if|while|for|struct|try)\b")
_DEDENT_THEN_INDENT_RE = re.compile(r"^(elif|else|catch|finally)\b")
_CLOSE_RE = re.compile(r"^end\b")
_INLINE_BLOCK_END_RE = re.compile(r"\bend\s*(#.*)?$")
_NATIVE_ENUM_RE = re.compile(r"^enum\s+[^\W\d]\w*(?:\s*\[|\s*$)")
_NATIVE_MATCH_RE = re.compile(r"^match\s+(?![\s=])")
_NATIVE_CASE_RE = re.compile(r"^case\s+(?![\s=])")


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


def _expression_function(code: str) -> bool:
    """Recognize a named expression-bodied function after its complete header.
    Equals signs in default arguments or strings do not close a block.
    """
    if not re.match(r"^fn\s+[^\W\d]\w*\s*(?:\[|\()",code):
        return False
    depth=0
    seen_params=False
    for i,ch in enumerate(code):
        if ch in "([{":
            if ch=="(" and depth==0:
                seen_params=True
            depth+=1
        elif ch in ")]}":
            depth=max(0,depth-1)
        elif ch=="=" and seen_params and depth==0:
            if (i==0 or code[i-1] not in "=!<>") and (i+1==len(code) or code[i+1]!="="):
                return True
    return False


def _net_block_delta(line: str) -> int:
    code = _strip_comments_and_strings(line)
    if re.match(r"^(?:trait|impl)\s+[^\W\d]\w*\b",code):
        return 1
    if re.match(r"^extern\s+fn\b", code):
        return 0
    tokens = re.findall(r"\b(?:fn|if|while|for|struct|try|end)\b", code)
    delta = 0
    for tok in tokens:
        if tok == "end":
            delta -= 1
        else:
            delta += 1
    return delta - (1 if _expression_function(code) else 0) + (1 if _NATIVE_ENUM_RE.match(code) or _NATIVE_MATCH_RE.match(code) else 0)


def format_source(source: str, *, indent_size: int = 4) -> str:
    """Normalize indentation and trailing whitespace in Rivet source code."""
    unit = " " * indent_size
    depth = 0
    result: List[str] = []
    blank_run = 0
    match_depths: List[int] = []
    trait_depth = None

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
        if re.match(r"^trait\s+[^\W\d]\w*\b",code):
            trait_depth=depth
        elif trait_depth is not None and is_close and depth == trait_depth+1:
            trait_depth=None

        if _NATIVE_CASE_RE.match(code) and match_depths:
            depth=match_depths[-1]+1
            result.append(f"{unit * depth}{stripped}")
            depth+=1
            continue
        if is_close and match_depths and depth in (match_depths[-1]+1,match_depths[-1]+2):
            depth=match_depths.pop()
            result.append(f"{unit * depth}{stripped}")
            continue
        if _NATIVE_MATCH_RE.match(code):
            match_depths.append(depth)
        if is_close or is_mid:
            depth = max(0, depth - 1)

        result.append(f"{unit * depth}{stripped}")

        delta = (0 if trait_depth is not None and re.match(r"^fn\s",code)
                 else _net_block_delta(stripped))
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

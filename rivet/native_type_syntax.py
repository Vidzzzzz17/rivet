"""Helpers for the parser's canonical named native type applications."""
from __future__ import annotations

def split_application(value: str):
    """Split Name[A,Box[B]] into name/arguments, or return None.

    Fixed arrays begin with '[' and are handled by the caller. The parser
    already guarantees well-formed bracket nesting, so this never evaluates
    source or slices a qualified type name at an inner dot.
    """
    if "[" not in value or value.startswith("["):
        return None
    name,rest=value.split("[",1)
    if not name or not rest.endswith("]"):
        raise ValueError("Malformed native type application")
    depth=0
    start=0
    arguments=[]
    inner=rest[:-1]
    for i,ch in enumerate(inner):
        if ch=="[":
            depth+=1
        elif ch=="]":
            depth-=1
            if depth<0:raise ValueError("Malformed native type application")
        elif ch=="," and depth==0:
            arguments.append(inner[start:i]);start=i+1
    arguments.append(inner[start:])
    if depth or not all(arguments):
        raise ValueError("Malformed native type application")
    return name,arguments

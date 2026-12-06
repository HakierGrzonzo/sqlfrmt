"""PostgreSQL formatter built on tree-sitter."""

import re

from .parser import SqlParseError, parse
from .printer import print_tree

__all__ = ["SqlParseError", "format_sql"]

_WS = re.compile(r"\s+")


def format_sql(src: str) -> str:
    """Format SQL source. Raises SqlParseError if the input does not parse."""
    out = print_tree(parse(src).root_node)
    # Safety net: formatting may only change whitespace and keyword case.
    if _WS.sub("", out).lower() != _WS.sub("", src).lower():
        raise RuntimeError("sqlfrmt bug: formatting changed the query's tokens")
    return out

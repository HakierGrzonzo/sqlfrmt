"""Parsing PostgreSQL with tree-sitter-sql, plus small workarounds for grammar gaps."""

import re
from functools import cache

import tree_sitter_sql
from tree_sitter import Language, Node, Parser, Tree

# tree-sitter-sql does not understand PostgreSQL's `DISTINCT ON (...)`. Before parsing we
# rewrite `DISTINCT ON (a, b) x` into `DISTINCT __distinct_on__(a, b), x`, which parses
# as an ordinary function call; the printer recognises the sentinel and prints it back.
DISTINCT_ON_SENTINEL = "__distinct_on__"


class SqlParseError(ValueError):
    """Raised when the input cannot be parsed without errors."""


@cache
def _parser() -> Parser:
    return Parser(Language(tree_sitter_sql.language()))


_LEX = re.compile(
    r"""
      (?P<ws>\s+)
    | (?P<comment>--[^\n]*|/\*.*?\*/)
    | (?P<dollar>\$(?P<tag>[A-Za-z_]\w*)?\$.*?\$(?P=tag)?\$)
    | (?P<string>[eE]?'(?:[^']|'')*')
    | (?P<qident>"(?:[^"]|"")*")
    | (?P<word>[A-Za-z_]\w*)
    | (?P<open>\()
    | (?P<close>\))
    | (?P<other>.)
    """,
    re.VERBOSE | re.DOTALL,
)


def _rewrite_distinct_on(src: str) -> str:
    toks = [(m.lastgroup, m.start(), m.end()) for m in _LEX.finditer(src)]
    # Significant tokens only (drop whitespace and comments).
    sig = [t for t in toks if t[0] not in ("ws", "comment")]
    edits: list[tuple[int, int, str]] = []
    for k in range(len(sig) - 2):
        a, b, c = sig[k], sig[k + 1], sig[k + 2]
        if (
            a[0] == "word" and src[a[1]:a[2]].upper() == "DISTINCT"
            and b[0] == "word" and src[b[1]:b[2]].upper() == "ON"
            and c[0] == "open"
        ):
            depth = 0
            for t in sig[k + 2:]:
                if t[0] == "open":
                    depth += 1
                elif t[0] == "close":
                    depth -= 1
                    if depth == 0:
                        edits.append((b[1], b[2], DISTINCT_ON_SENTINEL))
                        edits.append((t[2], t[2], ","))
                        break
    for start, end, text in sorted(edits, reverse=True):
        src = src[:start] + text + src[end:]
    return src


def _first_error(node: Node) -> Node | None:
    if node.is_error or node.is_missing:
        return node
    for child in node.children:
        if child.has_error or child.is_missing:
            found = _first_error(child)
            if found is not None:
                return found
    return None


def parse(src: str) -> Tree:
    """Parse SQL source, raising SqlParseError if tree-sitter reports any error."""
    tree = _parser().parse(_rewrite_distinct_on(src).encode())
    if tree.root_node.has_error:
        err = _first_error(tree.root_node)
        if err is not None:
            row, col = err.start_point
            raise SqlParseError(f"syntax error at line {row + 1}, column {col + 1}")
        raise SqlParseError("syntax error")
    return tree

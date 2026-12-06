"""Parsing PostgreSQL with tree-sitter-postgres (a port of PostgreSQL's own gram.y)."""

from functools import cache

import tree_sitter_postgres
from tree_sitter import Language, Node, Parser, Tree


class SqlParseError(ValueError):
    """Raised when the input cannot be parsed without errors."""


@cache
def _parser() -> Parser:
    return Parser(Language(tree_sitter_postgres.language()))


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
    tree = _parser().parse(src.encode())
    if tree.root_node.has_error:
        err = _first_error(tree.root_node)
        if err is not None:
            row, col = err.start_point
            raise SqlParseError(f"syntax error at line {row + 1}, column {col + 1}")
        raise SqlParseError("syntax error")
    return tree

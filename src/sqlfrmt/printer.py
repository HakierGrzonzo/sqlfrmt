"""Turn a tree-sitter-postgres syntax tree into formatted SQL text.

Layout: every clause keyword sits on its own line and its contents follow on lines
indented by two more spaces. Expressions stay on one line, except subqueries and window
specifications, which open a parenthesised block.

The grammar is a port of PostgreSQL's gram.y, so the tree has many single-child wrapper
nodes (`a_expr` -> `c_expr` -> `columnref` ...) and left-recursive lists
(`target_list` -> `target_list` `,` `target_el`); the helpers below see through both.
"""

from dataclasses import dataclass, field

from tree_sitter import Node

INDENT = 2

# Nodes that only group the clauses of a SELECT; their children are laid out as clauses.
SELECT_WRAPPERS = {
    "toplevel_stmt", "stmt", "SelectStmt", "PreparableStmt", "select_no_parens",
    "select_clause", "opt_sort_clause", "select_limit", "opt_select_limit",
    "opt_for_locking_clause",
}
CONDITION_CLAUSES = {"where_clause", "having_clause", "where_or_current_clause"}
# Clauses laid out as "KEYWORDS" then one item per line.
LIST_CLAUSES = {
    "sort_clause", "group_clause", "limit_clause", "offset_clause", "returning_clause",
    "opt_partition_clause", "window_clause",
}
CLAUSES = SELECT_WRAPPERS | CONDITION_CLAUSES | LIST_CLAUSES | {
    "simple_select", "from_clause", "values_clause", "for_locking_clause",
    "with_clause", "opt_with_clause",
}
# Nodes inside INSERT/UPDATE/... whose children belong to the statement's own sections.
SECTION_TRANSPARENT = {"insert_rest", "set_clause_list"}
# Keywords used as names (`note.owner`, `AS version`) keep their case, except in type names.
NAME_KEYWORD_WRAPPERS = {
    "unreserved_keyword", "col_name_keyword", "type_func_name_keyword",
    "reserved_keyword", "bare_label_keyword",
}
TYPE_NODES = {"Typename", "SimpleTypename", "GenericType", "ConstTypename", "func_type"}
# A "(" directly inside these attaches to the preceding name: f(x), NUMERIC(10, 2).
GLUE_PAREN_PARENTS = {
    "func_application", "func_expr_common_subexpr", "opt_type_modifiers", "opt_float",
    "CharacterWithLength", "BitWithLength", "ConstInterval", "opt_interval",
}
NO_SPACE_BEFORE = {".", ",", ")", "::", ";", "]", "["}
NO_SPACE_AFTER = {".", "(", "::", "["}


@dataclass
class _Tok:
    text: str
    glue_paren: bool = False  # for "(": attach to the previous token, as in f(x)
    line_comment: bool = False
    tight: bool = False  # no space after (unary minus)


def _is_keyword(node: Node) -> bool:
    return node.type.startswith("kw_")


def _upper_keyword(node: Node) -> bool:
    """Should this keyword leaf be uppercased (i.e. is it used as a keyword, not a name)?"""
    if not _is_keyword(node):
        return False
    parent = node.parent
    if parent is None or parent.type not in NAME_KEYWORD_WRAPPERS:
        return True
    for _ in range(4):  # a keyword-named type such as TEXT is still uppercased
        parent = parent.parent
        if parent is None:
            break
        if parent.type in TYPE_NODES:
            return True
    return False


def _keywordish(node: Node) -> bool:
    """A keyword, or a node made only of keywords (e.g. `LEFT OUTER`, `ON CONFLICT DO NOTHING`)."""
    if node.child_count == 0:
        return _upper_keyword(node)
    return all(_keywordish(c) for c in node.children)


def _unwrap(node: Node) -> Node:
    while node.child_count == 1:
        node = node.children[0]
    return node


def _flat(node: Node) -> list[Node]:
    """Children of a left-recursive list node, with nested same-type lists expanded."""
    if node.type.startswith("opt_") and node.child_count == 1:
        node = node.children[0]
    out: list[Node] = []
    for child in node.children:
        if child.type == node.type:
            out.extend(_flat(child))
        else:
            out.append(child)
    return out


def _text(node: Node) -> str:
    return node.text.decode()


@dataclass
class Writer:
    lines: list[tuple[int, list[str]]] = field(default_factory=list)
    _prev: _Tok | None = None

    @property
    def indent(self) -> int:
        return self.lines[-1][0] if self.lines else 0

    def line(self, indent: int) -> None:
        """Start a new line at `indent` (reuses the current line if it is still empty)."""
        if self.lines and not self.lines[-1][1]:
            self.lines[-1] = (indent, [])
        else:
            self.lines.append((indent, []))
        self._prev = None

    def blank(self) -> None:
        if self.lines and self.lines[-1][1]:
            self.lines.append((0, []))
            self.lines.append((0, []))

    def tok(self, tok: _Tok) -> None:
        if not self.lines:
            self.line(0)
        prev = self._prev
        if prev is not None and prev.line_comment:
            self.line(self.indent)
            prev = None
        parts = self.lines[-1][1]
        if prev is not None and self._space(prev, tok):
            parts.append(" ")
        parts.append(tok.text)
        self._prev = tok

    def word(self, text: str) -> None:
        self.tok(_Tok(text))

    def leaf(self, node: Node) -> None:
        text = _text(node)
        if _upper_keyword(node):
            text = text.upper()
        parent = node.parent
        glue = text == "(" and parent is not None and parent.type in GLUE_PAREN_PARENTS
        tight = (
            text in ("-", "+") and parent is not None and parent.child_count == 2
            and parent.children[0] == node
        )
        self.tok(_Tok(text, glue_paren=glue, tight=tight,
                      line_comment=node.type == "comment" and text.startswith("--")))

    @staticmethod
    def _space(prev: _Tok, cur: _Tok) -> bool:
        if prev.tight or cur.text in NO_SPACE_BEFORE or prev.text in NO_SPACE_AFTER:
            return False
        return not (cur.text == "(" and cur.glue_paren)

    def render(self) -> str:
        out = [(" " * indent + "".join(parts)).rstrip() for indent, parts in self.lines]
        while out and not out[-1]:
            out.pop()
        return "\n".join(out) + "\n"


class Printer:
    def __init__(self) -> None:
        self.w = Writer()

    # ---- entry point -----------------------------------------------------------

    def program(self, root: Node) -> str:
        after_statement = False
        for child in root.children:
            prev = child.prev_sibling
            if child.type == ";":
                self.w.leaf(child)
            elif child.type == "comment":
                if prev is not None and prev.end_point.row == child.start_point.row:
                    self.w.leaf(child)  # trailing comment stays on its line
                    continue
                if after_statement:
                    self.w.blank()
                self.w.line(0)
                self.w.leaf(child)
                after_statement = False
            else:
                if after_statement:
                    self.w.blank()
                self.clause(child, 0)
                after_statement = True
        return self.w.render()

    # ---- clauses ---------------------------------------------------------------

    def clause(self, node: Node, i: int) -> None:
        match node.type:
            case t if t in SELECT_WRAPPERS:
                self.wrapper(node, i)
            case "simple_select":
                self.simple_select(node, i)
            case "with_clause" | "opt_with_clause":
                self.with_(node, i)
            case "from_clause":
                self.from_(node, i)
            case "values_clause":
                self.values(node, i)
            case "for_locking_clause":
                self.w.line(i)
                self.expr(node)
            case "select_with_parens":
                self.w.line(i)
                self.block(node)
            case t if t in CONDITION_CLAUSES:
                self.condition_clause(node, i)
            case t if t in LIST_CLAUSES:
                self.list_clause(node, i)
            case ",":
                self.w.leaf(node)
            case "comment":
                self.w.line(i)
                self.w.leaf(node)
            case _ if node.child_count and (
                _keywordish(node.children[0]) or node.type.endswith("Stmt")
            ):
                self.sections(node, i)
            case _:
                self.w.line(i)
                self.expr(node)

    def wrapper(self, node: Node, i: int) -> None:
        """Children laid out as clauses; everything after a WITH list is indented."""
        for child in node.children:
            self.clause(child, i)
            if child.type in ("with_clause", "opt_with_clause"):
                i += INDENT

    def with_(self, node: Node, i: int) -> None:
        """`WITH [RECURSIVE]` then one CTE per line at +2."""
        node = _unwrap(node) if node.type == "opt_with_clause" else node
        self.w.line(i)
        for child in node.children:
            if child.type == "cte_list":
                for item in _flat(child):
                    if item.type == "common_table_expr":
                        self.cte(item, i + INDENT)
                    else:
                        self.clause(item, i + INDENT)
            elif child.type == "common_table_expr":
                self.cte(child, i + INDENT)
            else:
                self.w.leaf(child) if child.child_count == 0 else self.expr(child)

    def cte(self, node: Node, i: int) -> None:
        """`name AS [NOT] [MATERIALIZED] (` / body at +2 / `)`."""
        self.w.line(i)
        for child in node.children:
            if child.type == ")":
                self.w.line(i)
                self.w.leaf(child)
            elif child.type in SELECT_WRAPPERS or child.type.endswith("Stmt"):
                self.clause(child, i + INDENT)
            else:
                self.expr(child)

    def simple_select(self, node: Node, i: int) -> None:
        for child in node.children:
            match child.type:
                case "kw_select" | "kw_union" | "kw_intersect" | "kw_except":
                    self.w.line(i)  # set operators sit on their own line between operands
                    self.w.leaf(child)
                case "distinct_clause":
                    self.distinct(child, i)
                case "target_list" | "opt_target_list":
                    self.items(_flat(child), i + INDENT)
                case "set_quantifier" | "opt_all_clause":
                    self.expr(child)
                case _:
                    self.clause(child, i)

    def distinct(self, node: Node, i: int) -> None:
        """`DISTINCT` stays on the SELECT line; `DISTINCT ON (` opens a block."""
        if not any(c.type == "kw_on" for c in node.children):
            self.expr(node)
            return
        self.w.line(i + INDENT)
        for child in node.children:
            if child.type == "expr_list":
                self.items(_flat(child), i + 2 * INDENT)
            elif child.type == ")":
                self.w.line(i + INDENT)
                self.w.leaf(child)
            else:
                self.expr(child)

    def items(self, items: list[Node], i: int) -> None:
        """One item per line at indent `i`; commas stay attached to the previous item."""
        for item in items:
            if item.type == ",":
                self.w.leaf(item)
            else:
                self.w.line(i)
                self.expr(item)

    def sections(self, node: Node, i: int) -> None:
        """Generic keyword-led statement (INSERT, UPDATE, DELETE, DDL, ...).

        Runs of keywords start a line at `i`; other parts go on lines at `i + 2`, with
        adjacent parts (e.g. `t (a, b)`) sharing a line and commas starting a new one.
        """
        kids: list[Node] = []
        for child in node.children:
            kids.extend(_flat(child) if child.type in SECTION_TRANSPARENT else [child])
        prev = None
        for child in kids:
            if child.type in CLAUSES:
                self.clause(child, i)
                if child.type in ("with_clause", "opt_with_clause"):
                    i += INDENT
            elif _keywordish(child):
                if prev is None or not _keywordish(prev) or child.type == "kw_from":
                    self.w.line(i)
                self.expr(child)
            elif child.type == ",":
                self.w.leaf(child)
            elif child.type == "comment":
                self.w.line(i + INDENT)
                self.w.leaf(child)
            elif child.child_count and _keywordish(child.children[0]):
                self.sections(child, i)  # USING ..., ON CONFLICT (a) DO UPDATE SET ...
            else:
                if (prev is None or _keywordish(prev) or prev.type == ","
                        or prev.type in CLAUSES):
                    self.w.line(i + INDENT)
                self.expr(child)
            prev = child

    def from_(self, node: Node, i: int) -> None:
        for child in node.children:
            if child.type == "from_list":
                for item in _flat(child):
                    if item.type == ",":
                        self.w.leaf(item)
                    elif item.type == "comment":
                        self.w.line(i + INDENT)
                        self.w.leaf(item)
                    else:
                        self.table_ref(item, i)
            elif _is_keyword(child):
                self.w.line(i)
                self.w.leaf(child)
            else:
                self.clause(child, i)

    def table_ref(self, node: Node, i: int) -> None:
        inner = _unwrap(node)
        if inner.type == "joined_table" and inner.children[0].type == "table_ref":
            self.join(inner, i)
        else:
            self.w.line(i + INDENT)
            self.expr(node)

    def join(self, node: Node, i: int) -> None:
        """Left side as a FROM item, then `[LEFT ...] JOIN` / right side / `ON` condition."""
        kids = node.children
        self.table_ref(kids[0], i)
        self.w.line(i)
        for child in kids[1:]:
            if child.type == "table_ref":
                self.w.line(i + INDENT)
                self.expr(child)
            elif child.type == "join_qual":
                self.w.line(i + INDENT)
                for part in child.children:
                    if part.type == "kw_on":
                        self.w.leaf(part)
                    elif child.children[0].type == "kw_on":
                        self.condition(part, i + 2 * INDENT)
                    else:
                        self.expr(part)  # USING (a, b)
            else:
                self.expr(child)  # [NATURAL] [LEFT [OUTER]] JOIN

    def values(self, node: Node, i: int) -> None:
        """`VALUES` then one row per line."""
        self.w.line(i)
        prev = None
        for child in _flat(node):
            if child.type == "(" and prev is not None and (
                prev.type == "," or _is_keyword(prev)
            ):
                self.w.line(i + INDENT)
            self.expr(child)
            prev = child

    def condition_clause(self, node: Node, i: int) -> None:
        self.w.line(i)
        for child in node.children:
            if _is_keyword(child):
                self.w.leaf(child)
            elif child.type == "comment":
                self.w.line(i + INDENT)
                self.w.leaf(child)
            else:
                self.condition(child, i + INDENT)

    def condition(self, node: Node, i: int) -> None:
        """A boolean chain `a AND b AND c` is printed one operand/operator per line."""
        op = self._bool_op(node)
        if op is None:
            self.w.line(i)
            self.expr(node)
            return
        for k, operand in enumerate(self._flatten(node, op)):
            if k:
                self.w.line(i)
                self.w.word(op)
            self.w.line(i)
            self.expr(operand)

    @staticmethod
    def _bool_op(node: Node) -> str | None:
        node = _unwrap(node)
        if node.child_count == 3 and node.children[1].type in ("kw_and", "kw_or"):
            return node.children[1].type.removeprefix("kw_").upper()
        return None

    def _flatten(self, node: Node, op: str) -> list[Node]:
        if self._bool_op(node) != op:
            return [node]
        node = _unwrap(node)
        return self._flatten(node.children[0], op) + self._flatten(node.children[2], op)

    def list_clause(self, node: Node, i: int) -> None:
        self.w.line(i)
        started = False
        for child in node.children:
            if not started and _keywordish(child):
                self.expr(child)
                continue
            started = True
            if child.type in CLAUSES:
                self.clause(child, i)
            elif child.type == "," or _keywordish(child):
                self.expr(child)  # commas and trailing keywords continue the line
            elif child.type == "comment":
                self.w.line(i + INDENT)
                self.w.leaf(child)
            elif child.type.endswith("_list"):
                self.items(_flat(child), i + INDENT)
            else:
                self.w.line(i + INDENT)
                self.expr(child)

    # ---- expressions -----------------------------------------------------------

    def expr(self, node: Node) -> None:
        """Print an expression inline, expanding subqueries and window specs into blocks."""
        if node.child_count == 0:
            self.w.leaf(node)
        elif node.type == "select_with_parens" or (
            node.type == "window_specification"
            and any(c.type not in ("(", ")") for c in node.children)
        ):
            self.block(node)
        else:
            for child in node.children:
                self.expr(child)

    def block(self, node: Node) -> None:
        """`( ... )` whose contents are clauses: indented one level, `)` on its own line."""
        i = self.w.indent
        for child in node.children:
            if child.type == "(":
                self.w.leaf(child)
            elif child.type == ")":
                self.w.line(i)
                self.w.leaf(child)
            else:
                self.clause(child, i + INDENT)


def print_tree(root: Node) -> str:
    return Printer().program(root)

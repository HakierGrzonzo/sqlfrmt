"""Turn a tree-sitter-sql syntax tree into formatted SQL text.

Layout: every clause keyword sits on its own line and its contents follow on lines
indented by two more spaces. Expressions stay on one line, except subqueries and window
specifications, which open a parenthesised block.
"""

from dataclasses import dataclass, field

from tree_sitter import Node

from .parser import DISTINCT_ON_SENTINEL

INDENT = 2

# Clauses whose layout is "KEYWORDS" then one item per line.
LIST_CLAUSES = {"group_by", "order_by", "partition_by", "limit", "offset", "returning"}
CONDITION_CLAUSES = {"where", "having"}
CLAUSES = LIST_CLAUSES | CONDITION_CLAUSES | {
    "select", "from", "join", "lateral_join", "cross_join", "statement", "set_operation",
}
NO_SPACE_BEFORE = {".", ",", ")", "::", ";", "]"}
NO_SPACE_AFTER = {".", "(", "::", "["}


@dataclass
class _Tok:
    text: str
    glue_paren: bool = False  # for "(": attach to the previous token, as in f(x)
    line_comment: bool = False


def _is_keyword(node: Node) -> bool:
    return node.type.startswith("keyword_")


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
        if _is_keyword(node):
            text = text.upper()
        glue = False
        if text == "(" and node.parent is not None:
            prev = node.prev_sibling
            glue = node.parent.type == "invocation" or (
                prev is not None and prev.type == f"keyword_{node.parent.type}"
            )
        self.tok(_Tok(text, glue_paren=glue,
                      line_comment=node.type == "comment" and text.startswith("--")))

    @staticmethod
    def _space(prev: _Tok, cur: _Tok) -> bool:
        if cur.text in NO_SPACE_BEFORE or prev.text in NO_SPACE_AFTER:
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

    # ---- entry points ----------------------------------------------------------

    def program(self, root: Node) -> str:
        after_statement = False
        for child in root.children:
            prev = child.prev_sibling
            if child.type == ";":
                self.w.leaf(child)
            elif child.type in ("comment", "marginalia"):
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
                self.statement(child.children if child.type == "statement" else [child], 0)
                after_statement = True
        return self.w.render()

    def statement(self, children: list[Node], i: int) -> None:
        kids = list(children)
        if kids and kids[0].type == "keyword_with":
            self.w.line(i)
            k = 0
            while k < len(kids) and _is_keyword(kids[k]):  # WITH [RECURSIVE]
                self.w.leaf(kids[k])
                k += 1
            while k < len(kids) and kids[k].type in ("cte", ",", "comment"):
                if kids[k].type == "cte":
                    self.cte(kids[k], i + INDENT)
                elif kids[k].type == "comment":
                    self.w.line(i + INDENT)
                    self.w.leaf(kids[k])
                else:
                    self.w.leaf(kids[k])
                k += 1
            kids = kids[k:]
            i += INDENT
        for child in kids:
            self.clause(child, i)

    def cte(self, node: Node, i: int) -> None:
        """`name AS [NOT] [MATERIALIZED] (` / body at +2 / `)`."""
        self.w.line(i)
        for child in node.children:
            if child.type == ")":
                self.w.line(i)
                self.w.leaf(child)
            elif child.type == "statement":
                self.statement(child.children, i + INDENT)
            elif child.type in LIST_CLAUSES or child.type in ("select", "from"):
                self.clause(child, i + INDENT)
            else:
                self.expr(child)

    # ---- clauses ---------------------------------------------------------------

    def clause(self, node: Node, i: int) -> None:
        match node.type:
            case "select":
                self.select(node, i)
            case "from":
                self.from_(node, i)
            case "join" | "lateral_join" | "cross_join":
                self.join(node, i)
            case "statement":
                self.statement(node.children, i)
            case "set_operation":
                self.set_operation(node, i)
            case t if t in CONDITION_CLAUSES:
                self.condition_clause(node, i)
            case t if t in LIST_CLAUSES:
                self.list_clause(node, i)
            case ",":
                self.w.leaf(node)
            case _ if node.child_count and _is_keyword(node.children[0]):
                self.sections(node, i)
            case _:
                self.w.line(i)
                self.expr(node)

    def set_operation(self, node: Node, i: int) -> None:
        """Operands as clauses at `i`, `UNION [ALL]` on its own line between them."""
        prev_keyword = False
        for child in node.children:
            if _is_keyword(child):
                if not prev_keyword:
                    self.w.line(i)
                self.w.leaf(child)
                prev_keyword = True
            else:
                self.clause(child, i)
                prev_keyword = False

    def sections(self, node: Node, i: int) -> None:
        """Generic keyword-led statement (INSERT, UPDATE, DELETE, DDL, ...).

        Runs of keywords start a line at `i`; other parts go on lines at `i + 2`, with
        adjacent parts (e.g. `t (a, b)`) sharing a line and commas starting a new one.
        """
        prev = None
        for child in node.children:
            if child.type in CLAUSES:
                self.clause(child, i)
            elif _is_keyword(child):
                if prev is None or not _is_keyword(prev):
                    self.w.line(i)
                self.w.leaf(child)
            elif child.type == ",":
                self.w.leaf(child)
            else:
                if prev is None or _is_keyword(prev) or prev.type == "," or prev.type in CLAUSES:
                    self.w.line(i + INDENT)
                self.expr(child)
            prev = child

    def select(self, node: Node, i: int) -> None:
        self.w.line(i)
        exprs = None
        distinct = None
        for child in node.children:
            if child.type == "select_expression":
                exprs = child
            elif child.type == "keyword_distinct":
                distinct = child
            else:
                self.w.leaf(child) if child.child_count == 0 else self.expr(child)
        items = list(exprs.children) if exprs is not None else []
        on = self._distinct_on(items[0]) if items else None
        if distinct is not None and on is None:
            self.w.leaf(distinct)
        if on is not None:
            self.w.line(i + INDENT)
            self.w.leaf(distinct)
            self.w.word("ON")
            self.w.word("(")
            for arg in on.children:
                if arg.type == "parameter" or arg.type == "term":
                    self.w.line(i + 2 * INDENT)
                    self.expr(arg)
                elif arg.type == ",":
                    self.w.leaf(arg)
            self.w.line(i + INDENT)
            self.w.word(")")
            items = items[1:]
            if items and items[0].type == ",":
                items = items[1:]
        self.items(items, i + INDENT)

    @staticmethod
    def _distinct_on(term: Node) -> Node | None:
        value = term.child_by_field_name("value") if term.type == "term" else None
        if value is None or value.type != "invocation":
            return None
        name = value.children[0]
        if _text(name) == DISTINCT_ON_SENTINEL:
            return value
        return None

    def items(self, items: list[Node], i: int) -> None:
        """One item per line at indent `i`; commas stay attached to the previous item."""
        for item in items:
            if item.type == ",":
                self.w.leaf(item)
            else:
                self.w.line(i)
                self.expr(item)

    def from_(self, node: Node, i: int) -> None:
        for child in node.children:
            if child.type == "keyword_from":
                self.w.line(i)
                self.w.leaf(child)
            elif child.type in CLAUSES:
                self.clause(child, i)
            elif child.type == ",":
                self.w.leaf(child)
            else:
                self.w.line(i + INDENT)
                self.expr(child)

    def join(self, node: Node, i: int) -> None:
        self.w.line(i)
        seen_relation = False
        for child in node.children:
            if not seen_relation:
                if child.type == "relation" or not _is_keyword(child):
                    seen_relation = True
                    self.w.line(i + INDENT)
                    self.expr(child)
                else:
                    self.w.leaf(child)  # [LEFT|INNER|...] [OUTER] JOIN
            elif child.type == "keyword_on":
                self.w.line(i + INDENT)
                self.w.leaf(child)
            elif node.field_name_for_child(node.children.index(child)) == "predicate":
                self.condition(child, i + 2 * INDENT)
            elif _is_keyword(child):
                self.w.line(i + INDENT)
                self.w.leaf(child)
            else:
                self.expr(child)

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
        operands = self._flatten(node, op)
        for k, operand in enumerate(operands):
            if k:
                self.w.line(i)
                self.w.word(op)
            self.w.line(i)
            self.expr(operand)

    @staticmethod
    def _bool_op(node: Node) -> str | None:
        if node.type != "binary_expression":
            return None
        op = node.child_by_field_name("operator")
        if op is not None and op.type in ("keyword_and", "keyword_or"):
            return _text(op).upper()
        return None

    def _flatten(self, node: Node, op: str) -> list[Node]:
        if self._bool_op(node) != op:
            return [node]
        left = node.child_by_field_name("left")
        right = node.child_by_field_name("right")
        return self._flatten(left, op) + self._flatten(right, op)

    def list_clause(self, node: Node, i: int) -> None:
        self.w.line(i)
        started = False
        for child in node.children:
            if not started and _is_keyword(child):
                self.w.leaf(child)
                continue
            started = True
            if child.type in LIST_CLAUSES:
                self.clause(child, i)
            elif child.type == "," or _is_keyword(child):
                self.w.leaf(child)  # commas and trailing keywords continue the line
            else:
                self.w.line(i + INDENT)
                self.expr(child)

    # ---- expressions -----------------------------------------------------------

    def expr(self, node: Node) -> None:
        """Print an expression inline, expanding subqueries and window specs into blocks."""
        if node.child_count == 0:
            self.w.leaf(node)
        elif node.type == "subquery" or (
            node.type == "window_specification" and node.children[0].type == "("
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

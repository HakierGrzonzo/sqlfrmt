"""Property: formatting never changes the syntax tree, only whitespace and keyword case.

Run longer with `HYPOTHESIS_PROFILE=fuzz pytest tests/test_fuzz.py`.
"""

import re
from pathlib import Path

from hypothesis import assume, given
from hypothesis import strategies as st
from tree_sitter import Node

from sqlfrmt import SqlParseError, format_sql
from sqlfrmt.parser import parse

ROOT = Path(__file__).parent.parent


# --- the property ----------------------------------------------------------------------

def shape(node: Node, comments: list[str]) -> tuple:
    """The tree as nested tuples, comments left out (they are appended to `comments`)."""
    if node.child_count == 0:
        text = node.text.decode()
        return (node.type, text.lower() if node.type.startswith("kw_") else text)
    children = []
    for child in node.children:
        if child.type == "comment":
            comments.append(child.text.decode().rstrip())
        else:
            children.append(shape(child, comments))
    return (node.type, *children)


def tree_of(src: str) -> tuple[tuple, list[str]]:
    comments: list[str] = []
    return shape(parse(src).root_node, comments), comments


def check(src: str) -> None:
    try:
        before = tree_of(src)
    except SqlParseError:
        assume(False)
    out = format_sql(src)
    after = tree_of(out)
    assert after[1] == before[1], f"comments changed:\n{out}"
    assert after[0] == before[0], f"tree shape changed:\n{out}"
    assert format_sql(out) == out, "not idempotent"


# --- generated queries -----------------------------------------------------------------

# Includes keywords usable as names, to exercise keyword-vs-name casing.
NAMES = ["a", "b", "t", "u", "note", "Id", "version", "owner", "text", "name", "level"]
name = st.sampled_from(NAMES)
qualified = st.one_of(name, st.builds(lambda t, c: f"{t}.{c}", name, name))
string = st.sampled_from(["'x'", "'x y'", "'distinct on (x)'", "'-- no'", "'it''s'", "''"])
number = st.sampled_from(["0", "1", "42", "3.5", "$1"])
cast_type = st.sampled_from(["int", "text", "numeric(10, 2)", "uuid", "varchar(3)",
                             "action_status", "timestamp with time zone"])
compare = st.sampled_from(["=", "<>", "<", ">=", "is distinct from"])
order_item = st.builds(lambda e, d, n: f"{e}{d}{n}", qualified,
                       st.sampled_from(["", " asc", " desc"]),
                       st.sampled_from(["", " nulls first", " nulls last"]))


def comma(items: st.SearchStrategy[str], min_size: int = 1, max_size: int = 3):
    return st.lists(items, min_size=min_size, max_size=max_size).map(", ".join)


SIMPLE = re.compile(r"[\w.$']+")


def opt(strategy: st.SearchStrategy[str]) -> st.SearchStrategy[str]:
    return st.one_of(st.just(""), strategy)


atom = st.one_of(
    qualified, string, number,
    st.builds(lambda e, t: f"{e}::{t}", qualified | number, cast_type),
    st.just("count(*)"),
    st.builds(lambda f, args: f"{f}({args})", st.sampled_from(["coalesce", "lower", "f"]),
              comma(qualified)),
    st.builds(lambda parts, orders: f"row_number() over ({parts}{orders})",
              opt(comma(qualified).map(lambda s: f"partition by {s} ")),
              comma(order_item).map(lambda s: f"order by {s}")),
)


class Layer:
    """Expressions and SELECTs that may contain subqueries from the layer below (if any)."""

    def __init__(self, below: Layer | None = None):
        subquery = below and below.select.map(lambda s: f"({s})")

        def extend(children: st.SearchStrategy[str]) -> st.SearchStrategy[str]:
            # Operands of comparisons, arithmetic, unary ops and IS NULL are parenthesised
            # when compound: `a < not b` and `a < b < c` are not valid PostgreSQL.
            operand = children.map(lambda e: e if SIMPLE.fullmatch(e) else f"({e})")
            options = [
                st.builds(lambda a, op, b: f"{a} {op} {b}", operand, compare, operand),
                st.builds(lambda a, op, b: f"{a} {op} {b}", children,
                          st.sampled_from(["and", "or"]), children),
                st.builds(lambda a, op, b: f"{a} {op} {b}", operand,
                          st.sampled_from(["+", "*", "||"]), operand),
                operand.map(lambda e: f"not {e}"),
                operand.map(lambda e: f"-{e}"),
                children.map(lambda e: f"({e})"),
                st.builds(lambda c, a, b: f"case when {c} then {a} else {b} end",
                          children, children, children),
                st.builds(lambda e, vs: f"{e} in ({vs})", qualified, comma(number)),
                operand.map(lambda e: f"{e} is null"),
            ]
            if subquery is not None:
                options += [
                    st.builds(lambda e, s: f"{e} in {s}", qualified, subquery),
                    subquery.map(lambda s: f"exists {s}"),
                ]
            return st.one_of(options)

        self.expr = expr = st.recursive(atom, extend, max_leaves=6)
        self.target = target = st.one_of(
            st.just("*"), expr, st.builds(lambda e, a: f"{e} as {a}", expr, name))
        items = [name, st.builds(lambda t, a: f"{t} as {a}", name, name)]
        if subquery is not None:
            items.append(st.builds(lambda s, a: f"{s} as {a}", subquery, name))
        self.from_item = from_item = st.one_of(items)
        join = st.builds(lambda kind, item, cond: f" {kind} {item} on {cond}",
                         st.sampled_from(["join", "left join", "left outer join", "inner join",
                                          "right join", "full outer join"]), from_item, expr)
        from_clause = st.builds(lambda items, joins: f" from {items}{''.join(joins)}",
                                comma(from_item), st.lists(join, max_size=2))
        # A SELECT without ORDER BY / LIMIT / locking, so it can be a UNION arm.
        self.core = st.builds(
            lambda d, targets, f, w, g, h: f"select {d}{targets}{f}{w}{g}{h}",
            st.sampled_from(["", "distinct "])
            | comma(qualified).map(lambda s: f"distinct on ({s}) "),
            comma(target),
            opt(from_clause),
            opt(expr.map(lambda e: f" where {e}")),
            opt(comma(qualified).map(lambda s: f" group by {s}")),
            opt(expr.map(lambda e: f" having {e}")),
        )
        tail = st.builds(
            lambda o, lim, off, lock: f"{o}{lim}{off}{lock}",
            opt(comma(order_item).map(lambda s: f" order by {s}")),
            opt(number.map(lambda n: f" limit {n}")),
            opt(number.map(lambda n: f" offset {n}")),
            opt(st.sampled_from([" for update", " for share", " for update of t skip locked",
                                 " for no key update nowait"])),
        )
        self.select = st.builds(lambda arms, t: arms + t,
                                st.one_of(self.core, st.builds(
                                    lambda a, op, b: f"{a} {op} {b}", self.core,
                                    st.sampled_from(["union", "union all"]), self.core)),
                                tail)


# Subqueries nest at most two levels deep.
top = Layer(Layer(Layer()))
expr, target, from_item, simple_select = top.expr, top.target, top.from_item, top.select
select_stmt = st.one_of(
    simple_select,
    st.builds(lambda r, ctes, body: f"with {r}{ctes} {body}",
              st.sampled_from(["", "recursive "]),
              comma(st.builds(lambda n, s: f"{n} as ({s})", name, simple_select), max_size=2),
              simple_select),
)
insert_stmt = st.builds(
    lambda t, cols, src, conflict, ret: f"insert into {t} ({cols}) {src}{conflict}{ret}",
    name, comma(name),
    st.one_of(comma(comma(expr).map(lambda r: f"({r})")).map(lambda r: f"values {r}"),
              simple_select),
    opt(st.just(" on conflict do nothing")),
    opt(comma(target).map(lambda s: f" returning {s}")),
)
update_stmt = st.builds(
    lambda t, sets, f, w, ret: f"update {t} set {sets}{f}{w}{ret}",
    name, comma(st.builds(lambda c, e: f"{c} = {e}", name, expr)),
    opt(comma(from_item).map(lambda s: f" from {s}")),
    opt(expr.map(lambda e: f" where {e}")),
    opt(comma(target).map(lambda s: f" returning {s}")),
)
delete_stmt = st.builds(lambda t, w: f"delete from {t}{w}", name,
                        opt(expr.map(lambda e: f" where {e}")))
# deferred() keeps the strategy's repr short; the expanded one is megabytes long.
statement = st.deferred(
    lambda: st.one_of(select_stmt, select_stmt, insert_stmt, update_stmt, delete_stmt))


# --- re-spacing real queries -----------------------------------------------------------

TOKEN = re.compile(r"""
    --[^\n]*            # line comment
  | /\*.*?\*/           # block comment
  | '(?:[^']|'')*'      # string
  | "(?:[^"]|"")*"      # quoted identifier
  | \$\d+               # parameter
  | [A-Za-z_][\w$]*     # word
  | \d+(?:\.\d+)?       # number
  | ::|<>|<=|>=|!=|\|\| # multi-char operators
  | \S                  # anything else
""", re.VERBOSE | re.DOTALL)
WORD = re.compile(r"[A-Za-z_]\w*")


def tokenize(sql: str) -> list[str]:
    return TOKEN.findall(sql)


separator = st.one_of(
    st.just(" "),
    st.text(alphabet=" \t\n", min_size=1, max_size=4),
    st.just(" /* c */ "),
    st.just(" -- c\n"),
)


@st.composite
def respaced(draw, tokens_of: st.SearchStrategy[list[str]]) -> str:
    """Rejoin tokens with random whitespace/comments and random keyword-ish casing."""
    tokens = draw(tokens_of)
    out = []
    for i, tok in enumerate(tokens):
        if i:
            out.append(draw(separator))
        if WORD.fullmatch(tok):
            tok = draw(st.sampled_from([tok, tok.lower(), tok.upper()]))
        out.append(tok)
        if tok.startswith("--"):
            out.append("\n")
    return "".join(out)


CORPUS = [ROOT / "target.sql", *sorted((ROOT / "tests" / "fixtures").glob("*.in.sql"))]
corpus_statements = [
    s for path in CORPUS
    for s in re.split(r";\s*(?=\S)", path.read_text()) if s.strip()
]


@given(respaced(st.lists(statement, min_size=1, max_size=3)
                .map(lambda ss: tokenize("; ".join(ss)))))
def test_fuzz_generated(src):
    check(src)


@given(respaced(st.sampled_from(corpus_statements).map(tokenize)))
def test_fuzz_perturbed(src):
    check(src)

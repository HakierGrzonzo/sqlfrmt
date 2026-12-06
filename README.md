# sqlfrmt

A PostgreSQL query formatter built on [tree-sitter](https://tree-sitter.github.io/) and
[tree-sitter-postgres](https://pypi.org/project/tree-sitter-postgres/), a port of PostgreSQL's
own grammar.

Every clause keyword goes on its own line, with its contents on the lines below, indented two
spaces. Expressions stay on one line, except subqueries and window specifications, which open
an indented parenthesised block. Keywords are uppercased; keywords used as names
(`note.owner`, `AS version`) keep their case.

```console
$ echo "select a, count(*) from t where b = 1 group by a" | sqlfrmt
SELECT
  a,
  count(*)
FROM
  t
WHERE
  b = 1
GROUP BY
  a
```

Formatting only ever changes whitespace and keyword case. If it would change anything else,
sqlfrmt raises an error instead of producing output.

## Installation

Requires Python 3.14+.

```sh
pipx install sqlfrmt   # or: pip install sqlfrmt
```

## Usage

```sh
sqlfrmt [FILE ...]          # print formatted files (or stdin) to stdout
sqlfrmt -w FILE ...         # rewrite files in place (alias: -i, --in-place)
sqlfrmt --check FILE ...    # exit 1 if any file would be reformatted
```

Exit codes: `0` success, `1` `--check` found unformatted input, `2` a file failed to parse.

From Python:

```python
from sqlfrmt import format_sql, SqlParseError

format_sql("select a from t")  # 'SELECT\n  a\nFROM\n  t\n'
```

## Development

```sh
poetry install
poetry run pytest           # tests, including a short fuzz run
poetry run ruff check
```

`tests/fixtures/*.in.sql` / `*.out.sql` pairs are golden tests. `tests/test_fuzz.py` uses
[Hypothesis](https://hypothesis.readthedocs.io/) to check, on generated queries and on
re-spaced versions of the fixtures, that the formatted output parses to the same syntax tree
as the input, keeps all comments, and is stable when formatted again. For a long fuzz run:

```sh
HYPOTHESIS_PROFILE=fuzz poetry run pytest tests/test_fuzz.py
```

## License

GPL-3.0-only, see [LICENSE](LICENSE).

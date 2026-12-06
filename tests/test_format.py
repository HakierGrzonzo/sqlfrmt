import re
from pathlib import Path

import pytest

from sqlfrmt import SqlParseError, format_sql
from sqlfrmt.cli import main

ROOT = Path(__file__).parent.parent
FIXTURES = Path(__file__).parent / "fixtures"
TARGET = (ROOT / "target.sql").read_text()


def rstrip_lines(text: str) -> str:
    return "\n".join(line.rstrip() for line in text.splitlines()) + "\n"


def one_line(sql: str) -> str:
    return re.sub(r"\s+", " ", sql).strip()


@pytest.mark.parametrize(
    "src",
    [TARGET, one_line(TARGET), one_line(TARGET).lower()],
    ids=["as-is", "one-line", "one-line-lowercase"],
)
def test_target(src):
    assert format_sql(src) == rstrip_lines(TARGET)


@pytest.mark.parametrize("name", sorted(p.name.removesuffix(".in.sql")
                                        for p in FIXTURES.glob("*.in.sql")))
def test_fixture(name):
    src = (FIXTURES / f"{name}.in.sql").read_text()
    expected = (FIXTURES / f"{name}.out.sql").read_text()
    assert format_sql(src) == expected


@pytest.mark.parametrize("path", [ROOT / "target.sql", *FIXTURES.glob("*.sql")],
                         ids=lambda p: p.name)
def test_idempotent(path):
    once = format_sql(path.read_text())
    assert format_sql(once) == once


def test_distinct_on_inside_string_untouched():
    out = format_sql("select 'distinct on (x)' from t")
    assert "'distinct on (x)'" in out


def test_parse_error():
    with pytest.raises(SqlParseError):
        format_sql("select from where (")


def test_cli_check(tmp_path, capsys):
    f = tmp_path / "q.sql"
    f.write_text("select a from t")
    assert main(["--check", str(f)]) == 1
    assert main(["-i", str(f)]) == 0
    assert main(["--check", str(f)]) == 0
    assert f.read_text() == "SELECT\n  a\nFROM\n  t\n"


def test_cli_write(tmp_path):
    f = tmp_path / "q.sql"
    f.write_text("select a from t")
    assert main(["-w", str(f)]) == 0
    assert f.read_text() == "SELECT\n  a\nFROM\n  t\n"
    with pytest.raises(SystemExit):
        main(["-w"])
    with pytest.raises(SystemExit):
        main(["-w", "--check", str(f)])

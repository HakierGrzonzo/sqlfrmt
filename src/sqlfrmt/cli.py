"""Command line interface: `sqlfrmt [FILE ...] [-w] [--check]`."""

import argparse
import sys
from pathlib import Path

from . import SqlParseError, format_sql


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="sqlfrmt", description="Format PostgreSQL queries.")
    ap.add_argument("files", nargs="*", type=Path, help="files to format (default: stdin)")
    mode = ap.add_mutually_exclusive_group()
    mode.add_argument("-w", "--write", "-i", "--in-place", dest="in_place", action="store_true",
                      help="rewrite files in place")
    mode.add_argument("--check", action="store_true",
                      help="exit 1 if any file is not formatted, write nothing")
    args = ap.parse_args(argv)

    if not args.files:
        if args.in_place:
            ap.error("-w/--write needs at least one file")
        src = sys.stdin.read()
        try:
            out = format_sql(src)
        except SqlParseError as e:
            print(f"sqlfrmt: <stdin>: {e}", file=sys.stderr)
            return 2
        if args.check:
            return int(out != src)
        sys.stdout.write(out)
        return 0

    status = 0
    for path in args.files:
        src = path.read_text()
        try:
            out = format_sql(src)
        except SqlParseError as e:
            print(f"sqlfrmt: {path}: {e}", file=sys.stderr)
            status = 2
            continue
        if args.check:
            if out != src:
                print(f"would reformat {path}", file=sys.stderr)
                status = max(status, 1)
        elif args.in_place:
            if out != src:
                path.write_text(out)
        else:
            sys.stdout.write(out)
    return status


if __name__ == "__main__":
    sys.exit(main())

import argparse
from contextlib import redirect_stdout
from importlib import import_module
from pathlib import Path
import sys
import tomllib

from .schema import generate_sql
from .stubs import generate_stub


def main():
    parser = argparse.ArgumentParser(prog="python -m record")
    commands = parser.add_subparsers(dest="command", required=True)
    schema = commands.add_parser("schema", help="Print SQL from a TOML schema")
    schema.add_argument("path", type=Path)
    schema.add_argument("--dialect", choices=["sqlite", "postgresql"], required=True)
    stubs = commands.add_parser("stubs", help="Print a typing stub for an importable model module")
    stubs.add_argument("module")
    args = parser.parse_args()
    if args.command == "stubs":
        try:
            with redirect_stdout(sys.stderr):
                stub = generate_stub(import_module(args.module))
            print(stub, end="")
        except (ImportError, OSError, TypeError, ValueError) as error:
            parser.error(str(error))
        return
    try:
        with args.path.open("rb") as file:
            sql = generate_sql(tomllib.load(file), args.dialect)
    except (OSError, KeyError, TypeError, ValueError) as error:
        parser.error(str(error))
    print(sql)


if __name__ == "__main__":
    main()

import argparse
from pathlib import Path
import tomllib

from .schema import generate_sql


def main():
    parser = argparse.ArgumentParser(prog="python -m record")
    commands = parser.add_subparsers(dest="command", required=True)
    schema = commands.add_parser("schema", help="Print SQL from a TOML schema")
    schema.add_argument("path", type=Path)
    schema.add_argument("--dialect", choices=["sqlite", "postgresql"], required=True)
    args = parser.parse_args()
    try:
        with args.path.open("rb") as file:
            sql = generate_sql(tomllib.load(file), args.dialect)
    except (OSError, KeyError, TypeError, ValueError) as error:
        parser.error(str(error))
    print(sql)


if __name__ == "__main__":
    main()

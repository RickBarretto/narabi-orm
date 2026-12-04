"""Register the Narabi command tree and report CLI failures.

Cyclopts dispatches terminal commands to project, schema, and migration
handlers. Users can inspect configuration or preview a migration through
the same planning APIs that execute their changes. Expected failures are
reported on standard error with a nonzero exit status.
"""

import sys

from cyclopts import App

from .core.migrations import MigrationError
from .core.migrations.commands import create, diff, history, migrate, rollback, status
from .core.project.commands import console, doctor, init, inventory, seed, stubs
from .core.schema.commands import dump_schema, infer, load_models, load_schema, schema
from .driver._optional import MissingDriverError

app = App(name="narabi", help="Manage Narabi models and database migrations.")
migration = App(name="migration", help="Generate editable Python migrations.")
privacy = App(name="privacy", help="Inspect field classifications.")
schema_app = App(name="schema", help="Preview, dump, and load database schemas.")
app.command(migration)
app.command(privacy)
app.command(schema_app)


def _register_commands() -> None:
    """Expose the command summaries in the CLI help.

    Examples
    --------

        >>> from unittest.mock import patch
        >>> isolated = App(name="narabi")
        >>> with patch("narabi.cli.app", isolated), patch("narabi.cli.schema_app", App()), patch(
        ...     "narabi.cli.migration", App()
        ... ), patch("narabi.cli.privacy", App()):
        ...     _register_commands()
        >>> isolated["doctor"].help
        'Check configuration, model discovery and database connectivity.'
    """
    for command in (init, stubs, diff, migrate, rollback, history, status, seed, doctor, console):
        app.command(command, help=(command.__doc__ or "").partition("\n")[0])
    schema_app.default(schema)
    for command, name in ((load_models, None), (dump_schema, "dump"), (load_schema, "load"), (infer, None)):
        schema_app.command(command, name=name, help=(command.__doc__ or "").partition("\n")[0])
    migration.command(create, help=(create.__doc__ or "").partition("\n")[0])
    privacy.command(inventory, help=(inventory.__doc__ or "").partition("\n")[0])


_register_commands()


def main() -> None:
    """Run the CLI and report expected failures with an error exit status.

    Examples
    --------

        >>> from contextlib import redirect_stderr
        >>> from io import StringIO
        >>> from unittest.mock import patch
        >>> error = StringIO()
        >>> with patch("narabi.cli.app", side_effect=MigrationError("Invalid history")), redirect_stderr(error):
        ...     try:
        ...         main()
        ...     except SystemExit as result:
        ...         assert result.code == 1
        >>> error.getvalue().strip()
        'Error: Invalid history'
    """
    try:
        app()
    except (MigrationError, MissingDriverError, ValueError, OSError, ImportError, KeyError) as error:
        print(f"Error: {error}", file=sys.stderr)
        raise SystemExit(1) from None

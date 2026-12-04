"""Load optional database packages only when a connection needs them.

>>> load_driver("math", "sqlite").sqrt(4)
2.0
"""

from importlib import import_module


class MissingDriverError(RuntimeError):
    """A configured database driver is missing from the installation.

    >>> isinstance(MissingDriverError("missing driver"), RuntimeError)
    True
    """


def load_driver(module, extra):
    """Import an optional driver and provide an install hint if it is missing.

    >>> load_driver("narabi_missing_example_driver", "sqlite")
    Traceback (most recent call last):
    ...
    narabi.driver._optional.MissingDriverError: Install narabi-orm[sqlite] to use narabi_missing_example_driver
    """
    try:
        return import_module(module)
    except ModuleNotFoundError as error:
        if error.name != module:
            raise
        raise MissingDriverError(f"Install narabi-orm[{extra}] to use {module}") from error

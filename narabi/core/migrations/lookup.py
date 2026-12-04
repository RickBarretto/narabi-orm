"""Apply enum lookup data as part of a structural migration."""

from ..database import identifier
from .errors import MigrationError


def lookup_rows(mapping):
    updated = []
    names = set()
    values = set()
    for key, (name, value) in mapping.items():
        if type(key) is not int or not 0 <= key < 2**31:
            raise ValueError("Enum lookup IDs must be nonnegative 32-bit integers")
        if not isinstance(name, str) or not name.isidentifier():
            raise ValueError("Invalid enum member name")
        if (type(value) not in (int, str) or (isinstance(value, str) and "\0" in value)
                or (isinstance(value, int) and not -(2**31) <= value < 2**31)):
            raise ValueError("Expected a text or 32-bit integer enum value")
        if name in names:
            raise ValueError(f"Duplicate enum member name {name}")
        if value in values:
            raise ValueError(f"{name}: duplicate enum value {value!r}")
        names.add(name)
        values.add(value)
        updated.append((key, name, value))
    return tuple(sorted(updated))


async def apply_lookup(database, before, after):
    if after is None or after.lookup is None or (before and before.lookup == after.lookup):
        return
    old = {key: (name, value) for key, name, value in before.lookup or ()} if before else {}
    new = {key: (name, value) for key, name, value in after.lookup}
    changed = [key for key in old.keys() & new.keys() if old[key] != new[key]]
    table = identifier(after.name)
    bind = database.placeholder
    names = {name for name, _ in (*old.values(), *new.values())}
    values = {value for _, value in (*old.values(), *new.values())}
    integer = next(column for column in after.columns if column.name == "value").kind == "integer"
    candidate = -(2**31) if integer else 0

    # Stage all modified rows before applying any final values. Both types
    # retain their UNIQUE constraints, including during value swaps.
    for key in sorted(changed):
        temp_name = f"__narabi_enum_{key}"
        while temp_name in names:
            temp_name += "_"
        names.add(temp_name)
        while (candidate if integer else str(candidate)) in values:
            candidate += 1
        if integer and candidate >= 2**31:
            raise MigrationError("No temporary integer value is available for the enum edit")
        value = candidate if integer else str(candidate)
        candidate += 1
        await database.execute(f"UPDATE {table} SET name = {bind}, value = {bind} WHERE id = {bind}",
                               (temp_name, value, key))
    for key in sorted(old.keys() - new.keys()):
        await database.execute(f"DELETE FROM {table} WHERE id = {bind}", (key,))
    for key in sorted(changed):
        await database.execute(f"UPDATE {table} SET name = {bind}, value = {bind} WHERE id = {bind}",
                               (*new[key], key))
    for key in sorted(new.keys() - old.keys()):
        await database.execute(f"INSERT INTO {table} (id, name, value) VALUES ({bind}, {bind}, {bind})",
                               (key, *new[key]))


async def lookup_drift(database, schema):
    from .diff import Change

    changes = []
    for table in schema.tables:
        if table.lookup is None:
            continue
        rows = await database.execute(
            f"SELECT id, name, value FROM {identifier(table.name)} ORDER BY id", fetch=True,
        )
        if tuple(rows) != table.lookup:
            changes.append(Change("change_lookup", table.name))
    return tuple(changes)

ORM feasibility
===============

The prototype uses attrs to construct models in place. Bracket-style field
annotations resolve into Python types and metadata at runtime, including nested
markers, literal bounds, and nullable fields. The registry resolves forward
references in either declaration order. Relationship attributes build immutable
relations. Constructing or composing a relation performs zero I/O, and each
await calls the in-memory executor once.


Reproduce the checks
--------------------

With the locked test and development dependencies installed, run the checks
from the repository root.

~~~~ sh
uv run --no-sync python -m unittest discover -s tests -v
PYTHONPATH=tests uv run --no-sync python -m feasibility.check_typing
~~~~

The probe runs ty with Python 3.12 semantics and reports the version and
diagnostics. It writes fixture files and generated declarations to a temporary
directory.


ty 1.1.0 results
----------------

| Check                                          | Result                                                                                                                                                                                                                            |
| ---------------------------------------------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Decorator object with a plain typed field | ty reports that `object.__init__` has no `name` parameter. |
| Function decorator using `dataclass_transform` | ty accepts the correct constructor argument and rejects the wrong type. |
| Bracket-style source fields | ty rejects bare numeric generic arguments and treats `Unique[str]` as a wrapper type. |
| Imported models without a generated stub | ty reports missing constructor parameters, lookup and save methods, and the class relation. |
| Imported models with a generated stub | The lookup and relation type assertions pass. ty reports the two intentional misuses. |

The stub's `find` and `save` signatures are proposed interfaces exercised by
static checks. The prototype executes relation reads against a fake executor.


Milestone 1 recommendation
--------------------------

Keep bracket-style model declarations and generate model stubs for callers.
Use resolved field metadata to emit concrete field and constructor types. Extend
the generator alongside production methods so the declarations match runtime
behavior. Keep authored-module typing open as a separate design issue. A sibling
stub helps importing code, while ty still checks the original annotations
when it analyzes the model source directly.

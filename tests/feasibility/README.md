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

With the normal test dependencies and `pyright==1.1.408` installed in the active
environment, run the following from the repository root.

~~~~ sh
python -m unittest discover -s tests -v
(cd tests && python -m feasibility.check_typing)
~~~~

The typing probe prints the version and diagnostic details. Each run invokes
`pyright --pythonpath <active-python> --pythonversion 3.12 --outputjson <fixture-file>`.
It writes fixture files and generated declarations to a temporary directory.


Pyright 1.1.408 results
-----------------------

| Check                                          | Result                                                                                                                                                                                                                            |
| ---------------------------------------------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Decorator object with a plain typed field      | Pyright reports no constructor parameter for the field.                                                                                                                                                                           |
| Function decorator using `dataclass_transform` | Pyright accepts the correct constructor argument and rejects the wrong type.                                                                                                                                                      |
| Bracket-style source fields                    | Pyright rejects bare numeric generic arguments and treats `Unique[str]` as a wrapper type when the model source is checked.                                                                                                       |
| Imported models without a generated stub       | Pyright reports missing constructor parameters, lookup and save methods, and the class relation. It sees the authored relationship method as a callable.                                                                          |
| Imported models with a generated stub          | Pyright infers `Book \\\| None` from the awaited lookup, `Relation[Book]` from the class and relationship attributes, and `list[Book]` from awaiting the relationship. The only diagnostics are the two intentional misuse cases. |

The stub's `find` and `save` signatures are proposed interfaces exercised by
static checks. The prototype executes relation reads against a fake executor.


Milestone 1 recommendation
--------------------------

Keep bracket-style model declarations and generate model stubs for callers.
Use resolved field metadata to emit concrete field and constructor types. Extend
the generator alongside production methods so the declarations match runtime
behavior. Keep authored-module typing open as a separate design issue. A sibling
stub helps importing code, while Pyright still checks the original annotations
when it analyzes the model source directly.

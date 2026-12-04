"""Emit typing declarations for source modules containing Narabi models."""

import ast
import inspect
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from copy import deepcopy
from types import ModuleType
from typing import Any, cast, get_args, get_origin

import attrs

from .fields import Field
from .query.relation import Relation
from .query.scopes import Scope
from .relations.relationships import HasMany

type _Render = Callable[[object], str]
type _Method = ast.FunctionDef | ast.AsyncFunctionDef
type _ScopeDeclarations = Sequence[tuple[ast.FunctionDef, Scope]]

_API = """
from decimal import Decimal as _RecordDecimal
from collections.abc import Iterable as _RecordIterable, Mapping as _RecordMapping
from typing import Any as _RecordAny, ClassVar as _RecordClassVar, Self as _RecordSelf
from typing import TypeVar as _RecordTypeVar
from narabi import Database as _RecordDatabase, Relation as _RecordRelation
from narabi import ValidationResult as _RecordValidation
from narabi.query.expressions import Descending as _RecordDescending, Field as _RecordField
from narabi.query.expressions import Predicate as _RecordPredicate
from narabi.relations.references import Reference as _RecordReference
from narabi.query.relation import _Scalar as _RecordScalar

_RecordProjection = _RecordTypeVar("_RecordProjection")
"""

_RECORD_METHODS = """
async def validate(self) -> _RecordValidation: ...
def to_dict(self, *, include_private: bool = ...) -> dict[str, _RecordAny]: ...
def to_json(self, *, include_private: bool = ...) -> str: ...
@classmethod
def from_dict(cls, data: _RecordMapping[str, _RecordAny]) -> _RecordSelf: ...
@classmethod
def from_record(cls, source: object) -> _RecordSelf: ...
"""

_TABLE_METHODS = """
all: _RecordClassVar[{class_relation}]
count: _RecordClassVar[_RecordScalar[int]]
exists: _RecordClassVar[_RecordScalar[bool]]
@classmethod
async def avg(cls, field: str | _RecordField, *, db: _RecordDatabase | None = None) -> float | _RecordDecimal | None: ...
@classmethod
async def sum(cls, field: str | _RecordField, *, db: _RecordDatabase | None = None) -> int | float | _RecordDecimal | None: ...
@classmethod
def where(cls, *predicates: _RecordPredicate, db: _RecordDatabase | None = None, **values: object) -> {method_relation}: ...
@classmethod
def order_by(cls, name: str | _RecordField | _RecordDescending, *, descending: bool = False, db: _RecordDatabase | None = None) -> {method_relation}: ...
@classmethod
async def select(cls, target: type[_RecordProjection], *, db: _RecordDatabase | None = None) -> list[_RecordProjection]: ...
@classmethod
async def find(cls, value: {key_type}, *, db: _RecordDatabase | None = None) -> _RecordSelf | None: ...
@classmethod
async def require(cls, value: {key_type}, *, db: _RecordDatabase | None = None) -> _RecordSelf: ...
@classmethod
async def find_by(cls, *, db: _RecordDatabase | None = None, **values: object) -> _RecordSelf | None: ...
@classmethod
async def create(cls, *, db: _RecordDatabase | None = None, **values: object) -> _RecordSelf: ...
@classmethod
async def bulk_insert(cls, rows: _RecordIterable[_RecordMapping[str, object]], *, db: _RecordDatabase | None = None) -> int: ...
@classmethod
async def bulk_upsert(cls, rows: _RecordIterable[_RecordMapping[str, object]], *, conflict: str | _RecordIterable[str], update: str | _RecordIterable[str], db: _RecordDatabase | None = None) -> int: ...
async def update(self, *, db: _RecordDatabase | None = None, **values: object) -> _RecordSelf: ...
async def save(self, *, db: _RecordDatabase | None = None) -> None: ...
async def delete(self, *, db: _RecordDatabase | None = None) -> bool: ...
@property
def persisted(self) -> bool: ...
@property
def changed(self) -> bool: ...
@property
def changes(self) -> dict[str, tuple[object, object]]: ...
def discard_changes(self) -> None: ...
async def refresh(self, *, db: _RecordDatabase | None = None) -> None: ...
"""


_SOFT_DELETE_METHODS = """
with_deleted: _RecordClassVar[{class_relation}]
async def restore(self, *, db: _RecordDatabase | None = None) -> bool: ...
async def destroy(self, *, db: _RecordDatabase | None = None) -> bool: ...
"""


class _Declarations(ast.NodeTransformer):
    def visit_FunctionDef[T: _Method](self, node: T) -> T:
        node.body = [ast.Expr(value=ast.Constant(value=Ellipsis))]
        return node

    visit_AsyncFunctionDef = visit_FunctionDef


def _annotation(field: Field, render: _Render, *, nullable: bool = False) -> str:
    annotation = render(field.type)
    return f"{annotation} | None" if field.nullable or nullable else annotation


def _scope_method[T: _Method](member: T, relation: str, *, receiver: str, decorator: str | None) -> T:
    result = deepcopy(member)
    first = (result.args.posonlyargs or result.args.args)[0]
    first.arg, first.annotation = receiver, None
    result.returns = ast.Name(id=relation)
    result.decorator_list = [ast.Name(id=decorator)] if decorator else []
    result.args.defaults = [ast.Constant(value=Ellipsis) for value in result.args.defaults]
    result.args.kw_defaults = [
        None if value is None else ast.Constant(value=Ellipsis)
        for value in result.args.kw_defaults
    ]
    return result


def _field_declarations(
    cls: type[Any], fields: Iterable[str], render: _Render,
) -> tuple[list[str], dict[str, str]]:
    """Render model fields and the annotations reused in its constructor.

    Examples
    --------

        >>> from narabi import record
        >>> @record
        ... class Label:
        ...     text: str
        >>> _field_declarations(Label, ("text",), lambda annotation: annotation.__name__)
        (['text: str'], {'text': 'str'})
    """
    metadata = cls._record_metadata
    managed_fields = vars(cls).get("_record_managed_fields", ())
    automatic_key = vars(cls).get("_record_automatic_key")
    annotations = {}
    declarations = [f"{name}: {_annotation(metadata[name], render)}" for name in managed_fields]
    references = vars(cls).get("_record_references", {})
    for name in fields:
        reference = references.get(name)
        if reference is None:
            annotations[name] = _annotation(metadata[name], render, nullable=name == automatic_key)
            declarations.append(f"{name}: {annotations[name]}")
            continue
        target = reference.target()
        model_type = render(target)
        key_type = render(target._record_metadata[target._record_key].type)
        suffix = " | None" if metadata[name].nullable else ""
        annotations[name] = f"{model_type} | {key_type}{suffix}"
        declarations.extend([
            "@property",
            f"def {name}(self) -> _RecordReference[{model_type}{suffix}, {key_type}{suffix}]: ...",
            f"@{name}.setter",
            f"def {name}(self, value: {annotations[name]}) -> None: ...",
        ])
    return declarations, annotations


def _constructor(
    cls: type, fields: Mapping[str, attrs.Attribute], annotations: Mapping[str, str],
) -> str:
    """Render constructor aliases, annotations and defaults in signature order.

    Examples
    --------

        >>> from narabi import record
        >>> @record
        ... class Label:
        ...     text: str = "empty"
        >>> fields = {field.name: field for field in attrs.fields(Label)}
        >>> _constructor(Label, fields, {"text": "str"})
        'def __init__(self, text: str = ...) -> None: ...'
    """
    aliases = {field.alias: field.name for field in fields.values()}
    parameters = ["self"]
    keyword_only = False
    for name, parameter in inspect.signature(cls).parameters.items():
        if parameter.kind is inspect.Parameter.KEYWORD_ONLY and not keyword_only:
            parameters.append("*")
            keyword_only = True
        declaration = f"{name}: {annotations[aliases[name]]}"
        if parameter.default is not inspect.Parameter.empty:
            declaration += " = ..."
        parameters.append(declaration)
    return f"def __init__({', '.join(parameters)}) -> None: ..."


def _relationship_declaration(member: _Method, actual: object, cls: type, render: _Render) -> _Method:
    """Emit the declaration for a relationship property or async method.

    Examples
    --------

        >>> member = ast.parse("def entries(self): ...").body[0]
        >>> from types import SimpleNamespace
        >>> original = SimpleNamespace(_record_relationship=True)
        >>> rewritten = _relationship_declaration(member, original, object, str)
        >>> ast.unparse(rewritten).splitlines()[0]
        'async def entries(self, *, db: _RecordDatabase | None=None):'
    """
    relation = _has_many_relation(member, actual, cls, render)
    if relation is not None:
        return relation
    if isinstance(actual, HasMany) or getattr(actual, "_record_relationship", False):
        member.decorator_list = []
        member.args.kwonlyargs.append(ast.arg(arg="db", annotation=ast.parse(
            "_RecordDatabase | None", mode="eval",
        ).body))
        member.args.kw_defaults.append(ast.Constant(value=None))
        if isinstance(member, ast.FunctionDef):
            return ast.AsyncFunctionDef(**vars(member))
    return member


def _has_many_relation(member: _Method, actual: object, cls: type, render: _Render) -> ast.FunctionDef | None:
    r"""Render a relation property when a member is a HasMany descriptor.

    Examples
    --------

        >>> member = ast.parse("def labels(self): ...").body[0]
        >>> _has_many_relation(member, object(), object, str) is None
        True
    """
    if not isinstance(actual, HasMany):
        return None
    kind, target = actual.signature(cls)
    if kind is not Relation:
        return None
    scoped = target.__module__ == cls.__module__ and any(
        isinstance(value, Scope) for value in vars(target).values()
    )
    relation = f"_RecordRelationFor{target.__name__}" if scoped else f"_RecordRelation[{render(target)}]"
    return cast(ast.FunctionDef, ast.parse(f"@property\ndef {member.name}(self) -> {relation}: ...").body[0])


def _preserved_members(node: ast.ClassDef, cls: type, render: _Render, replaced: set[str]) -> Iterator[ast.stmt]:
    r"""Keep declarations that the generated model API does not replace.

    Examples
    --------

        >>> model = ast.parse("class Label: \n    text: str\n    def display(self): ...").body[0]
        >>> member, = _preserved_members(model, object, str, {"text"})
        >>> member.name
        'display'
    """
    for member in node.body:
        if isinstance(member, ast.AnnAssign) and isinstance(member.target, ast.Name) and member.target.id in replaced:
            continue
        if isinstance(member, ast.FunctionDef | ast.AsyncFunctionDef):
            actual = vars(cls).get(member.name)
            if member.name in replaced or getattr(actual, "_record_rules", ()) or getattr(actual, "_record_hooks", ()):
                continue
            member = _relationship_declaration(member, actual, cls, render)
        yield member


def _model_body(
    node: ast.ClassDef, cls: type[Any], render: _Render,
    scope_declarations: _ScopeDeclarations, relation_name: str | None,
) -> list[ast.stmt]:
    metadata = cls._record_metadata
    fields = {field.name: field for field in attrs.fields(cls) if field.init}
    declarations, annotations = _field_declarations(cls, fields, render)
    if not any(isinstance(member, ast.FunctionDef) and member.name == "__init__" for member in node.body):
        declarations.append(_constructor(cls, fields, annotations))
    generated = ast.parse("\n".join(declarations) + _RECORD_METHODS).body
    if "_record_key" in vars(cls):
        generated.extend(_table_declarations(cls, metadata, render, scope_declarations, relation_name))
    replaced = {
        member.name if isinstance(member, ast.FunctionDef | ast.AsyncFunctionDef) else cast(ast.Name, cast(ast.AnnAssign, member).target).id
        for member in generated
    }
    generated.extend(_preserved_members(node, cls, render, replaced))
    return generated


def _table_declarations(
    cls: type[Any], metadata: Mapping[str, Field], render: _Render,
    scope_declarations: _ScopeDeclarations, relation_name: str | None,
) -> list[ast.stmt]:
    r"""Render persistence methods for a table.

    Examples
    --------

        >>> from narabi import Primary, table
        >>> @table
        ... class Label:
        ...     id: Primary[int]
        >>> methods = _table_declarations(Label, Label._record_metadata, lambda kind: kind.__name__, [], None)
        >>> any(getattr(method, "name", None) == "save" for method in methods)
        True
    """
    key_type = render(metadata[cls._record_key].type)
    class_relation = relation_name or f"_RecordRelation[{cls.__name__}]"
    method_relation = relation_name or "_RecordRelation[_RecordSelf]"
    generated = ast.parse(_TABLE_METHODS.format(
        key_type=key_type, class_relation=class_relation, method_relation=method_relation,
    )).body
    if vars(cls).get("_record_soft_delete"):
        generated.extend(ast.parse(_SOFT_DELETE_METHODS.format(class_relation=class_relation)).body)
    for member, scope in scope_declarations:
        if scope.is_property:
            generated.extend(ast.parse(f"{member.name}: _RecordClassVar[{relation_name}]").body)
        else:
            generated.append(_scope_method(member, cast(str, relation_name), receiver="cls", decorator="classmethod"))
    return generated


def generate_stub(module: ModuleType) -> str:
    """Return a sibling .pyi declaration for a trusted, importable source module."""
    tree = ast.parse(inspect.getsource(module))
    imports = {}

    class QualifiedTypes(ast.NodeTransformer):
        def visit_Attribute(self, node: ast.Attribute) -> ast.AST:
            owner = ast.unparse(node.value)
            if owner == module.__name__:
                return ast.Name(id=node.attr)
            if owner in imports:
                return ast.Attribute(value=ast.Name(id=imports[owner]), attr=node.attr)
            return self.generic_visit(node)

    def render(annotation: object) -> str:
        return _render_annotation(annotation, module, imports, QualifiedTypes)

    _render_models(tree, module, render)
    _insert_prelude(tree, imports)
    tree.body = [
        node for node in tree.body
        if not (isinstance(node, ast.If) and ast.unparse(node.test) == "__name__ == '__main__'")
    ]
    return "# Generated by python -m narabi stubs.\n" + ast.unparse(_Declarations().visit(tree)) + "\n"


def _render_annotation(
    annotation: object, module: ModuleType, imports: dict[str, str], transformer: type[ast.NodeTransformer],
) -> str:
    r"""Render an annotation while recording its import dependencies.

    Examples
    --------

        >>> from decimal import Decimal
        >>> from types import SimpleNamespace
        >>> imports = {}
        >>> _render_annotation(list[Decimal], SimpleNamespace(__name__="example"), imports, ast.NodeTransformer)
        'list[decimal.Decimal]'
        >>> imports
        {'decimal': '_RecordType0'}
    """
    _collect_annotation_imports(annotation, module.__name__, imports)
    expression = ast.parse(inspect.formatannotation(annotation, base_module=module.__name__), mode="eval")
    return ast.unparse(transformer().visit(expression))


def _collect_annotation_imports(item: object, module_name: str, imports: dict[str, str]) -> None:
    """Record external modules referenced by a type and its arguments.

    Examples
    --------

        >>> from decimal import Decimal
        >>> imports = {}
        >>> _collect_annotation_imports(dict[str, Decimal], "example", imports)
        >>> imports
        {'decimal': '_RecordType0'}
    """
    owner = getattr(get_origin(item) or item, "__module__", None)
    if owner and owner not in ("builtins", "types", module_name) and owner not in imports:
        imports[owner] = f"_RecordType{len(imports)}"
    for argument in get_args(item):
        _collect_annotation_imports(argument, module_name, imports)


def _render_models(tree: ast.Module, module: ModuleType, render: _Render) -> None:
    r"""Replace record bodies and append relation subclasses for their scopes.

    Examples
    --------

        >>> from narabi import record
        >>> from types import SimpleNamespace
        >>> @record
        ... class Label:
        ...     text: str
        >>> tree = ast.parse("@record\nclass Label: text: str")
        >>> module = SimpleNamespace(Label=Label)
        >>> _render_models(tree, module, lambda annotation: annotation.__name__)
        >>> tree.body[0].decorator_list
        []
    """
    scoped_relations = []
    found = False
    for node in tree.body:
        found = _render_model(node, module, render, scoped_relations) or found
    if not found:
        raise ValueError(f"No Narabi models declared in {module.__name__}")

    tree.body.extend(scoped_relations)


def _render_model(
    node: ast.stmt, module: ModuleType, render: _Render, scoped_relations: list[ast.ClassDef],
) -> bool:
    r"""Rewrite a declared Narabi model, if present.

    Examples
    --------

        >>> from types import SimpleNamespace
        >>> _render_model(ast.parse("class Plain: ...").body[0], SimpleNamespace(Plain=object), str, [])
        False
    """
    if not isinstance(node, ast.ClassDef):
        return False
    cls = vars(module).get(node.name)
    if not isinstance(cls, type) or "_record_metadata" not in vars(cls):
        return False
    scope_declarations = _scope_declarations(node, cls)
    relation_name = f"_RecordRelationFor{node.name}" if scope_declarations else None
    if relation_name:
        relation = cast(ast.ClassDef, ast.parse(f"class {relation_name}(_RecordRelation[{node.name}]): ...").body[0])
        relation.body = [
            _scope_method(member, relation_name, receiver="self", decorator="property" if scope.is_property else None)
            for member, scope in scope_declarations
        ]
        scoped_relations.append(relation)
    node.body = _model_body(node, cls, render, scope_declarations, relation_name)
    node.decorator_list = []
    return True


def _scope_declarations(node: ast.ClassDef, cls: type) -> list[tuple[ast.FunctionDef, Scope]]:
    r"""Read scopes declared by a persistent model.

    Examples
    --------

        >>> from narabi import Primary, table
        >>> @table
        ... class Book:
        ...     id: Primary[int]
        >>> _scope_declarations(ast.parse("class Book: pass").body[0], Book)
        []
    """
    if "_record_key" not in vars(cls):
        return []
    return [
        (member, vars(cls)[member.name])
        for member in node.body
        if isinstance(member, ast.FunctionDef) and isinstance(vars(cls).get(member.name), Scope)
    ]


def _insert_prelude(tree: ast.Module, imports: Mapping[str, str]) -> None:
    r"""Insert Narabi's stub declarations after the docstring and future imports.

    Examples
    --------

        >>> tree = ast.parse('"Example"\nfrom __future__ import annotations\nclass Label: ...')
        >>> _insert_prelude(tree, {"enum": "_RecordType0"})
        >>> ast.unparse(tree.body[2])
        'import enum as _RecordType0'
    """
    index = 0
    if isinstance(tree.body[0], ast.Expr) and isinstance(tree.body[0].value, ast.Constant):
        index = 1
    while index < len(tree.body):
        node = tree.body[index]
        if not isinstance(node, ast.ImportFrom) or node.module != "__future__":
            break
        index += 1
    prelude = "".join(f"import {name} as {alias}\n" for name, alias in imports.items()) + _API
    tree.body[index:index] = ast.parse(prelude).body

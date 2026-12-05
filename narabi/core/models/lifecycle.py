"""Lifecycle notifications for model writes and field assignments.

Lifecycle hooks let an application attach work to changes without
reimplementing persistence. Hooks that describe the transaction outcome
run after that outcome is known, so a save inside a larger transaction
does not signal an early commit.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable, Collection, Mapping, Sequence
from contextvars import ContextVar
from functools import partial
from inspect import isawaitable, iscoroutine, iscoroutinefunction
from typing import TYPE_CHECKING, Any, Protocol, cast

import attrs

from ..relations.references import field_value

if TYPE_CHECKING:
    from ..database import Database
type _Hook = Callable[[Any], object | Awaitable[object]]
type _Setter = Callable[[object, str, object], None]


class _HookDecorator(Protocol):
    def __call__[F: _Hook](self, method: F, /) -> F: ...


def _hook(stage: str, event: str) -> _HookDecorator:
    def decorate[F: _Hook](method: F) -> F:
        if stage == "change" and iscoroutinefunction(method):
            raise TypeError("@on.change requires a synchronous method")
        cast(Any, method)._record_hooks = (*getattr(method, "_record_hooks", ()), (stage, event))
        return method

    return decorate


class _Before:
    create = staticmethod(_hook("before", "create"))
    update = staticmethod(_hook("before", "update"))
    save = staticmethod(_hook("before", "save"))
    delete = staticmethod(_hook("before", "delete"))


class _After:
    create = staticmethod(_hook("after", "create"))
    update = staticmethod(_hook("after", "update"))
    save = staticmethod(_hook("after", "save"))
    delete = staticmethod(_hook("after", "delete"))
    commit = staticmethod(_hook("after", "commit"))
    rollback = staticmethod(_hook("after", "rollback"))


class _On:
    @staticmethod
    def change(field: str) -> _HookDecorator:
        return _hook("change", field)


before = _Before()
after = _After()
on = _On()
_quiet_receiver: ContextVar[object] = ContextVar("record_quiet_assignment", default=None)


def assign_fields(instance: object, values: Mapping[str, object]) -> None:
    """Apply database and validation values without firing change hooks."""
    token = _quiet_receiver.set(instance)
    try:
        for name, value in values.items():
            setattr(instance, name, value)
    finally:
        _quiet_receiver.reset(token)


@attrs.define(eq=False, repr=False, slots=False, match_args=False)
class Lifecycle:
    _hooks: Mapping[tuple[str, str], Sequence[_Hook]] = attrs.field(alias="hooks")
    has_persistence_hooks: bool = attrs.field(init=False)

    def __attrs_post_init__(self) -> None:
        self.has_persistence_hooks = any(stage != "change" for stage, _ in self._hooks)

    def has(self, stage: str, *events: str) -> bool:
        return any((stage, event) in self._hooks for event in events)

    async def run(self, instance: object, stage: str, *events: str) -> None:
        for event in events:
            for method in self._hooks.get((stage, event), ()):
                result = method(instance)
                if isawaitable(result):
                    await result

    def schedule_completion(self, database: Database, instance: object) -> None:
        commit = partial(self.run, instance, "after", "commit") if self.has("after", "commit") else None
        rollback = partial(self.run, instance, "after", "rollback") if self.has("after", "rollback") else None
        if commit is not None or rollback is not None:
            database._on_completion(id(instance), commit=commit, rollback=rollback)

    assign = staticmethod(assign_fields)


def configure_lifecycle(cls: Any, fields: Collection[str]) -> Lifecycle:
    """Collect hooks and install assignment tracking on a decorated model."""
    members = {}
    for base in reversed(cls.__mro__):
        members.update(vars(base))

    hooks = {}
    for method in members.values():
        for stage, event in getattr(method, "_record_hooks", ()):
            if stage == "change" and event not in fields:
                raise TypeError(f"Unknown field {event!r} in @on.change on {cls.__name__}")
            hooks.setdefault((stage, event), []).append(method)

    changes = {event: methods for (stage, event), methods in hooks.items() if stage == "change"}
    _install_change_tracking(cls, changes)
    return Lifecycle(hooks)


def _install_change_tracking(cls: Any, changes: Mapping[str, Sequence[_Hook]]) -> None:
    """Wrap model assignment so observers only see actual field changes.

    Examples
    --------

        >>> class Book:
        ...     def __init__(self):
        ...         self.title = "Earthsea"
        >>> observed = []
        >>> _install_change_tracking(Book, {"title": [lambda book: observed.append(book.title)]})
        >>> book = Book()
        >>> book.title = "Tehanu"
        >>> observed
        ['Tehanu']
    """
    if not changes and not any(getattr(base.__setattr__, "_record_lifecycle_setter", False) for base in cls.__mro__):
        return

    cls.__setattr__ = _tracking_setter(cls.__setattr__, changes)


def _notify_change(self: object, methods: Sequence[_Hook]) -> None:
    """Run change observers synchronously after field assignment.

    Examples
    --------

        >>> observed = []
        >>> _notify_change("Earthsea", [observed.append])
        >>> observed
        ['Earthsea']
    """
    for method in methods:
        result = method(self)
        if isawaitable(result):
            if iscoroutine(result):
                result.close()
            raise TypeError("@on.change requires a synchronous method")


def _tracking_setter(original_setter: _Setter, changes: Mapping[str, Sequence[_Hook]]) -> _Setter:
    """Build a setter that preserves quiet writes and invokes field observers.

    Examples
    --------

        >>> setter = _tracking_setter(object.__setattr__, {})
        >>> setter._record_lifecycle_setter
        True
    """

    def tracked_setattr(self, name: str, value: object) -> None:
        """Notify observers after a watched field changes.

        Examples
        --------

            >>> from narabi import on, record
            >>> observed = []
            >>> @record
            ... class Book:
            ...     title: str
            ...     @on.change("title")
            ...     def changed_title(self):
            ...         observed.append(self.title)
            >>> book = Book("Earthsea")
            >>> book.title = "Earthsea"
            >>> book.title = "Tehanu"
            >>> observed
            ['Tehanu']
        """
        if _quiet_receiver.get() is self:
            original_setter(self, name, value)
            return
        watched = name in changes and name in vars(self)
        previous = field_value(self, name) if watched else None
        token = _quiet_receiver.set(self)
        try:
            original_setter(self, name, value)
        finally:
            _quiet_receiver.reset(token)
        if watched and field_value(self, name) != previous:
            _notify_change(self, changes[name])

    cast(Any, tracked_setattr)._record_lifecycle_setter = True
    return tracked_setattr

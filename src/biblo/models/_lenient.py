"""Lenient parsing: one unexpected value doesn't fail a whole response.

The API's spec is good but not perfect; it sometimes sends null where the spec promises a
string, say. Every generated field carries `Lenient`: if its value doesn't validate, the raw
value is kept (and logged at DEBUG on the "biblo" logger) instead of raising, so the rest of
the response is still usable.

Tests turn this off with `strict()`. `record_drift()` (public as `biblo.record_drift`)
collects what was kept, for scripts/find_drift.py and for apps that want to report it; the
fixes go in spec/patches.json.
"""

from __future__ import annotations

import logging
from collections.abc import Generator
from contextlib import contextmanager
from contextvars import ContextVar
from typing import Any, NamedTuple

from pydantic import ValidationError, ValidationInfo, ValidatorFunctionWrapHandler, WrapValidator

log = logging.getLogger("biblo")

_strict: ContextVar[bool] = ContextVar("biblo_strict_models", default=False)
_drift: ContextVar[list[Drift] | None] = ContextVar("biblo_drift", default=None)


@contextmanager
def strict() -> Generator[None]:
    """Raise on any value that doesn't match the models, instead of keeping it."""
    token = _strict.set(True)
    try:
        yield
    finally:
        _strict.reset(token)


class Drift(NamedTuple):
    """A value the API sent that didn't match the models, and was kept as sent."""

    model: str
    """The model's name, e.g. `"ListedLoan"`."""
    field: str
    """The field's Python name, e.g. `"is_renewable"`."""
    error: str
    """Pydantic's error type and message, e.g. `"bool_parsing: Input should be a valid
    boolean, unable to interpret input"`. Never holds the value."""
    value: str
    """The value's repr, cut to 60 characters. It may be personal data, such as a title."""


@contextmanager
def record_drift() -> Generator[list[Drift]]:
    """Collect a `Drift` for every value kept as sent while the block runs.

    Works per task (a `ContextVar`): with asyncio, calls awaited inside the block count, and
    other tasks' calls don't.
    """
    found: list[Drift] = []
    token = _drift.set(found)
    try:
        yield found
    finally:
        _drift.reset(token)


def _lenient(value: Any, handler: ValidatorFunctionWrapHandler, info: ValidationInfo) -> Any:
    try:
        return handler(value)
    except ValidationError as err:
        if _strict.get():
            raise
        model = str(info.config.get("title", "?")) if info.config else "?"
        field = info.field_name or "?"
        first = err.errors()[0]
        log.debug("Keeping %s.%s = %r as sent: %s", model, field, value, first["msg"])
        if (found := _drift.get()) is not None:
            found.append(Drift(model, field, f"{first['type']}: {first['msg']}", f"{value!r:.60}"))
        return value


Lenient = WrapValidator(_lenient)

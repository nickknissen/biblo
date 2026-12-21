"""Pydantic models of the API's responses, generated from its OpenAPI spec.

Field names are snake_case (`loan.due_date`); `model_dump(by_alias=True)` gives the API's
camelCase. Fields and enum values the spec doesn't know yet are kept, not rejected, so a
change on the server doesn't break the client. A few, for endpoints the spec doesn't
describe, are written by hand (`_listed.py`).
"""

from ._generated import *  # noqa: F403
from ._generated import __all__ as _generated_all
from ._listed import ListedLoan, Periodical

__all__ = [*_generated_all, "ListedLoan", "Periodical"]

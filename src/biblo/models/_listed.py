"""Models written by hand: endpoints the apps call that the spec doesn't describe.

The spec stopped being public in 2026-12, so these follow recorded responses
(tests/fixtures) and the field names in the apps' code.
"""

from __future__ import annotations

from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from ._generated import Loan
from ._lenient import Lenient

__all__ = ["ListedLoan", "Periodical"]


class Periodical(BaseModel):
    """Which issue of a periodical was borrowed."""

    model_config = ConfigDict(extra="allow", populate_by_name=True, use_attribute_docstrings=True)
    display_text: Annotated[str | None, Field(alias="displayText"), Lenient] = None
    volume: Annotated[str | None, Lenient] = None
    number: Annotated[str | None, Lenient] = None
    year: Annotated[str | None, Lenient] = None


class ListedLoan(Loan):
    """A loan as `loans.list()` gives it: a `Loan`, plus what the apps' v2 list adds.

    v2 (`GET /v2/agencies/{agencyId}/account/loans`, which the apps use from 1.6) nests the
    dates under `details`, the record's ids under `record.catalogue` and the periodical
    under `record`; they are read into `Loan`'s places and `periodical`, so code written for
    `Loan` works unchanged.
    """

    type: Annotated[Literal["singleLibrary", "interLibrary"] | str | None, Lenient] = None
    """`interLibrary` for a loan sent from another library, else `singleLibrary`."""
    material_id: Annotated[str | None, Field(alias="materialId"), Lenient] = None
    """The barcode of the borrowed copy. Physical loans only."""
    periodical: Annotated[Periodical | None, Lenient] = None
    """Which issue, for a periodical."""

    @model_validator(mode="before")
    @classmethod
    def _flatten_v2(cls, data: Any) -> Any:
        if not isinstance(data, dict) or not isinstance(details := data.get("details"), dict):
            return data
        flat = {key: value for key, value in data.items() if key != "details"}
        flat.update(details)
        if isinstance(record := data.get("record"), dict):
            record = dict(record)
            if (periodical := record.pop("periodical", None)) is not None:
                flat["periodical"] = periodical
            if isinstance(catalogue := record.pop("catalogue", None), dict):
                record.update(catalogue)
            flat["record"] = record
        return flat

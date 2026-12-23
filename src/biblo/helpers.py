"""Small facts every integration computes from the models.

    from biblo.helpers import days_until_due, is_overdue

    for loan in biblo.loans.list():
        print(loan.record.title, days_until_due(loan), is_overdue(loan))

Dates are Danish: a loan is due on its due date in Copenhagen time, wherever the code runs.
"""

from __future__ import annotations

import re
from datetime import UTC, date, datetime
from typing import NamedTuple
from urllib.parse import quote
from zoneinfo import ZoneInfo

from .models import Loan, Record, ReservationItem, Work

__all__ = [
    "ExternalLender",
    "cover_id",
    "days_until_due",
    "due_day",
    "edition",
    "external_lender",
    "is_overdue",
    "is_ready_for_pickup",
    "person_name",
    "work_url",
]

DANISH_TIME = ZoneInfo("Europe/Copenhagen")


def _danish_date(value: date | datetime) -> date:
    """The calendar date in Copenhagen of an instant; a naive datetime is read as UTC."""
    if isinstance(value, datetime):
        aware = value if value.tzinfo is not None else value.replace(tzinfo=UTC)
        return aware.astimezone(DANISH_TIME).date()
    return value


def _danish_today() -> date:
    return datetime.now(DANISH_TIME).date()


def due_day(loan: Loan) -> date:
    """The day `loan` is due: its due date's calendar date in Danish time (Europe/Copenhagen).

    The time of day in the API's timestamp is not a deadline, so a loan due at 23:00 UTC is
    due the next day in Denmark, wherever the code runs.
    """
    return _danish_date(loan.due_date)


def days_until_due(loan: Loan, today: date | None = None) -> int:
    """Whole days from `today` to the day `loan` is due: 0 on the due day, negative once overdue.

    The due date is `due_day(loan)`. `today` defaults to the current date in Danish time, so
    the answer doesn't depend on the machine's time zone. Works for digital and physical
    loans.
    """
    start = _danish_today() if today is None else _danish_date(today)
    return (due_day(loan) - start).days


def is_overdue(loan: Loan, today: date | None = None) -> bool:
    """Whether `loan` was due before `today` (in Danish time); see `days_until_due`."""
    return days_until_due(loan, today) < 0


def is_ready_for_pickup(reservation: ReservationItem) -> bool:
    """Whether the reservation is waiting to be picked up (state `READY_FOR_PICKUP`)."""
    return reservation.state == "READY_FOR_PICKUP"


def edition(work: Work, category: str) -> Record | None:
    """The first of `work.variations` whose material-type category is `category`, or None.

    `category` is a `MaterialType.category` such as `"EBOOKS"`, `"AUDIO_BOOKS_ONLINE"` or
    `"BOOKS"`. Which editions a work lists depends on the `catalogue=` it was fetched with:
    printed books, say, only under `catalogue="all"`.
    """
    return next((r for r in work.variations if r.material_type.category == category), None)


class ExternalLender(NamedTuple):
    """Who lends a record outside Biblo (`source`, e.g. "eReolen Global") and where to
    borrow it (`url`)."""

    source: str
    url: str


def external_lender(record: Record) -> ExternalLender | None:
    """Who lends `record` outside Biblo and where to borrow it, e.g.
    `ExternalLender("eReolen Global", "http://link.overdrive.com/...")`; None for a record
    Biblo lends.

    Such records have `web_access.external_access`; borrowing them through the API fails
    (`loans.borrow()` raises `ExternalLoanError`). `source` is the record's first `source`,
    else the link's `origin`, as in the Biblo app.
    """
    external = record.web_access.external_access if record.web_access else None
    if external is None:
        return None
    source = next(iter(record.source or []), None) or external.origin
    return ExternalLender(source, external.url)


_COVER = re.compile(r"https://fbiinfo-present\.dbc\.dk/images/([A-Za-z0-9_-]+)/")


def cover_id(cover_url: str | None) -> str | None:
    """The image id in a `cover_url`, e.g. "ydF9rP7ARdGDtX6ng3HnWg"; None for no URL or one
    from elsewhere.

    Cover URLs are signed and the signature expires after a month or two, when the API
    returns the same image with a new one, so key a cover cache on this id, not the URL.
    Each edition (`Record`) has its own id; a work's cover is its first edition's. The URL
    only serves the size it was signed for: a smaller cover has to be shrunk locally.
    """
    match = _COVER.match(cover_url or "")
    return match[1] if match else None


_LIFE_DATES = re.compile(r"\s+\((?:(?:f|d)\.\s*)?\d{4}(?:-\d{2}-\d{2})?(?:\s*-\s*(?:\d{4})?)?\)$")


def person_name(name: str) -> str:
    """`name` without the life dates library records add to it: "Mark Manson (f. 1984)",
    "Daniel Kahneman (1934-)" and "Name (1900-1980)" become the bare name.

    Works' `creators` and records' contributors carry them. Other brackets are kept, and
    the same person can appear in one list both with and without dates.
    """
    return _LIFE_DATES.sub("", name)


def work_url(work_id: str) -> str:
    """The work's public page on bibliotek.dk, e.g. for `work-of:870970-basis:22252852`.

    The id is URL-quoted, keeping its `:` characters as the site expects.
    """
    return f"https://bibliotek.dk/work/{quote(work_id, safe=':')}"

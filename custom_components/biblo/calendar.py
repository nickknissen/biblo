"""Calendar platform for Biblo: the days loans are due."""

from datetime import datetime, timedelta

from biblo.helpers import due_day
from biblo.models import ListedLoan

from homeassistant.components.calendar import (
    CalendarEntity,
    CalendarEntityDescription,
    CalendarEvent,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.util import dt as dt_util

from .coordinator import BibloConfigEntry
from .entity import BibloEntity

PARALLEL_UPDATES = 0

DUE_DATES = CalendarEntityDescription(key="due_dates", translation_key="due_dates")


async def async_setup_entry(
    hass: HomeAssistant,
    entry: BibloConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the Biblo calendar."""
    async_add_entities([BibloDueDates(entry.runtime_data, DUE_DATES)])


class BibloDueDates(BibloEntity, CalendarEntity):
    """An all-day event on the day each loan is due."""

    @property
    def event(self) -> CalendarEvent | None:
        """Return the current or next due day."""
        now = dt_util.now()
        return next((e for e in self._events() if e.end_datetime_local > now), None)

    async def async_get_events(
        self, hass: HomeAssistant, start_date: datetime, end_date: datetime
    ) -> list[CalendarEvent]:
        """Return the due days that overlap the range."""
        return [
            event
            for event in self._events()
            if event.end_datetime_local > start_date
            and event.start_datetime_local < end_date
        ]

    def _events(self) -> list[CalendarEvent]:
        events = [_event(loan) for loan in self.coordinator.data.loans]
        return sorted(events, key=lambda event: event.start_datetime_local)


def _event(loan: ListedLoan) -> CalendarEvent:
    """Describe a loan with the library's own data, which needs no translation."""
    day = due_day(loan)
    return CalendarEvent(
        start=day,
        end=day + timedelta(days=1),
        summary=loan.record.title,
        description=loan.record.author,
        uid=loan.id,
    )

"""Tests for the Biblo sensors and calendar."""

from datetime import datetime
from typing import Any

from freezegun.api import FrozenDateTimeFactory
from homeassistant.components.calendar import DOMAIN as CALENDAR_DOMAIN
from homeassistant.core import HomeAssistant
from homeassistant.util import dt as dt_util

from tests.fake import FakeBiblo
from tests.ha.conftest import SetupIntegration, state

# Before the recorded loans' due dates: two digital loans are due on 21 December.
NOW = "2026-12-20T12:00:00+01:00"
CALENDAR = "calendar.test_laner_due_dates"


async def test_sensors_count_loans_and_reservations(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, setup_integration: SetupIntegration
) -> None:
    """Test the counts cover digital and physical items, as the apps list them."""
    freezer.move_to(NOW)
    await setup_integration()

    loans = state(hass, "sensor.test_laner_loans")
    assert loans.state == "8"
    first = loans.attributes["loans"][0]
    assert first["title"].startswith("Sigurd fortæller")
    assert first["due"] == "2027-01-18"
    assert first["material"]
    assert first["from_another_library"] is False
    physical = loans.attributes["loans"][4]
    assert physical["title"] == "Eddie hjælper til"
    assert physical["renewable"] is True

    assert state(hass, "sensor.test_laner_reservations").state == "3"
    ready = state(hass, "sensor.test_laner_ready_reservations")
    assert ready.state == "1"
    [reservation] = ready.attributes["reservations"]
    assert reservation["title"].startswith("Eddie vil have")
    assert reservation["ready"] is True
    assert reservation["available_until"] == "2026-12-01T22:59:00+00:00"


async def test_next_due_date_is_the_danish_day(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, setup_integration: SetupIntegration
) -> None:
    """Test 22:59:59Z on the 21st counts as the 21st, as in Denmark, and names the titles."""
    freezer.move_to(NOW)
    await setup_integration()

    due = state(hass, "sensor.test_laner_next_due_date")
    assert due.state == "2026-12-21"
    assert len(due.attributes["titles"]) == 2
    assert all(title.startswith("Sallys far") for title in due.attributes["titles"])


async def test_no_loans(
    hass: HomeAssistant,
    fake: FakeBiblo,
    freezer: FrozenDateTimeFactory,
    setup_integration: SetupIntegration,
) -> None:
    """Test an account without loans has no next due date."""
    freezer.move_to(NOW)
    fake.loans = {app_type: [] for app_type in fake.loans}
    await setup_integration()

    assert state(hass, "sensor.test_laner_loans").state == "0"
    assert state(hass, "sensor.test_laner_next_due_date").state == "unknown"


async def test_calendar_has_an_all_day_event_per_loan(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, setup_integration: SetupIntegration
) -> None:
    """Test each loan is an all-day event on its due day, the next one first."""
    freezer.move_to(NOW)
    await setup_integration()

    calendar = state(hass, CALENDAR)
    assert calendar.state == "off"  # the next due day is tomorrow
    assert calendar.attributes["start_time"] == "2026-12-21 00:00:00"
    assert calendar.attributes["all_day"] is True
    assert calendar.attributes["message"].startswith("Sallys far")

    zone = dt_util.get_default_time_zone()
    result: Any = await hass.services.async_call(
        CALENDAR_DOMAIN,
        "get_events",
        {
            "entity_id": CALENDAR,
            "start_date_time": datetime(2026, 12, 22, tzinfo=zone),
            "end_date_time": datetime(2027, 1, 1, tzinfo=zone),
        },
        blocking=True,
        return_response=True,
    )
    events = result[CALENDAR]["events"]
    assert [(e["start"], e["end"]) for e in events] == [
        ("2026-12-23", "2026-12-24"),
        *[("2026-12-29", "2026-12-30")] * 4,
    ]
    assert events[0]["summary"].startswith("Støj")


async def test_calendar_is_on_during_a_due_day(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, setup_integration: SetupIntegration
) -> None:
    """Test the calendar is on on a day a loan is due."""
    freezer.move_to("2026-12-21T09:00:00+01:00")
    await setup_integration()

    assert state(hass, CALENDAR).state == "on"

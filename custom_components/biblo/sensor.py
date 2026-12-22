"""Sensor platform for Biblo."""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import date
from typing import Any

from biblo.helpers import due_day, is_ready_for_pickup
from biblo.models import ListedLoan, ReservationItem

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .coordinator import BibloConfigEntry, BibloData
from .entity import BibloEntity

PARALLEL_UPDATES = 0


def loan_summary(loan: ListedLoan) -> dict[str, Any]:
    """Describe a loan in an attribute."""
    return {
        "title": loan.record.title,
        "author": loan.record.author,
        "material": loan.record.material_type.display,
        "due": due_day(loan).isoformat(),
        "renewable": loan.is_renewable,
        "from_another_library": loan.type == "interLibrary",
    }


def reservation_summary(reservation: ReservationItem) -> dict[str, Any]:
    """Describe a reservation in an attribute."""
    physical = reservation.physical
    claim = reservation.claim
    return {
        "title": reservation.details.title,
        "author": reservation.details.author,
        "material": reservation.details.material_type.display,
        "ready": is_ready_for_pickup(reservation),
        "queue_position": physical.number_in_queue if physical else None,
        "available_until": claim.available_until.isoformat() if claim else None,
    }


def next_due(data: BibloData) -> date | None:
    """Return the first day a loan is due, or None without loans."""
    return min((due_day(loan) for loan in data.loans), default=None)


def ready(data: BibloData) -> list[ReservationItem]:
    """Return the reservations waiting to be collected or borrowed."""
    return [r for r in data.reservations if is_ready_for_pickup(r)]


@dataclass(frozen=True, kw_only=True)
class BibloSensorEntityDescription(SensorEntityDescription):
    """A sensor computed from the loans and reservations."""

    value_fn: Callable[[BibloData], int | date | None]
    attributes_fn: Callable[[BibloData], dict[str, Any]]


SENSORS: tuple[BibloSensorEntityDescription, ...] = (
    BibloSensorEntityDescription(
        key="loans",
        translation_key="loans",
        value_fn=lambda data: len(data.loans),
        attributes_fn=lambda data: {"loans": [loan_summary(x) for x in data.loans]},
    ),
    BibloSensorEntityDescription(
        key="next_due_date",
        translation_key="next_due_date",
        device_class=SensorDeviceClass.DATE,
        value_fn=next_due,
        attributes_fn=lambda data: {
            "titles": [
                x.record.title for x in data.loans if due_day(x) == next_due(data)
            ]
        },
    ),
    BibloSensorEntityDescription(
        key="reservations",
        translation_key="reservations",
        value_fn=lambda data: len(data.reservations),
        attributes_fn=lambda data: {
            "reservations": [reservation_summary(x) for x in data.reservations]
        },
    ),
    BibloSensorEntityDescription(
        key="ready_reservations",
        translation_key="ready_reservations",
        value_fn=lambda data: len(ready(data)),
        attributes_fn=lambda data: {
            "reservations": [reservation_summary(x) for x in ready(data)]
        },
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: BibloConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the Biblo sensors."""
    coordinator = entry.runtime_data
    async_add_entities(BibloSensor(coordinator, description) for description in SENSORS)


class BibloSensor(BibloEntity, SensorEntity):
    """A count or date from the account's loans and reservations."""

    entity_description: BibloSensorEntityDescription
    # The lists change with every loan; the state's history is what is worth keeping.
    _unrecorded_attributes = frozenset({"loans", "reservations", "titles"})

    @property
    def native_value(self) -> int | date | None:
        """Return the count or date."""
        return self.entity_description.value_fn(self.coordinator.data)

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Return the loans or reservations behind the value."""
        return self.entity_description.attributes_fn(self.coordinator.data)

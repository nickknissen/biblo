"""Diagnostics for Biblo, with personal data redacted."""

from typing import Any

from homeassistant.components.diagnostics import async_redact_data
from homeassistant.const import CONF_PIN
from homeassistant.core import HomeAssistant

from .const import CONF_API_KEY, CONF_CLIENT_SECRET, CONF_USER_ID
from .coordinator import BibloConfigEntry

# What a library user borrows and reserves is private, so titles and everything that
# identifies a record or a copy go; dates, material types and states stay, which is what
# a bug report about reading the API needs.
TO_REDACT = {
    CONF_USER_ID,
    CONF_PIN,
    CONF_API_KEY,
    CONF_CLIENT_SECRET,
    "title",
    "unique_id",
    "id",
    "author",
    "isbn",
    "record_id",
    "work_id",
    "cover_url",
    "shelfmark",
    "material_id",
    "display_text",
    "number",
    "volume",
}


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant, entry: BibloConfigEntry
) -> dict[str, Any]:
    """Return the entry and the latest loans and reservations, without personal data."""
    coordinator = entry.runtime_data
    data = coordinator.data
    return {
        **async_redact_data(
            {
                "entry": entry.as_dict(),
                "data": {
                    # warnings=False: a value biblo kept as sent is dumped as it came.
                    "loans": [
                        loan.model_dump(mode="json", warnings=False)
                        for loan in data.loans
                    ],
                    "reservations": [
                        r.model_dump(mode="json", warnings=False)
                        for r in data.reservations
                    ],
                },
            },
            TO_REDACT,
        ),
        # Field names and pydantic's errors, never the values, so nothing to redact; and
        # redacting would hide a field named like one of TO_REDACT, such as "title".
        "unexpected_values": coordinator.unexpected_values.as_dict(),
    }

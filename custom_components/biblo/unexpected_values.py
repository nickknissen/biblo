"""Keep which fields the API sent in an unexpected form, and ask the user to report it.

biblo keeps such a value as sent instead of failing the update (`biblo.record_drift`), so
the integration keeps working, but what it shows from that field may be wrong. Only the
model, the field and pydantic's error are kept, never the value: it may be a title or other
personal data, and the field's name is enough to reproduce it with scripts/find_drift.py.
"""

from collections.abc import Iterable
from typing import Any

from biblo import Drift

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers.storage import Store
from homeassistant.loader import async_get_integration
from homeassistant.util import dt as dt_util

from .const import DOMAIN, ISSUES_URL

STORAGE_VERSION = 1


def _store(hass: HomeAssistant, entry_id: str) -> Store[dict[str, Any]]:
    return Store(hass, STORAGE_VERSION, f"{DOMAIN}.{entry_id}.unexpected_values")


def _issue_id(entry_id: str) -> str:
    return f"unexpected_values_{entry_id}"


class UnexpectedValues:
    """The fields of one account the API sent in a form biblo's models don't expect.

    Kept until the integration is updated: the version in use may already read the field,
    and reports it again if not. One record per field bounds what is kept.
    """

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        """Keep the fields in the entry's own store."""
        self._hass = hass
        self._entry = entry
        self._store = _store(hass, entry.entry_id)
        self._version = ""
        self._fields: dict[str, dict[str, str]] = {}

    async def async_load(self) -> None:
        """Load what this version of the integration kept before the last restart."""
        integration = await async_get_integration(self._hass, DOMAIN)
        self._version = str(integration.version)
        data = await self._store.async_load() or {}
        if data.get("integration_version") == self._version:
            self._fields = data.get("fields", {})
        self._async_update_issue()

    async def async_record(self, drift: Iterable[Drift]) -> None:
        """Keep each field not kept yet, with the first error it gave."""
        new = False
        for found in drift:
            key = f"{found.model}.{found.field}"
            if key in self._fields:
                continue
            self._fields[key] = {
                "first_seen": dt_util.utcnow().isoformat(),
                "error": found.error,
            }
            new = True
        if not new:
            return
        await self._store.async_save(self.as_dict())
        self._async_update_issue()

    def as_dict(self) -> dict[str, Any]:
        """Return what is kept, as it is stored and as the diagnostics show it."""
        return {"integration_version": self._version, "fields": self._fields}

    @callback
    def _async_update_issue(self) -> None:
        if not self._fields:
            ir.async_delete_issue(self._hass, DOMAIN, _issue_id(self._entry.entry_id))
            return
        ir.async_create_issue(
            self._hass,
            DOMAIN,
            _issue_id(self._entry.entry_id),
            is_fixable=False,
            severity=ir.IssueSeverity.WARNING,
            learn_more_url=ISSUES_URL,
            translation_key="unexpected_values",
            translation_placeholders={
                "account": self._entry.title,
                "fields": ", ".join(sorted(self._fields)),
            },
        )


async def async_remove_unexpected_values(hass: HomeAssistant, entry_id: str) -> None:
    """Delete the entry's kept fields and its repair issue."""
    await _store(hass, entry_id).async_remove()
    ir.async_delete_issue(hass, DOMAIN, _issue_id(entry_id))

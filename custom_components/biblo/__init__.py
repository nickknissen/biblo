"""The Biblo integration: a Danish public library account's loans and reservations."""

from homeassistant.core import HomeAssistant

from .client import create_client
from .const import CONF_LIBRARY, PLATFORMS
from .coordinator import BibloConfigEntry, BibloCoordinator
from .issues import async_update_succeeded
from .token_storage import HomeAssistantTokenStorage
from .unexpected_values import UnexpectedValues, async_remove_unexpected_values


async def async_setup_entry(hass: HomeAssistant, entry: BibloConfigEntry) -> bool:
    """Set up Biblo from a config entry."""
    client = create_client(
        hass,
        entry.data[CONF_LIBRARY],
        storage=HomeAssistantTokenStorage(hass, entry.entry_id),
    )
    unexpected_values = UnexpectedValues(hass, entry)
    await unexpected_values.async_load()
    coordinator = BibloCoordinator(hass, entry, client, unexpected_values)
    await coordinator.async_config_entry_first_refresh()
    entry.runtime_data = coordinator
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: BibloConfigEntry) -> bool:
    """Unload a config entry."""
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)


async def async_remove_entry(hass: HomeAssistant, entry: BibloConfigEntry) -> None:
    """Delete the entry's stored session, what it kept and its repair issues."""
    await HomeAssistantTokenStorage(hass, entry.entry_id).async_remove()
    await async_remove_unexpected_values(hass, entry.entry_id)
    async_update_succeeded(hass, entry.entry_id)

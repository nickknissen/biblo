"""Base entity for Biblo."""

from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo
from homeassistant.helpers.entity import EntityDescription
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import CONF_LIBRARY_NAME, DOMAIN
from .coordinator import BibloCoordinator


class BibloEntity(CoordinatorEntity[BibloCoordinator]):
    """An entity on the account's device."""

    _attr_has_entity_name = True

    def __init__(
        self, coordinator: BibloCoordinator, description: EntityDescription
    ) -> None:
        """Key the entity on the account and the description's key."""
        super().__init__(coordinator)
        self.entity_description = description
        entry = coordinator.config_entry
        # The config flow sets a unique ID made from the library and the card number or
        # CPR, which it does not reveal.
        assert entry.unique_id is not None
        self._attr_unique_id = f"{entry.unique_id}_{description.key}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry.unique_id)},
            name=entry.title,
            manufacturer=entry.data[CONF_LIBRARY_NAME],
            model="Biblo",
            entry_type=DeviceEntryType.SERVICE,
        )

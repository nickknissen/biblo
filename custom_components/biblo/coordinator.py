"""Poll the account's loans and reservations."""

from dataclasses import dataclass

from biblo import AsyncBiblo, BibloError, Drift, LoginRequiredError, record_drift
from biblo.models import ListedLoan, ReservationItem

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_PIN
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .const import CONF_LIBRARY, CONF_USER_ID, DOMAIN, LOGGER, UPDATE_INTERVAL
from .issues import async_update_failed, async_update_succeeded
from .unexpected_values import UnexpectedValues

type BibloConfigEntry = ConfigEntry[BibloCoordinator]


@dataclass
class BibloData:
    """What one update fetched: digital loans and reservations, then physical ones."""

    loans: list[ListedLoan]
    reservations: list[ReservationItem]


class BibloCoordinator(DataUpdateCoordinator[BibloData]):
    """Poll one library account."""

    config_entry: BibloConfigEntry

    def __init__(
        self,
        hass: HomeAssistant,
        entry: BibloConfigEntry,
        client: AsyncBiblo,
        unexpected_values: UnexpectedValues,
    ) -> None:
        """Poll the account through `client`."""
        super().__init__(
            hass,
            LOGGER,
            config_entry=entry,
            name=DOMAIN,
            update_interval=UPDATE_INTERVAL,
        )
        self.client = client
        self.unexpected_values = unexpected_values

    async def _async_update_data(self) -> BibloData:
        try:
            try:
                data, drift = await self._async_fetch()
            except LoginRequiredError:
                # No session yet, or it ended: log in again with the stored card number
                # or CPR and pincode, as the app does.
                LOGGER.debug("Logging in to the library")
                await self._async_login()
                data, drift = await self._async_fetch()
        except LoginRequiredError as err:
            async_update_failed(self.hass, self.config_entry, err)
            raise ConfigEntryAuthFailed(
                translation_domain=DOMAIN,
                translation_key="auth_failed",
                translation_placeholders={"error": str(err)},
            ) from err
        except BibloError as err:
            async_update_failed(self.hass, self.config_entry, err)
            raise UpdateFailed(
                translation_domain=DOMAIN,
                translation_key="update_failed",
                translation_placeholders={"error": str(err)},
            ) from err
        async_update_succeeded(self.hass, self.config_entry.entry_id)
        await self.unexpected_values.async_record(drift)
        return data

    async def _async_login(self) -> None:
        data = self.config_entry.data
        await self.client.login(data[CONF_USER_ID], data[CONF_PIN], data[CONF_LIBRARY])

    async def _async_fetch(self) -> tuple[BibloData, list[Drift]]:
        """Fetch, with the values biblo kept as sent instead of reading them."""
        with record_drift() as drift:
            data = BibloData(
                loans=await self.client.loans.list(),
                reservations=await self.client.reservations.list(),
            )
        return data, drift

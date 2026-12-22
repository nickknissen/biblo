"""Tests for setting up, updating and removing the Biblo integration."""

from datetime import timedelta

import httpx
from homeassistant.config_entries import SOURCE_REAUTH, ConfigEntryState
from homeassistant.const import CONF_PIN
from homeassistant.core import HomeAssistant
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util
from pytest_homeassistant.common import MockConfigEntry, async_fire_time_changed

from custom_components.biblo.const import DOMAIN, UPDATE_INTERVAL
from tests.fake import LIBRARY, FakeBiblo
from tests.ha.conftest import ENTRY_DATA, SetupIntegration, logins, state


def session_store(hass: HomeAssistant, entry: MockConfigEntry) -> Store[dict[str, object]]:
    """Return the store the entry keeps its session in."""
    return Store(hass, 1, f"{DOMAIN}.{entry.entry_id}.session", private=True)


async def test_setup_logs_in_and_keeps_the_session(
    hass: HomeAssistant, fake: FakeBiblo, setup_integration: SetupIntegration
) -> None:
    """Test the first setup logs in once and stores the session for the next start."""
    entry = await setup_integration()

    assert entry.state is ConfigEntryState.LOADED
    assert logins(fake) == 1
    stored = await session_store(hass, entry).async_load()
    assert stored is not None
    assert stored["library_id"] == LIBRARY

    await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()

    assert entry.state is ConfigEntryState.LOADED
    assert logins(fake) == 1


async def test_requests_say_they_come_from_home_assistant(
    hass: HomeAssistant, fake: FakeBiblo, setup_integration: SetupIntegration
) -> None:
    """Test the API's owners can tell the integration's requests apart."""
    await setup_integration()

    [request, *_] = fake.api_requests("/account/loans")
    assert request.headers["user-agent"].startswith("HomeAssistant biblo-python/")


async def test_an_ended_session_logs_in_again(
    hass: HomeAssistant, fake: FakeBiblo, setup_integration: SetupIntegration
) -> None:
    """Test a session the API no longer accepts is replaced by a new login."""
    entry = await setup_integration()
    fake.revoked.add(fake.access_token)
    fake.refresh_works = False

    async_fire_time_changed(hass, dt_util.utcnow() + UPDATE_INTERVAL + timedelta(seconds=1))
    await hass.async_block_till_done()

    assert entry.state is ConfigEntryState.LOADED
    assert logins(fake) == 2
    assert state(hass, "sensor.test_laner_loans").state == "8"


async def test_a_changed_pincode_asks_for_the_new_one(
    hass: HomeAssistant, config_entry: MockConfigEntry, setup_integration: SetupIntegration
) -> None:
    """Test a refused pincode stops the entry and starts reauthentication."""
    hass.config_entries.async_update_entry(config_entry, data={**ENTRY_DATA, CONF_PIN: "0000"})

    entry = await setup_integration()

    assert entry.state is ConfigEntryState.SETUP_ERROR
    [flow] = hass.config_entries.flow.async_progress()
    assert flow["context"]["source"] == SOURCE_REAUTH


async def test_an_unreachable_api_retries_setup(
    hass: HomeAssistant, fake: FakeBiblo, setup_integration: SetupIntegration
) -> None:
    """Test setup is retried later while the API fails."""
    path = f"/v2/agencies/{LIBRARY}/account/loans"
    fake.overrides[("GET", path)] = lambda request: httpx.Response(503)

    entry = await setup_integration()

    assert entry.state is ConfigEntryState.SETUP_RETRY


async def test_an_entry_unloads(hass: HomeAssistant, setup_integration: SetupIntegration) -> None:
    """Test the entry unloads."""
    entry = await setup_integration()

    assert await hass.config_entries.async_unload(entry.entry_id)
    assert entry.state is ConfigEntryState.NOT_LOADED


async def test_removing_the_entry_deletes_its_session(
    hass: HomeAssistant, setup_integration: SetupIntegration
) -> None:
    """Test the stored session goes with the entry."""
    entry = await setup_integration()

    await hass.config_entries.async_remove(entry.entry_id)
    await hass.async_block_till_done()

    assert await session_store(hass, entry).async_load() is None

"""Fixtures for the Biblo Home Assistant tests."""

from collections.abc import Awaitable, Callable, Generator
from unittest.mock import AsyncMock, patch

import pytest
import respx
from homeassistant.const import CONF_PIN
from homeassistant.core import HomeAssistant, State
from pytest_homeassistant.common import MockConfigEntry

from custom_components.biblo.const import (
    CONF_API_KEY,
    CONF_CLIENT_SECRET,
    CONF_LIBRARY,
    CONF_LIBRARY_NAME,
    CONF_USER_ID,
    DOMAIN,
)
from tests.fake import API_KEY, CLIENT_SECRET, LIBRARY, PIN, USER, FakeBiblo

type SetupIntegration = Callable[[], Awaitable[MockConfigEntry]]

LIBRARY_NAME = "Vejle Bibliotekerne"
ACCOUNT_NAME = "Test Låner"  # the recorded account's (anonymised) name
UNIQUE_ID = "0123456789abcdef0123456789abcdef"
KEYS = {CONF_API_KEY: API_KEY, CONF_CLIENT_SECRET: CLIENT_SECRET}
ENTRY_DATA = {
    CONF_LIBRARY: LIBRARY,
    CONF_LIBRARY_NAME: LIBRARY_NAME,
    CONF_USER_ID: USER,
    CONF_PIN: PIN,
    **KEYS,
}


@pytest.fixture(autouse=True)
def no_keys_from_the_environment(app_keys: None, monkeypatch: pytest.MonkeyPatch) -> None:
    """Make the integration use the entry's keys, not the ones tests/conftest.py sets."""
    monkeypatch.delenv("BIBLO_API_KEY")
    monkeypatch.delenv("BIBLO_CLIENT_SECRET")


@pytest.fixture(autouse=True)
def biblo_backend(fake: FakeBiblo) -> Generator[FakeBiblo]:
    """Route every request Home Assistant's httpx2 clients send to the fake API.

    The integration builds its own httpx2 client as in production; only the transport is
    replaced, so the real biblo library runs in these tests. These tests import httpx, as
    biblo, respx and tests/fake.py do: Home Assistant aliases it to httpx2.
    """
    with respx.mock(assert_all_called=False) as router:
        router.route().mock(side_effect=fake.handle)
        yield fake


@pytest.fixture
def mock_setup_entry() -> Generator[AsyncMock]:
    """Skip setting up the entry a config flow creates."""
    with patch("custom_components.biblo.async_setup_entry", return_value=True) as mock_setup_entry:
        yield mock_setup_entry


@pytest.fixture
def config_entry(hass: HomeAssistant) -> MockConfigEntry:
    """Return a Biblo config entry for the recorded account, added to Home Assistant."""
    entry = MockConfigEntry(
        domain=DOMAIN, title=ACCOUNT_NAME, unique_id=UNIQUE_ID, data=dict(ENTRY_DATA)
    )
    entry.add_to_hass(hass)
    return entry


@pytest.fixture
def setup_integration(hass: HomeAssistant, config_entry: MockConfigEntry) -> SetupIntegration:
    """Return a function that sets up the config entry and returns it."""

    async def setup() -> MockConfigEntry:
        await hass.config_entries.async_setup(config_entry.entry_id)
        await hass.async_block_till_done()
        return config_entry

    return setup


def state(hass: HomeAssistant, entity_id: str) -> State:
    """Return the entity's state, which must exist."""
    found = hass.states.get(entity_id)
    assert found is not None, entity_id
    return found


def logins(fake: FakeBiblo) -> int:
    """Return how many times the integration logged in at login.bib.dk."""
    return sum(1 for r in fake.requests if r.url.path.startswith("/login/identityProvider"))

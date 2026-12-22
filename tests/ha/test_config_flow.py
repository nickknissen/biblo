"""Tests for the Biblo config flow."""

from collections.abc import Callable
from typing import Any
from unittest.mock import AsyncMock

import httpx
import pytest
from homeassistant.config_entries import SOURCE_USER, ConfigEntryState, ConfigFlowResult
from homeassistant.const import CONF_PIN
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from pytest_homeassistant.common import MockConfigEntry

from custom_components.biblo.const import (
    CONF_API_KEY,
    CONF_CLIENT_SECRET,
    CONF_LIBRARY,
    CONF_USER_ID,
    DOMAIN,
)
from tests.fake import API_KEY, CLIENT_SECRET, LIBRARY, PIN, USER, FakeBiblo, fixture
from tests.ha.conftest import ACCOUNT_NAME, ENTRY_DATA, KEYS, logins

ACCOUNT = ("GET", f"/v1/agencies/{LIBRARY}/account")


async def open_account_step(hass: HomeAssistant) -> ConfigFlowResult:
    """Open the flow and submit the API key, reaching the account step."""
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "user"
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_API_KEY: API_KEY}
    )
    assert result["step_id"] == "account"
    return result


async def start_flow(hass: HomeAssistant, **changes: str) -> ConfigFlowResult:
    """Submit the API key, then the library, card number, pincode and client secret."""
    result = await open_account_step(hass)
    form = {
        CONF_LIBRARY: LIBRARY,
        CONF_USER_ID: USER,
        CONF_PIN: PIN,
        CONF_CLIENT_SECRET: CLIENT_SECRET,
        **changes,
    }
    return await hass.config_entries.flow.async_configure(result["flow_id"], form)


def schema(result: ConfigFlowResult) -> Any:
    """Return the form's schema."""
    data_schema = result["data_schema"]
    assert data_schema is not None
    return data_schema.schema


async def test_user_adds_an_account(hass: HomeAssistant, mock_setup_entry: AsyncMock) -> None:
    """Test the account is added under the account holder's name."""
    result = await start_flow(hass, **{CONF_USER_ID: f" {USER} "})

    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == ACCOUNT_NAME
    assert result["data"] == ENTRY_DATA
    assert len(mock_setup_entry.mock_calls) == 1


async def test_the_unique_id_does_not_reveal_the_card_number(
    hass: HomeAssistant, mock_setup_entry: AsyncMock
) -> None:
    """Test the unique ID, which entity IDs are made from, holds no card number or CPR."""
    result = await start_flow(hass)

    unique_id = result["result"].unique_id
    assert len(unique_id) == 32
    assert USER not in unique_id


async def test_the_form_lists_every_library_by_name(hass: HomeAssistant) -> None:
    """Test the library is picked from the API's list of libraries, sorted by name."""
    result = await open_account_step(hass)

    options = schema(result)[CONF_LIBRARY].config["options"]
    labels = [option["label"] for option in options]
    assert len(labels) == len(fixture("agencies")["data"])
    assert labels == sorted(labels)
    assert {"value": LIBRARY, "label": "Vejle Bibliotekerne"} in options


async def test_a_wrong_pincode_is_shown_and_can_be_corrected(
    hass: HomeAssistant, mock_setup_entry: AsyncMock
) -> None:
    """Test a refused login shows invalid_auth, keeps the card number, and can be retried."""
    result = await start_flow(hass, **{CONF_PIN: "0000"})

    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": "invalid_auth"}
    suggested = {
        str(key): key.description.get("suggested_value")
        for key in schema(result)
        if key.description
    }
    assert suggested[CONF_USER_ID] == USER
    assert suggested.get(CONF_PIN) is None
    assert suggested.get(CONF_CLIENT_SECRET) is None

    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {
            CONF_LIBRARY: LIBRARY,
            CONF_USER_ID: USER,
            CONF_PIN: PIN,
            CONF_CLIENT_SECRET: CLIENT_SECRET,
        },
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY


def blocked(fake: FakeBiblo) -> None:
    """Block logins, as login.bib.dk does after too many wrong pincodes."""
    fake.login_blocked = "Blocked"
    fake.login_error = None


def unreachable(fake: FakeBiblo) -> None:
    """Fail like a network without login.bib.dk."""

    def fail(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("down", request=request)

    setattr(fake, "_login", fail)  # noqa: B010


def account_answers(status: int) -> Callable[[FakeBiblo], None]:
    """Answer the account request after logging in with `status`."""

    def answer(fake: FakeBiblo) -> None:
        fake.overrides[ACCOUNT] = lambda request: httpx.Response(status, json={"message": "?"})

    return answer


@pytest.mark.parametrize(
    ("break_it", "pin", "error"),
    [
        (blocked, "0000", "login_blocked"),
        (unreachable, PIN, "cannot_connect"),
        (account_answers(503), PIN, "cannot_connect"),
        (account_answers(418), PIN, "unknown"),
    ],
    ids=["blocked", "unreachable", "server_error", "unexpected_answer"],
)
async def test_a_failed_login_shows_why(
    hass: HomeAssistant,
    fake: FakeBiblo,
    mock_setup_entry: AsyncMock,
    break_it: Callable[[FakeBiblo], None],
    pin: str,
    error: str,
) -> None:
    """Test each way logging in fails has its own error."""
    break_it(fake)

    result = await start_flow(hass, **{CONF_PIN: pin})

    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": error}
    mock_setup_entry.assert_not_called()


async def test_the_flow_stops_without_the_list_of_libraries(
    hass: HomeAssistant, fake: FakeBiblo
) -> None:
    """Test the flow aborts when the API can't list the libraries."""
    fake.overrides[("GET", "/v1/agencies")] = lambda request: httpx.Response(503)

    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_API_KEY: API_KEY}
    )

    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "cannot_connect"


async def test_a_wrong_api_key_is_asked_for_again(
    hass: HomeAssistant, mock_setup_entry: AsyncMock
) -> None:
    """Test the API key is checked by listing the libraries before anything else."""
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})

    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_API_KEY: "wrong"}
    )

    assert result["step_id"] == "user"
    assert result["errors"] == {"base": "invalid_api_key"}
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_API_KEY: API_KEY}
    )
    assert result["step_id"] == "account"


async def test_a_wrong_client_secret_is_shown(
    hass: HomeAssistant, mock_setup_entry: AsyncMock
) -> None:
    """Test a client secret the API refuses is an error of its own, and can be corrected."""
    result = await start_flow(hass, **{CONF_CLIENT_SECRET: "wrong"})

    assert result["errors"] == {"base": "invalid_keys"}
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {
            CONF_LIBRARY: LIBRARY,
            CONF_USER_ID: USER,
            CONF_PIN: PIN,
            CONF_CLIENT_SECRET: CLIENT_SECRET,
        },
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"] == ENTRY_DATA


async def test_another_account_reuses_the_keys(
    hass: HomeAssistant, config_entry: MockConfigEntry, mock_setup_entry: AsyncMock
) -> None:
    """Test a second account skips the API key and doesn't ask for the client secret."""
    hass.config_entries.async_update_entry(config_entry, data={**ENTRY_DATA, CONF_USER_ID: "1"})

    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})

    assert result["step_id"] == "account"
    assert CONF_CLIENT_SECRET not in schema(result)
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_LIBRARY: LIBRARY, CONF_USER_ID: USER, CONF_PIN: PIN}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"] == ENTRY_DATA


async def test_the_same_account_cannot_be_added_twice(
    hass: HomeAssistant, config_entry: MockConfigEntry, fake: FakeBiblo
) -> None:
    """Test the flow aborts for an account already added, before logging in."""
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_LIBRARY: LIBRARY, CONF_USER_ID: f" {USER}", CONF_PIN: PIN}
    )

    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "already_configured"
    assert logins(fake) == 0


async def test_reauth_updates_the_pincode(
    hass: HomeAssistant, config_entry: MockConfigEntry, mock_setup_entry: AsyncMock
) -> None:
    """Test reauthentication asks for the pincode again and stores it."""
    hass.config_entries.async_update_entry(config_entry, data={**ENTRY_DATA, CONF_PIN: "9999"})
    result = await config_entry.start_reauth_flow(hass)
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "reauth_confirm"

    result = await hass.config_entries.flow.async_configure(result["flow_id"], {CONF_PIN: "0000"})
    assert result["errors"] == {"base": "invalid_auth"}

    result = await hass.config_entries.flow.async_configure(result["flow_id"], {CONF_PIN: PIN})
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "reauth_successful"
    assert config_entry.data == ENTRY_DATA


async def test_reauth_can_replace_changed_keys(
    hass: HomeAssistant, config_entry: MockConfigEntry, mock_setup_entry: AsyncMock
) -> None:
    """Test keys entered on reauthentication replace the stored ones."""
    hass.config_entries.async_update_entry(
        config_entry, data={**ENTRY_DATA, CONF_API_KEY: "old", CONF_CLIENT_SECRET: "old"}
    )
    result = await config_entry.start_reauth_flow(hass)

    result = await hass.config_entries.flow.async_configure(result["flow_id"], {CONF_PIN: PIN})
    assert result["errors"] == {"base": "invalid_keys"}

    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_PIN: PIN, **KEYS}
    )
    assert result["reason"] == "reauth_successful"
    assert config_entry.data == ENTRY_DATA


async def test_an_entry_from_before_the_keys_were_removed_asks_for_them(
    hass: HomeAssistant, config_entry: MockConfigEntry
) -> None:
    """Test an entry without keys can't set up, and its reauthentication requires them."""
    without_keys = {k: v for k, v in ENTRY_DATA.items() if k not in KEYS}
    hass.config_entries.async_update_entry(config_entry, data=without_keys)

    await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()

    flows = hass.config_entries.flow.async_progress()
    assert [flow["step_id"] for flow in flows] == ["reauth_keys"]
    result = await hass.config_entries.flow.async_configure(
        flows[0]["flow_id"], {CONF_PIN: PIN, **KEYS}
    )
    await hass.async_block_till_done()  # the reload the flow ends with
    assert result["reason"] == "reauth_successful"
    assert config_entry.data == ENTRY_DATA
    assert config_entry.state is ConfigEntryState.LOADED

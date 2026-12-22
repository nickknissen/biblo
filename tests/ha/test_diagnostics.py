"""Tests for the Biblo diagnostics."""

import json
from typing import Any

from homeassistant.core import HomeAssistant
from pytest_homeassistant.components.diagnostics import get_diagnostics_for_config_entry
from pytest_homeassistant.typing import ClientSessionGenerator

from tests.fake import API_KEY, CLIENT_SECRET, PIN, USER, recorded_per_app_type
from tests.ha.conftest import ACCOUNT_NAME, UNIQUE_ID, SetupIntegration


async def test_diagnostics_leave_out_what_identifies_the_reader(
    hass: HomeAssistant, hass_client: ClientSessionGenerator, setup_integration: SetupIntegration
) -> None:
    """Test diagnostics keep the shape of the data but not who borrows what."""
    entry = await setup_integration()

    diagnostics: Any = await get_diagnostics_for_config_entry(hass, hass_client, entry)

    text = json.dumps(diagnostics, ensure_ascii=False)
    loans = [loan for loans in recorded_per_app_type("account_loans").values() for loan in loans]
    hidden = (USER, PIN, API_KEY, CLIENT_SECRET, ACCOUNT_NAME, UNIQUE_ID)
    for secret in (*hidden, *(loan["id"] for loan in loans)):
        assert secret not in text
    for loan in loans:
        assert loan["record"]["title"] not in text
    [loan, *_] = diagnostics["data"]["loans"]
    assert loan["due_date"]
    assert loan["record"]["material_type"]["category"]
    assert len(diagnostics["data"]["reservations"]) == 3

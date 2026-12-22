"""Tests for the repair issue asking to report values the API sent in an unexpected form."""

import json
from collections.abc import Iterator
from datetime import timedelta
from typing import Any

import pytest
from freezegun.api import FrozenDateTimeFactory
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers.storage import Store
from pytest_homeassistant.common import MockConfigEntry, async_fire_time_changed
from pytest_homeassistant.components.diagnostics import get_diagnostics_for_config_entry
from pytest_homeassistant.typing import ClientSessionGenerator

from custom_components.biblo.const import DOMAIN, UPDATE_INTERVAL
from tests.fake import FakeBiblo
from tests.ha.conftest import SetupIntegration

FIELD = "ListedLoan.is_renewable"
VALUE = "Sallys far, maybe"  # stands in for a value that could be personal


@pytest.fixture
def strict_models() -> Iterator[None]:
    """Parse leniently, as in production, instead of tests/conftest.py's strict mode."""
    yield


def unexpected_loans(fake: FakeBiblo) -> None:
    """Make every app type's first loan hold a value the models don't expect."""
    for loans in fake.loans.values():
        loans[0]["details"]["isRenewable"] = VALUE


def store(hass: HomeAssistant, entry: MockConfigEntry) -> Store[dict[str, Any]]:
    """Return the store the entry keeps the unexpected fields in."""
    return Store(hass, 1, f"{DOMAIN}.{entry.entry_id}.unexpected_values")


def issue(hass: HomeAssistant, entry: MockConfigEntry) -> ir.IssueEntry | None:
    """Return the entry's repair issue, if raised."""
    return ir.async_get(hass).async_get_issue(DOMAIN, f"unexpected_values_{entry.entry_id}")


async def test_expected_answers_raise_nothing(
    hass: HomeAssistant, setup_integration: SetupIntegration
) -> None:
    """Test the recorded account's answers raise no issue."""
    entry = await setup_integration()

    assert issue(hass, entry) is None
    assert await store(hass, entry).async_load() is None


async def test_an_unexpected_value_raises_a_repair_issue_and_keeps_working(
    hass: HomeAssistant, fake: FakeBiblo, setup_integration: SetupIntegration
) -> None:
    """Test the update succeeds, and the issue names the field."""
    unexpected_loans(fake)

    entry = await setup_integration()

    assert entry.state is ConfigEntryState.LOADED
    raised = issue(hass, entry)
    assert raised is not None
    assert raised.translation_key == "unexpected_values"
    assert raised.severity is ir.IssueSeverity.WARNING
    assert raised.is_fixable is False
    assert raised.translation_placeholders == {"account": entry.title, "fields": FIELD}


async def test_the_diagnostics_name_the_field_but_not_the_value(
    hass: HomeAssistant,
    hass_client: ClientSessionGenerator,
    fake: FakeBiblo,
    setup_integration: SetupIntegration,
) -> None:
    """Test a report carries what is needed to reproduce it, and no personal data."""
    unexpected_loans(fake)
    entry = await setup_integration()

    diagnostics: Any = await get_diagnostics_for_config_entry(hass, hass_client, entry)

    kept = diagnostics["unexpected_values"]
    assert kept["integration_version"]
    assert list(kept["fields"]) == [FIELD]
    assert kept["fields"][FIELD]["error"].startswith("bool_parsing: ")
    stored = await store(hass, entry).async_load()
    assert VALUE not in json.dumps(stored, ensure_ascii=False)
    assert VALUE not in json.dumps(kept, ensure_ascii=False)


async def test_a_field_is_kept_once_with_when_it_was_first_seen(
    hass: HomeAssistant,
    fake: FakeBiblo,
    setup_integration: SetupIntegration,
    freezer: FrozenDateTimeFactory,
) -> None:
    """Test later updates sending the same field don't rewrite it."""
    unexpected_loans(fake)
    entry = await setup_integration()
    first = await store(hass, entry).async_load()

    freezer.tick(UPDATE_INTERVAL + timedelta(seconds=1))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()

    assert await store(hass, entry).async_load() == first


async def test_the_repair_issue_comes_back_after_a_restart(
    hass: HomeAssistant, fake: FakeBiblo, setup_integration: SetupIntegration
) -> None:
    """Test what was kept outlives a reload, even when the API reads fine again."""
    readable = {app_type: [dict(loan) for loan in loans] for app_type, loans in fake.loans.items()}
    unexpected_loans(fake)
    entry = await setup_integration()
    ir.async_delete_issue(hass, DOMAIN, f"unexpected_values_{entry.entry_id}")
    fake.loans = readable

    await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()

    assert issue(hass, entry) is not None


async def test_fields_kept_by_another_version_are_dropped(
    hass: HomeAssistant, config_entry: MockConfigEntry, setup_integration: SetupIntegration
) -> None:
    """Test an update of the integration starts over: it may read the field by now."""
    await store(hass, config_entry).async_save(
        {"integration_version": "0.0.1", "fields": {FIELD: {"error": "x", "first_seen": "y"}}}
    )

    entry = await setup_integration()

    assert issue(hass, entry) is None


async def test_removing_the_account_removes_the_fields_and_the_repair_issue(
    hass: HomeAssistant, fake: FakeBiblo, setup_integration: SetupIntegration
) -> None:
    """Test nothing is left of an account that is gone."""
    unexpected_loans(fake)
    entry = await setup_integration()

    await hass.config_entries.async_remove(entry.entry_id)
    await hass.async_block_till_done()

    assert issue(hass, entry) is None
    assert await store(hass, entry).async_load() is None

"""Tests for the repair issue raised when the API keeps answering unexpectedly."""

import copy
from datetime import timedelta

import httpx
from freezegun.api import FrozenDateTimeFactory
from homeassistant.core import HomeAssistant
from homeassistant.helpers import issue_registry as ir
from pytest_homeassistant.common import MockConfigEntry, async_fire_time_changed

from custom_components.biblo.const import DOMAIN, UPDATE_INTERVAL
from tests.fake import LIBRARY, FakeBiblo
from tests.ha.conftest import SetupIntegration

LOANS = f"/v2/agencies/{LIBRARY}/account/loans"


def unreadable_loans(fake: FakeBiblo) -> None:
    """Make every app type's first loan hold a value the models can't read.

    These tests parse strictly (tests/conftest.py), so biblo raises ResponseValidationError
    instead of keeping the value, as it would for an answer it can't read at all.
    """
    for loans in fake.loans.values():
        loans[0]["details"]["isRenewable"] = "maybe"


def server_down(fake: FakeBiblo) -> None:
    """Make the loan list answer 503."""
    fake.overrides[("GET", LOANS)] = lambda _: httpx.Response(503)


async def update(hass: HomeAssistant, freezer: FrozenDateTimeFactory, after: timedelta) -> None:
    """Run the update due `after` from now."""
    freezer.tick(after)
    async_fire_time_changed(hass)
    await hass.async_block_till_done()


def issue(hass: HomeAssistant, entry: MockConfigEntry) -> ir.IssueEntry | None:
    """Return the entry's repair issue, if raised."""
    return ir.async_get(hass).async_get_issue(DOMAIN, f"api_changed_{entry.entry_id}")


async def test_a_day_of_unexpected_answers_raises_a_repair_issue(
    hass: HomeAssistant,
    fake: FakeBiblo,
    setup_integration: SetupIntegration,
    freezer: FrozenDateTimeFactory,
) -> None:
    """Test the issue is raised after a day of unexpected answers, not before."""
    entry = await setup_integration()
    unreadable_loans(fake)

    await update(hass, freezer, UPDATE_INTERVAL)
    await update(hass, freezer, timedelta(hours=23, minutes=59))
    assert issue(hass, entry) is None

    await update(hass, freezer, UPDATE_INTERVAL)

    raised = issue(hass, entry)
    assert raised is not None
    assert raised.translation_key == "api_changed"
    assert raised.severity is ir.IssueSeverity.ERROR
    assert raised.is_fixable is False
    assert raised.translation_placeholders is not None
    assert raised.translation_placeholders["account"] == entry.title
    assert "account/loans" in raised.translation_placeholders["error"]


async def test_a_server_that_is_down_starts_the_day_over(
    hass: HomeAssistant,
    fake: FakeBiblo,
    setup_integration: SetupIntegration,
    freezer: FrozenDateTimeFactory,
) -> None:
    """Test an outage, which passes by itself, raises nothing and resets the count."""
    entry = await setup_integration()
    unreadable_loans(fake)
    await update(hass, freezer, UPDATE_INTERVAL)

    server_down(fake)
    await update(hass, freezer, timedelta(hours=23))
    fake.overrides.clear()
    await update(hass, freezer, timedelta(hours=2))

    assert issue(hass, entry) is None


async def test_the_repair_issue_goes_away_when_an_update_succeeds(
    hass: HomeAssistant,
    fake: FakeBiblo,
    setup_integration: SetupIntegration,
    freezer: FrozenDateTimeFactory,
) -> None:
    """Test a successful update withdraws the issue."""
    entry = await setup_integration()
    readable = copy.deepcopy(fake.loans)
    unreadable_loans(fake)
    await update(hass, freezer, UPDATE_INTERVAL)
    await update(hass, freezer, timedelta(days=1))
    assert issue(hass, entry) is not None

    fake.loans = readable
    await update(hass, freezer, UPDATE_INTERVAL)

    assert issue(hass, entry) is None


async def test_removing_the_account_removes_the_repair_issue(
    hass: HomeAssistant,
    fake: FakeBiblo,
    setup_integration: SetupIntegration,
    freezer: FrozenDateTimeFactory,
) -> None:
    """Test no issue is left for an account that is gone."""
    entry = await setup_integration()
    unreadable_loans(fake)
    await update(hass, freezer, UPDATE_INTERVAL)
    await update(hass, freezer, timedelta(days=1))
    assert issue(hass, entry) is not None

    await hass.config_entries.async_remove(entry.entry_id)
    await hass.async_block_till_done()

    assert issue(hass, entry) is None

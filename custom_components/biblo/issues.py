"""The repair issue for an API that keeps answering in a way biblo can't read."""

from datetime import datetime

from biblo import (
    BadRequestError,
    BibloError,
    LoginFlowError,
    NotFoundError,
    PermissionDeniedError,
    ResponseValidationError,
)

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import issue_registry as ir
from homeassistant.util import dt as dt_util
from homeassistant.util.hass_dict import HassKey

from .const import DOMAIN, ISSUES_URL, UNEXPECTED_ANSWERS_BEFORE_ISSUE

# Errors that mean DDF or login.bib.dk changed something, so an update of the integration
# may help: an answer biblo can't read, a login page it doesn't know, or an endpoint that
# moved or was refused. A server error, a timeout or a rate limit passes by itself.
CHANGED_API_ERRORS = (
    ResponseValidationError,
    LoginFlowError,
    BadRequestError,
    NotFoundError,
    PermissionDeniedError,
)

# When each entry's unbroken run of unexpected answers began, by entry ID. Kept outside the
# coordinator, which is made anew each time Home Assistant retries a failed setup.
UNEXPECTED_SINCE: HassKey[dict[str, datetime]] = HassKey(f"{DOMAIN}_unexpected_since")


def _issue_id(entry_id: str) -> str:
    return f"api_changed_{entry_id}"


@callback
def async_update_succeeded(hass: HomeAssistant, entry_id: str) -> None:
    """Forget the unexpected answers and withdraw the repair issue.

    Also called when the entry is removed.
    """
    hass.data.setdefault(UNEXPECTED_SINCE, {}).pop(entry_id, None)
    ir.async_delete_issue(hass, DOMAIN, _issue_id(entry_id))


@callback
def async_update_failed(
    hass: HomeAssistant, entry: ConfigEntry, err: BibloError
) -> None:
    """Raise the repair issue once the answers have been unexpected for a day.

    Any other failure in between starts the day over: an API that is down or busy passes by
    itself, and no update of the integration helps.
    """
    since = hass.data.setdefault(UNEXPECTED_SINCE, {})
    if not isinstance(err, CHANGED_API_ERRORS):
        since.pop(entry.entry_id, None)
        return
    began = since.setdefault(entry.entry_id, dt_util.utcnow())
    if dt_util.utcnow() - began < UNEXPECTED_ANSWERS_BEFORE_ISSUE:
        return
    ir.async_create_issue(
        hass,
        DOMAIN,
        _issue_id(entry.entry_id),
        is_fixable=False,
        severity=ir.IssueSeverity.ERROR,
        learn_more_url=ISSUES_URL,
        translation_key="api_changed",
        translation_placeholders={"account": entry.title, "error": str(err)},
    )

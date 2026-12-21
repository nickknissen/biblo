"""Constants for the Biblo integration."""

from datetime import timedelta
from logging import getLogger

from homeassistant.const import Platform

LOGGER = getLogger(__package__)

DOMAIN = "biblo"
PLATFORMS: list[Platform] = [Platform.CALENDAR, Platform.SENSOR]

CONF_LIBRARY = "library"
CONF_LIBRARY_NAME = "library_name"
CONF_USER_ID = "user_id"

# Loans and reservations change a few times a week; a reservation becoming ready is the
# most urgent of them, and the library also sends an email or text message for it.
UPDATE_INTERVAL = timedelta(minutes=30)
# Patience with login.bib.dk and the API, as the library's own client has.
REQUEST_TIMEOUT_SECONDS = 30.0
# Sent before the library's own User-Agent, so the API's owners can tell who is calling.
USER_AGENT = "HomeAssistant"

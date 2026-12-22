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
# The Biblo app's keys, which the library doesn't ship: every entry stores them.
CONF_API_KEY = "api_key"
CONF_CLIENT_SECRET = "client_secret"

# Loans and reservations change a few times a week; a reservation becoming ready is the
# most urgent of them, and the library also sends an email or text message for it.
UPDATE_INTERVAL = timedelta(minutes=30)
# Patience with login.bib.dk and the API, as the library's own client has.
REQUEST_TIMEOUT_SECONDS = 30.0
# Where users report what the integration can't read, with its diagnostics attached.
ISSUES_URL = "https://github.com/nickknissen/biblo/issues"
# How long the API's answers must stay unreadable before the user is asked to update or
# report: a server having a bad hour passes by itself.
UNEXPECTED_ANSWERS_BEFORE_ISSUE = timedelta(days=1)
# Sent before the library's own User-Agent, so the API's owners can tell who is calling.
USER_AGENT = "HomeAssistant"

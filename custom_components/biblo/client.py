"""Create the library's client with Home Assistant's HTTP client."""

from collections.abc import Mapping
from typing import Any

from biblo import AsyncBiblo, AsyncTokenStorage

from homeassistant.core import HomeAssistant
from homeassistant.helpers.httpx_client import create_async_httpx_client

from .const import CONF_API_KEY, CONF_CLIENT_SECRET, REQUEST_TIMEOUT_SECONDS, USER_AGENT


def create_client(
    hass: HomeAssistant,
    keys: Mapping[str, Any],
    library_id: str | None = None,
    storage: AsyncTokenStorage | None = None,
) -> AsyncBiblo:
    """Return a client on an HTTP client of its own, with the Biblo app's `keys`.

    Its own, not the shared one: logging in sets login.bib.dk's cookies, which must not
    mix with another account's. It also waits as long as the library does. It never reads
    the library's `config.toml`: the keys are the entry's, and reading a file would block
    the event loop.
    """
    http_client = create_async_httpx_client(hass, timeout=REQUEST_TIMEOUT_SECONDS)
    return AsyncBiblo(
        library_id,
        storage=storage,
        # biblo is typed against httpx, which Home Assistant aliases to httpx2 at runtime.
        http_client=http_client,  # type: ignore[arg-type]
        user_agent=USER_AGENT,
        api_key=keys.get(CONF_API_KEY),
        client_secret=keys.get(CONF_CLIENT_SECRET),
        read_config_file=False,
    )

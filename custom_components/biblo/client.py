"""Create the library's client with Home Assistant's HTTP client."""

from biblo import AsyncBiblo, AsyncTokenStorage

from homeassistant.core import HomeAssistant
from homeassistant.helpers.httpx_client import create_async_httpx_client

from .const import REQUEST_TIMEOUT_SECONDS, USER_AGENT


def create_client(
    hass: HomeAssistant,
    library_id: str | None = None,
    storage: AsyncTokenStorage | None = None,
) -> AsyncBiblo:
    """Return a client on an HTTP client of its own.

    Its own, not the shared one: logging in sets login.bib.dk's cookies, which must not
    mix with another account's. It also waits as long as the library does.
    """
    http_client = create_async_httpx_client(hass, timeout=REQUEST_TIMEOUT_SECONDS)
    return AsyncBiblo(
        library_id,
        storage=storage,
        # biblo is typed against httpx, which Home Assistant aliases to httpx2 at runtime.
        http_client=http_client,  # type: ignore[arg-type]
        user_agent=USER_AGENT,
    )

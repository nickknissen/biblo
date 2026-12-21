"""Config flow for Biblo."""

from collections.abc import Mapping
from typing import Any
from uuid import uuid4

from biblo import (
    AsyncBiblo,
    BibloConnectionError,
    BibloError,
    InvalidCredentialsError,
    LoginBlockedError,
    RateLimitError,
    ServerError,
)
import probatio

from homeassistant.config_entries import ConfigFlow, ConfigFlowResult
from homeassistant.const import CONF_PIN
from homeassistant.helpers.selector import (
    SelectOptionDict,
    SelectSelector,
    SelectSelectorConfig,
    SelectSelectorMode,
    TextSelector,
    TextSelectorConfig,
    TextSelectorType,
)

from .client import create_client
from .const import CONF_LIBRARY, CONF_LIBRARY_NAME, CONF_USER_ID, DOMAIN, LOGGER

PIN_SELECTOR = TextSelector(
    TextSelectorConfig(type=TextSelectorType.PASSWORD, autocomplete="current-password")
)
REAUTH_SCHEMA = probatio.Schema({probatio.Required(CONF_PIN): PIN_SELECTOR})


class BibloConfigFlow(ConfigFlow, domain=DOMAIN):
    """Log in to a library account with its card number or CPR and pincode."""

    VERSION = 1

    def __init__(self) -> None:
        """Start without the list of libraries or a client."""
        self._libraries: dict[str, str] = {}
        self._biblo: AsyncBiblo | None = None

    def _client(self) -> AsyncBiblo:
        """Return the flow's client; its session lives only as long as the flow."""
        if self._biblo is None:
            self._biblo = create_client(self.hass)
        return self._biblo

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Ask for the library, the card number or CPR, and the pincode."""
        if not self._libraries:
            try:
                agencies = await self._client().libraries.list()
            except BibloError:
                LOGGER.exception("Could not list the libraries")
                return self.async_abort(reason="cannot_connect")
            self._libraries = {
                a.id: a.name for a in sorted(agencies, key=lambda a: a.name)
            }

        errors: dict[str, str] = {}
        if user_input is not None:
            library = user_input[CONF_LIBRARY]
            user_id = user_input[CONF_USER_ID].strip()
            pin = user_input[CONF_PIN].strip()
            self._async_abort_entries_match(
                {CONF_LIBRARY: library, CONF_USER_ID: user_id}
            )
            errors, name = await self._async_try_login(library, user_id, pin)
            if not errors:
                # Not the card number or CPR: the unique ID ends up in entity IDs and
                # registries, and a CPR number's hash is easily reversed.
                await self.async_set_unique_id(uuid4().hex)
                return self.async_create_entry(
                    title=name or self._libraries[library],
                    data={
                        CONF_LIBRARY: library,
                        CONF_LIBRARY_NAME: self._libraries[library],
                        CONF_USER_ID: user_id,
                        CONF_PIN: pin,
                    },
                )
        schema = probatio.Schema(
            {
                probatio.Required(CONF_LIBRARY): SelectSelector(
                    SelectSelectorConfig(
                        options=[
                            SelectOptionDict(value=library_id, label=name)
                            for library_id, name in self._libraries.items()
                        ],
                        mode=SelectSelectorMode.DROPDOWN,
                        sort=False,
                    )
                ),
                probatio.Required(CONF_USER_ID): TextSelector(
                    TextSelectorConfig(autocomplete="username")
                ),
                probatio.Required(CONF_PIN): PIN_SELECTOR,
            }
        )
        return self.async_show_form(
            step_id="user",
            data_schema=self.add_suggested_values_to_schema(
                schema, {k: v for k, v in (user_input or {}).items() if k != CONF_PIN}
            ),
            errors=errors,
        )

    async def async_step_reauth(
        self, entry_data: Mapping[str, Any]
    ) -> ConfigFlowResult:
        """Start reauthentication after the library refused the stored pincode."""
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Ask for the account's new pincode."""
        entry = self._get_reauth_entry()
        errors: dict[str, str] = {}
        if user_input is not None:
            pin = user_input[CONF_PIN].strip()
            errors, _ = await self._async_try_login(
                entry.data[CONF_LIBRARY], entry.data[CONF_USER_ID], pin
            )
            if not errors:
                return self.async_update_reload_and_abort(
                    entry, data_updates={CONF_PIN: pin}
                )
        return self.async_show_form(
            step_id="reauth_confirm",
            data_schema=REAUTH_SCHEMA,
            description_placeholders={
                "name": entry.title,
                "library": entry.data[CONF_LIBRARY_NAME],
            },
            errors=errors,
        )

    async def _async_try_login(
        self, library: str, user_id: str, pin: str
    ) -> tuple[dict[str, str], str | None]:
        """Log in; return the form's errors and, on success, the account holder's name."""
        client = self._client()
        try:
            await client.login(user_id, pin, library)
            account = await client.account.get()
        except InvalidCredentialsError:
            return {"base": "invalid_auth"}, None
        except LoginBlockedError:
            return {"base": "login_blocked"}, None
        except BibloConnectionError, ServerError, RateLimitError:
            return {"base": "cannot_connect"}, None
        except BibloError:
            LOGGER.exception("Unexpected answer from the library while logging in")
            return {"base": "unknown"}, None
        return {}, account.name

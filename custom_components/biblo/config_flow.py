"""Config flow for Biblo."""

from collections.abc import Mapping
from typing import Any
from uuid import uuid4

from biblo import (
    AsyncBiblo,
    AuthenticationError,
    BibloConnectionError,
    BibloError,
    InvalidCredentialsError,
    LoginBlockedError,
    PermissionDeniedError,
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
from .const import (
    CONF_API_KEY,
    CONF_CLIENT_SECRET,
    CONF_LIBRARY,
    CONF_LIBRARY_NAME,
    CONF_USER_ID,
    DOMAIN,
    LOGGER,
)

PIN_SELECTOR = TextSelector(
    TextSelectorConfig(type=TextSelectorType.PASSWORD, autocomplete="current-password")
)
KEY_SELECTOR = TextSelector(TextSelectorConfig(type=TextSelectorType.PASSWORD))
KEYS = (CONF_API_KEY, CONF_CLIENT_SECRET)


class BibloConfigFlow(ConfigFlow, domain=DOMAIN):
    """Log in to a library account with its card number or CPR and pincode.

    biblo doesn't ship the Biblo app's API key and client secret, so the flow asks for
    them, unless an account already added has them.
    """

    VERSION = 1

    def __init__(self) -> None:
        """Start without the keys, the list of libraries or a client."""
        self._keys: dict[str, str] = {}
        self._libraries: dict[str, str] = {}
        self._biblo: AsyncBiblo | None = None
        self._biblo_keys: dict[str, str] = {}

    def _client(self, keys: Mapping[str, str]) -> AsyncBiblo:
        """Return the flow's client for `keys`; its session lives only as long as the flow."""
        if self._biblo is None or self._biblo_keys != dict(keys):
            self._biblo = create_client(self.hass, keys)
            self._biblo_keys = dict(keys)
        return self._biblo

    def _known_keys(self) -> dict[str, str]:
        """Return the keys of an account already added, if one has them."""
        for entry in self._async_current_entries(include_ignore=False):
            if all(entry.data.get(key) for key in KEYS):
                return {key: entry.data[key] for key in KEYS}
        return {}

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Ask for the Biblo app's API key, unless an account already added has it."""
        if not self._keys:
            self._keys = self._known_keys()
        errors: dict[str, str] = {}
        if user_input is not None:
            self._keys = {CONF_API_KEY: user_input[CONF_API_KEY].strip()}
        if self._keys:
            errors = await self._async_list_libraries()
            if not errors:
                return await self.async_step_account()
            if errors["base"] == "cannot_connect":
                return self.async_abort(reason="cannot_connect")
            self._keys = {}
        return self.async_show_form(
            step_id="user",
            data_schema=probatio.Schema(
                {probatio.Required(CONF_API_KEY): KEY_SELECTOR}
            ),
            errors=errors,
        )

    async def _async_list_libraries(self) -> dict[str, str]:
        """Fetch the libraries, which also tells whether the API key is right."""
        try:
            agencies = await self._client(self._keys).libraries.list()
        except AuthenticationError, PermissionDeniedError:
            return {"base": "invalid_api_key"}
        except BibloError:
            LOGGER.exception("Could not list the libraries")
            return {"base": "cannot_connect"}
        self._libraries = {a.id: a.name for a in sorted(agencies, key=lambda a: a.name)}
        return {}

    async def async_step_account(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Ask for the library, card number or CPR, pincode and, unless known, secret."""
        ask_secret = CONF_CLIENT_SECRET not in self._keys
        errors: dict[str, str] = {}
        if user_input is not None:
            library = user_input[CONF_LIBRARY]
            user_id = user_input[CONF_USER_ID].strip()
            pin = user_input[CONF_PIN].strip()
            keys = dict(self._keys)
            if ask_secret:
                keys[CONF_CLIENT_SECRET] = user_input[CONF_CLIENT_SECRET].strip()
            self._async_abort_entries_match(
                {CONF_LIBRARY: library, CONF_USER_ID: user_id}
            )
            errors, name = await self._async_try_login(keys, library, user_id, pin)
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
                        **keys,
                    },
                )
        fields: dict[Any, Any] = {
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
        if ask_secret:
            fields[probatio.Required(CONF_CLIENT_SECRET)] = KEY_SELECTOR
        return self.async_show_form(
            step_id="account",
            data_schema=self.add_suggested_values_to_schema(
                probatio.Schema(fields),
                {
                    k: v
                    for k, v in (user_input or {}).items()
                    if k not in (CONF_PIN, CONF_CLIENT_SECRET)
                },
            ),
            errors=errors,
        )

    async def async_step_reauth(
        self, entry_data: Mapping[str, Any]
    ) -> ConfigFlowResult:
        """Start reauthentication after a refused login or for an entry without keys.

        An entry added with 0.4 has no keys: biblo shipped the Biblo app's then.
        """
        if all(entry_data.get(key) for key in KEYS):
            return await self.async_step_reauth_confirm()
        return await self.async_step_reauth_keys()

    async def async_step_reauth_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Ask for the account's new pincode and, if they changed, the app's keys."""
        return await self._async_reauth("reauth_confirm", user_input)

    async def async_step_reauth_keys(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Ask for the app's keys, which the entry doesn't have yet, and the pincode."""
        return await self._async_reauth("reauth_keys", user_input)

    async def _async_reauth(
        self, step_id: str, user_input: dict[str, Any] | None
    ) -> ConfigFlowResult:
        """Show `step_id`'s form; log in with what was entered and store it.

        A key left empty keeps the stored one: only reauth_keys requires them.
        """
        entry = self._get_reauth_entry()
        errors: dict[str, str] = {}
        if user_input is not None:
            pin = user_input[CONF_PIN].strip()
            keys = {key: entry.data.get(key, "") for key in KEYS}
            keys |= {key: v for key in KEYS if (v := user_input.get(key, "").strip())}
            errors, _ = await self._async_try_login(
                keys, entry.data[CONF_LIBRARY], entry.data[CONF_USER_ID], pin
            )
            if not errors:
                return self.async_update_reload_and_abort(
                    entry, data_updates={CONF_PIN: pin, **keys}
                )
        marker = probatio.Required if step_id == "reauth_keys" else probatio.Optional
        return self.async_show_form(
            step_id=step_id,
            data_schema=probatio.Schema(
                {
                    probatio.Required(CONF_PIN): PIN_SELECTOR,
                    **{marker(key): KEY_SELECTOR for key in KEYS},
                }
            ),
            description_placeholders={
                "name": entry.title,
                "library": entry.data[CONF_LIBRARY_NAME],
            },
            errors=errors,
        )

    async def _async_try_login(
        self, keys: Mapping[str, str], library: str, user_id: str, pin: str
    ) -> tuple[dict[str, str], str | None]:
        """Log in; return the form's errors and, on success, the account holder's name."""
        client = self._client(keys)
        try:
            await client.login(user_id, pin, library)
            account = await client.account.get()
        except InvalidCredentialsError:
            return {"base": "invalid_auth"}, None
        except LoginBlockedError:
            return {"base": "login_blocked"}, None
        except AuthenticationError, PermissionDeniedError:
            # The API refused the app's keys when exchanging the login for tokens.
            return {"base": "invalid_keys"}, None
        except BibloConnectionError, ServerError, RateLimitError:
            return {"base": "cannot_connect"}, None
        except BibloError:
            LOGGER.exception("Unexpected answer from the library while logging in")
            return {"base": "unknown"}, None
        return {}, account.name

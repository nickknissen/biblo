from __future__ import annotations

import asyncio
from types import TracebackType
from typing import Any, Self

import httpx

from .. import _base, models
from .._base import Session, Tokens
from .._constants import (
    API_BASE_URL,
    DEFAULT_TIMEOUT_SECONDS,
)
from ..exceptions import (
    AuthenticationError,
    BadRequestError,
    BibloConnectionError,
    NoLibraryError,
    NotLoggedInError,
)
from .login import password_login_code
from .resources import (
    AsyncAccount,
    AsyncCatalog,
    AsyncContent,
    AsyncDevices,
    AsyncFavorites,
    AsyncLibraries,
    AsyncLoans,
    AsyncMessages,
    AsyncReservations,
)
from .storage import AsyncTokenStorage


class AsyncBiblo:
    """Client for the Biblo API, the backend of the Danish public libraries' Biblo app.

        async with AsyncBiblo("763000") as biblo:          # Vejle Bibliotekerne
            result = await biblo.catalog.search("harry potter")
            await biblo.login("1234567890", "1234")
            for loan in await biblo.loans.list():
                print(loan.record.title, loan.due_date)

    `library_id` is the library ("agency") catalogue calls default to;
    `biblo.libraries.find()` looks it up. Searching and browsing work without logging in.
    Account calls default to the library the user logged in at. With a `storage`, the
    session (tokens, that library, installation id) survives restarts and token refreshes
    are saved as they happen.

    Pass `http_client` to share an `httpx.AsyncClient`, e.g. Home Assistant's; the client
    then leaves closing it to you. API requests replace its `User-Agent` with
    `biblo-python/<version> (+<project url>)`, preceded by `user_agent` (e.g. "myapp/1.2")
    if given, so the API's owners can tell who is calling.

    The Biblo app's API key (every call) and client secret (logging in, refreshing the
    session) are not part of this library, at the request of Det Digitale Folkebibliotek.
    Each comes from `api_key=`/`client_secret=`, else `BIBLO_API_KEY`/`BIBLO_CLIENT_SECRET`,
    else `config.toml` beside the default session file, unless `read_config_file` is false.
    Without one, calls that need it raise `MissingKeyError` and send nothing.
    """

    def __init__(
        self,
        library_id: str | None = None,
        *,
        storage: AsyncTokenStorage | None = None,
        http_client: httpx.AsyncClient | None = None,
        base_url: str = API_BASE_URL,
        timeout: float = DEFAULT_TIMEOUT_SECONDS,
        user_agent: str | None = None,
        api_key: str | None = None,
        client_secret: str | None = None,
        client_id: str | None = None,
        redirect_uri: str | None = None,
        read_config_file: bool = True,
    ) -> None:
        self._library_id = library_id
        self._app_client_given = (client_id, client_secret, redirect_uri, api_key)
        self._read_config_file = read_config_file
        self._app: _base.AppClient | None = None
        self._storage = storage
        self._owns_http = http_client is None
        self._http = http_client or httpx.AsyncClient(timeout=timeout)
        self._base_url = base_url.rstrip("/")
        self._user_agent = _base.api_user_agent(user_agent)
        self._session: Session | None = None
        self._refresh_lock = asyncio.Lock()

        self.libraries = AsyncLibraries(self)
        self.catalog = AsyncCatalog(self)
        self.account = AsyncAccount(self)
        self.loans = AsyncLoans(self)
        self.reservations = AsyncReservations(self)
        self.favorites = AsyncFavorites(self)
        self.messages = AsyncMessages(self)
        self.content = AsyncContent(self)
        self.devices = AsyncDevices(self)

    async def __aenter__(self) -> Self:
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        await self.aclose()

    async def aclose(self) -> None:
        if self._owns_http:
            await self._http.aclose()

    # ------------------------------------------------------------------ session

    async def _loaded(self) -> Session:
        session = self._session
        if session is None:
            saved = await self._storage.load() if self._storage else None
            session = Session.from_dict(saved) or Session()
            self._session = session
        return session

    async def _save(self) -> None:
        if self._storage is not None and self._session is not None:
            await self._storage.save(self._session.to_dict())

    async def library_id(self) -> str | None:
        """The library catalogue calls default to: the client's, else the logged-in user's."""
        return self._default_library(await self._loaded(), account=False)

    def _default_library(self, session: Session, *, account: bool) -> str | None:
        """The client's library or the login library, whichever applies first.

        Account calls prefer the login library: the user's account lives there.
        """
        if account:
            return session.library_id or self._library_id
        return self._library_id or session.library_id

    async def login_library_id(self) -> str | None:
        """The library the user logged in at; account calls default to it."""
        return (await self._loaded()).library_id

    async def is_logged_in(self) -> bool:
        return (await self._loaded()).tokens is not None

    async def tokens(self) -> Tokens | None:
        """The current tokens, refreshed if they are about to expire."""
        return await self._fresh_tokens()

    # --------------------------------------------------------------------- auth

    async def login(self, user_id: str, pincode: str, library_id: str | None = None) -> None:
        """Log in with card number or CPR and pincode at a library. No browser needed.

        Raises InvalidCredentialsError if login.bib.dk refuses them.
        """
        app = self._app_client()
        app.required_secret()  # before the pincode is sent anywhere
        app.required_api_key()
        session = await self._loaded()
        library = library_id or self._default_library(session, account=False)
        if not library:
            raise NoLibraryError("Logging in needs a library_id (see libraries.find())")
        try:
            code = await password_login_code(self._http, user_id, pincode, library, app)
        except httpx.TransportError as err:
            raise BibloConnectionError(
                f"login.bib.dk could not be reached: {_base.transport_reason(err)}"
            ) from err
        session.library_id = library
        await self.login_with_code(code)

    def _app_client(self) -> _base.AppClient:
        if self._app is None:
            self._app = _base.app_client(
                *self._app_client_given, read_config_file=self._read_config_file
            )
        return self._app

    def authorize_url(self) -> str:
        """The login.bib.dk page to open in a browser for MitID and other browser logins.

        After logging in the browser is sent to a `biblo://?code=...` URL it can't open; pass
        that URL (or just the code) to `login_with_code`.
        """
        app = self._app_client()
        return _base.authorize_url(client_id=app.client_id, redirect_uri=app.redirect_uri)

    async def login_with_code(self, code_or_redirect_url: str) -> None:
        session = await self._loaded()
        code = _base.code_from_redirect(code_or_redirect_url)
        data = await self._token_request(
            "/v1/auth/login", {"code": code, "redirect_uri": self._app_client().redirect_uri}
        )
        session.tokens = Tokens.from_response(data)
        await self._save()

    async def refresh(self) -> None:
        """Get new tokens with the refresh token. Happens on its own before they expire.

        With a storage, tokens another client (or process) saved there since are used
        instead when they are still fresh, so clients sharing a session file don't log each
        other out.
        """
        session = await self._loaded()
        if session.tokens is None:
            raise NotLoggedInError("Not logged in")
        if await self._adopt_stored_tokens(session) and not session.tokens.expires_soon:
            return
        tried = session.tokens
        try:
            data = await self._token_request(
                "/v1/auth/token-refresh", {"refresh_token": tried.refresh_token}
            )
        except (AuthenticationError, BadRequestError) as err:
            if await self._adopt_stored_tokens(session):
                return  # refreshed elsewhere meanwhile; the refresh token we sent was spent
            session.tokens = None
            await self._save()
            raise NotLoggedInError("The session has expired; log in again") from err
        session.tokens = Tokens.from_response(data)
        await self._save()

    async def _adopt_stored_tokens(self, session: Session) -> bool:
        """Take the tokens in storage if they differ from `session`'s. True if it did."""
        if self._storage is None:
            return False
        stored = Session.from_dict(await self._storage.load())
        if stored is None or stored.tokens is None or stored.tokens == session.tokens:
            return False
        session.tokens = stored.tokens
        return True

    async def logout(self) -> None:
        """End the session at the API and forget the tokens. The library is remembered."""
        session = await self._loaded()
        if session.tokens is None:
            return
        try:
            await self._call(
                None,
                "POST",
                "/v1/auth/logout",
                json={"accessToken": session.tokens.access_token},
            )
        finally:
            session.tokens = None
            await self._save()

    async def _token_request(self, template: str, form: dict[str, str]) -> dict[str, Any]:
        app = self._app_client()
        secret = app.required_secret()
        session = await self._loaded()
        response = await self._send(
            "POST",
            template,
            template,
            session,
            None,
            data=form,
            auth=httpx.BasicAuth(app.client_id, secret),
        )
        return _base.payload(response)

    async def _fresh_tokens(self) -> Tokens | None:
        session = await self._loaded()
        if session.tokens is not None and session.tokens.expires_soon:
            async with self._refresh_lock:
                if session.tokens is not None and session.tokens.expires_soon:
                    await self.refresh()
        return session.tokens

    # ------------------------------------------------------------------- global

    async def config(self) -> models.GlobalConfig:
        return await self._get(models.GlobalConfig, "/v1/config")

    async def request(
        self,
        method: str,
        path: str,
        *,
        params: dict[str, Any] | None = None,
        json: Any = None,
    ) -> Any:
        """Call any endpoint and get its JSON (without the `data` envelope), for endpoints
        this library doesn't cover yet. `{agencyId}` in `path` is filled in."""
        return await self._call(Any, method.upper(), path, params=params, json=json)

    # ---------------------------------------------------------------- transport

    async def _get[T](
        self,
        tp: type[T] | Any,
        template: str,
        path_params: dict[str, str] | None = None,
        *,
        params: dict[str, Any] | None = None,
        library_id: str | None = None,
        auth: bool = False,
        app_type: str | None = None,
    ) -> T:
        return await self._call(
            tp,
            "GET",
            template,
            path_params,
            params=params,
            library_id=library_id,
            auth=auth,
            app_type=app_type,
        )

    async def _call(
        self,
        tp: Any,
        method: str,
        template: str,
        path_params: dict[str, str] | None = None,
        *,
        params: dict[str, Any] | None = None,
        json: Any = None,
        library_id: str | None = None,
        auth: bool = False,
        app_type: str | None = None,
    ) -> Any:
        """`app_type` asks for an `x-app-type` other than the endpoint's default; it picks
        which data the API answers with (see _app_types.py)."""
        app_type = _base.app_type(method, template, app_type)  # raises before anything is sent
        session = await self._loaded()
        if auth and session.tokens is None:
            raise NotLoggedInError(f"{method} {template} needs a logged-in user")
        path_values = dict(path_params or {})
        if "{agencyId}" in template:
            library = library_id or self._default_library(session, account=auth)
            if not library:
                raise NoLibraryError("No library given (see libraries.find())")
            path_values["agencyId"] = library
        path = _base.fill_path(template, path_values)

        tokens = await self._fresh_tokens()
        kwargs: dict[str, Any] = {
            "params": _base.query(params),
            "json": json,
            "app_type": app_type,
        }
        response = await self._send(method, template, path, session, tokens, **kwargs)
        if response.status_code == 401 and tokens is not None:
            async with self._refresh_lock:
                if session.tokens is tokens:  # nobody refreshed while we waited
                    await self.refresh()
            response = await self._send(method, template, path, session, session.tokens, **kwargs)
        data = _base.payload(response)
        return data if tp is Any else _base.parse(tp, data, method, template)

    async def _send(
        self,
        method: str,
        template: str,
        path: str,
        session: Session,
        tokens: Tokens | None,
        app_type: str | None = None,
        **kwargs: Any,
    ) -> httpx.Response:
        headers = _base.headers(
            method,
            template,
            session.installation_id,
            tokens,
            self._user_agent,
            self._app_client().required_api_key(),
            app_type,
        )
        try:
            return await self._http.request(
                method, f"{self._base_url}{path}", headers=headers, **kwargs
            )
        except httpx.TransportError as err:
            reason = _base.transport_reason(err)
            raise BibloConnectionError(f"The Biblo API could not be reached: {reason}") from err

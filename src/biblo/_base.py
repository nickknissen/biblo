"""What the async and sync clients share: everything that does no I/O."""

from __future__ import annotations

import html
import os
import re
import sys
import tomllib
import uuid
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from functools import cache
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path
from typing import Any, cast, get_args
from urllib.parse import parse_qs, parse_qsl, quote, unquote, urlencode, urlparse, urlsplit

import httpx
from pydantic import TypeAdapter, ValidationError

from ._app_types import ACCEPTED_APP_TYPES, DEFAULT_APP_TYPE
from ._constants import (
    API_KEY_ENV,
    APP_VERSION,
    CLIENT_ID,
    CLIENT_ID_ENV,
    CLIENT_SECRET_ENV,
    LOGIN_BASE_URL,
    PROJECT_URL,
    REDIRECT_URI,
    REDIRECT_URI_ENV,
    SESSION_VERSION,
    TOKEN_RENEWAL_MARGIN_SECONDS,
)
from .exceptions import (
    AppTypeNotAcceptedError,
    BibloError,
    InvalidCredentialsError,
    LoginBlockedError,
    LoginError,
    LoginFlowError,
    MissingKeyError,
    ResponseValidationError,
    UnknownCatalogueError,
    UnknownMaterialError,
    UnsupportedLinkError,
    api_error,
)
from .types import Catalogue, Material, Related

try:
    VERSION = version("biblo")
except PackageNotFoundError:  # running from a source tree without installing
    VERSION = "0.0.0"

# ------------------------------------------------------------------------- session


@dataclass
class Tokens:
    """The API's OAuth tokens. The access token lasts about a month (seen 2026-11-20); the
    client refreshes it before it expires."""

    access_token: str
    refresh_token: str
    expires_at: datetime

    @classmethod
    def from_response(cls, data: dict[str, Any]) -> Tokens:
        return cls(
            access_token=data["access_token"],
            refresh_token=data["refresh_token"],
            expires_at=datetime.now(UTC) + timedelta(seconds=int(data["expires_in"])),
        )

    @classmethod
    def from_dict(cls, data: Any) -> Tokens | None:
        """Tokens saved by `to_dict`, or None if `data` isn't such a dict."""
        try:
            return cls(
                access_token=data["access_token"],
                refresh_token=data["refresh_token"],
                expires_at=datetime.fromisoformat(data["expires_at"]),
            )
        except (KeyError, TypeError, ValueError):
            return None

    def to_dict(self) -> dict[str, str]:
        return {
            "access_token": self.access_token,
            "refresh_token": self.refresh_token,
            "expires_at": self.expires_at.isoformat(),
        }

    @property
    def expires_soon(self) -> bool:
        margin = timedelta(seconds=TOKEN_RENEWAL_MARGIN_SECONDS)
        return datetime.now(UTC) + margin >= self.expires_at

    def __repr__(self) -> str:  # keep tokens out of logs and tracebacks
        return f"Tokens(expires_at={self.expires_at.isoformat()})"


CONFIG_DIR_ENV = "BIBLO_CONFIG_DIR"


def default_session_path() -> Path:
    """The session file `biblo auth login` saves to: `$BIBLO_CONFIG_DIR/session.json`, else
    `session.json` in the platform's config folder for biblo.

    The folder is the one `click.get_app_dir("biblo")` gives (the CLI's), worked out here so
    the library needs neither typer nor click: `%APPDATA%\\biblo` (else `~\\biblo`) on
    Windows, `~/Library/Application Support/biblo` on macOS, and `$XDG_CONFIG_HOME/biblo`
    (else `~/.config/biblo`) elsewhere.
    """
    return _config_dir() / "session.json"


def default_config_path() -> Path:
    """The optional settings file: `config.toml` in the folder of `default_session_path`."""
    return _config_dir() / "config.toml"


def _config_dir() -> Path:
    if override := os.environ.get(CONFIG_DIR_ENV):
        return Path(override)
    if sys.platform.startswith("win"):
        folder = os.environ.get("APPDATA", os.path.expanduser("~"))
    elif sys.platform == "darwin":
        folder = os.path.expanduser("~/Library/Application Support")
    else:
        folder = os.environ.get("XDG_CONFIG_HOME", os.path.expanduser("~/.config"))
    return Path(folder, "biblo")


@dataclass(frozen=True)
class AppClient:
    """The app the library calls as: its API key, and the OAuth client to log in as (the
    Biblo app's, unless another is set)."""

    client_id: str
    redirect_uri: str
    secret: str | None = field(repr=False)
    api_key: str | None = field(default=None, repr=False)
    config_path: Path | None = field(default=None, repr=False)
    """The `config.toml` the keys could have come from, named in `MissingKeyError`."""

    def required_secret(self) -> str:
        if self.secret:
            return self.secret
        raise MissingKeyError("client_secret", self.config_path)

    def required_api_key(self) -> str:
        if self.api_key:
            return self.api_key
        raise MissingKeyError("api_key", self.config_path)


def app_client(
    client_id: str | None = None,
    client_secret: str | None = None,
    redirect_uri: str | None = None,
    api_key: str | None = None,
    *,
    read_config_file: bool = True,
) -> AppClient:
    """Each value from the first that has it: the argument, its `BIBLO_*` environment
    variable, `config.toml` (unless `read_config_file` is false), and for the client id and
    redirect URI the Biblo app's own.

    The library ships neither the API key nor the client secret, at the request of Det
    Digitale Folkebibliotek. Reading `config.toml`, only when a value is still missing, is
    the one piece of I/O in this module.
    """
    path = default_config_path() if read_config_file else None
    saved: dict[str, str] | None = None

    def setting(given: str | None, env: str, key: str) -> str | None:
        nonlocal saved
        if found := given or os.environ.get(env):
            return found
        if path is None:
            return None
        if saved is None:
            saved = _saved_settings(path)
        return saved.get(key)

    return AppClient(
        client_id=setting(client_id, CLIENT_ID_ENV, "client_id") or CLIENT_ID,
        redirect_uri=setting(redirect_uri, REDIRECT_URI_ENV, "redirect_uri") or REDIRECT_URI,
        secret=setting(client_secret, CLIENT_SECRET_ENV, "client_secret"),
        api_key=setting(api_key, API_KEY_ENV, "api_key"),
        config_path=path,
    )


def _saved_settings(path: Path) -> dict[str, str]:
    try:
        with path.open("rb") as file:
            found = tomllib.load(file)
    except FileNotFoundError:
        return {}
    except (OSError, tomllib.TOMLDecodeError) as err:
        raise BibloError(f"Can't read {path}: {err}") from err
    return {key: value for key, value in found.items() if isinstance(value, str)}


def _new_installation_id() -> str:
    return str(uuid.uuid4())


@dataclass
class Session:
    """What a TokenStorage keeps between runs."""

    library_id: str | None = None
    installation_id: str = field(default_factory=_new_installation_id)
    tokens: Tokens | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "version": SESSION_VERSION,
            "library_id": self.library_id,
            "installation_id": self.installation_id,
            "tokens": self.tokens.to_dict() if self.tokens else None,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any] | None) -> Session | None:
        """A session saved by `to_dict`; None if there is none or it has an old version."""
        if not data or data.get("version") != SESSION_VERSION:
            return None
        installation_id = data.get("installation_id")
        if not isinstance(installation_id, str):
            installation_id = _new_installation_id()
        return cls(
            library_id=data.get("library_id"),
            installation_id=installation_id,
            tokens=Tokens.from_dict(data.get("tokens")),
        )


# ------------------------------------------------------------------------- requests


def app_type(method: str, path: str, wanted: str | None = None) -> str:
    """The `x-app-type` to send (see _app_types.py): `wanted` if given, else "biblo" where the
    endpoint accepts it. `path` may be the template (`/v1/agencies/{agencyId}/branches`) or a
    filled-in path. Raises AppTypeNotAcceptedError if the endpoint refuses `wanted`."""
    accepted = _accepted_app_types(method, path)
    if wanted is None:
        return DEFAULT_APP_TYPE if accepted is None or DEFAULT_APP_TYPE in accepted else accepted[0]
    if accepted is None:
        raise AppTypeNotAcceptedError(
            f"Can't send x-app-type {wanted!r} to {method} {path}: the spec doesn't list it"
        )
    if wanted not in accepted:
        raise AppTypeNotAcceptedError(
            f"{method} {path} doesn't accept x-app-type {wanted!r}, only {', '.join(accepted)}"
        )
    return wanted


CATALOGUE_APP_TYPES: dict[Catalogue, str] = {
    "digital": "biblo",
    "children": "biblogo",
    "all": "mybiblo",
}
"""Each `types.Catalogue` and the `x-app-type` of the app that shows it."""


def catalogue_app_type(catalogue: Catalogue) -> str:
    """The `x-app-type` that asks for `catalogue`. Raises UnknownCatalogueError for a value
    that isn't a `types.Catalogue` (a caller without type checking)."""
    try:
        return CATALOGUE_APP_TYPES[catalogue]
    except KeyError:
        choices = ", ".join(get_args(Catalogue))
        raise UnknownCatalogueError(
            f"Unknown catalogue {catalogue!r}: use one of {choices}"
        ) from None


MATERIAL_FACETS: dict[Material, str] = {
    "ebook": "e-bog",
    "audiobook": "lydbog (online)",
    "podcast": "podcast",
    "magazine": "tidsskrift (online)",
}
"""Each `types.Material` and the catalogue's `materialTypesSpecific` facet value for it."""


def material_facets(material: Material | Iterable[Material] | None) -> list[str]:
    """The facet values for one material or several. Raises UnknownMaterialError for a value
    that isn't a `types.Material` (a caller without type checking)."""
    if material is None:
        return []
    # Checked at runtime: a caller without type checking can pass anything.
    wanted = cast(list[str], [material] if isinstance(material, str) else list(material))
    if unknown := [value for value in wanted if value not in MATERIAL_FACETS]:
        choices = ", ".join(get_args(Material))
        raise UnknownMaterialError(
            f"Unknown material {', '.join(map(repr, unknown))}: use one of {choices}"
        )
    return [MATERIAL_FACETS[cast(Material, value)] for value in wanted]


# Endpoints the apps call that the spec doesn't describe (it stopped being public in
# 2026-12), with the app types a real request was answered under.
UNLISTED_APP_TYPES: dict[tuple[str, str], tuple[str, ...]] = {
    # Each lists its own items, as v1 does (recorded 2026-12-21).
    ("GET", "/v2/agencies/{agencyId}/account/loans"): ("mybiblo", "biblo", "biblogo"),
    # A work's AUTHOR and NARRATOR links (`Work.related`); each app type answers from its own
    # catalogue (probed 2026-12-22).
    ("GET", "/v1/agencies/{agencyId}/search/query"): ("mybiblo", "biblo", "biblogo"),
}


def _accepted_app_types(method: str, path: str) -> tuple[str, ...] | None:
    if found := ACCEPTED_APP_TYPES.get((method, path)) or UNLISTED_APP_TYPES.get((method, path)):
        return found
    for pattern, accepted in _endpoint_patterns():
        if pattern.fullmatch(f"{method} {path}"):
            return accepted
    return None


@cache
def _endpoint_patterns() -> list[tuple[re.Pattern[str], tuple[str, ...]]]:
    """Each endpoint's `METHOD /path/{param}` as a regex where `{param}` is one segment,
    those with fewer parameters first, so `.../reservations/convert` beats `.../{id}`."""

    def pattern(method: str, path: str) -> re.Pattern[str]:
        literal_parts = re.split(r"\{\w+\}", f"{method} {path}")
        return re.compile("[^/]+".join(map(re.escape, literal_parts)))

    known = ACCEPTED_APP_TYPES | UNLISTED_APP_TYPES
    endpoints = sorted(known.items(), key=lambda item: item[0][1].count("{"))
    return [(pattern(*key), accepted) for key, accepted in endpoints]


def api_user_agent(product: str | None = None) -> str:
    """`biblo-python/<version> (+<url>)`, after the caller's own `product` token if given.

    The app headers are copied from Biblo; this is how the API's owners can tell our
    traffic apart from the app's and find the project."""
    ours = f"biblo-python/{VERSION} (+{PROJECT_URL})"
    return f"{product} {ours}" if product else ours


def headers(
    method: str,
    template: str,
    installation_id: str,
    tokens: Tokens | None,
    user_agent: str,
    api_key: str,
    chosen_app_type: str | None = None,
) -> dict[str, str]:
    """`chosen_app_type` is one `app_type()` already returned; without it, the default."""
    result = {
        "User-Agent": user_agent,
        "x-app": f"Android/{APP_VERSION}",
        "x-app-type": chosen_app_type or app_type(method, template),
        "x-installation-id": installation_id,
        "x-api-key": api_key,
    }
    if tokens is not None:
        result["Authorization"] = f"Bearer {tokens.access_token}"
    return result


def fill_path(template: str, params: dict[str, str]) -> str:
    """`/v1/agencies/{agencyId}` with agencyId="763000" -> `/v1/agencies/763000`."""
    return re.sub(r"\{(\w+)\}", lambda m: quote(str(params[m.group(1)]), safe=":"), template)


_RELATED_PATHS: list[tuple[re.Pattern[str], Related | None]] = [
    (re.compile(r"/v1/agencies/(\d+)/search/query"), None),
    (re.compile(r"/v1/agencies/(\d+)/series/([^/]+)"), "series"),
    (re.compile(r"/v1/agencies/(\d+)/works/([^/]+)/recommendations"), "recommendations"),
]


def related_target(url: str) -> tuple[Related, str, str]:
    """What a `Link.url` from `Work.related` lists: `(kind, library id, value)`, where value is
    the author's or narrator's name as the link gives it, the series id or the work id.

    Raises UnsupportedLinkError for any other link, including one to another host."""
    parts = urlsplit(url)
    if not parts.scheme and not parts.netloc:
        for pattern, kind in _RELATED_PATHS:
            if not (match := pattern.fullmatch(parts.path)):
                continue
            library_id = match.group(1)
            if kind is not None:
                return kind, library_id, unquote(match.group(2))
            params = dict(parse_qsl(parts.query))
            for name in ("author", "narrator"):
                if params.get(name):
                    return cast(Related, name), library_id, params[name]
    raise UnsupportedLinkError(
        f"Not a link to works by an author or narrator, a series or recommendations: {url}"
    )


def query(params: dict[str, Any] | None) -> dict[str, Any]:
    """Drop unset parameters; lists become repeated keys (`ids=a&ids=b`), as the app sends."""
    return {k: v for k, v in (params or {}).items() if v is not None and v != []}


def ids(value: str | Iterable[str]) -> list[str]:
    """One id or several, as a list: `"a"` -> `["a"]`."""
    return [value] if isinstance(value, str) else list(value)


def transport_reason(err: httpx.TransportError) -> str:
    """`ConnectError: <text>`, or just `ReadTimeout` for the errors whose text is empty."""
    name = type(err).__name__
    return f"{name}: {err}" if str(err) else name


def payload(response: httpx.Response) -> Any:
    """The JSON body without its `{"data": ...}` envelope; raises APIError for errors."""
    if response.is_error:
        try:
            body: Any = response.json()
        except ValueError:
            body = response.text
        raise api_error(response.status_code, body, response.request.method, str(response.url))
    if not response.content:
        return None
    body = response.json()
    if isinstance(body, dict) and "data" in body and set(body) <= {"data", "isExternal"}:
        return body["data"]
    return body


@cache
def _adapter(tp: Any) -> TypeAdapter[Any]:
    return TypeAdapter(tp)


def parse[T](tp: type[T] | Any, data: Any, method: str, path: str) -> T:
    try:
        return _adapter(tp).validate_python(data)
    except ValidationError as err:
        raise ResponseValidationError(method, path, str(err)) from err


# ---------------------------------------------------------------------------- login


def authorize_url(**extra_params: str) -> str:
    """The login.bib.dk page the app opens. Use it for logins that need a browser (MitID)."""
    app = app_client()
    params = {
        "response_type": "code",
        "client_id": app.client_id,
        "redirect_uri": app.redirect_uri,
        "force_login": "1",  # the app always sends this
        **extra_params,
    }
    return f"{LOGIN_BASE_URL}/oauth/authorize?{urlencode(params)}"


def code_from_redirect(url_or_code: str) -> str:
    """The OAuth code from a bare code or from the `biblo://?code=...` URL."""
    text = url_or_code.strip()
    if "=" not in text:
        return text
    found = parse_qs(urlparse(text).query)
    if "error" in found:
        raise InvalidCredentialsError(f"login.bib.dk refused the login: {found}")
    if codes := found.get("code"):
        return codes[0]
    raise LoginFlowError(f"No code in the redirect URL: {text}")


def login_form_action(page: str) -> str | None:
    """The action of login.bib.dk's library-card form, or None if the page has none."""
    form = re.search(r'<form[^>]*id="borchk-login-form"[^>]*>', page)
    if form is None:
        return None
    action = re.search(r'action="([^"]+)"', form.group(0))
    return html.unescape(action.group(1)) if action else None


_WRONG_CREDENTIALS = "wrong card number/CPR or pincode"
_REFUSED_LOGIN_MESSAGES = {  # the codes that are the user's to fix; others: LoginFlowError
    "bonfd": _WRONG_CREDENTIALS,  # borrower not found
    "bonui": _WRONG_CREDENTIALS,  # ... and the input didn't look like a user id
    "bnimu": (  # borrower not in municipality
        "The library says you don't live in its municipality; "
        "log in at your own municipality's library"
    ),
}


def returned_login_form_error(url: str, page: str) -> LoginError:
    """The error for login.bib.dk's form shown again after submitting it.

    login.bib.dk (DBC's hejmdal) redirects back to its form with `error=<code>` and, while
    tries are left, `retries=<n>`. A wrong card number/pincode or municipality is an
    InvalidCredentialsError. Its other codes (e.g. "sevua", service unavailable, or "bcnsl",
    the library can't check the municipality) are no fault of the user's: LoginFlowError."""
    query = parse_qs(urlparse(url).query)
    code = query.get("error", [None])[0]
    retries = query.get("retries", [""])[0]
    retries_left = int(retries) if retries.isdigit() else None
    if code is None:
        message = login_page_error(page) or _WRONG_CREDENTIALS
    elif code in _REFUSED_LOGIN_MESSAGES:
        message = _REFUSED_LOGIN_MESSAGES[code]
    else:
        detail = login_page_error(page)
        return LoginFlowError(
            f"login.bib.dk could not check the login (error {code})"
            + (f": {detail}" if detail else "")
        )
    if retries_left is not None:
        message += f" ({retries_left} {'try' if retries_left == 1 else 'tries'} left)"
    return InvalidCredentialsError(message, code=code, retries_left=retries_left)


def blocked_login_error(page: str) -> LoginBlockedError:
    """The error for login.bib.dk's 429 page after too many failed logins.

    hejmdal's page says "Login blokeret i N minutter." (or "... 1 minut.")."""
    found = re.search(r"blokeret i (\d+) minut", page)
    minutes = int(found.group(1)) if found else None
    wait = (
        f"wait {minutes} minute{'' if minutes == 1 else 's'}"
        if minutes is not None
        else "wait a while"
    )
    return LoginBlockedError(
        f"login.bib.dk blocks logins after too many failed ones; {wait} and try again",
        minutes=minutes,
    )


def login_page_error(page: str) -> str | None:
    """The message login.bib.dk shows after a refused login, if one can be found."""
    pattern = r'<[^>]+(?:class|id)="[^"]*(?:error|alert)[^"]*"[^>]*>(.*?)</'
    for raw in re.findall(pattern, page, re.S | re.I):
        text = " ".join(html.unescape(re.sub(r"<[^>]+>", " ", raw)).split())
        if text:
            return text
    return None

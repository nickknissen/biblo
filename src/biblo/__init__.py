"""Unofficial client for Biblo, the Danish public libraries' app for e-books, audiobooks and
podcasts (Det Digitale Folkebibliotek).

    from biblo import Biblo

    with Biblo("763000") as biblo:                       # Vejle Bibliotekerne
        for work in biblo.catalog.search("harry potter").works:
            print(work.title)

`AsyncBiblo` is the same client for asyncio.
"""

from . import helpers, models, types
from ._async import AsyncBiblo, AsyncFileTokenStorage, AsyncMemoryTokenStorage, AsyncTokenStorage
from ._base import VERSION as __version__
from ._base import Tokens, authorize_url, code_from_redirect, default_session_path
from ._sync import Biblo, FileTokenStorage, MemoryTokenStorage, TokenStorage
from .exceptions import (
    APIError,
    AuthenticationError,
    BadRequestError,
    BibloConnectionError,
    BibloError,
    ConflictError,
    ExternalLoanError,
    InvalidCredentialsError,
    LoginBlockedError,
    LoginError,
    LoginFlowError,
    LoginRequiredError,
    MissingKeyError,
    NoLibraryError,
    NotFoundError,
    NotLoggedInError,
    PermissionDeniedError,
    PickupBranchRequiredError,
    RateLimitError,
    ResponseValidationError,
    ServerError,
    UnknownCatalogueError,
    UnknownMaterialError,
    UnsupportedLinkError,
)
from .models._lenient import Drift, record_drift
from .types import Catalogue, Material

__all__ = [
    "APIError",
    "AsyncBiblo",
    "AsyncFileTokenStorage",
    "AsyncMemoryTokenStorage",
    "AsyncTokenStorage",
    "AuthenticationError",
    "BadRequestError",
    "Biblo",
    "BibloConnectionError",
    "BibloError",
    "Catalogue",
    "ConflictError",
    "Drift",
    "ExternalLoanError",
    "FileTokenStorage",
    "InvalidCredentialsError",
    "LoginBlockedError",
    "LoginError",
    "LoginFlowError",
    "LoginRequiredError",
    "Material",
    "MemoryTokenStorage",
    "MissingKeyError",
    "NoLibraryError",
    "NotFoundError",
    "NotLoggedInError",
    "PermissionDeniedError",
    "PickupBranchRequiredError",
    "RateLimitError",
    "ResponseValidationError",
    "ServerError",
    "TokenStorage",
    "Tokens",
    "UnknownCatalogueError",
    "UnknownMaterialError",
    "UnsupportedLinkError",
    "__version__",
    "authorize_url",
    "code_from_redirect",
    "default_session_path",
    "helpers",
    "models",
    "record_drift",
    "types",
]

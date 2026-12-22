from __future__ import annotations

import os
import time
from collections.abc import AsyncIterator, Generator, Iterator
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from importlib.util import find_spec
from pathlib import Path

import httpx
import pytest

from biblo import AsyncBiblo, AsyncMemoryTokenStorage, Biblo, MemoryTokenStorage
from biblo._base import Session, Tokens
from biblo.models._lenient import strict
from tests.fake import API_KEY, CLIENT_SECRET, LIBRARY, FakeBiblo

# The Home Assistant tests need its environment: uv sync --no-default-groups --group ha.
collect_ignore = [] if find_spec("homeassistant") else ["ha"]


def pytest_terminal_summary(terminalreporter: pytest.TerminalReporter) -> None:
    if collect_ignore:
        terminalreporter.write_line(
            "tests/ha not run: homeassistant is not installed. Run scripts/ha-test.sh.",
            yellow=True,
        )


@contextmanager
def machine_time_zone(name: str) -> Generator[None]:
    """Run as if the machine's local time zone were `name` (POSIX only)."""
    before = os.environ.get("TZ")
    os.environ["TZ"] = name
    time.tzset()
    try:
        yield
    finally:
        if before is None:
            del os.environ["TZ"]
        else:
            os.environ["TZ"] = before
        time.tzset()


@pytest.fixture(autouse=True)
def app_keys(
    request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """The keys the fake API expects, where a user would put the real ones, and an empty
    config folder so the machine's own `config.toml` is never read.

    Live tests keep the machine's: the real keys, from `BIBLO_API_KEY` (a secret in CI) or
    `config.toml`."""
    if request.node.get_closest_marker("live"):
        return
    monkeypatch.setenv("BIBLO_API_KEY", API_KEY)
    monkeypatch.setenv("BIBLO_CLIENT_SECRET", CLIENT_SECRET)
    monkeypatch.setenv("BIBLO_CONFIG_DIR", str(tmp_path / "biblo-config"))


@pytest.fixture(autouse=True)
def strict_models() -> Iterator[None]:
    """Tests fail on any value that doesn't match the models, instead of keeping it."""
    with strict():
        yield


@pytest.fixture
def fake() -> FakeBiblo:
    return FakeBiblo()


@pytest.fixture
def storage() -> AsyncMemoryTokenStorage:
    return AsyncMemoryTokenStorage()


@pytest.fixture
async def biblo(fake: FakeBiblo, storage: AsyncMemoryTokenStorage) -> AsyncIterator[AsyncBiblo]:
    http = httpx.AsyncClient(transport=httpx.MockTransport(fake.handle))
    async with AsyncBiblo(LIBRARY, storage=storage, http_client=http) as client:
        yield client
    await http.aclose()


@pytest.fixture
async def logged_in(fake: FakeBiblo, storage: AsyncMemoryTokenStorage) -> AsyncIterator[AsyncBiblo]:
    """A client restored from a saved session, as after `biblo auth login`."""
    fake.token_number = 1
    storage.data = saved_session(access="access-1", refresh="refresh-1")
    http = httpx.AsyncClient(transport=httpx.MockTransport(fake.handle))
    async with AsyncBiblo(storage=storage, http_client=http) as client:
        yield client
    await http.aclose()


@pytest.fixture
def sync_biblo(fake: FakeBiblo) -> Iterator[Biblo]:
    http = httpx.Client(transport=httpx.MockTransport(fake.handle))
    with Biblo(LIBRARY, storage=MemoryTokenStorage(), http_client=http) as client:
        yield client
    http.close()


def saved_session(
    access: str = "access-1", refresh: str = "refresh-1", expires_in: timedelta = timedelta(hours=1)
) -> dict:
    tokens = Tokens(access, refresh, datetime.now(UTC) + expires_in)
    return Session(library_id=LIBRARY, installation_id="install-1", tokens=tokens).to_dict()

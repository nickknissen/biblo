"""A fake Biblo API and login.bib.dk, served through httpx.MockTransport.

Catalogue endpoints answer with real responses recorded by scripts/capture_fixtures.py.
Account endpoints start from a real account's anonymised responses (tests/fixtures/README.md),
each as the asking app type saw it. What that account didn't hold (a digital reservation, a
printed book of a made-up record) is made up below, shaped like what the real API returned
(#3), for tests to add.
"""

from __future__ import annotations

import base64
import json
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs

import httpx

from biblo._base import _accepted_app_types
from biblo._constants import CLIENT_ID

API_KEY = "test-api-key"
CLIENT_SECRET = "test-client-secret"
"""Made up, like `API_KEY`: the real ones are not in the repo. `conftest.py` puts both in
the environment."""

FIXTURES = Path(__file__).parent / "fixtures"
API = "api.detdigitalefolkebibliotek.dk"
LOGIN = "login.bib.dk"
USER, PIN = "0102031234", "1234"
LIBRARY = "763000"
PAGE = "2cc7760a-33ff-4268-b07a-d0d283dc88f4"  # the recorded content page
# The recorded work's SERIES link, and the names its AUTHOR and NARRATOR links give.
SERIES = "0b75d1ae84f09c571070addcf8a2bbc2a03e2c4d4250d22aaf223be965750e7a"
BY = {"author": "Joanne K. Rowling", "narrator": "Jesper Christensen (f. 1948)"}
APP_TYPES = ("biblo", "biblogo", "mybiblo")


def fixture(name: str) -> Any:
    return json.loads((FIXTURES / f"{name}.json").read_text())["body"]


def recorded(name: str, app_type: str) -> Any:
    """An account fixture as `app_type` saw it: `<name>_<app type>` where that app type's
    answer differed from Biblo's, else `<name>` (see tests/fixtures/README.md)."""
    variant = f"{name}_{app_type}"
    return fixture(variant if (FIXTURES / f"{variant}.json").exists() else name)


def recorded_per_app_type(name: str) -> dict[str, list[dict[str, Any]]]:
    return {app_type: recorded(name, app_type)["data"] for app_type in APP_TYPES}


# The recorded account (tests/fixtures/README.md): 4 digital loans listed under "biblo",
# 3 of them under "biblogo"; 4 physical loans, only under "mybiblo", the third not
# renewable; 3 physical reservations, only under "mybiblo", the first ready for pickup.
# Loans are as the v2 list gives them.
DIGITAL_LOAN_IDS = [f"TestLoan00000000000{n}" for n in (1, 2, 3, 4)]
DIGITAL_LOAN_ID = DIGITAL_LOAN_IDS[1]  # Støj, borrowed under "biblo"
PHYSICAL_LOAN_IDS = [f"TestLoan00000000000{n}" for n in (5, 6, 7, 8)]
RESERVATION_IDS = ["900000001", "900000002", "900000003"]

# Made up: the recorded account had no digital reservation.
RESERVATION = {
    "id": "r-1",
    "reservationDate": "2026-11-01T10:00:00.000Z",
    "state": "RESERVED",
    "details": {
        "recordId": "870970-basis:141661116",
        "workId": "work-of:870970-basis:22252852",
        "title": "Harry Potter og De Vises Sten",
        "materialType": {
            "display": "lydbog (online)",
            "displayWithPronoun": "Denne lydbog (online)",
            "category": "AUDIO_BOOKS_ONLINE",
        },
        "blueTitle": False,
    },
}
# An eReolen Global (OverDrive) audiobook, recorded anonymously: its record has
# webAccess.externalAccess, and borrowing it answers error_borrow_external (#25).
EXTERNAL_WORK = "work-of:850160-katalog:990004275700907386"
EXTERNAL_RECORD = "150061-netlydbog:ODN0002766628"
EXTERNAL_URL = "http://link.overdrive.com/?websiteID=100515&titleID=2766628"
PRINTED_BOOK = {"display": "bog", "displayWithPronoun": "Denne bog", "category": "BOOKS"}
# A made-up printed book: fixtures carry no real account's ids (#3).
PHYSICAL_RECORD = "870970-basis:99999901"
# A physical loan, as `x-app-type: mybiblo` lists them in v2 (account_loans_mybiblo.json).
PHYSICAL_LOAN: dict[str, Any] = {
    "id": "p-loan-1",
    "details": {
        "type": "singleLibrary",
        "loanDate": "2026-11-12T10:00:00.000Z",
        "dueDate": "2026-12-10T10:00:00.000Z",
        "isRenewable": True,
        "materialId": "TestMaterial9001",
    },
    "record": {
        "title": "En trykt bog",
        "author": "En Forfatter",
        "publishYear": "2024",
        "catalogue": {
            "workId": "work-of:870970-basis:99999901",
            "recordId": PHYSICAL_RECORD,
            "materialType": PRINTED_BOOK,
            "blueTitle": False,
            "series": False,
        },
    },
}


def v1_loan(loan: dict[str, Any]) -> dict[str, Any]:
    """A v2 listed loan in v1's shape, which a renewal answers with."""
    details = {k: v for k, v in loan["details"].items() if k not in ("type", "materialId")}
    record = {k: v for k, v in loan["record"].items() if k not in ("catalogue", "periodical")}
    return {"id": loan["id"], **details, "record": {**record, **loan["record"]["catalogue"]}}


# Made up: no physical renewal has been recorded yet (#8). The spec gives `renewalStatus` no
# values and the apps never read it (#27), so this value is invented, not the API's.
INVENTED_RENEWAL_STATUS = ["INVENTED_BY_TESTS"]
RENEWED_DUE_DATE = "2027-01-07T10:00:00.000Z"

Handler = Callable[[httpx.Request], httpx.Response]


@dataclass
class FakeBiblo:
    """`loans`, `reservations`, `favorites` and `messages` are what each app type lists."""

    requests: list[httpx.Request] = field(default_factory=list)
    token_number: int = 0
    refresh_works: bool = True
    revoked: set[str] = field(default_factory=set)
    overrides: dict[tuple[str, str], Handler] = field(default_factory=dict)
    loans: dict[str, list[dict[str, Any]]] = field(
        default_factory=lambda: recorded_per_app_type("account_loans")
    )
    reservations: dict[str, list[dict[str, Any]]] = field(
        default_factory=lambda: recorded_per_app_type("account_reservations")
    )
    favorites: dict[str, list[dict[str, Any]]] = field(
        default_factory=lambda: recorded_per_app_type("favorites")
    )
    messages: dict[str, list[dict[str, Any]]] = field(
        default_factory=lambda: {
            t: recorded("messages", t)["data"]["messages"] for t in ("biblo", "mybiblo")
        }
    )
    account: dict[str, Any] = field(default_factory=lambda: fixture("account")["data"])
    quotas: dict[str, Any] = field(default_factory=lambda: fixture("account_quotas")["data"])
    fees: list[dict[str, Any]] = field(default_factory=lambda: fixture("account_fees")["data"])
    renewal_status: list[str] = field(default_factory=lambda: list(INVENTED_RENEWAL_STATUS))
    # How login.bib.dk (hejmdal) refuses a wrong card number/pincode: a redirect back to its
    # form with `error=<code>&retries=<n>`, each left out when None; or, when `login_blocked`
    # holds the page's text, hejmdal's 429 "Blocked" page.
    login_error: str | None = "bonfd"
    login_retries: int | None = 4
    login_blocked: str | None = None

    @property
    def access_token(self) -> str:
        return f"access-{self.token_number}"

    def handle(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if request.url.host == LOGIN:
            return self._login(request)
        if request.url.host != API:
            raise AssertionError(f"Unexpected host {request.url}")
        if (invalid := _check_body(request)) is not None:
            return _error(400, 4000, "VALIDATION", invalid)
        if (override := self.overrides.get((request.method, request.url.path))) is not None:
            return override(request)
        return self._api(request)

    def api_requests(self, path_part: str = "") -> list[httpx.Request]:
        return [r for r in self.requests if r.url.host == API and path_part in r.url.path]

    # --------------------------------------------------------------- login.bib.dk

    def _login(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path == "/oauth/authorize":
            assert request.url.params["client_id"] == CLIENT_ID
            assert request.url.params["redirect_uri"] == "biblo://"
            return httpx.Response(302, headers={"location": "/login"})
        if path == "/login" and request.method == "GET":
            page = (FIXTURES / "login_page.html").read_text()
            if "returnurl" in request.url.params:  # sent back after a refused login
                page = page.replace(
                    "<body",
                    '<body><div class="error-message">Forkert lånernummer eller pinkode</div',
                    1,
                )
            return httpx.Response(200, text=page)
        if path.startswith("/login/identityProviderCallback/borchk/") and request.method == "POST":
            form = parse_qs(request.content.decode())
            ok = form.get("loginBibDkUserId") == [USER] and form.get("pincode") == [PIN]
            if not ok or form.get("agency") != [LIBRARY]:
                return self._refused_login()
            return httpx.Response(302, headers={"location": "/oauth/authorize/continue"})
        if path == "/oauth/authorize/continue":
            return httpx.Response(302, headers={"location": "biblo://?code=the-code&state="})
        return httpx.Response(404)

    def _refused_login(self) -> httpx.Response:
        """Like hejmdal's identityProviderValidationFailed and blockClientUntilTime."""
        if self.login_blocked is not None:
            page = f"<html><body><p class='error'>{self.login_blocked}</p></body></html>"
            return httpx.Response(429, text=page)
        location = f"/login?token=smaug-token&returnurl=biblo%3A%2F%2F&agency={LIBRARY}"
        if self.login_error is not None:
            location += f"&error={self.login_error}&presel={LIBRARY}"
        if self.login_retries is not None:
            location += f"&retries={self.login_retries}"
        return httpx.Response(302, headers={"location": location})

    # ------------------------------------------------------------------------ API

    def _api(self, request: httpx.Request) -> httpx.Response:
        if request.headers.get("x-api-key") != API_KEY:
            return _recorded_error("error_missing_api_key")
        path = request.url.path
        method = request.method

        if path == "/v1/auth/login":
            if refused := self._check_client_auth(request):
                return refused
            form = parse_qs(request.content.decode())
            assert form == {"code": ["the-code"], "redirect_uri": ["biblo://"]}, form
            return self._new_tokens()
        if path == "/v1/auth/token-refresh":
            if refused := self._check_client_auth(request):
                return refused
            form = parse_qs(request.content.decode())
            if not self.refresh_works or form["refresh_token"] != [f"refresh-{self.token_number}"]:
                return _error(401, 4103, "UNAUTHORIZED", "Invalid refresh token")
            return self._new_tokens()
        if path == "/v1/auth/logout":
            return httpx.Response(204)

        sent = request.headers["x-app-type"]
        accepted = _accepted_app_types(method, path)
        if accepted is not None and sent not in accepted:
            # As recorded in error_forbidden_app_type*.json.
            listed = ", ".join(accepted)
            message = f"This endpoint is available to app-type(s): {listed}. Received: {sent}."
            return _error(403, 4205, "FORBIDDEN", message)

        # Mit Biblo sees print and CDs too: where one was recorded, its own fixture (#1).
        mit_biblo = request.headers["x-app-type"] == "mybiblo"
        lib = f"/v1/agencies/{LIBRARY}"
        work = f"{lib}/works/work-of:870970-basis:22252852"
        external_work = f"{lib}/works/{EXTERNAL_WORK}"
        page = f"{lib}/content/pages/{PAGE}"
        public = {
            "/v1/agencies": "agencies",
            f"{lib}/configuration": "agency_configuration",
            f"{lib}/branches": "branches",
            f"{lib}/openstatus": "open_status",
            f"{lib}/events": "events",
            f"{lib}/search/facets": "facets",
            f"{lib}/search/suggest": "suggest",
            work: "work_all" if mit_biblo else "work",
            f"{work}/material-type-status": "availability",
            f"{work}/recommendations": "recommendations",
            f"{lib}/series/{SERIES}": "series",
            f"{lib}/records/870970-basis:141629433": "record",
            external_work: "work_external",
            f"{external_work}/material-type-status": "availability_external",
            f"{lib}/records/{EXTERNAL_RECORD}": "record_external",
            f"{lib}/content/categories": "categories",
            f"{lib}/content/known-pages": "known_pages_all" if mit_biblo else "known_pages",
            page: "page",
        }
        if method == "GET" and path in public:
            return httpx.Response(200, json=fixture(public[path]))
        if method == "GET" and path.startswith(f"{page}/elements/"):
            return httpx.Response(200, json=fixture("page_element"))
        if method == "GET" and (match := re.fullmatch(r"/v1/agencies/(\d+)", path)):
            agency = [a for a in fixture("agencies")["data"] if a["id"] == match.group(1)]
            if agency:
                return httpx.Response(200, json={"data": agency[0]})
        if method == "GET" and path == f"/v1/agencies/{LIBRARY}/search/works":
            return self._search(request)
        if method == "GET" and path == f"{lib}/search/query":
            for role in ("author", "narrator"):
                if request.url.params.get(role) == BY[role]:
                    return httpx.Response(200, json=fixture(f"by_{role}"))
                if role in request.url.params:
                    return httpx.Response(200, json={"data": []})
            return _error(400, 1000, "VALIDATION", "✖ Invalid input")

        if path.startswith(f"/v1/agencies/{LIBRARY}/account") or path.startswith("/v1/user"):
            if (denied := self._check_bearer(request)) is not None:
                return denied
            return self._account(request)
        if (method, path) == ("GET", f"/v2/agencies/{LIBRARY}/account/loans"):
            if (denied := self._check_bearer(request)) is not None:
                return denied
            return self._account(request)
        return _error(404, 4000, "NOT_FOUND", f"Cannot find any route matching [{method}] {path}")

    def _search(self, request: httpx.Request) -> httpx.Response:
        """The recorded page of 5 works, sliced as if the catalogue had 12 hits."""
        mit_biblo = request.headers["x-app-type"] == "mybiblo"
        works = fixture("search_all" if mit_biblo else "search")["data"]["works"]
        offset = int(request.url.params.get("offset", 0))
        limit = int(request.url.params.get("limit", 10))
        catalogue = [works[i % len(works)] for i in range(12)]
        page = catalogue[offset : offset + limit]
        return httpx.Response(200, json={"data": {"hitcount": 12, "works": page}})

    def _account(self, request: httpx.Request) -> httpx.Response:
        path, method = request.url.path, request.method
        # The real API lists physical items only to Mit Biblo, and digital ones only to the
        # others (#3); Biblo GO lists only the loans made in Biblo GO.
        app_type = request.headers["x-app-type"]
        mit_biblo = app_type == "mybiblo"
        base = f"/v1/agencies/{LIBRARY}/account"
        if (method, path) == ("GET", base):
            return httpx.Response(200, json={"data": self.account})
        if (method, path) == ("PATCH", base):
            body = json.loads(request.content)
            if (branch_id := body.get("preferredPickupBranchId")) is not None:
                [branch] = [b for b in fixture("branches")["data"] if b["id"] == branch_id]
                self.account["preferredPickupBranch"] = {"id": branch_id, "name": branch["name"]}
            return httpx.Response(200, json={"data": self.account})
        if (method, path) == ("GET", f"{base}/quotas"):
            return httpx.Response(200, json={"data": self.quotas})
        if (method, path) == ("GET", f"{base}/fees"):
            return httpx.Response(200, json={"data": self.fees})
        if (method, path) == ("GET", f"/v2/agencies/{LIBRARY}/account/loans"):
            return httpx.Response(200, json={"data": self.loans[app_type]})
        if (method, path) == ("POST", f"{base}/loans"):
            body = json.loads(request.content)
            if body.get("recordId") == EXTERNAL_RECORD:
                return _recorded_error("error_borrow_external")
            loan = fixture("account_borrow")["data"]
            loan["record"]["recordId"] = body["recordId"]
            return httpx.Response(200, json={"data": loan})
        if (method, path) == ("POST", f"{base}/loans/renew"):
            ids = request.url.params.get_list("loanIds")
            digital = {loan["id"] for t in ("biblo", "biblogo") for loan in self.loans[t]}
            if digital.intersection(ids):
                # The API takes "Only physical loan IDs" and refuses the whole request.
                return _recorded_error("error_renew_digital")
            # A refused renewal is left out of `data`; the apps judge by that alone (#27).
            # Refused here: an id Mit Biblo doesn't list, or a loan that isn't renewable.
            renewable = {
                loan["id"]: v1_loan(loan)
                for loan in self.loans["mybiblo"]
                if loan["details"].get("isRenewable") is not False
            }
            return httpx.Response(
                200,
                json={
                    "data": [
                        {
                            "loanDetails": {**renewable[i], "dueDate": RENEWED_DUE_DATE},
                            "renewalStatus": self.renewal_status,
                        }
                        for i in ids
                        if i in renewable
                    ]
                },
            )
        if (method, path) == ("GET", f"{base}/reservations"):
            return httpx.Response(200, json={"data": self.reservations[app_type]})
        if (method, path) == ("POST", f"{base}/reservations"):
            record_ids = json.loads(request.content)["recordIds"]
            if PHYSICAL_RECORD in record_ids and not mit_biblo:
                # The status and message the real API answered with on 2026-11-20 (#3).
                message = f"No material types found for records: {PHYSICAL_RECORD}"
                return _error(400, 4000, "VALIDATION", message)
            return httpx.Response(200, json={"data": [RESERVATION]})
        if (method, path) == ("DELETE", f"{base}/reservations"):
            return httpx.Response(204)
        if method == "PATCH" and (match := re.fullmatch(f"{base}/reservations/([^/]+)", path)):
            return self._update_reservation(match.group(1), json.loads(request.content))
        if (method, path) == ("GET", "/v1/user/favorites"):
            return httpx.Response(200, json={"data": self.favorites[app_type]})
        if method in ("PUT", "DELETE") and path.startswith("/v1/user/favorites"):
            return httpx.Response(204)
        if (method, path) == ("GET", "/v1/user/messages"):
            return httpx.Response(200, json={"data": {"messages": self.messages[app_type]}})
        return _error(404, 4000, "NOT_FOUND", f"No fake for [{method}] {path}")

    def _update_reservation(self, reservation_id: str, body: dict[str, Any]) -> httpx.Response:
        """Change a physical reservation. Made up: no update has been recorded yet (#8), so
        the new expiry date (the reservation date plus `expiryInterval` days) is a guess."""
        found = [r for r in self.reservations["mybiblo"] if r["id"] == reservation_id]
        if not found or not found[0].get("physical"):
            message = f"Reservation {reservation_id} not found"
            return _error(404, 4000, "NOT_FOUND", message)
        reservation = found[0]
        physical = reservation["physical"]
        if (branch_id := body.get("pickupBranch")) is not None:
            physical["pickupBranch"] = branch_id
        if (days := body.get("expiryInterval")) is not None:
            reserved = datetime.fromisoformat(reservation["reservationDate"]).date()
            physical["expiryDate"] = (reserved + timedelta(days=days)).isoformat()
        return httpx.Response(200, json={"data": reservation})

    def _check_client_auth(self, request: httpx.Request) -> httpx.Response | None:
        """A 401 for a wrong client secret. Made up: the real API's answer isn't recorded."""
        expected = base64.b64encode(f"{CLIENT_ID}:{CLIENT_SECRET}".encode()).decode()
        if request.headers.get("authorization") != f"Basic {expected}":
            return _error(401, 4101, "UNAUTHORIZED", "Invalid client credentials")
        return None

    def _check_bearer(self, request: httpx.Request) -> httpx.Response | None:
        header = request.headers.get("authorization", "")
        token = re.sub(r"^Bearer ", "", header)
        if not header.startswith("Bearer ") or token != self.access_token or token in self.revoked:
            return _recorded_error("error_invalid_token")
        return None

    def _new_tokens(self) -> httpx.Response:
        self.token_number += 1
        return httpx.Response(
            200,
            json={
                "access_token": self.access_token,
                "token_type": "Bearer",
                "expires_in": 3600,
                "refresh_token": f"refresh-{self.token_number}",
            },
        )


SPEC = json.loads((Path(__file__).parents[1] / "spec" / "ddf-openapi.json").read_text())
BODY_SCHEMAS = [
    (method.upper(), re.compile(re.sub(r"\{[^}]+\}", "[^/]+", template)), body["schema"])
    for template, operations in SPEC["paths"].items()
    for method, operation in operations.items()
    if isinstance(operation, dict)
    if (body := operation.get("requestBody", {}).get("content", {}).get("application/json"))
]


def _check_body(request: httpx.Request) -> str | None:
    """Why a JSON body doesn't match the spec's request schema, or None if it does.

    Checks keys, required fields and types, not the spec's patterns and lengths. Unlike the
    spec, unknown keys are always refused, so a misspelled field can't pass unnoticed.
    """
    if not request.content or "json" not in request.headers.get("content-type", ""):
        return None
    for method, path, schema in BODY_SCHEMAS:
        if method == request.method and path.fullmatch(request.url.path):
            return _mismatch(json.loads(request.content), schema, "body")
    return None


def _mismatch(value: Any, schema: dict[str, Any], where: str) -> str | None:
    if value is None and schema.get("nullable"):
        return None
    if "$ref" in schema:
        return _mismatch(value, SPEC["components"]["schemas"][schema["$ref"].split("/")[-1]], where)
    if value is None:
        return f"{where} is null"
    for part in schema.get("allOf", []):
        if (problem := _mismatch(value, part, where)) is not None:
            return problem
    if options := schema.get("anyOf") or schema.get("oneOf"):
        problems = [_mismatch(value, option, where) for option in options]
        if None not in problems:
            return " or ".join(p for p in problems if p)
    if "enum" in schema and value not in schema["enum"]:
        return f"{where} is {value!r}, not one of {schema['enum']}"
    match schema.get("type"):
        case "object":
            if not isinstance(value, dict):
                return f"{where} is not an object"
            properties = schema.get("properties", {})
            if unknown := sorted(set(value) - set(properties)):
                return f"{where} has unknown keys {unknown}"
            if missing := sorted(set(schema.get("required", [])) - set(value)):
                return f"{where} misses {missing}"
            for key, item in value.items():
                if (problem := _mismatch(item, properties[key], f"{where}.{key}")) is not None:
                    return problem
        case "array":
            if not isinstance(value, list):
                return f"{where} is not an array"
            for i, item in enumerate(value):
                if (
                    problem := _mismatch(item, schema.get("items", {}), f"{where}[{i}]")
                ) is not None:
                    return problem
        case "string" if not isinstance(value, str):
            return f"{where} is not a string"
        case "integer" if not isinstance(value, int) or isinstance(value, bool):
            return f"{where} is not an integer"
        case "number" if not isinstance(value, int | float) or isinstance(value, bool):
            return f"{where} is not a number"
        case "boolean" if not isinstance(value, bool):
            return f"{where} is not a boolean"
    return None


def _error(status: int, code: int, kind: str, message: str) -> httpx.Response:
    return httpx.Response(status, json={"id": code, "type": kind, "message": message})


def _recorded_error(name: str) -> httpx.Response:
    recording = json.loads((FIXTURES / f"{name}.json").read_text())
    return httpx.Response(recording["status"], json=recording["body"])

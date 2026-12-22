"""The endpoints return typed models (parsed strictly in tests) and send the right bodies."""

from __future__ import annotations

import json
import logging

import httpx
import pytest

from biblo import (
    AsyncBiblo,
    BadRequestError,
    Biblo,
    BibloError,
    ExternalLoanError,
    NotFoundError,
    PermissionDeniedError,
    PickupBranchRequiredError,
    ResponseValidationError,
    UnsupportedLinkError,
    models,
    record_drift,
)
from biblo.models import _lenient
from tests.fake import (
    BY,
    DIGITAL_LOAN_ID,
    DIGITAL_LOAN_IDS,
    EXTERNAL_RECORD,
    EXTERNAL_URL,
    LIBRARY,
    PHYSICAL_LOAN,
    PHYSICAL_LOAN_IDS,
    PHYSICAL_RECORD,
    RESERVATION,
    RESERVATION_IDS,
    SERIES,
    FakeBiblo,
    fixture,
)


async def test_catalogue(biblo: AsyncBiblo) -> None:
    result = await biblo.catalog.search("harry potter", limit=5)
    assert result.hitcount == 12
    assert isinstance(result.works[0], models.WorkLight)

    work = await biblo.catalog.work(result.works[0].id)
    assert work.title.startswith("Harry Potter")
    assert {v.material_type.display for v in work.variations} >= {"e-bog"}

    availability = await biblo.catalog.availability(work.id)
    assert all(isinstance(a.available, bool) for a in availability)

    record = await biblo.catalog.record("870970-basis:141629433")
    assert record.material_type.category == "EBOOKS"

    facets = await biblo.catalog.facets("harry potter")
    assert any(f.id == "materialTypesSpecific" for f in facets.facets)
    assert (await biblo.catalog.suggest("harr"))[0].title


async def test_iter_search_pages_through_every_hit(biblo: AsyncBiblo, fake: FakeBiblo) -> None:
    works = [w async for w in biblo.catalog.iter_search("potter", page_size=5)]
    assert len(works) == 12
    offsets = [r.url.params.get("offset") for r in fake.api_requests("/search/works")]
    assert offsets == ["0", "5", "10"]


async def test_iter_search_stops_at_max_results(biblo: AsyncBiblo, fake: FakeBiblo) -> None:
    works = [w async for w in biblo.catalog.iter_search("potter", page_size=5, max_results=7)]
    assert len(works) == 7
    limits = [r.url.params.get("limit") for r in fake.api_requests("/search/works")]
    assert limits == ["5", "2"]


async def test_related_follows_each_of_a_works_links(biblo: AsyncBiblo, fake: FakeBiblo) -> None:
    work = await biblo.catalog.work("work-of:870970-basis:22252852")
    links = {link.type: link for link in work.related or []}
    assert links.keys() == {"AUTHOR", "NARRATOR", "SERIES", "RECOMMENDATION"}
    for link in links.values():
        works = await biblo.catalog.related(link)
        assert works
        assert all(isinstance(w, models.WorkLight) for w in works)

    queries = [dict(r.url.params) for r in fake.api_requests("/search/query")]
    # The narrator's name is sent as the link gives it, life dates and all.
    assert queries == [{"author": BY["author"]}, {"narrator": BY["narrator"]}]
    assert fake.api_requests(f"/series/{SERIES}")
    assert fake.api_requests("/recommendations")


async def test_by_author_and_narrator_ask_the_chosen_catalogue(
    biblo: AsyncBiblo, fake: FakeBiblo
) -> None:
    works = await biblo.catalog.by_author(BY["author"])
    assert works[0].title
    assert await biblo.catalog.by_narrator("Someone else") == []
    await biblo.catalog.by_author(BY["author"], catalogue="all")
    await biblo.catalog.series(SERIES, catalogue="children")
    app_types = [r.headers["x-app-type"] for r in fake.api_requests("/search/query")]
    assert app_types == ["biblo", "biblo", "mybiblo"]
    assert fake.api_requests("/series/")[-1].headers["x-app-type"] == "biblogo"


async def test_related_uses_the_library_the_link_names(biblo: AsyncBiblo, fake: FakeBiblo) -> None:
    link = models.Link(type="AUTHOR", url="/v1/agencies/746100/search/query?author=X%20Y")
    with pytest.raises(NotFoundError):  # the fake knows only one library
        await biblo.catalog.related(link)
    [sent] = fake.api_requests("/search/query")
    assert sent.url.path == "/v1/agencies/746100/search/query"
    assert dict(sent.url.params) == {"author": "X Y"}


@pytest.mark.parametrize(
    "url",
    [
        "/v1/agencies/763000/search/works?q=potter&type=creator",
        "/v1/agencies/763000/content/pages/abc",
        "/v1/agencies/763000/search/query",
        "/v1/agencies/763000/search/query?title=Potter",
        "https://example.com/v1/agencies/763000/series/abc",
        "//example.com/v1/agencies/763000/series/abc",
    ],
)
async def test_related_refuses_other_links(biblo: AsyncBiblo, fake: FakeBiblo, url: str) -> None:
    with pytest.raises(UnsupportedLinkError):
        await biblo.catalog.related(models.Link(type="SEARCH_SUGGESTION", url=url))
    assert fake.api_requests("/v1/") == []


async def test_libraries(biblo: AsyncBiblo) -> None:
    vejle = await biblo.libraries.find("vejle")
    assert [a.id for a in vejle] == [LIBRARY]
    config = await biblo.libraries.configuration()
    assert config.reservations.expiry_intervals
    status = await biblo.libraries.open_status()
    assert status.status_list[0].branch_id
    assert await biblo.libraries.events()
    assert await biblo.content.categories()


async def test_branch_names_maps_each_branch_id_to_its_name(
    biblo: AsyncBiblo, fake: FakeBiblo
) -> None:
    names = await biblo.libraries.branch_names()
    assert names["DK-763004"] == "Børkop Bibliotek"
    assert names == {b["id"]: b["name"] for b in fixture("branches")["data"]}
    assert len(fake.api_requests("/branches")) == 1


def test_branch_names_in_the_sync_client(sync_biblo: Biblo) -> None:
    assert sync_biblo.libraries.branch_names(library_id=LIBRARY)["DK-763007"].startswith("Vejle")


async def test_loans(logged_in: AsyncBiblo, fake: FakeBiblo) -> None:
    loans = await logged_in.loans.list()
    assert loans[1].id == DIGITAL_LOAN_ID
    assert loans[1].record.title.startswith("Støj")
    assert loans[1].record.shelfmark == "13.16"
    assert loans[1].due_date.tzinfo is not None
    assert loans[1].type == "singleLibrary"

    loan = await logged_in.loans.borrow("870970-basis:141629433")
    assert loan.record.record_id == "870970-basis:141629433"
    assert json.loads(fake.api_requests("/account/loans")[-1].content) == {
        "recordId": "870970-basis:141629433"
    }


async def test_borrowing_a_title_lent_elsewhere_says_where(logged_in: AsyncBiblo) -> None:
    with pytest.raises(ExternalLoanError) as error:
        await logged_in.loans.borrow(EXTERNAL_RECORD)
    assert isinstance(error.value, NotFoundError)
    assert error.value.external_url == EXTERNAL_URL
    assert error.value.source == "eReolen Global"
    assert EXTERNAL_URL in str(error.value)
    assert "eReolen Global" in str(error.value)


async def test_a_borrow_is_one_request(logged_in: AsyncBiblo, fake: FakeBiblo) -> None:
    before = len(fake.api_requests())
    await logged_in.loans.borrow("870970-basis:141629433")
    assert len(fake.api_requests()) == before + 1


@pytest.mark.parametrize(
    "record_id",
    [
        "870970-basis:141629433",  # a record the API lends: the 404 had another cause
        "870970-basis:00000000",  # a record whose lookup fails too
    ],
)
async def test_other_404s_from_borrowing_stay_as_they_are(
    logged_in: AsyncBiblo, fake: FakeBiblo, record_id: str
) -> None:
    fake.overrides[("POST", f"/v1/agencies/{LIBRARY}/account/loans")] = lambda _: httpx.Response(
        404, json=fixture("error_borrow_external")
    )
    with pytest.raises(NotFoundError) as error:
        await logged_in.loans.borrow(record_id)
    assert type(error.value) is NotFoundError
    assert error.value.method == "POST"
    assert fake.api_requests("/records/")[-1].url.path.endswith(record_id)


async def test_a_loan_left_out_of_the_renewal_answer_was_not_renewed(
    logged_in: AsyncBiblo, fake: FakeBiblo
) -> None:
    details = {**PHYSICAL_LOAN["details"], "isRenewable": False}
    refused = {**PHYSICAL_LOAN, "id": "p-loan-2", "details": details}
    fake.loans["mybiblo"] += [PHYSICAL_LOAN, refused]
    renewed = await logged_in.loans.renew(["p-loan-1", "p-loan-2", "no-such-loan"])
    assert [r.loan_details.id for r in renewed] == ["p-loan-1"]
    assert renewed[0].loan_details.due_date.year == 2027
    sent = fake.api_requests("/renew")[-1].url.params.get_list("loanIds")
    assert sent == ["p-loan-1", "p-loan-2", "no-such-loan"]


async def test_renewing_a_digital_loan_is_refused(logged_in: AsyncBiblo) -> None:
    """The API renews only physical loans, and refuses the whole request (recorded)."""
    with pytest.raises(BadRequestError, match="Could not resolve request"):
        await logged_in.loans.renew([DIGITAL_LOAN_ID])


async def test_reservations(logged_in: AsyncBiblo, fake: FakeBiblo) -> None:
    made = await logged_in.reservations.create("870970-basis:141661116", expiry_days=30)
    assert made[0].state == "RESERVED"
    assert json.loads(fake.api_requests("/account/reservations")[-1].content) == {
        "recordIds": ["870970-basis:141661116"],
        "expiryInterval": 30,
    }
    await logged_in.reservations.cancel(["r-1", "r-2"])
    cancel = fake.api_requests("/account/reservations")[-1]
    assert cancel.method == "DELETE"
    assert cancel.url.params.get_list("reservationIds") == ["r-1", "r-2"]


def reserved_with(fake: FakeBiblo) -> dict:
    [post] = [r for r in fake.api_requests("/account/reservations") if r.method == "POST"]
    return json.loads(post.content)


async def test_reserving_a_periodical_issue_sends_the_specs_fields(
    logged_in: AsyncBiblo, fake: FakeBiblo
) -> None:
    await logged_in.reservations.create(
        "870970-basis:141661116",
        pickup_branch_id="b",
        periodical_volume="1",
        periodical_number="2",
        periodical_year="2026",
    )
    assert reserved_with(fake)["periodical"] == {"volume": "1", "number": "2", "year": "2026"}


async def test_a_periodical_issue_can_be_picked_by_year_alone(
    logged_in: AsyncBiblo, fake: FakeBiblo
) -> None:
    await logged_in.reservations.create("870970-basis:141661116", periodical_year="2026")
    assert reserved_with(fake)["periodical"] == {"year": "2026"}


async def test_the_old_periodical_parameters_are_gone(logged_in: AsyncBiblo) -> None:
    with pytest.raises(TypeError):
        await logged_in.reservations.create("870970-basis:141661116", volume_number="2")  # ty: ignore[unknown-argument]


async def test_account_listings_include_physical_items(
    logged_in: AsyncBiblo, fake: FakeBiblo
) -> None:
    """The API hides physical items unless asked as Mit Biblo (#3)."""
    reservations = await logged_in.reservations.list()
    assert [r.id for r in reservations] == RESERVATION_IDS  # recorded under "mybiblo" only
    assert all(r.physical is not None for r in reservations)
    assert reservations[0].claim is not None

    fake.reservations["biblo"].append(RESERVATION)
    reservations = await logged_in.reservations.list()
    assert [(r.id, r.physical is not None) for r in reservations][:2] == [
        ("r-1", False),
        (RESERVATION_IDS[0], True),
    ]
    loans = await logged_in.loans.list()
    assert [loan.id for loan in loans] == [*DIGITAL_LOAN_IDS, *PHYSICAL_LOAN_IDS]
    assert {loan.record.material_type.category for loan in loans[4:]} == {"BOOKS"}
    assert [loan.material_id for loan in loans[3:5]] == [None, "TestMaterial0001"]
    assert [loan.is_renewable for loan in loans[4:]] == [True, True, False, True]


async def test_an_item_listed_under_both_app_types_appears_once(
    logged_in: AsyncBiblo, fake: FakeBiblo
) -> None:
    fake.reservations["biblo"].append(fake.reservations["mybiblo"][0])
    fake.loans["mybiblo"].append(fake.loans["biblo"][0])
    assert [r.id for r in await logged_in.reservations.list()] == RESERVATION_IDS
    loans = await logged_in.loans.list()
    assert [loan.id for loan in loans] == [*DIGITAL_LOAN_IDS, *PHYSICAL_LOAN_IDS]


def test_sync_account_listings_include_physical_items(sync_biblo: Biblo) -> None:
    sync_biblo.login("0102031234", "1234")
    assert [r.id for r in sync_biblo.reservations.list()] == RESERVATION_IDS
    loans = sync_biblo.loans.list()
    assert [loan.id for loan in loans] == [*DIGITAL_LOAN_IDS, *PHYSICAL_LOAN_IDS]


async def test_a_reservation_with_a_pickup_branch_is_made_as_mit_biblo(
    logged_in: AsyncBiblo, fake: FakeBiblo
) -> None:
    """Under "biblo" the API doesn't know physical records (#3)."""
    await logged_in.reservations.create(["870970-basis:141661116"], pickup_branch_id="DK-1")
    await logged_in.reservations.create(["870970-basis:141661116"])
    physical, digital = [r for r in fake.api_requests("/reservations") if r.method == "POST"]
    assert physical.headers["x-app-type"] == "mybiblo"
    assert digital.headers["x-app-type"] == "biblo"


async def test_reserving_a_physical_record_without_a_branch_says_it_needs_one(
    logged_in: AsyncBiblo,
) -> None:
    with pytest.raises(PickupBranchRequiredError) as caught:
        await logged_in.reservations.create(PHYSICAL_RECORD)
    assert isinstance(caught.value, BibloError)
    assert "physical" in str(caught.value)
    assert "pickup_branch_id" in str(caught.value)


async def test_the_fake_api_refuses_bodies_the_spec_does_not_describe(
    logged_in: AsyncBiblo,
) -> None:
    """So the client can't drift from the spec's request models unnoticed."""
    body = {"recordIds": ["870970-basis:141661116"], "periodical": {"volumeNumber": "2"}}
    with pytest.raises(BadRequestError, match="volumeNumber"):
        await logged_in.request("POST", "/v1/agencies/{agencyId}/account/reservations", json=body)


def test_sync_client_reserves_a_periodical_issue(sync_biblo: Biblo, fake: FakeBiblo) -> None:
    sync_biblo.login("0102031234", "1234")
    sync_biblo.reservations.create(
        "870970-basis:141661116",
        pickup_branch_id="b",
        periodical_volume="1",
        periodical_number="2",
        periodical_year="2026",
    )
    assert reserved_with(fake)["periodical"] == {"volume": "1", "number": "2", "year": "2026"}


async def test_account_favorites_and_messages(logged_in: AsyncBiblo, fake: FakeBiblo) -> None:
    quotas = await logged_in.account.quotas()
    assert quotas.remaining_loan_quotas.ebook == 6
    assert await logged_in.account.fees() == []
    favorites = await logged_in.favorites.list()
    assert len(favorites) == 4
    assert favorites[0].title
    await logged_in.favorites.add("work-of:1")
    assert json.loads(fake.api_requests("/favorites")[-1].content) == {"workId": "work-of:1"}
    assert await logged_in.messages.list() == []  # the recorded message is Mit Biblo's


async def test_raw_request_for_uncovered_endpoints(biblo: AsyncBiblo) -> None:
    data = await biblo.request("GET", "/v1/agencies/{agencyId}/search/works", params={"q": "x"})
    assert data["hitcount"] == 12  # plain JSON, envelope removed


async def test_api_errors_are_typed(biblo: AsyncBiblo, fake: FakeBiblo) -> None:
    with pytest.raises(NotFoundError) as info:
        await biblo.catalog.work("work-of:does-not-exist")
    assert info.value.status_code == 404
    assert info.value.type == "NOT_FOUND"

    def forbidden(request: httpx.Request) -> httpx.Response:
        return httpx.Response(403, json={"id": 4205, "type": "FORBIDDEN", "message": "app-type"})

    fake.overrides[("GET", f"/v1/agencies/{LIBRARY}/search/works")] = forbidden
    with pytest.raises(PermissionDeniedError, match="app-type"):
        await biblo.catalog.search("x")


def _with_null_title(request: httpx.Request) -> httpx.Response:
    body = fixture("work")
    body["data"]["title"] = None
    return httpx.Response(200, json=body)


async def test_unexpected_values_fail_in_strict_mode(biblo: AsyncBiblo, fake: FakeBiblo) -> None:
    fake.overrides[("GET", f"/v1/agencies/{LIBRARY}/works/w")] = _with_null_title
    with pytest.raises(ResponseValidationError, match="title"):
        await biblo.catalog.work("w")


def test_content_pages_may_lack_a_link_box_color_and_a_page_image() -> None:
    """The live API sends null for both (#40), which the spec forbids."""
    box = models.ElementLinkBox.model_validate(
        {
            "type": "AppContentElementGoLinkbox",
            "id": "1",
            "title": "Lydbøger",
            "description": "",
            "color": None,
            "image": "https://example.com/box.png",
            "contentId": "c-1",
        }
    )
    assert box.color is None
    page = models.Page.model_validate(
        {"title": "Forside", "subtitle": "", "image": None, "elements": []}
    )
    assert page.image is None


def test_unexpected_values_are_kept_and_logged_when_lenient(
    fake: FakeBiblo, caplog: pytest.LogCaptureFixture
) -> None:
    fake.overrides[("GET", f"/v1/agencies/{LIBRARY}/works/w")] = _with_null_title
    token = _lenient._strict.set(False)
    try:
        http = httpx.Client(transport=httpx.MockTransport(fake.handle))
        with (
            caplog.at_level(logging.DEBUG, "biblo"),
            record_drift() as drift,
            Biblo(LIBRARY, http_client=http) as client,
        ):
            work = client.catalog.work("w")
    finally:
        _lenient._strict.reset(token)
    assert work.title is None  # kept as sent
    assert work.variations  # the rest still parsed
    [found] = drift
    assert (found.model, found.field, found.value) == ("Work", "title", "None")
    assert found.error.startswith("string_type: ")
    assert "Work.title" in caplog.text


def test_sync_client_mirrors_the_async_one(sync_biblo: Biblo, fake: FakeBiblo) -> None:
    works = list(sync_biblo.catalog.iter_search("potter", page_size=5, max_results=6))
    assert len(works) == 6
    sync_biblo.login("0102031234", "1234")
    assert sync_biblo.loans.list()[1].id == DIGITAL_LOAN_ID
    assert fake.api_requests("/account/loans")[-1].headers["authorization"] == "Bearer access-1"

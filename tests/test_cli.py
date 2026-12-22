from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

import httpx
import pytest

from biblo import Biblo, __version__
from biblo.cli import _state, main
from tests.conftest import machine_time_zone
from tests.fake import (
    DIGITAL_LOAN_ID,
    EXTERNAL_RECORD,
    EXTERNAL_URL,
    EXTERNAL_WORK,
    LIBRARY,
    PHYSICAL_LOAN,
    PHYSICAL_LOAN_IDS,
    PHYSICAL_RECORD,
    PIN,
    RESERVATION,
    RESERVATION_IDS,
    USER,
    FakeBiblo,
    fixture,
)

Run = Callable[..., tuple[int, str, str]]


@pytest.fixture(autouse=True)
def cli_env(fake: FakeBiblo, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Point the CLI at a temp config dir and the fake API."""
    monkeypatch.setenv("BIBLO_CONFIG_DIR", str(tmp_path))
    monkeypatch.delenv("BIBLO_LIBRARY", raising=False)
    monkeypatch.delenv("BIBLO_USER", raising=False)
    monkeypatch.delenv("BIBLO_PIN", raising=False)
    monkeypatch.setenv("COLUMNS", "200")

    class FakeBackedBiblo(Biblo):
        def __init__(self, *args: Any, **kwargs: Any) -> None:
            kwargs["http_client"] = httpx.Client(transport=httpx.MockTransport(fake.handle))
            super().__init__(*args, **kwargs)

    monkeypatch.setattr(_state, "Biblo", FakeBackedBiblo)
    return tmp_path


@pytest.fixture
def run(capsys: pytest.CaptureFixture[str]) -> Run:
    """Run the real entry point, so its error handling and exit codes are tested too."""

    def invoke(*args: str) -> tuple[int, str, str]:
        with pytest.raises(SystemExit) as exit_info:
            main(list(args))
        captured = capsys.readouterr()
        code = exit_info.value.code
        status = code if isinstance(code, int) else (0 if code is None else 1)
        return status, captured.out, captured.err

    return invoke


def test_search_table_and_json(run: Run) -> None:
    code, out, _ = run("search", "harry potter", "-l", LIBRARY, "-n", "3")
    assert code == 0
    assert "Harry Potter" in out
    assert "work-of:" in out

    code, out, _ = run("search", "harry potter", "-l", LIBRARY, "-n", "2", "--json")
    works = json.loads(out)
    assert len(works) == 2
    assert works[0]["title"]


def test_search_format_flags_filter_by_material(run: Run, fake: FakeBiblo) -> None:
    code, _, _ = run("search", "potter", "-l", LIBRARY, "--audiobook", "--magazine", "--json")
    assert code == 0
    params = fake.api_requests("/search/works")[-1].url.params
    assert params.get_list("materialTypesSpecific") == ["lydbog (online)", "tidsskrift (online)"]


def test_the_cli_has_no_facet_strings_of_its_own() -> None:
    source = (Path(__file__).parents[1] / "src/biblo/cli/catalog.py").read_text()
    for facet in ("e-bog", "lydbog (online)", "tidsskrift (online)"):
        assert facet not in source


def test_search_all_catalogues_finds_print(run: Run, fake: FakeBiblo) -> None:
    code, out, _ = run("search", "harry potter", "-l", LIBRARY, "--catalogue", "all", "--json")
    assert code == 0
    formats = {t["display"] for w in json.loads(out) for t in w["material_types"]}
    assert "bog" in formats
    assert fake.api_requests("/search/works")[-1].headers["x-app-type"] == "mybiblo"


def test_work_in_all_catalogues_lists_printed_editions(run: Run, fake: FakeBiblo) -> None:
    work_id = "work-of:870970-basis:22252852"
    code, out, _ = run("work", work_id, "-l", LIBRARY, "--catalogue", "all", "--json")
    assert code == 0
    formats = {v["material_type"]["display"] for v in json.loads(out)["work"]["variations"]}
    assert "bog" in formats
    assert {r.headers["x-app-type"] for r in fake.api_requests("/works/")} == {"mybiblo"}


def test_work_points_to_its_related_lists(run: Run) -> None:
    work_id = "work-of:870970-basis:22252852"
    code, out, err = run("work", work_id, "-l", LIBRARY)
    assert code == 0, err
    assert f"More by Joanne K. Rowling: biblo related {work_id} author" in out
    assert f"More read by Jesper Christensen: biblo related {work_id} narrator" in out
    assert f"The series Harry Potter: biblo related {work_id} series" in out
    assert f"Works like this: biblo related {work_id} recommendations" in out


def test_related_lists_the_works_a_link_leads_to(run: Run, fake: FakeBiblo) -> None:
    work_id = "work-of:870970-basis:22252852"
    code, out, err = run("related", work_id, "narrator", "-l", LIBRARY)
    assert code == 0, err
    assert "Harry Potter og fangen fra Azkaban" in out
    assert dict(fake.api_requests("/search/query")[-1].url.params) == {
        "narrator": "Jesper Christensen (f. 1948)"
    }

    code, out, _ = run("related", work_id, "series", "-l", LIBRARY, "--json")
    assert [w["title"] for w in json.loads(out)][0] == "Harry Potter og de vises sten"


def test_related_without_that_link_or_with_a_bad_kind_fails(run: Run) -> None:
    code, _, err = run("related", EXTERNAL_WORK, "narrator", "-l", LIBRARY)
    assert code == 1
    assert "has no narrator link" in err
    code, _, err = run("related", EXTERNAL_WORK, "publisher", "-l", LIBRARY)
    assert code == 2
    assert "KIND must be author, narrator, series or recommendations" in err


def test_work_lent_elsewhere_links_there_instead_of_borrow(run: Run) -> None:
    code, out, err = run("work", EXTERNAL_WORK, "-l", LIBRARY)
    assert code == 0, err
    assert f"Borrow in eReolen Global: {EXTERNAL_URL}" in out
    assert "biblo borrow" not in out


def test_work_lent_both_ways_links_and_suggests_borrow(run: Run, fake: FakeBiblo) -> None:
    work = fixture("work_external")
    work["data"]["variations"].append(fixture("record")["data"])
    path = f"/v1/agencies/{LIBRARY}/works/{EXTERNAL_WORK}"
    fake.overrides[("GET", path)] = lambda _: httpx.Response(200, json=work)
    code, out, err = run("work", EXTERNAL_WORK, "-l", LIBRARY)
    assert code == 0, err
    assert f"Borrow in eReolen Global: {EXTERNAL_URL}" in out
    assert "Borrow with: biblo borrow <record id>" in out


def test_work_lent_by_biblo_suggests_borrow(run: Run) -> None:
    code, out, err = run("work", "work-of:870970-basis:22252852", "-l", LIBRARY)
    assert code == 0, err
    assert "Borrow with: biblo borrow <record id>" in out
    assert "Borrow in" not in out


def test_unknown_catalogue_is_a_usage_error(run: Run) -> None:
    code, _, err = run("search", "harry potter", "-l", LIBRARY, "--catalogue", "nope")
    assert code == 2
    assert "catalogue" in err


def test_library_by_name(run: Run) -> None:
    code, out, err = run("search", "potter", "-l", "vejle", "-n", "1")
    assert code == 0, err


def test_the_cli_names_itself_on_every_api_request(run: Run, fake: FakeBiblo) -> None:
    code, _, err = run("search", "potter", "-l", "vejle", "-n", "1")
    assert code == 0, err
    agents = [r.headers["user-agent"] for r in fake.api_requests()]
    assert len(agents) >= 2  # resolving the library by name, then the search
    assert all(a.startswith(f"biblo-cli/{__version__} biblo-python/") for a in agents)


def test_ambiguous_library_name_is_a_usage_error(run: Run) -> None:
    code, _, err = run("search", "potter", "-l", "bibliotek")
    assert code == 2
    assert "several libraries" in err


def test_without_a_library_says_how_to_pick_one(run: Run) -> None:
    code, _, err = run("search", "potter")
    assert code == 2
    assert "--library" in err


def test_account_commands_need_login_with_exit_code_4(run: Run) -> None:
    code, _, err = run("loans")
    assert code == 4
    assert "biblo auth login" in err


def test_login_then_loans_then_logout(
    run: Run, cli_env: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("BIBLO_PIN", PIN)
    code, _, err = run("auth", "login", "-l", LIBRARY, "--user", USER)
    assert code == 0, err
    assert "Logged in to" in err
    session_file = cli_env / "session.json"
    assert json.loads(session_file.read_text())["library_id"] == LIBRARY
    assert PIN not in session_file.read_text()

    code, out, _ = run("loans")
    assert code == 0
    assert "Støj" in out

    code, out, _ = run("auth", "status", "--json")
    assert json.loads(out)["logged_in"] is True

    code, _, _ = run("auth", "logout")
    assert code == 0
    assert json.loads(session_file.read_text())["tokens"] is None


def test_wrong_pincode(run: Run, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("BIBLO_PIN", "0000")
    code, _, err = run("auth", "login", "-l", LIBRARY, "--user", USER)
    assert code == 1
    assert "Login refused" in err
    assert "4 tries left" in err


def test_a_blocked_login_says_how_long_to_wait(
    run: Run, fake: FakeBiblo, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake.login_blocked = "Login blokeret i 15 minutter."
    monkeypatch.setenv("BIBLO_PIN", "0000")
    code, _, err = run("auth", "login", "-l", LIBRARY, "--user", USER)
    assert code == 1
    assert "wait 15 minutes" in err
    assert "biblo auth login" not in err


def test_a_failed_refresh_exits_with_4_and_the_login_hint(
    run: Run, fake: FakeBiblo, logged_in: None
) -> None:
    fake.revoked.add("access-1")
    fake.refresh_works = False
    code, _, err = run("loans")
    assert code == 4
    assert "biblo auth login" in err


def test_a_lingering_401_exits_with_4_and_the_login_hint(
    run: Run, fake: FakeBiblo, logged_in: None
) -> None:
    fake.revoked.update({"access-1", "access-2"})  # refreshed, and still refused
    code, _, err = run("loans")
    assert code == 4
    assert "biblo auth login" in err
    assert "Login refused" not in err


def test_api_command_fills_in_the_library(run: Run) -> None:
    code, out, _ = run("api", "v1/agencies/{agencyId}/search/works", "-p", "q=x", "-l", LIBRARY)
    assert code == 0
    assert json.loads(out)["hitcount"] == 12


@pytest.fixture
def logged_in(run: Run, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("BIBLO_PIN", PIN)
    code, _, err = run("auth", "login", "-l", LIBRARY, "--user", USER)
    assert code == 0, err


def test_a_pickup_branch_missing_from_the_branches_shows_its_id(
    run: Run, fake: FakeBiblo, logged_in: None
) -> None:
    ready = fake.reservations["mybiblo"][0]
    ready["claim"] = None
    ready["physical"]["pickupBranch"] = "DK-999999"  # e.g. a branch closed since
    code, out, err = run("reservations")
    assert code == 0, err
    assert "ready at DK-999999 until 2027-11-20" in out


def test_reservations_without_a_pickup_branch_fetch_no_branches(
    run: Run, fake: FakeBiblo, logged_in: None
) -> None:
    fake.reservations["mybiblo"] = []
    fake.reservations["biblo"].append(RESERVATION)
    code, out, err = run("reservations")
    assert code == 0, err
    assert "reserved" in out
    assert not fake.api_requests("/branches")


def test_reservations_and_loans_show_physical_items(
    run: Run, fake: FakeBiblo, logged_in: None
) -> None:
    fake.reservations["biblo"].append(RESERVATION)
    code, out, err = run("reservations")
    assert code == 0, err
    assert "Harry Potter" in out
    assert "Eddie vil have et kæledyr" in out
    assert "ready at Børkop Bibliotek until 2026-12-01" in out
    assert "number 2 in queue" in out
    assert len(fake.api_requests("/branches")) == 1

    code, out, err = run("reservations", "--json")
    assert code == 0, err
    listed = json.loads(out)
    assert [r["id"] for r in listed] == ["r-1", *RESERVATION_IDS]
    assert listed[1]["physical"]["pickup_branch"] == "DK-763004"
    assert listed[1]["claim"]["id"] == "Xxx001"

    code, out, err = run("loans")
    assert code == 0, err
    assert "Støj" in out
    assert "Eddie hjælper til" in out
    assert "not renewable" in out

    code, out, err = run("loans", "--json")
    assert code == 0, err
    ids = [loan["id"] for loan in json.loads(out)]  # by due date
    assert ids == [
        "TestLoan000000000003",
        "TestLoan000000000004",
        DIGITAL_LOAN_ID,
        *PHYSICAL_LOAN_IDS,
        "TestLoan000000000001",
    ]


@pytest.fixture
def physical_loans(fake: FakeBiblo) -> None:
    """p-loan-1 can be renewed; p-loan-2 can't, so the API leaves it out of its answer."""
    refused: dict[str, Any] = json.loads(json.dumps(PHYSICAL_LOAN))
    refused["id"] = "p-loan-2"
    refused["details"]["isRenewable"] = False
    refused["record"]["title"] = "En anden bog"
    fake.loans["mybiblo"] += [PHYSICAL_LOAN, refused]


def test_borrowing_a_title_lent_elsewhere_says_where(run: Run, logged_in: None) -> None:
    code, _, err = run("borrow", EXTERNAL_RECORD)
    assert code == 1
    assert "lent through eReolen Global, not Biblo" in err
    assert EXTERNAL_URL in err
    assert "POST" not in err


@pytest.mark.usefixtures("physical_loans")
def test_renew_judges_each_loan_by_whether_the_answer_lists_it(
    run: Run, fake: FakeBiblo, logged_in: None
) -> None:
    fake.renewal_status = []
    code, _, err = run("renew", "p-loan-1", "p-loan-2")
    assert code == 0, err
    assert "En trykt bog: due 2027-01-07" in err
    assert "p-loan-2: not renewed" in err


def test_names_are_shown_without_life_dates(run: Run, logged_in: None) -> None:
    code, out, err = run("favorites")
    assert code == 0, err
    assert "Mark Manson" in out
    assert "(f. 1984)" not in out

    code, out, _ = run("favorites", "--json")
    assert "Mark Manson (f. 1984)" in out  # --json passes the data on as sent


@pytest.mark.usefixtures("physical_loans")
def test_renew_prints_renewal_status_as_is(run: Run, fake: FakeBiblo, logged_in: None) -> None:
    fake.renewal_status = ["SOMETHING_UNKNOWN"]
    code, _, err = run("renew", "p-loan-1")
    assert code == 0, err
    assert "En trykt bog: due 2027-01-07" in err
    assert "SOMETHING_UNKNOWN" in err


@pytest.mark.usefixtures("physical_loans")
def test_renew_fails_when_nothing_was_renewed(run: Run, logged_in: None) -> None:
    code, out, err = run("renew", "p-loan-2", "--json")
    assert code == 1
    assert json.loads(out) == []
    assert "p-loan-2: not renewed" in err
    assert "No loans were renewed" in err


@pytest.mark.usefixtures("physical_loans")
def test_renew_all_renews_only_renewable_loans(run: Run, fake: FakeBiblo, logged_in: None) -> None:
    code, _, err = run("renew", "--all")
    assert code == 0, err
    renewable = [*PHYSICAL_LOAN_IDS[:2], PHYSICAL_LOAN_IDS[3], "p-loan-1"]  # the 3rd isn't
    assert fake.api_requests("/renew")[-1].url.params.get_list("loanIds") == renewable
    assert "En trykt bog: due 2027-01-07" in err


def test_renewing_a_digital_loan_says_digital_loans_cannot_be_renewed(
    run: Run, logged_in: None
) -> None:
    code, _, err = run("renew", DIGITAL_LOAN_ID)
    assert code == 1
    assert "Digital loans can't be renewed" in err
    assert "Støj" in err
    assert "Could not resolve request" not in err


def test_loans_mark_an_interlibrary_loan(run: Run, fake: FakeBiblo, logged_in: None) -> None:
    [loan, *_] = fake.loans["mybiblo"]
    loan["details"]["type"] = "interLibrary"
    code, out, err = run("loans")
    assert code == 0, err
    assert out.count("from another library") == 1


def test_loans_show_the_due_date_in_danish_time(run: Run, fake: FakeBiblo, logged_in: None) -> None:
    # 23:30Z on the 23rd is 00:30 on the 24th in Copenhagen; the machine runs on UTC.
    [loan, *_] = fake.loans["biblo"]
    fake.loans["biblo"] = [
        {**loan, "details": {**loan["details"], "dueDate": "2026-12-23T23:30:00.000Z"}}
    ]
    fake.loans["mybiblo"] = []
    with machine_time_zone("UTC"):
        code, out, err = run("loans")
    assert code == 0, err
    assert "2026-12-24" in out
    assert "2026-12-23" not in out


def test_set_pickup_branch_by_part_of_its_name(run: Run, fake: FakeBiblo, logged_in: None) -> None:
    code, _, err = run("account", "set", "--pickup-branch", "børkop")
    assert code == 0, err
    assert "Børkop Bibliotek" in err
    [patch] = [r for r in fake.api_requests("/account") if r.method == "PATCH"]
    assert json.loads(patch.content) == {"preferredPickupBranchId": "DK-763004"}

    code, out, _ = run("account")
    assert "Pickup branch: Børkop Bibliotek" in out


def test_set_pickup_branch_by_id_prints_the_account_as_json(
    run: Run, fake: FakeBiblo, logged_in: None
) -> None:
    code, out, err = run("account", "set", "--pickup-branch", "dk-763007", "--json")
    assert code == 0, err
    [patch] = [r for r in fake.api_requests("/account") if r.method == "PATCH"]
    assert json.loads(patch.content) == {"preferredPickupBranchId": "DK-763007"}
    assert json.loads(out)["preferred_pickup_branch"] == {
        "id": "DK-763007",
        "name": "Vejle Bibliotek - Spinderiet",
    }


def test_unknown_pickup_branch_is_a_usage_error(run: Run, logged_in: None) -> None:
    code, _, err = run("account", "set", "--pickup-branch", "atlantis")
    assert code == 2
    assert "biblo branches" in err


def test_ambiguous_pickup_branch_lists_the_candidates(run: Run, logged_in: None) -> None:
    code, _, err = run("account", "set", "--pickup-branch", "bus")
    assert code == 2
    assert "DK-763020" in err
    assert "FBS-630009" in err


def test_set_pickup_branch_needs_login(run: Run) -> None:
    code, _, err = run("account", "set", "--pickup-branch", "børkop")
    assert code == 4
    assert "biblo auth login" in err


@pytest.fixture
def no_pickup_branch(fake: FakeBiblo) -> None:
    """The recorded account has one; these tests need an account without."""
    del fake.account["preferredPickupBranch"]


@pytest.mark.usefixtures("no_pickup_branch")
def test_account_without_a_subcommand_still_shows_it(run: Run, logged_in: None) -> None:
    code, out, _ = run("account")
    assert code == 0
    assert "Test Låner" in out
    assert "Digital quota" in out
    assert "Pickup branch" not in out

    code, out, _ = run("account", "--json")
    assert set(json.loads(out)) == {"account", "quotas", "fees"}


def reserved_with(fake: FakeBiblo) -> dict[str, Any]:
    [post] = [r for r in fake.api_requests("/account/reservations") if r.method == "POST"]
    return json.loads(post.content)


def test_reserve_picks_up_at_the_preferred_branch(
    run: Run, fake: FakeBiblo, logged_in: None
) -> None:
    fake.account["preferredPickupBranch"] = {"id": "DK-763004", "name": "Børkop Bibliotek"}
    code, _, err = run("reserve", "870970-basis:141661116")
    assert code == 0, err
    assert reserved_with(fake)["pickupBranchId"] == "DK-763004"


def test_reserve_branch_option_wins_over_the_preferred_branch(
    run: Run, fake: FakeBiblo, logged_in: None
) -> None:
    fake.account["preferredPickupBranch"] = {"id": "DK-763004", "name": "Børkop Bibliotek"}
    code, _, err = run("reserve", "870970-basis:141661116", "--branch", "DK-763007")
    assert code == 0, err
    assert reserved_with(fake)["pickupBranchId"] == "DK-763007"


@pytest.mark.usefixtures("no_pickup_branch")
def test_reserve_without_any_branch_sends_none(run: Run, fake: FakeBiblo, logged_in: None) -> None:
    code, _, err = run("reserve", "870970-basis:141661116")
    assert code == 0, err
    assert "pickupBranchId" not in reserved_with(fake)


@pytest.mark.usefixtures("no_pickup_branch")
def test_rejected_reservation_without_a_branch_says_how_to_give_one(
    run: Run, logged_in: None
) -> None:
    code, _, err = run("reserve", PHYSICAL_RECORD)
    assert code == 1
    assert "No material types found for records" in err
    assert "physical item" in err
    assert "--branch" in err
    assert "biblo account set --pickup-branch" in err
    assert "pickup_branch_id" not in err  # the library's wording, not the CLI's


def test_reserve_with_a_branch_reserves_a_physical_record(
    run: Run, fake: FakeBiblo, logged_in: None
) -> None:
    code, _, err = run("reserve", PHYSICAL_RECORD, "--branch", "DK-763004")
    assert code == 0, err
    [post] = [r for r in fake.api_requests("/account/reservations") if r.method == "POST"]
    assert post.headers["x-app-type"] == "mybiblo"


@pytest.mark.usefixtures("no_pickup_branch")
def test_login_hints_at_setting_a_pickup_branch_only_when_there_is_none(
    run: Run, fake: FakeBiblo, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("BIBLO_PIN", PIN)
    code, _, err = run("auth", "login", "-l", LIBRARY, "--user", USER)
    assert code == 0, err
    assert "biblo account set --pickup-branch" in err

    fake.account["preferredPickupBranch"] = {"id": "DK-763004", "name": "Børkop Bibliotek"}
    code, _, err = run("auth", "login", "-l", LIBRARY, "--user", USER)
    assert code == 0, err
    assert "--pickup-branch" not in err


def test_version(run: Run) -> None:
    code, out, _ = run("--version")
    assert code == 0
    assert out.startswith("biblo ")


def test_bad_filter_is_a_usage_error(run: Run) -> None:
    code, _, err = run("search", "x", "-l", LIBRARY, "-f", "colour=red")
    assert code == 2
    assert "material_types_specific" in err


def patched_with(fake: FakeBiblo) -> list[dict[str, Any]]:
    return [
        json.loads(r.content)
        for r in fake.api_requests("/account/reservations/")
        if r.method == "PATCH"
    ]


def test_update_reservation_branch_by_id(run: Run, fake: FakeBiblo, logged_in: None) -> None:
    code, _, err = run("reservations", "update", RESERVATION_IDS[1], "--branch", "dk-763007")
    assert code == 0, err
    assert patched_with(fake) == [{"pickupBranch": "DK-763007"}]
    assert "Vejle Bibliotek - Spinderiet" in err
    [patch] = [r for r in fake.api_requests("/account/reservations/") if r.method == "PATCH"]
    assert patch.headers["x-app-type"] == "mybiblo"
    assert not fake.api_requests("/configuration")


def test_update_reservation_branch_by_part_of_its_name(
    run: Run, fake: FakeBiblo, logged_in: None
) -> None:
    code, out, err = run(
        "reservations", "update", RESERVATION_IDS[1], "--branch", "børkop", "--json"
    )
    assert code == 0, err
    assert patched_with(fake) == [{"pickupBranch": "DK-763004"}]
    updated = json.loads(out)
    assert updated["id"] == RESERVATION_IDS[1]
    assert updated["physical"]["pickup_branch"] == "DK-763004"

    code, out, err = run("reservations", "--json")
    assert code == 0, err
    [listed] = [r for r in json.loads(out) if r["id"] == RESERVATION_IDS[1]]
    assert listed["physical"]["pickup_branch"] == "DK-763004"


def test_update_reservation_days(run: Run, fake: FakeBiblo, logged_in: None) -> None:
    code, _, err = run("reservations", "update", RESERVATION_IDS[0], "--days", "60")
    assert code == 0, err
    assert patched_with(fake) == [{"expiryInterval": 60}]
    assert "Eddie vil have et kæledyr" in err
    assert "2027-01-19" in err  # the fake's expiry: reserved 2026-11-20, plus 60 days


def test_update_reservation_branch_and_days(run: Run, fake: FakeBiblo, logged_in: None) -> None:
    code, _, err = run(
        "reservations", "update", RESERVATION_IDS[1], "--branch", "DK-763004", "--days", "31"
    )
    assert code == 0, err
    assert patched_with(fake) == [{"pickupBranch": "DK-763004", "expiryInterval": 31}]


def test_update_reservation_with_nothing_to_change_is_a_usage_error(
    run: Run, fake: FakeBiblo, logged_in: None
) -> None:
    before = len(fake.requests)
    code, _, err = run("reservations", "update", RESERVATION_IDS[1])
    assert code == 2
    assert "--branch" in err
    assert "--days" in err
    assert len(fake.requests) == before


def test_update_reservation_days_the_library_does_not_offer(
    run: Run, fake: FakeBiblo, logged_in: None
) -> None:
    code, _, err = run("reservations", "update", RESERVATION_IDS[1], "--days", "999")
    assert code == 2
    assert "999" in err
    assert "31 (1 måned)" in err
    assert "365 (1 år)" in err
    assert not patched_with(fake)


def test_update_unknown_reservation(run: Run, logged_in: None) -> None:
    code, _, err = run("reservations", "update", "no-such-reservation", "--branch", "DK-763004")
    assert code == 1
    assert "no-such-reservation" in err


def test_update_reservation_needs_login(run: Run) -> None:
    code, _, err = run("reservations", "update", RESERVATION_IDS[1], "--days", "60")
    assert code == 4
    assert "biblo auth login" in err


def test_reserve_days_the_library_does_not_offer(
    run: Run, fake: FakeBiblo, logged_in: None
) -> None:
    code, _, err = run("reserve", "870970-basis:141661116", "--days", "999")
    assert code == 2
    assert "60 (2 måneder)" in err
    assert not [r for r in fake.api_requests("/account/reservations") if r.method == "POST"]


def test_reserve_days_the_library_offers(run: Run, fake: FakeBiblo, logged_in: None) -> None:
    code, _, err = run("reserve", "870970-basis:141661116", "--days", "90")
    assert code == 0, err
    assert reserved_with(fake)["expiryInterval"] == 90


def test_reserve_without_days_fetches_no_configuration(
    run: Run, fake: FakeBiblo, logged_in: None
) -> None:
    code, _, err = run("reserve", "870970-basis:141661116")
    assert code == 0, err
    assert not fake.api_requests("/configuration")

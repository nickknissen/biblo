from __future__ import annotations

from collections.abc import Sequence
from typing import Annotated, cast, get_args

import typer
from rich.markup import escape

from ..exceptions import BibloError
from ..helpers import external_lender, person_name
from ..models import WorkLight
from ..types import SEARCH_FILTER_PARAMS, Catalogue, Material, Related, SearchBy, SearchFilters
from ._output import console, join, people, print_json, table
from ._state import JsonOption, LibraryOption, UsageError, client

CatalogueOption = Annotated[
    str,
    typer.Option(
        help="Which catalogue: digital (e-books, online audiobooks, podcasts), children "
        "(the children's part of it) or all (print, CDs and the rest of the shelves too).",
    ),
]


def search(
    query: Annotated[str, typer.Argument(help="What to search for.")],
    by: Annotated[
        str | None,
        typer.Option(help="Match only: title, creator or subject.", show_default=False),
    ] = None,
    ebook: Annotated[bool, typer.Option("--ebook", help="Only e-books.")] = False,
    audiobook: Annotated[bool, typer.Option("--audiobook", help="Only audiobooks.")] = False,
    podcast: Annotated[bool, typer.Option("--podcast", help="Only podcasts.")] = False,
    magazine: Annotated[bool, typer.Option("--magazine", help="Only magazines.")] = False,
    language: Annotated[
        str | None,
        typer.Option(help="Only this language, as a code: dan, eng, ...", show_default=False),
    ] = None,
    filters: Annotated[
        list[str] | None,
        typer.Option(
            "--filter",
            "-f",
            help="Any facet filter as name=value, e.g. -f subjects=krimi. Repeatable.",
            show_default=False,
        ),
    ] = None,
    limit: Annotated[int, typer.Option("--limit", "-n", help="How many results.")] = 20,
    catalogue: CatalogueOption = "digital",
    library: LibraryOption = None,
    as_json: JsonOption = False,
) -> None:
    """Search the catalogue. Show a result with: biblo work <id>"""
    if by is not None and by not in get_args(SearchBy):
        raise UsageError("--by must be title, creator or subject")
    chosen_catalogue = _catalogue(catalogue)
    chosen = _parse_filters(filters or [])
    flags: dict[Material, bool] = {
        "ebook": ebook,
        "audiobook": audiobook,
        "podcast": podcast,
        "magazine": magazine,
    }
    materials = [material for material, on in flags.items() if on]
    if language:
        chosen["main_languages"] = language

    with client(library) as biblo:
        works = list(
            biblo.catalog.iter_search(
                query,
                by=cast(SearchBy | None, by),
                max_results=limit,
                catalogue=chosen_catalogue,
                material=materials or None,
                **chosen,
            )
        )
    _print_works(works, as_json)


def _print_works(works: Sequence[WorkLight], as_json: bool) -> None:
    if as_json:
        print_json(works)
        return
    if not works:
        console.print("No results.")
        return
    t = table("Title", "By", "Year", "Formats", "Id")
    for w in works:
        title = w.title
        if w.series:
            series = join(join([s.title, s.number_in_series], " ") for s in w.series)
            title += f" [dim]({series})[/dim]"
        formats_text = join(m.display for m in w.material_types)
        t.add_row(title, people(w.creators), w.work_year or "", formats_text, f"[dim]{w.id}[/dim]")
    console.print(t)


def _parse_filters(raw: list[str]) -> SearchFilters:
    """`-f subjects=krimi -f mainLanguages=dan` (snake_case or the API's camelCase)."""
    by_any_name = {param: name for name, param in SEARCH_FILTER_PARAMS.items()} | {
        name: name for name in SEARCH_FILTER_PARAMS
    }
    result: dict[str, list[str]] = {}
    for item in raw:
        name, sep, value = item.partition("=")
        if not sep or name not in by_any_name:
            known = ", ".join(sorted(SEARCH_FILTER_PARAMS))
            raise UsageError(f"Bad filter {item!r}: use name=value with a name from: {known}")
        result.setdefault(by_any_name[name], []).append(value)
    return cast(SearchFilters, result)


def _catalogue(value: str) -> Catalogue:
    choices = get_args(Catalogue)
    if value not in choices:
        raise UsageError(f"--catalogue must be {', '.join(choices[:-1])} or {choices[-1]}")
    return cast(Catalogue, value)


def work(
    work_id: Annotated[
        str, typer.Argument(help="A work id from search, e.g. work-of:870970-basis:22252852")
    ],
    catalogue: CatalogueOption = "digital",
    library: LibraryOption = None,
    as_json: JsonOption = False,
) -> None:
    """Show a work: description, formats, availability and the records to borrow.

    Printed books, CDs and their record ids show up with --catalogue all."""
    chosen = _catalogue(catalogue)
    with client(library) as biblo:
        w = biblo.catalog.work(work_id, catalogue=chosen)
        availability = biblo.catalog.availability(work_id, catalogue=chosen)
    if as_json:
        print_json({"work": w, "availability": availability})
        return
    console.print(f"[bold]{w.title}[/bold]")
    if w.creators:
        console.print(people(w.creators))
    facts = join(
        [w.details.year, w.details.publisher, w.details.extent, join(w.details.languages)], " · "
    )
    if facts:
        console.print(f"[dim]{facts}[/dim]")
    for s in w.series or []:
        console.print(f"[dim]Series: {s.title} {s.number_in_series or ''} ({s.series_id})[/dim]")
    if w.abstract:
        console.print(f"\n{w.abstract}")
    if w.subjects:
        console.print(f"\n[dim]Subjects: {join(w.subjects)}[/dim]")

    t = table("Format", "Available", "Reservable", title="\nAvailability")
    for a in availability:
        t.add_row(a.material_type.display, _yes(a.available), _yes(a.reservable))
    console.print(t)

    t = table("Format", "Year", "Publisher", "Extent", "Record id", title="\nRecords")
    for r in w.variations:
        t.add_row(
            r.material_type.display, r.year or "", join(r.publisher), r.extent or "", r.record_id
        )
    console.print(t)
    # Records lent outside Biblo (eReolen Global through OverDrive) can't be borrowed here:
    # the Biblo app only links to them (#25).
    lenders = [external_lender(r) for r in w.variations]
    console.print()
    if None in lenders:
        console.print("[dim]Borrow with: biblo borrow <record id>[/dim]")
    for lender in dict.fromkeys(lender for lender in lenders if lender):
        console.print(f"Borrow in {escape(lender.source)}: {escape(lender.url)}", soft_wrap=True)
    for link in w.related or []:
        if kind := RELATED_KINDS.get(link.type):
            label = RELATED_LABELS[kind].format(escape(person_name(link.title or "")))
            console.print(f"[dim]{label}: biblo related {w.id} {kind}[/dim]", soft_wrap=True)


# A work's related link types, and the kind `biblo related` takes for each.
RELATED_KINDS: dict[str, Related] = {
    "AUTHOR": "author",
    "NARRATOR": "narrator",
    "SERIES": "series",
    "RECOMMENDATION": "recommendations",
}
RELATED_LABELS: dict[Related, str] = {
    "author": "More by {}",
    "narrator": "More read by {}",
    "series": "The series {}",
    "recommendations": "Works like this",
}


def related(
    work_id: Annotated[str, typer.Argument(help="A work id, e.g. work-of:870970-basis:22252852")],
    kind: Annotated[
        str, typer.Argument(help="author, narrator, series or recommendations", metavar="KIND")
    ],
    catalogue: CatalogueOption = "digital",
    library: LibraryOption = None,
    as_json: JsonOption = False,
) -> None:
    """List more by a work's author or narrator, the rest of its series, or works like it.

    The author and narrator lists hold up to 10 works."""
    kinds = get_args(Related)
    if kind not in kinds:
        raise UsageError(f"KIND must be {', '.join(kinds[:-1])} or {kinds[-1]}")
    chosen = _catalogue(catalogue)
    with client(library) as biblo:
        w = biblo.catalog.work(work_id, catalogue=chosen)
        link = next((li for li in w.related or [] if RELATED_KINDS.get(li.type) == kind), None)
        if link is None:
            raise BibloError(f"{w.title} has no {kind} link")
        works = biblo.catalog.related(link, catalogue=chosen)
    _print_works(works, as_json)


def _yes(value: bool) -> str:
    return "[green]yes[/green]" if value else "[red]no[/red]"

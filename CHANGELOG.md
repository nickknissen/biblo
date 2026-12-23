# Changelog

All notable changes to this project. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and the project uses
[Semantic Versioning](https://semver.org/); until 1.0, minor versions may change the API.

## [Unreleased]

### Added

- `biblo.helpers.cover_id(cover_url)`: the image id in a cover URL, which stays the same
  when the URL's signature expires and the API signs it anew, so covers can be cached under
  it (#50). The README says what cover URLs allow.

## [0.6.0] - 2026-12-23

### Added

- `biblo.helpers.person_name(name)`: a creator's name without the life dates library
  records add to it, e.g. "Mark Manson (f. 1984)" becomes "Mark Manson".
- `catalog.by_author(name)` and `catalog.by_narrator(name)`: up to 10 works by an author or
  read by a narrator, from the endpoint behind a work's AUTHOR and NARRATOR links, which the
  spec doesn't list (#49).
- `catalog.related(link)`: the works one of `Work.related`'s links leads to (author,
  narrator, series or recommendations). Other links raise `UnsupportedLinkError`.
- `catalog.series()` takes `catalogue=`.
- `biblo related WORK_ID KIND` lists them, and `biblo work` points to each.

### Changed

- The CLI's tables and `biblo work` show creators without life dates, each once. `--json`
  output is unchanged.

## [0.5.0] - 2026-12-22

### Changed

- **Breaking:** biblo no longer includes the Biblo app's API key and client secret, at the
  request of Det Digitale Folkebibliotek. Every call needs the API key, and logging in and
  refreshing a session need the client secret. Give them in `config.toml` beside the
  session file (`api_key = "..."`, `client_secret = "..."`), in `BIBLO_API_KEY` and
  `BIBLO_CLIENT_SECRET`, or as `api_key=` and `client_secret=` to `Biblo`/`AsyncBiblo`.
  Without them, calls raise the new `biblo.MissingKeyError` (with `key`) and send nothing,
  not even the pincode. See "The API key and client secret" in the README.
- **Breaking:** the Home Assistant integration asks for the API key, then the library, card
  number, pincode and client secret; a second account reuses the first one's keys.
  Accounts added with 0.4 stop updating and ask for the keys and the pincode. A
  reauthentication can also replace keys that have changed. The diagnostics leave the
  keys out.
- **Breaking:** `authorize_url()` on the clients is no longer a static method: call it on a
  client, or use `biblo.authorize_url()`.

### Added

- The OAuth client the library logs in as can be set: `client_id=` and `redirect_uri=` on
  `Biblo`/`AsyncBiblo`, else `BIBLO_CLIENT_ID` and `BIBLO_REDIRECT_URI`, else the same keys
  in `config.toml`. They default to the Biblo app's.
- `read_config_file=False` on `Biblo`/`AsyncBiblo` keeps the client from reading
  `config.toml`, e.g. in an event loop where reading a file would block.

## [0.4.1] - 2026-12-22

### Added

- The Home Assistant integration has an icon: the Biblo app's logo, in Home Assistant and
  the Marketplace.

## [0.4.0] - 2026-12-22

### Added

- A Home Assistant integration, installed from this repo through the Marketplace (HACS):
  sensors for your loans, the next due date, your reservations and the ready ones, and a
  calendar of due dates, for digital and physical items. It needs Home Assistant 2026.11.
  See [docs/home-assistant.md](docs/home-assistant.md). It raises a repair when the API's
  answers stay unreadable for a day, and asks for a report when the API sends a field in an
  unexpected form, with the field (never its value) in the diagnostics.
- `biblo.helpers.due_day(loan)`: the day a loan is due, in Danish time.
- `biblo.record_drift()` and `biblo.Drift(model, field, error, value)`: the values the API
  sent that didn't match the models and were kept as sent, collected while the block runs.
- A refused login tells why, from login.bib.dk's error code instead of its page's text:
  `InvalidCredentialsError` has `code` (e.g. `"bonfd"`, wrong card number/CPR or pincode;
  `"bnimu"`, not living in the library's municipality) and `retries_left`, and
  `biblo auth login` shows how many tries are left (#37).
- `biblo.LoginBlockedError` (a `LoginError`, not a `LoginRequiredError`) when login.bib.dk
  blocks logins after too many failed ones, with the `minutes` to wait (#37).
- `biblo.ExternalLoanError` (a `NotFoundError`), raised by `loans.borrow()` for a record lent
  outside Biblo, such as an eReolen Global title lent through OverDrive (Libby), with its
  `external_url` and `source`. The API refuses these with a bare 404 (#25).
- `biblo.helpers.external_lender(record)`: who lends a record outside Biblo and where, as an
  `ExternalLender(source, url)`, or None (#25).

### Changed

- `loans.list()` reads the v2 loan list (`/v2/agencies/{agencyId}/account/loans`), which
  the 1.6 apps use instead of v1's. It returns `models.ListedLoan`, a `Loan` with three more
  fields: `type` (`"interLibrary"` for a loan sent from another library, else
  `"singleLibrary"`), `material_id` (a physical copy's barcode) and `periodical` (which
  issue). Code written for `Loan` works unchanged. `biblo loans` marks inter-library loans
  "from another library", and `--json` includes the new fields.
- `biblo work` links to records lent outside Biblo ("Borrow in eReolen Global: <url>")
  instead of suggesting `biblo borrow` for them, and `biblo borrow` says where to borrow
  such a title instead of "Not found" (#25).
- The message of `InvalidCredentialsError` for a wrong card number/CPR or pincode is now
  biblo's English one, not login.bib.dk's Danish page text; the page text is still used when
  login.bib.dk gives no code (#37).

### Fixed

- `ElementRecommendation.title` can be None: content categories send null for some
  recommendations. Expect None where you read it.
- A login blocked after too many failed ones raised `LoginFlowError` ("did not send the
  browser back to the app"), as if login.bib.dk had changed (#37).
- login.bib.dk's service errors (e.g. `sevua`, the library's patron check is down) raise
  `LoginFlowError` with the code, not `InvalidCredentialsError` (#37).
- A `LoginFlowError` for an unexpected page no longer includes the page's query string,
  which can hold login.bib.dk's session token (#37).
- `ElementLinkBox.color` and `Page.image` are `str | None`, so expect `None`: the API sends
  null for some of Biblo GO's link boxes and some content pages (#40).

## [0.3.0] - 2026-11-24

### Added

- Filter searches by format without Biblo's Danish facet values: `catalog.search`,
  `iter_search` and `facets` take `material="ebook" | "audiobook" | "podcast" | "magazine"`
  (the new `biblo.Material` type), or a list of them to match any. It can be combined with
  `material_types_specific=`, and both sets of values are sent. An unknown value raises the
  new `UnknownMaterialError` (a `ValueError`) before anything is sent (#22).
- `biblo search --magazine` finds only online magazines, next to `--ebook`, `--audiobook`
  and `--podcast` (#22).
- `biblo.LoginRequiredError`, one class to catch when the user has to log in (again). It is
  a base of `InvalidCredentialsError`, `NotLoggedInError` and `AuthenticationError` (a 401
  that persists after refreshing the session), which keep their other bases, so existing
  `except` clauses catch what they did. `LoginFlowError` is not one (#20).
- `biblo.default_session_path()` returns the session file `biblo auth login` saves to
  (`$BIBLO_CONFIG_DIR/session.json`, else the platform's config folder), and
  `AsyncFileTokenStorage.default()` / `FileTokenStorage.default()` make a storage for it, so
  scripts and servers can reuse the CLI's login. Neither imports typer or click (#21).
- `libraries.branch_names()` maps each branch id to its name, from one `branches()` request,
  to show a physical reservation's `pickup_branch` (an id) by name. A branch missing from it,
  such as one closed since, is best shown by its id: `names.get(branch_id, branch_id)` (#23).
- `biblo reservations update ID [--branch BRANCH] [--days N]` changes a physical
  reservation's pickup branch (an id or part of a name, as for
  `biblo account set --pickup-branch`) or expiry. `biblo reservations` is now a group;
  without a subcommand it lists your reservations as before (#10).
- `biblo.helpers`, typed functions for what integrations compute from the models:
  `days_until_due(loan)` and `is_overdue(loan)` count by the due date in Danish time,
  whatever the machine's time zone; `is_ready_for_pickup(reservation)`;
  `edition(work, "AUDIO_BOOKS_ONLINE")` picks a work's first edition in a material category;
  `work_url(work_id)` gives the work's page on bibliotek.dk (#24).

### Changed

- The CLI exits with code 4 and the "Log in with: biblo auth login" hint on a 401 that
  persists after refreshing the session, as it already did without a session. A refused
  pincode still exits with code 1 and "Login refused" (#20).
- `biblo reservations` shows a ready physical reservation's pickup branch by name, or by id
  if the library no longer lists the branch. It asks for the branches only when a listed
  reservation is ready with a pickup branch; `--json` still gives the id (#23).
- `biblo reserve --days N` checks `N` against the expiry intervals the library's
  configuration offers, and with any other number exits with status 2, listing them, without
  reserving. The configuration is fetched only when `--days` is given (#10).
- The CLI shows due dates and other dates in Danish time instead of the machine's time zone
  (#24).

### Fixed

- Clients sharing a session, e.g. the CLI and a long-running server, no longer log each other
  out. Before refreshing, a client re-reads its storage and uses tokens another client saved
  there; if the API refuses its refresh token, it takes newer tokens from storage and retries
  instead of saving an empty session over them (#21).
- `biblo renew` judges each loan by whether the API's answer lists it, as the apps do, instead
  of by guessed `renewalStatus` values. A renewed loan shows its new due date (and any
  `renewalStatus` as-is); a requested loan left out of the answer gets a "not renewed"
  warning. The exit status is 1 when no loan was renewed (#27).
- `biblo renew` with a digital loan says that digital loans can't be renewed, and names them,
  instead of the API's "Could not resolve request" (#27).
- `loans.renew()` documents that a loan missing from its result was not renewed (#27).

## [0.2.0] - 2026-11-23

### Added

- Search and browse the children's catalogue or the whole library, print and CDs too. A
  `catalogue="digital" | "children" | "all"` keyword (the new `biblo.Catalogue` type) on
  `catalog.search`, `iter_search`, `facets`, `suggest`, `work`, `availability`,
  `recommendations`, `content.known_pages`, `page`, `page_element` and `favorites.list` asks
  as Biblo, Biblo GO or Mit Biblo. The default, `"digital"`, sends what was sent before.
  `catalog.work(..., catalogue="all")` lists printed editions and their record ids, to
  reserve with a pickup branch. An unknown value raises the new `UnknownCatalogueError` (a
  `ValueError`) before anything is sent (#1).
- `biblo search` and `biblo work` take `--catalogue digital|children|all` (#1).
- `biblo account set --pickup-branch` sets the account's preferred pickup branch, from a branch
  id or part of its name. The setting is saved on the account, so the apps and the library's
  website use it too (#4).
- `biblo reserve` without `--branch` picks up at the account's preferred branch. If it has none
  and the library refuses the reservation, the error says how to give a branch (#4).
- `biblo auth login` points to `biblo account set --pickup-branch` when the account has no
  pickup branch (#4).

### Changed

- API requests send `User-Agent: biblo-python/<version> (+https://github.com/nickknissen/biblo)`
  instead of httpx's default. `Biblo(user_agent="myapp/1.2")` and `AsyncBiblo(...)` put your
  application's name in front, and the CLI sends `biblo-cli/<version>` first. A `User-Agent`
  on your own `http_client` is replaced on API requests; the login at login.bib.dk still
  looks like a mobile browser (#5).

### Fixed

- Physical loans and reservations show up. The API lists them only to the Mit Biblo app, so
  `loans.list()` and `reservations.list()` (and `biblo loans` / `biblo reservations`) now ask
  as Biblo and as Mit Biblo and merge the answers: digital items first, then physical, each
  once. They make two requests where they made one (#3).
- Physical items can be reserved. `reservations.create` with a `pickup_branch_id` is sent as
  Mit Biblo; under Biblo the API refused every physical record. Reserving one without a branch
  raises the new `PickupBranchRequiredError` (a `BadRequestError`), whose message says the
  record may be physical and needs a pickup branch (#3).
- Reserving an issue of a periodical sends the fields the API expects. `reservations.create`
  takes `periodical_volume`, `periodical_number` and `periodical_year` in place of
  `volume_number` and `volume_year`, which sent field names the API doesn't know (#2).
  **Breaking:** calls passing the old names now raise `TypeError`; they never made a valid
  request.
- `BibloConnectionError` always names what went wrong. A timeout used to give
  `The Biblo API could not be reached: ` with nothing after it; now it ends in `ReadTimeout`,
  and other errors in their type and text (e.g. `ConnectError: ...`). The same goes for
  login.bib.dk (#9).
- `FileTokenStorage.save` no longer leaves a `.tmp` file behind when the session can't be
  written as JSON.

## [0.1.0] - 2026-11-20

The first release: an unofficial Python client and command line for Biblo, the Danish public
libraries' app for e-books, audiobooks and podcasts.

### Added

- `Biblo` and `AsyncBiblo` clients for the Biblo app's API
  (`api.detdigitalefolkebibliotek.dk`), with the same methods, grouped by topic:
  - `catalog`: search (with facet filters and `iter_search` paging), works, records,
    availability, series, recommendations, reviews, samples
  - `loans`: list, borrow, renew, and Scan & Loan borrowing and returns
  - `reservations`: list, create, update, cancel, and turning ready digital reservations
    into loans
  - `account` (details, digital quota, fees, pincode), `favorites`, `messages`, `devices`
  - `libraries`: all libraries, branches, opening hours, open now, events
  - `content`: the app's editorial front page
  - `request()` for any other endpoint
- Login with card number or CPR and pincode through login.bib.dk, without a browser, and
  `authorize_url()` + `login_with_code()` for MitID and other browser logins.
- Sessions kept by a `TokenStorage` (file, memory or your own); tokens are refreshed before
  they expire and once more after a 401.
- Typed Pydantic models generated from the API's own OpenAPI spec. Unknown fields and enum
  values are kept, and a value that contradicts the spec is passed through and logged
  instead of failing the call.
- Each endpoint gets the `x-app-type` it requires (some only answer the Mit Biblo app).
- Errors as `BibloError` subclasses, with `APIError` subclasses per HTTP status.
- Works with a shared `httpx` client, e.g. Home Assistant's.
- The `biblo` command (`pip install 'biblo[cli]'`): `auth`, `search`, `work`, `loans`,
  `borrow`, `renew`, `reservations`, `reserve`, `cancel`, `favorites`, `account`,
  `messages`, `libraries`, `branches`, `hours`, `events` and `api`. Libraries by name
  (`-l vejle`), tables or `--json`, exit code 4 when not logged in.

### Known limitations

- Loans, reservations and fees follow the API's spec but have not yet been checked against
  a real account that has them. Please report anything that looks wrong.
- Reading and listening still happen in the Biblo app: books are DRM-protected and are not
  downloaded.
- Not affiliated with Det Digitale Folkebibliotek or the libraries.

[Unreleased]: https://github.com/nickknissen/biblo/compare/v0.6.0...HEAD
[0.6.0]: https://github.com/nickknissen/biblo/compare/v0.5.0...v0.6.0
[0.5.0]: https://github.com/nickknissen/biblo/compare/v0.4.1...v0.5.0
[0.4.1]: https://github.com/nickknissen/biblo/compare/v0.4.0...v0.4.1
[0.4.0]: https://github.com/nickknissen/biblo/compare/v0.3.0...v0.4.0
[0.3.0]: https://github.com/nickknissen/biblo/compare/v0.2.0...v0.3.0
[0.2.0]: https://github.com/nickknissen/biblo/compare/v0.1.0...v0.2.0
[0.1.0]: https://github.com/nickknissen/biblo/releases/tag/v0.1.0

# Home Assistant

The Biblo integration shows a Danish public library account in Home Assistant: your loans,
the day the next one is due, your reservations and which ones are ready, and a calendar of
due dates. It covers digital loans (e-books, audiobooks, podcasts) and physical ones
(printed books, CDs) together, as the Biblo and Mit Biblo apps show them.

It is unofficial: Det Digitale Folkebibliotek (DDF) does not make or support it. Its icon
is the Biblo app's logo, which belongs to DDF; it is shown only to say which service the
integration connects to.

## Installation

The integration needs Home Assistant 2026.11 or later.

1. In Home Assistant, open the Marketplace (HACS), choose **Add from a GitHub link**, enter
   `https://github.com/nickknissen/biblo`, choose the type **Integration**, and download
   **Biblo**.
2. Restart Home Assistant.
3. Go to **Settings > Devices & services > Add integration** and choose **Biblo**.

## Configuration

| Field | What to enter |
| --- | --- |
| API key | The Biblo app's API key (see below). Asked first; the list of libraries needs it. |
| Library | The library you borrow from, usually your municipality's. |
| Card number or CPR number | What you log in to the Biblo app with. |
| Pincode | Your library card's pincode. |
| Client secret | The Biblo app's client secret (see below). |

An account added after the first reuses its keys and doesn't ask for them.

### The API key and client secret

The integration talks to the API as the Biblo app does, with the app's API key and client
secret. At the request of Det Digitale Folkebibliotek, which runs the API, biblo no longer
includes them, and this project doesn't publish them or explain how to get them. DDF is
looking at how clients like biblo can get keys of their own; this section will say how
once that is settled.

**Upgrading from 0.4:** after the update and restart, accounts added with 0.4 stop
updating and ask for the keys and the pincode (the entry shows that it needs
reauthenticating). If the keys change later, reauthenticating lets you enter new ones.

Logging in with MitID is not supported: the integration has to log in again on its own, and
MitID needs you. Ask your library for a pincode if you don't have one.

Each account is its own entry, so a family can add one per library card. The entry is named
after the account holder.

The card number or CPR number, the pincode and the keys are kept in Home Assistant's
configuration, like any integration's password, so it can log in again when the session
ends.

## Entities

Each account is a device with:

| Entity | State | Attributes |
| --- | --- | --- |
| Loans | How many loans you have | `loans`: each loan's title, author, material, due date, whether it can be renewed and whether it came from another library |
| Next due date | The first day a loan is due | `titles`: the loans due that day |
| Reservations | How many reservations you have | `reservations`: each one's title, author, material, queue position and whether it is ready |
| Ready reservations | How many are ready to collect or borrow | `reservations`: as above, with the day you must collect it by |
| Due dates (calendar) | On during a day a loan is due | One all-day event per loan, named after its title |

The attributes are not kept in the recorder's history; the states are.

## Examples

Remind yourself the day before a loan is due:

```yaml
triggers:
  - trigger: calendar
    event: start
    entity_id: calendar.anne_due_dates
    offset: "-24:00:00"
actions:
  - action: notify.notify
    data:
      message: "Due back tomorrow: {{ trigger.calendar_event.summary }}"
```

Tell you when a reservation is ready:

```yaml
triggers:
  - trigger: state
    entity_id: sensor.anne_ready_reservations
conditions:
  - condition: template
    value_template: "{{ trigger.to_state.state | int(0) > trigger.from_state.state | int(0) }}"
actions:
  - action: notify.notify
    data:
      message: "A reservation is ready at the library"
```

Entity IDs start with the account holder's name, here Anne; use your own.

## How it updates

The integration asks the library every 30 minutes, four requests each time: digital and
physical loans and reservations. When the session ends it logs in again with the stored
card number and pincode. If the library refuses the pincode, Home Assistant asks you for
the new one (the entry shows that it needs reauthenticating) and stops asking the library
until then, so a wrong pincode doesn't get your card blocked.

## Known limitations

- It only reads: renewing loans and reserving are not available yet. The `biblo` command
  line and Python library can do both.
- No MitID login (see Configuration).
- Reservations are read from the list the apps used before 1.6; when the apps change, the
  integration follows.
- DDF can change its API at any time. The integration is updated when it does.

## Troubleshooting

- **The API refused the API key or the client secret**: check them. If DDF has changed
  them, reauthenticate the entry and enter the new ones.
- **Wrong card number, CPR number or pincode**: try them in the Biblo app first.
- **Too many failed logins**: login.bib.dk blocks logging in for a while after several wrong
  pincodes. Wait, then try again.
- **Could not reach the library**: the API or login.bib.dk is down or slow. The integration
  tries again on its own.
- **"Biblo no longer understands the library's answers"** (a repair in **Settings >
  System > Repairs**): updates have failed for a day because the API's answers changed.
  Update the integration in the Marketplace; on the latest version already, report it with
  the diagnostics. It goes away when an update succeeds.
- **"Help Biblo read the library's answers"**: the API sent a field in a form the
  integration didn't expect. Updates go on, but what it shows from that field may be
  wrong. The diagnostics name the field and the error, never the value, so a report helps
  fix it. You can also ignore it; it goes away when the integration is updated.
- For a bug report, download the entry's diagnostics: they leave out your card number,
  pincode, the keys, your name and what you borrow, and keep the dates and types that show
  what went wrong. Report at <https://github.com/nickknissen/biblo/issues>.

## Removal

Delete the entry in **Settings > Devices & services > Biblo**. That also deletes its stored
session, what it noted about unexpected answers and its repairs. Then remove the
integration in the Marketplace (HACS) if you no longer need it.

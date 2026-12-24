# Contribution format

Every city's data is converted into this one shape, one row per contribution.
Each city gets its own file, `data/contributions/<city>.csv`, next to a small
`<city>.about.json` that says where the rows came from and when.

| Column | Meaning | Example |
| --- | --- | --- |
| `city` | City whose filing officer received the report | `San Diego` |
| `committee_id` | State (FPPC) committee ID | `1460125` |
| `committee_name` | Committee name as filed | `Pat Lee for Council 2026` |
| `committee_type` | `candidate`, `measure`, `general`, `primarily-formed`, or blank | `candidate` |
| `source_form` | `460-A` (regular report, Schedule A), `460-C` (gifts of goods or services, Schedule C) or `497` (late, 24-hour report) | `460-A` |
| `filing_id` | The filing's ID in the city's system (Solana Beach: its filing date) | `300072408` |
| `contributor_name` | The group's name as filed; people are always `Individual contributions`, and donors of unclear type are never named | `Builders PAC` |
| `contributor_type` | `person`, `candidate` (the candidate's own money), `committee`, `party`, `small-contributor-committee`, `other`, or `unclear` (blank or unknown on the filing) | `person` |
| `contributor_city` | City as filed | `San Diego` |
| `contributor_state` | Two-letter state | `CA` |
| `contributor_zip` | First 5 digits only | `92129` |
| `contributor_employer` | As filed for groups; always blank for people | |
| `contributor_occupation` | As filed for groups; always blank for people | |
| `date` | Date received, `YYYY-MM-DD` | `2026-10-12` |
| `amount` | Dollars | `500.0` |
| `filing_url` | A page where a reader can check the original filing | `https://efile.sandiego.gov/...` |

Solana Beach's export has no committee IDs, donor types, or donor city,
state, ZIP, employer or occupation. Its `committee_id` is made from the
committee name (`sb-...`), a donor without a group word in its name (Inc,
LLC, PAC, Committee, "for", Union...) is treated as a person, and the other
donor columns stay blank.

## Rules

- **Individual donors are never named.** Every gift from a person is added
  into one `Individual contributions` row per filing and place (city, state,
  ZIP), dated with its latest gift, with employer and occupation left blank.
  Groups stay named, one row per gift. The filings themselves remain public at
  each city; this project just doesn't republish people's names. Hand-entered
  filings follow the same shape: type groups row by row, and one summed
  `Individual contributions` row (type `person`) for each filing's people.

- **The candidate's own money is summed separately.** A person's gift to a
  candidate committee whose first and last name are both in the committee's
  name (and who has no "Jr", "IV" etc. that the committee name lacks) is
  typed `candidate` and summed into a `Candidate's own money` row the same
  way. Loans (Schedule B) are not contributions and are not included.

- **A donor of unclear type is never named.** If a San Diego filing's donor
  code is blank or not one the state uses, the donor could be a person, so the
  gift is typed `unclear` and summed into a `Donor type not clear (name
  withheld)` row the same way.

- **No street addresses, ever.** California requires cities to redact street
  names and building numbers before posting filings online (Gov. Code 84616),
  and this project follows the same rule.
- **No double counting.** A 497 late contribution is repeated on the next
  Form 460, so a 497 row is kept only when none of the committee's Form 460
  reports covers its date. (San Diego checks each report's period, so late
  gifts still count when the City's export is missing a Form 460.)
- **One committee, one ID.** San Diego committees file their first reports with
  a blank or "Pending" ID. Those reports get the real ID filed later under the
  same name; `KNOWN_COMMITTEE_IDS` in `fetch/san_diego.py` covers names that
  were reworded.
- **Memo lines are left out.** A Schedule C memo entry only explains another
  entry, and the form doesn't add it to its own total.
- **Amendments replace originals.** Only the newest version of an amended
  filing is kept.
- **Group names are shown as filed.** Different spellings of one group are
  not merged automatically.

## Printed totals (`data/filing-totals.csv`)

One line for every Del Mar and Encinitas contribution filing, including ones
with no gifts. Every figure is read from the filing itself; leave a figure
blank rather than guess it.

- `form`, `from_date`, `thru_date`: `460` and the period on its cover page, or
  `497` and the date received (in both columns).
- `filing_total`: what the filing says it received this period: summary page,
  **Column A**, line 1 (money) plus line 4 (goods and services), without loans.
  Never Column B, which is the year so far and repeats earlier filings.
- `small_gifts`: gifts under $100 reported only as one sum (Schedule A line 2).
  The site leaves these out. Blank for a 497, which has no such line.
- `repeated_gifts`: gifts the filing lists twice, entered once.
- `printed_total`: the itemized total the entered rows must add up to.
- `counted`: `no` for a filing left out on purpose (an original replaced by
  its amendment, or a late report repeated on a 460); `note` says why.

`python3 fetch/check_filing_totals.py` (and the tests) check that the rows add
up to `printed_total`, and that `printed_total`, `small_gifts` and
`repeated_gifts` together equal `filing_total`.

## Outside spending (`data/independent-expenditures.csv`)

Form 496 (independent expenditures) and Form 497 "contributions made" report
money going **out**, so they have their own file, one row per payment:
`city, spender_name, source_form (496 or 497), filing_id, date, amount,
action (supports, opposes or gave-to), target, office, description,
printed_cumulative, filing_url`.

- `target` is the candidate (or committee, for `gave-to`) the money went for or
  against; `office` says what they run for.
- `printed_cumulative` is the "cumulative to date" total the filing prints,
  repeated on each of that filing's rows; `fetch/outside_spending.py` checks
  the rows add up to it. Leave it blank when the filing prints none.
- San Diego's rows are in `data/independent-expenditures-san-diego.csv`, in the
  same columns. `fetch/san_diego.py` rewrites that file every day from the
  City's Form 496 data, so never edit it by hand. Only City races and measures
  are kept. A 496 that names no one gets its candidate from the matching
  payment on the group's own Form 460 (Schedule D).
- The major-donor lists on a 496 are not entered: they are money given to the
  spender, not to the race, and a 460 already reports a committee's own donors.

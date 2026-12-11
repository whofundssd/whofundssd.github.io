"""Import Solana Beach contributions from Excel exports saved by hand.

Solana Beach's filing portal (CampaignDocs eRetrieval) forbids robots, so
after each filing deadline the owner downloads its Advanced Search results
("Show Transactions", then "Export Search Results To Excel") and saves the
file in data/solana-beach-exports/ on their own computer. The exports name
every donor, so that folder is never committed. This script:

  1. reads every saved export (older .xls files),
  2. keeps contributions received (Form 460 Schedules A and C, Form 497),
  3. keeps only the newest amendment of each report that lists transactions,
  4. drops 497 rows that were later repeated on a 460 (to avoid counting twice),
  5. sums individual donors' gifts per filing, so no person is named,
  6. writes them in the shared format to data/contributions/solana-beach.csv.

The export has no committee IDs and no donor city, ZIP, employer or
occupation, so those columns stay blank and the committee ID is made from
the committee's name.

Run it with:  python3 fetch/solana_beach.py
Needs:        pip install xlrd   (only for reading the .xls files)
"""

import datetime
import re
from pathlib import Path

from contribution_format import (
    clean_text, lump_individual_contributions, mark_candidates_own_money, write_about, write_csv,
)

# ----- Settings -----
CITY_NAME = "Solana Beach"
SOURCE_PAGE = "https://www.southtechhosting.com/SolanaBeachCity/CampaignDocsWebRetrieval/Search/SearchByAdvanced.aspx"

REPO_ROOT = Path(__file__).resolve().parent.parent
EXPORTS_FOLDER = REPO_ROOT / "data" / "solana-beach-exports"
OUTPUT_CSV = REPO_ROOT / "data" / "contributions" / "solana-beach.csv"
OUTPUT_ABOUT = REPO_ROOT / "data" / "contributions" / "solana-beach.about.json"

# The export's column headings, exactly as eRetrieval writes them
EXPECTED_COLUMNS = [
    "Filer Name", "Form Type", "Amendment #", "Filing Date", "Filing Period Covered",
    "Entity Name", "Transaction Type", "Transaction Date", "Amount",
]

# Transaction types that are money (or goods) given to the committee
CONTRIBUTION_TYPES = {
    "Monetary Contributions Received": "460-A",
    "Nonmonetary Contributions Received": "460-C",
    "Contribution Received": "497",
}

EXCEL_START_DATE = datetime.date(1899, 12, 30)  # Excel stores dates as days since this day

# Words that mark a donor as a group (business, committee, union...) rather than a person.
# A name without one is treated as a person, so a person is never named by mistake.
GROUP_NAME_PATTERN = re.compile(
    r"\b(inc|llc|l\.l\.c|llp|lp|corp|corporation|company|co|pac|committee|campaign|association|"
    r"union|local|party|foundation|coalition|federation|council|club|properties|investments|"
    r"management|communities|capital|city of|for)\b",
    re.IGNORECASE,
)


# ===== Reading the saved exports =====

def read_export(file_path):
    """Read one export into a list of {column heading: value} dictionaries."""
    import xlrd  # imported here so the tests can run without it installed

    sheet = xlrd.open_workbook(file_path).sheet_by_index(0)
    headings = [str(sheet.cell_value(0, column)).strip() for column in range(sheet.ncols)]
    if headings != EXPECTED_COLUMNS:
        raise ValueError(f"{Path(file_path).name}: unexpected columns {headings}")
    return [
        dict(zip(headings, (sheet.cell_value(row, column) for column in range(sheet.ncols))))
        for row in range(1, sheet.nrows)
    ]


def combine_exports(rows_per_file):
    """Merge several exports, taking each filing from only one file.

    Exports saved at different times overlap. A filing is identified by its
    committee, form, amendment number and filing time; once one file has
    supplied a filing, the same filing in a later file is skipped.
    """
    combined = []
    filings_taken = set()
    for rows in rows_per_file:
        filings_in_this_file = set()
        for row in rows:
            filing = filing_key(row)
            if filing in filings_taken:
                continue
            filings_in_this_file.add(filing)
            combined.append(row)
        filings_taken |= filings_in_this_file
    return combined


# ===== Small conversions =====

def filing_key(row):
    """What identifies one filing: committee, form, amendment and filing time."""
    return (row["Filer Name"], row["Form Type"], str(row["Amendment #"]), str(row["Filing Date"]))


def form_number(form_type):
    """ "460  Recipient Committee Campaign Statement" becomes "460"; "460-A ..." stays "460-A"."""
    return str(form_type).split()[0] if str(form_type).strip() else ""


def amendment_number(raw_value):
    """The amendment number as a whole number (blank means the original, 0)."""
    try:
        return int(float(raw_value))
    except (TypeError, ValueError):
        return 0


def us_date_to_iso(raw_date):
    """ "08/16/2022" becomes "2022-08-16". Anything else (like a date range) becomes blank."""
    match = re.fullmatch(r"\s*(\d{1,2})/(\d{1,2})/(\d{4})\s*", str(raw_date or ""))
    if not match:
        return ""
    month, day, year = (int(part) for part in match.groups())
    return f"{year:04d}-{month:02d}-{day:02d}"


def period_end(period_text):
    """ "7/1/2024 - 9/21/2024" becomes "2024-09-21" (blank if there is no period)."""
    parts = str(period_text or "").split("-")
    return us_date_to_iso(parts[-1]) if len(parts) == 2 else ""


def excel_date_to_iso(excel_days):
    """Excel's day number (46288.5) becomes "2026-09-23"; anything else becomes blank."""
    try:
        return (EXCEL_START_DATE + datetime.timedelta(days=int(float(excel_days)))).isoformat()
    except (TypeError, ValueError):
        return ""


# Words that mark a political committee rather than a business ("Pat Lee for Council 2022")
COMMITTEE_NAME_PATTERN = re.compile(
    r"\b(pac|committee|campaign|for|yes on|no on|party)\b",
    re.IGNORECASE,
)


def contributor_type_from_name(entity_name):
    """The export has no donor type, so guess from the name.

    Campaign committees and PACs ("Pat Lee for Council", "Builders PAC") are
    "committee", other groups (businesses, unions, the City) are "other",
    and anything without a group word is a "person".
    """
    if COMMITTEE_NAME_PATTERN.search(entity_name):
        return "committee"
    if GROUP_NAME_PATTERN.search(entity_name):
        return "other"
    return "person"


def committee_id_from_name(filer_name):
    """The export has no state ID, so make a stable one from the name."""
    slug = re.sub(r"[^a-z0-9]+", "-", filer_name.lower()).strip("-")
    return f"sb-{slug}"


def committee_type_from_name(filer_name):
    """Measure committees name their measure; everything else here is a candidate."""
    if re.search(r"\b(measure|yes on|no on|prop)\b", filer_name, re.IGNORECASE):
        return "measure"
    return "candidate"


# ===== Choosing which rows count =====

def newest_amendments_only(rows):
    """For each report (committee + form + period), keep the newest amendment that lists transactions.

    Amendments filed on paper appear in the export with no transactions, so
    falling back to the newest version that has any keeps those reports
    instead of dropping them.
    """
    def report_key(row):
        base_form = form_number(row["Form Type"]).split("-")[0]  # "460-A" is an amended 460
        return (row["Filer Name"], base_form, row["Filing Period Covered"] or row["Filing Date"])

    newest_with_rows = {}
    for row in rows:
        key = report_key(row)
        version = (amendment_number(row["Amendment #"]), float(row["Filing Date"] or 0))
        newest_with_rows[key] = max(newest_with_rows.get(key, version), version)

    return [
        row for row in rows
        if (amendment_number(row["Amendment #"]), float(row["Filing Date"] or 0)) == newest_with_rows[report_key(row)]
    ]


def convert_row(row, source_form):
    """One export row becomes one shared-format contribution."""
    filer_name = clean_text(row["Filer Name"])
    return {
        "city": CITY_NAME,
        "committee_id": committee_id_from_name(filer_name),
        "committee_name": filer_name,
        "committee_type": committee_type_from_name(filer_name),
        "source_form": source_form,
        "filing_id": excel_date_to_iso(row["Filing Date"]),  # no ID in the export; the filing date finds it
        "contributor_name": clean_text(row["Entity Name"]),
        "contributor_type": contributor_type_from_name(clean_text(row["Entity Name"])),
        "contributor_city": "",
        "contributor_state": "",
        "contributor_zip": "",
        "contributor_employer": "",
        "contributor_occupation": "",
        "date": us_date_to_iso(row["Transaction Date"]),
        "amount": float(row["Amount"] or 0),
        "filing_url": SOURCE_PAGE,
    }


def build_contributions(rows):
    """Turn export rows into a clean list of contributions.

    A 497 late contribution is repeated on the committee's next Form 460, so
    a 497 row is kept only if it is dated after the committee's latest 460.
    """
    contribution_rows = [row for row in rows if row["Transaction Type"] in CONTRIBUTION_TYPES]
    contribution_rows = newest_amendments_only(contribution_rows)

    # The last day covered by each committee's Form 460 reports
    latest_460_end = {}
    for row in contribution_rows:
        if form_number(row["Form Type"]).startswith("460"):
            end = period_end(row["Filing Period Covered"])
            latest_460_end[row["Filer Name"]] = max(latest_460_end.get(row["Filer Name"], ""), end)

    contributions = []
    for row in contribution_rows:
        source_form = CONTRIBUTION_TYPES[row["Transaction Type"]]
        if source_form == "497" and us_date_to_iso(row["Transaction Date"]) <= latest_460_end.get(row["Filer Name"], ""):
            continue  # already counted on a Form 460
        contributions.append(convert_row(row, source_form))

    # Individual donors are summed, never named (the candidate's own gifts separately)
    contributions = lump_individual_contributions(mark_candidates_own_money(contributions))

    # A stable order (committee, then date) so the file diffs cleanly
    contributions.sort(key=lambda c: (c["committee_name"], c["date"], c["contributor_name"], c["amount"]))
    return contributions


# ===== Running it =====

def main():
    export_files = sorted(EXPORTS_FOLDER.glob("*.xls"), reverse=True)  # newest file name first
    if not export_files:
        print("No Solana Beach exports saved yet; nothing to do.")
        return

    rows = combine_exports([read_export(file_path) for file_path in export_files])
    contributions = build_contributions(rows)
    write_csv(contributions, OUTPUT_CSV)
    write_about({
        "city": CITY_NAME,
        "source": SOURCE_PAGE,
        "years": "2022-" + str(datetime.date.today().year),
        "fetched_at": export_files[0].name[:10],
        "note": "From the city's Excel export, which is saved by hand and refreshed after filing deadlines. The export leaves out donor city, ZIP, employer and occupation.",
        "row_count": len(contributions),  # individual gifts are summed, so rows are not gifts
    }, OUTPUT_ABOUT)
    print(f"Wrote {len(contributions)} Solana Beach contributions from {len(export_files)} export(s)")


if __name__ == "__main__":
    main()

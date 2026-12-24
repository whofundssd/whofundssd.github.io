"""Fetch City of San Diego campaign contributions from eFile-SD.

eFile-SD (the City Clerk's filing system) publishes one Excel file per year
in the state's standard "CAL" layout, refreshed hourly. This script:

  1. asks eFile-SD for each year's file link and downloads it,
  2. keeps the contributions (Form 460 Schedule A for money, Schedule C for
     donated goods and services, and Form 497 late reports),
  3. drops 497 rows that were later repeated on a 460 (to avoid counting twice),
  4. writes them in the shared format to data/contributions/san-diego.csv,
     plus a short san-diego.about.json saying where and when they came from,
  5. writes groups' own spending on City races (Form 496) to
     data/independent-expenditures-san-diego.csv.

Run it with:  python3 fetch/san_diego.py
Needs:        pip install openpyxl   (only for reading the Excel files)
"""

import csv
import datetime
import json
import re
import sys
import tempfile
import urllib.request
from pathlib import Path

import outside_spending
import san_diego_outside_spending
from contribution_format import (
    city_without_street_address,
    clean_text,
    committee_type_from_code,
    contributor_type_from_code,
    lump_individual_contributions,
    mark_people_filed_as_groups,
    remove_people_from_group_names,
    mark_candidates_own_money,
    date_from_state_format,
    five_digit_zip,
    person_or_group_name,
    write_csv,
    write_about,
)

# ----- Settings -----
CITY_NAME = "San Diego"
FIRST_YEAR = 2022  # Solana Beach's online records start here too, so all cities line up

EXPORT_LINK_API = (
    "https://efile.sandiego.gov/api/v1/public/campaign-bulk-export-url"
    "?year={year}&most_recent_only=true"
)
# If the API is down, eFile-SD's files have so far lived at this predictable address
EXPORT_FILE_BACKUP = (
    "https://efs-efile-campaign-exports.s3.amazonaws.com/csd/export/"
    "City_of_San_Diego_CAL_{year}_most_recent.xlsx"
)
COMMITTEE_FILINGS_PAGE = "https://efile.sandiego.gov/public/search/campaign?state_id={committee_id}"
SOURCE_PAGE = "https://efile.sandiego.gov/public/search/campaign/bulk-export"

# A plain, honest user agent so the City can see who is fetching and why
USER_AGENT = "WhoFundsSD-data/0.1 (non-commercial public-interest project; https://whofundssd.github.io)"

REPO_ROOT = Path(__file__).resolve().parent.parent
OUTPUT_CSV = REPO_ROOT / "data" / "contributions" / "san-diego.csv"
MEASURES_FILE = REPO_ROOT / "data" / "measures.csv"
OUTPUT_ABOUT = REPO_ROOT / "data" / "contributions" / "san-diego.about.json"
# Each Form 460's own reported total, so fetch/totals_report.py can check our numbers against it
OUTPUT_REPORTED_TOTALS = REPO_ROOT / "data" / "reported-totals" / "san-diego.csv"
REPORTED_TOTALS_FIELDS = ["city", "committee_id", "committee_name", "filing_id", "from_date", "thru_date", "reported_total", "small_gifts",
                          "repeated_gifts"]

# Sheet names inside each yearly Excel file
REGULAR_CONTRIBUTIONS_SHEET = "F460-A-Contribs"
IN_KIND_CONTRIBUTIONS_SHEET = "F460-C-Contribs"  # donated goods and services
LATE_CONTRIBUTIONS_SHEET = "S497"
REPORT_SUMMARY_SHEET = "F460-Summary"
OUTSIDE_SPENDING_SHEET = "S496"
SPENDING_ON_RACES_SHEET = "F460-D-ContribIndepExpn"  # Schedule D repeats 496 payments
SUMMARY_MONETARY_CONTRIBUTIONS_LINE = "1"  # Form 460 summary page, line 1, column A (this report's period)
LATE_CONTRIBUTION_RECEIVED = "F497P1"  # P2 rows are contributions *made*, not received

# Committees whose first reports had no state ID yet, under a name worded slightly
# differently from the one they registered. Checked by hand: the same gifts (donor,
# date and amount) appear on the Form 460 filed under the ID given here.
KNOWN_COMMITTEE_IDS = {
    "Estamos con Gerardo Ramirez for San Diego City Council District 8 "
    "sponsored by the Western States Regional Council of Carpenters": "1496252",
    "Working Families in support of Crosby City Council 2026, sponsored by "
    "Laborers' International Union of North America Local 89": "1496581",
}


# ===== Downloading =====

def fetch_url(url):
    """Download a URL and return its bytes."""
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(request, timeout=120) as response:
        return response.read()


def find_export_link(year):
    """Ask eFile-SD where this year's Excel file is; fall back to the usual address."""
    try:
        answer = json.loads(fetch_url(EXPORT_LINK_API.format(year=year)))
    except Exception as error:  # network trouble or a changed API
        print(f"  Could not ask eFile-SD for {year} ({error}); using the usual address")
        return EXPORT_FILE_BACKUP.format(year=year)

    if answer.get("success") and str(answer.get("data", "")).startswith("https://"):
        return answer["data"]
    return EXPORT_FILE_BACKUP.format(year=year)


def read_sheet(workbook, sheet_name):
    """Read one sheet into a list of {column name: value} dictionaries."""
    if sheet_name not in workbook.sheetnames:
        return []
    rows = workbook[sheet_name].iter_rows(values_only=True)
    column_names = next(rows, None) or []
    return [dict(zip(column_names, row)) for row in rows]


def download_year(year, download_folder):
    """Download one year's file and return the sheets we use."""
    import openpyxl  # imported here so the tests can run without it installed

    link = find_export_link(year)
    file_path = Path(download_folder) / f"san-diego-{year}.xlsx"
    file_path.write_bytes(fetch_url(link))
    workbook = openpyxl.load_workbook(file_path, read_only=True)
    return {
        "regular": read_sheet(workbook, REGULAR_CONTRIBUTIONS_SHEET),
        "in_kind": read_sheet(workbook, IN_KIND_CONTRIBUTIONS_SHEET),
        "late": read_sheet(workbook, LATE_CONTRIBUTIONS_SHEET),
        "summary": read_sheet(workbook, REPORT_SUMMARY_SHEET),
        "outside_spending": read_sheet(workbook, OUTSIDE_SPENDING_SHEET),
        "spending_on_races": read_sheet(workbook, SPENDING_ON_RACES_SHEET),
    }


# ===== Cleaning up the raw rows =====

def keep_latest_amendments(rows):
    """When a filing was amended, keep only the rows from its newest version.

    Every version of a filing shares an "orig_e_filing_id"; the newest version
    has the highest "e_filing_id". The yearly files already drop old versions,
    but an amendment filed in a later year can still leave one behind.
    """
    newest_version = {}
    for row in rows:
        original_id = str(row.get("orig_e_filing_id") or row.get("e_filing_id"))
        version_id = int(row.get("e_filing_id") or 0)
        newest_version[original_id] = max(newest_version.get(original_id, 0), version_id)

    return [
        row for row in rows
        if int(row.get("e_filing_id") or 0)
        == newest_version[str(row.get("orig_e_filing_id") or row.get("e_filing_id"))]
    ]


def simplified_name(name):
    """A committee name with only its letters and digits, so case and punctuation don't matter."""
    return re.sub(r"[^a-z0-9]", "", str(name or "").lower())


def fill_in_missing_committee_ids(years_of_sheets):
    """Give reports filed without a state ID the ID the same committee got later.

    A new committee files its first reports with a blank or "Pending" ID, then
    switches to its real one. Without this, it looks like two committees and
    the same gift is counted on both. A name is matched only when exactly one
    real ID was ever filed under it (or it is in KNOWN_COMMITTEE_IDS).
    """
    all_rows = [row for sheets in years_of_sheets for sheet in sheets.values() for row in sheet]

    # Which real IDs were filed under each name
    ids_by_name = {simplified_name(name): {known_id} for name, known_id in KNOWN_COMMITTEE_IDS.items()}
    for row in all_rows:
        filer_id = str(row.get("Filer_ID") or "")
        if filer_id.isdigit():
            ids_by_name.setdefault(simplified_name(row.get("Filer_NamL")), set()).add(filer_id)

    # Fill in the reports that had none
    for row in all_rows:
        if str(row.get("Filer_ID") or "").isdigit():
            continue
        matching_ids = ids_by_name.get(simplified_name(row.get("Filer_NamL")), set())
        if len(matching_ids) == 1:
            row["Filer_ID"] = next(iter(matching_ids))
    return years_of_sheets


def filer_key(row):
    """Identify a filer within the export: its ID, plus its name when the ID is "Pending".

    Several committees can share "Pending" while waiting for a state ID, so
    the ID alone would mix their transactions and report dates together.
    """
    filer_id = str(row.get("Filer_ID") or "")
    if filer_id.isdigit():
        return filer_id
    return f"{filer_id}|{clean_text(row.get('Filer_NamL'))}"


def drop_refiled_duplicates(rows):
    """Keep one copy of a transaction that a committee reported on two filings.

    Some committees file a second, overlapping report instead of an amendment,
    so the same transaction (same committee and transaction ID) appears twice.
    The copy on the newest filing wins. Rows without a transaction ID are kept.
    """
    newest_copy = {}
    rows_without_id = []
    for row in rows:
        transaction_id = str(row.get("Tran_ID") or "").strip()
        if not transaction_id:
            rows_without_id.append(row)
            continue
        key = (filer_key(row), transaction_id)
        current = newest_copy.get(key)
        if current is None or int(row.get("e_filing_id") or 0) > int(current.get("e_filing_id") or 0):
            newest_copy[key] = row
    return list(newest_copy.values()) + rows_without_id


def report_periods(rows):
    """For each committee, the (first day, last day) of every Form 460 report we have."""
    periods = {}
    for row in rows:
        first_day = date_from_state_format(row.get("From_Date"))
        last_day = date_from_state_format(row.get("Thru_Date"))
        if first_day and last_day:
            periods.setdefault(filer_key(row), set()).add((first_day, last_day))
    return periods


def is_covered_by_a_report(contribution_date, committee_periods):
    """True when one of the committee's Form 460s covers this day, so the gift is already on it.

    Checking each period, not just the latest one, keeps late gifts from a
    stretch whose Form 460 is missing from the City's export.
    """
    return any(first_day <= contribution_date <= last_day for first_day, last_day in committee_periods)


def committee_types_by_id(rows):
    """For each committee, its type as stated on its Form 460 reports."""
    types = {}
    for row in rows:
        committee_type = committee_type_from_code(row.get("Cmtte_Type"))
        if committee_type:
            types[filer_key(row)] = committee_type
    return types


def is_memo_line(row):
    """True for a memo entry (the export writes True, "TRUE" or "X" in Memo_Code)."""
    return str(row.get("Memo_Code") or "").strip().upper() in {"TRUE", "X"}


# ===== Each filing's own reported total =====

def refiled_gifts_by_filing(regular_rows):
    """Dollars on each Form 460 that aren't counted there because a newer, overlapping filing repeats them."""
    newest_rows = keep_latest_amendments(regular_rows)
    counted_rows = {id(row) for row in drop_refiled_duplicates(newest_rows)}
    refiled = {}
    for row in newest_rows:
        if id(row) not in counted_rows:
            filing_id = str(row.get("e_filing_id") or "")
            refiled[filing_id] = round(refiled.get(filing_id, 0.0) + float(row.get("Amount") or 0), 2)
    return refiled


def build_reported_totals(summary_rows, regular_rows=()):
    """One line per Form 460: the monetary contributions the filing itself reports for its period.

    This is line 1 of the summary page (page 2 of the form). It counts every
    monetary gift, including unitemized ones under $100 that never appear
    as rows, so the itemized rows on the site can be equal to it or lower, never higher.
    Only the newest version of each filing is kept. "small_gifts" is what the
    filing says it received in gifts under $100 (Schedule A line 2), blank
    when the City's file doesn't include that line. "repeated_gifts" are ones
    the site counts on a newer, overlapping filing instead.
    """
    summary_rows = keep_latest_amendments(summary_rows)

    # Gifts under $100 that each filing reports only as one sum
    small_gifts_by_filing = {
        str(row.get("e_filing_id") or ""): float(row.get("Amount_A") or 0)
        for row in summary_rows
        if row.get("Form_Type") == "A" and str(row.get("Line_Item")) == "2"
    }

    refiled_gifts = refiled_gifts_by_filing(regular_rows)
    reported_by_filing = {}
    for row in summary_rows:
        if row.get("Form_Type") != "F460" or str(row.get("Line_Item")) != SUMMARY_MONETARY_CONTRIBUTIONS_LINE:
            continue
        filing_id = str(row.get("e_filing_id") or "")
        reported_by_filing[filing_id] = {
            "city": CITY_NAME,
            "committee_id": str(row.get("Filer_ID") or ""),
            "committee_name": clean_text(row.get("Filer_NamL")),
            "filing_id": filing_id,
            "from_date": date_from_state_format(row.get("From_Date")),
            "thru_date": date_from_state_format(row.get("Thru_Date")),
            "reported_total": float(row.get("Amount_A") or 0),
            "small_gifts": small_gifts_by_filing.get(filing_id, ""),
            "repeated_gifts": refiled_gifts.get(filing_id, 0.0),
        }
    return sorted(reported_by_filing.values(), key=lambda line: (line["committee_name"], line["thru_date"], line["filing_id"]))


def write_reported_totals(reported_totals, csv_path):
    """Write the reported totals to a small CSV."""
    csv_path = Path(csv_path)
    csv_path.parent.mkdir(parents=True, exist_ok=True)
    with csv_path.open("w", newline="", encoding="utf-8") as csv_file:
        writer = csv.DictWriter(csv_file, fieldnames=REPORTED_TOTALS_FIELDS)
        writer.writeheader()
        writer.writerows(reported_totals)


# ===== Converting to the shared format =====

def convert_regular_contribution(row, source_form="460-A"):
    """One Form 460 Schedule A (or, for donated goods and services, C) row becomes one contribution."""
    committee_id = str(row.get("Filer_ID") or "")
    return {
        "city": CITY_NAME,
        "committee_id": committee_id,
        "committee_name": clean_text(row.get("Filer_NamL")),
        "committee_type": committee_type_from_code(row.get("Cmtte_Type")),
        "source_form": source_form,
        "filing_id": str(row.get("e_filing_id") or ""),
        "contributor_name": person_or_group_name(row.get("Ctrib_NamF"), row.get("Ctrib_NamL")),
        "contributor_type": contributor_type_from_code(row.get("Entity_Cd")),
        "contributor_city": city_without_street_address(row.get("Ctrib_City")),
        "contributor_state": clean_text(row.get("Ctrib_ST")),
        "contributor_zip": five_digit_zip(row.get("Ctrib_ZIP4")),
        "contributor_employer": clean_text(row.get("Ctrib_Emp")),
        "contributor_occupation": clean_text(row.get("Ctrib_Occ")),
        "date": date_from_state_format(row.get("Rcpt_Date")),
        "amount": float(row.get("Amount") or 0),
        "filing_url": COMMITTEE_FILINGS_PAGE.format(committee_id=committee_id),
    }


def convert_late_contribution(row, committee_type):
    """One Form 497 "received" row becomes one shared-format contribution."""
    committee_id = str(row.get("Filer_ID") or "")
    return {
        "city": CITY_NAME,
        "committee_id": committee_id,
        "committee_name": clean_text(row.get("Filer_NamL")),
        "committee_type": committee_type,
        "source_form": "497",
        "filing_id": str(row.get("e_filing_id") or ""),
        "contributor_name": person_or_group_name(row.get("Enty_NamF"), row.get("Enty_NamL")),
        "contributor_type": contributor_type_from_code(row.get("Entity_Cd")),
        "contributor_city": city_without_street_address(row.get("Enty_City")),
        "contributor_state": clean_text(row.get("Enty_ST")),
        "contributor_zip": five_digit_zip(row.get("Enty_ZIP4")),
        "contributor_employer": clean_text(row.get("Ctrib_Emp")),
        "contributor_occupation": clean_text(row.get("Ctrib_Occ")),
        "date": date_from_state_format(row.get("Ctrib_Date")),
        "amount": float(row.get("Amount") or 0),
        "filing_url": COMMITTEE_FILINGS_PAGE.format(committee_id=committee_id),
    }


def build_contributions(years_of_sheets):
    """Turn every downloaded year's sheets into one clean list of contributions.

    A 497 late contribution is repeated on the committee's next Form 460, so
    a 497 row is kept only if none of the committee's 460s covers its date.
    """
    # Join up committees that filed their first reports before getting a state ID
    years_of_sheets = fill_in_missing_committee_ids(years_of_sheets)

    # Pool every year's rows together
    regular_rows, in_kind_rows, late_rows, summary_rows = [], [], [], []
    for sheets in years_of_sheets:
        regular_rows += sheets["regular"]
        in_kind_rows += sheets["in_kind"]
        late_rows += sheets["late"]
        summary_rows += sheets["summary"]

    # Drop superseded versions of amended filings
    regular_rows = keep_latest_amendments(regular_rows)
    in_kind_rows = keep_latest_amendments(in_kind_rows)
    late_rows = keep_latest_amendments(late_rows)
    summary_rows = keep_latest_amendments(summary_rows)

    # Drop transactions reported twice on overlapping filings
    regular_rows = drop_refiled_duplicates(regular_rows)
    in_kind_rows = drop_refiled_duplicates(in_kind_rows)
    late_rows = drop_refiled_duplicates(late_rows)

    # Memo lines on Schedule C only explain another entry; the form leaves them out of its total
    in_kind_rows = [row for row in in_kind_rows if not is_memo_line(row)]

    # Regular reports: every Schedule A row (money) and Schedule C row (goods and services) counts
    contributions = [convert_regular_contribution(row) for row in regular_rows]
    contributions += [convert_regular_contribution(row, source_form="460-C") for row in in_kind_rows]

    # Late reports: only "received" rows not yet covered by a 460
    periods = report_periods(summary_rows + regular_rows)
    committee_types = committee_types_by_id(summary_rows + regular_rows)
    for row in late_rows:
        if row.get("Form_Type") != LATE_CONTRIBUTION_RECEIVED:
            continue
        committee_key = filer_key(row)
        contribution_date = date_from_state_format(row.get("Ctrib_Date"))
        if is_covered_by_a_report(contribution_date, periods.get(committee_key, ())):
            continue  # already counted on a Form 460
        contributions.append(convert_late_contribution(row, committee_types.get(committee_key, "")))

    # Individual donors are summed, never named (the candidate's own gifts separately).
    # People miscoded as groups are caught first, by their employer or occupation.
    contributions = mark_people_filed_as_groups(contributions)
    contributions = remove_people_from_group_names(contributions)  # "Acme, LLC(Pat Lee)" becomes "Acme, LLC"
    contributions = lump_individual_contributions(mark_candidates_own_money(contributions))

    # A stable order (committee, then date) so the files diff cleanly day to day
    contributions.sort(key=lambda c: (c["committee_name"], c["date"], c["contributor_name"], c["amount"]))
    return contributions


def build_outside_spending(years_of_sheets, measures):
    """Groups' own spending for or against City candidates and measures, with old copies dropped."""
    def newest_rows(sheet_name):
        rows = [row for sheets in years_of_sheets for row in sheets[sheet_name]]
        return drop_refiled_duplicates(keep_latest_amendments(rows))

    return san_diego_outside_spending.convert_outside_spending(
        newest_rows("outside_spending"), newest_rows("spending_on_races"), measures)


# ===== Running it =====

def main():
    this_year = datetime.date.today().year
    years = range(FIRST_YEAR, this_year + 1)

    years_of_sheets = []
    with tempfile.TemporaryDirectory() as download_folder:
        for year in years:
            print(f"Downloading San Diego {year}...")
            years_of_sheets.append(download_year(year, download_folder))
    years_of_sheets = fill_in_missing_committee_ids(years_of_sheets)  # also used by the reported totals below

    contributions = build_contributions(years_of_sheets)
    about = {
        "city": CITY_NAME,
        "source": SOURCE_PAGE,
        "years": f"{FIRST_YEAR}-{this_year}",
        "fetched_at": datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="minutes"),
        "note": "Only statements filed electronically. Paper filings aren't included.",
    }
    write_csv(contributions, OUTPUT_CSV)

    # Groups' own spending on City races
    with MEASURES_FILE.open(encoding="utf-8") as measures_file:
        measures = list(csv.DictReader(measures_file))
    spending = build_outside_spending(years_of_sheets, measures)
    san_diego_outside_spending.write_spending(spending, outside_spending.SAN_DIEGO_SPENDING_FILE)
    print(f"Wrote {len(spending)} outside-spending payments to {outside_spending.SAN_DIEGO_SPENDING_FILE.name}")

    all_summary_rows = [row for sheets in years_of_sheets for row in sheets["summary"]]
    all_regular_rows = [row for sheets in years_of_sheets for row in sheets["regular"]]
    write_reported_totals(build_reported_totals(all_summary_rows, all_regular_rows), OUTPUT_REPORTED_TOTALS)
    about["row_count"] = len(contributions)  # individual gifts are summed, so rows are not gifts
    write_about(about, OUTPUT_ABOUT)
    print(f"Wrote {len(contributions)} contributions to {OUTPUT_CSV.name}")


if __name__ == "__main__":
    sys.exit(main())

"""Check every data/contributions/<city>.csv before it goes on the website.

Rows entered from PDFs are easy to get slightly wrong, so this catches the common
slips: a missing column, a date in the wrong format, an amount with a "$",
a ZIP+4, a street address typed into the city column, a person's name, or a
missing link to the original filing.

Run it with:  python3 fetch/check_contribution_files.py
It prints each problem with its file and line, and exits with an error if
there are any (so the tests and the daily Action stop before publishing).
"""

import csv
import re
import sys
from pathlib import Path

from contribution_format import (CANDIDATES_OWN_MONEY, DONOR_TYPE_NOT_CLEAR, FIELDS,
                                 INDIVIDUAL_CONTRIBUTIONS, STREET_NUMBER_PATTERN, SUMMED_TYPES,
                                 group_name_without_person)

REPO_ROOT = Path(__file__).resolve().parent.parent
CONTRIBUTIONS_FOLDER = REPO_ROOT / "data" / "contributions"

DATE_PATTERN = re.compile(r"^\d{4}-\d{2}-\d{2}$")
ZIP_PATTERN = re.compile(r"^(\d{5})?$")

# The donor kinds the website knows how to group (see data/schema.md)
CONTRIBUTOR_TYPES = {"person", "candidate", "committee", "party", "small-contributor-committee", "other", "unclear"}


def problems_in_row(row):
    """A list of plain-English problems with one contribution row (empty if fine)."""
    problems = []

    if not row["city"] or not row["committee_name"] or not row["contributor_name"]:
        problems.append("city, committee_name and contributor_name are required")

    if not DATE_PATTERN.match(row["date"]):
        problems.append(f"date should look like 2026-10-12, not {row['date']!r}")

    try:
        float(row["amount"])
    except ValueError:
        problems.append(f"amount should be a plain number like 250.00, not {row['amount']!r}")

    if not ZIP_PATTERN.match(row["contributor_zip"]):
        problems.append(f"contributor_zip should be 5 digits or blank, not {row['contributor_zip']!r}")

    if STREET_NUMBER_PATTERN.match(row["contributor_city"]):
        problems.append("contributor_city looks like a street address; never enter street addresses")

    # People are never named: only a summed "Individual contributions" row, without employer or occupation
    if row["contributor_type"] == "person" and (
        row["contributor_name"] != INDIVIDUAL_CONTRIBUTIONS
        or row["contributor_employer"] or row["contributor_occupation"]
    ):
        problems.append(f"people are never named: use contributor_name {INDIVIDUAL_CONTRIBUTIONS!r} "
                        "with blank employer and occupation")

    # The candidate's own money is summed too, under one fixed name
    if row["contributor_type"] == "candidate" and (
        row["contributor_name"] != CANDIDATES_OWN_MONEY
        or row["contributor_employer"] or row["contributor_occupation"]
    ):
        problems.append(f"the candidate's own money uses contributor_name {CANDIDATES_OWN_MONEY!r} "
                        "with blank employer and occupation")

    # A donor of unclear type might be a person, so it is never named either
    if row["contributor_type"] == "unclear" and (
        row["contributor_name"] != DONOR_TYPE_NOT_CLEAR
        or row["contributor_employer"] or row["contributor_occupation"]
    ):
        problems.append(f"a donor of unclear type uses contributor_name {DONOR_TYPE_NOT_CLEAR!r} "
                        "with blank employer and occupation")

    # Groups have no employer or occupation: a row with one is a person filed under a group code
    if row["contributor_type"] not in SUMMED_TYPES and (
        row["contributor_employer"] or row["contributor_occupation"]
    ):
        problems.append("a group row has an employer or occupation, so it is a person: "
                        "change contributor_type to person and sum it into 'Individual contributions'")

    # A business's name can't carry a person's name in brackets, like "Acme, LLC(Pat Lee)"
    if row["contributor_type"] not in SUMMED_TYPES and (
        group_name_without_person(row["contributor_name"]) != row["contributor_name"]
    ):
        problems.append("a group's name ends with a person's name in brackets: remove the bracketed name")

    if row["contributor_type"] not in CONTRIBUTOR_TYPES:
        problems.append(f"contributor_type should be one of {', '.join(sorted(CONTRIBUTOR_TYPES))}, "
                        f"not {row['contributor_type']!r}")

    if not row["filing_url"].startswith("https://"):
        problems.append("filing_url must link to the original filing (https://...)")

    return problems


def problems_in_file(csv_path):
    """Every problem in one CSV file, each starting with its file name and line."""
    with Path(csv_path).open(encoding="utf-8") as csv_file:
        reader = csv.DictReader(csv_file)
        if reader.fieldnames != FIELDS:
            return [f"{Path(csv_path).name}: the header must be exactly: {','.join(FIELDS)}"]

        problems = []
        for line_number, row in enumerate(reader, start=2):
            for problem in problems_in_row(row):
                problems.append(f"{Path(csv_path).name} line {line_number}: {problem}")
        return problems


def main():
    all_problems = []
    for csv_path in sorted(CONTRIBUTIONS_FOLDER.glob("*.csv")):
        all_problems += problems_in_file(csv_path)

    if all_problems:
        print(f"{len(all_problems)} problem(s) found:")
        print("\n".join(all_problems[:200]))
        return 1
    print("All contribution files look right.")
    return 0


if __name__ == "__main__":
    sys.exit(main())

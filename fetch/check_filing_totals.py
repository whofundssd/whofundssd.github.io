r"""Check that rows entered from PDFs add up to the total printed on each filing.

Every Form 460 prints a total of its itemized (Schedule A) contributions.
AI (Claude) reads the PDFs and enters their rows, and adds one line to
data/filing-totals.csv with that printed total. This check adds up the
entered rows for each filing and flags any filing where the two differ, which
points to a wrong amount, a missed row or an unreadable scan.

Run it from the project's main folder.
  Mac or Linux:          python3 fetch/check_filing_totals.py
  Windows:               py fetch\check_filing_totals.py
  Windows PowerShell, if "py" isn't found (change 312 to your Python version):
      & "$env:LOCALAPPDATA\Programs\Python\Python312\python.exe" fetch\check_filing_totals.py
"""

import csv
import sys
from collections import defaultdict
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
CONTRIBUTIONS_FOLDER = REPO_ROOT / "data" / "contributions"
TOTALS_FILE = REPO_ROOT / "data" / "filing-totals.csv"

# Every column is explained in data/schema.md
TOTALS_FIELDS = ["filing_url", "city", "committee_id", "form", "from_date", "thru_date", "filing_total",
                 "small_gifts", "repeated_gifts", "printed_total", "counted", "note"]


def add_up_rows_by_filing(contribution_rows):
    """Total the entered rows for each filing, keyed by filing_url."""
    totals = defaultdict(float)
    for row in contribution_rows:
        totals[row["filing_url"]] += float(row["amount"])
    return totals


def total_mismatches(contribution_rows, printed_totals):
    """Plain-English lines for every filing whose entered rows differ from its printed total.

    printed_totals is a list of dictionaries with filing_url and printed_total.
    A filing with no entered rows at all counts as 0, so a forgotten filing shows up.
    """
    entered_totals = add_up_rows_by_filing(contribution_rows)
    problems = []

    for printed in printed_totals:
        if printed.get("counted") == "no":
            continue  # left out on purpose, such as an original replaced by its amendment
        filing_url = printed["filing_url"]
        printed_total = float(printed["printed_total"])
        entered_total = entered_totals.get(filing_url, 0.0)

        # Compare in whole cents so float rounding never causes a false alarm
        if round(entered_total * 100) != round(printed_total * 100):
            problems.append(
                f"{filing_url}: entered rows add up to {entered_total:.2f} "
                f"but the filing prints {printed_total:.2f}"
            )
    return problems


def filing_total_gaps(printed_totals):
    """Plain-English lines for every filing whose own total isn't fully explained.

    What the site counts, plus the gifts under $100 it leaves out, plus gifts
    the filing lists twice, must equal the total the filing prints.
    """
    problems = []
    for printed in printed_totals:
        if printed["counted"] == "no":
            continue
        explained = sum(float(printed[column] or 0) for column in ("printed_total", "small_gifts", "repeated_gifts"))
        if round(explained * 100) != round(float(printed["filing_total"]) * 100):
            problems.append(f"{printed['filing_url']}: {explained:.2f} is explained "
                            f"but the filing's total is {float(printed['filing_total']):.2f}")
    return problems


def read_csv(csv_path):
    """All rows of a CSV file as dictionaries (empty list if the file is missing)."""
    if not Path(csv_path).exists():
        return []
    with Path(csv_path).open(encoding="utf-8") as csv_file:
        return list(csv.DictReader(csv_file))


def main():
    contribution_rows = []
    for csv_path in sorted(CONTRIBUTIONS_FOLDER.glob("*.csv")):
        contribution_rows += read_csv(csv_path)

    printed_totals = read_csv(TOTALS_FILE)
    problems = total_mismatches(contribution_rows, printed_totals) + filing_total_gaps(printed_totals)
    if problems:
        print(f"{len(problems)} filing(s) do not add up:")
        print("\n".join(problems))
        return 1
    print("Every filing with a printed total adds up.")
    return 0


if __name__ == "__main__":
    sys.exit(main())

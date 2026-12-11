"""Read, check and summarize money that groups spent on or gave to other races.

Form 496 (independent expenditures) and Form 497 "contributions made" report
money going OUT, so they don't fit the contributions files, which hold money
coming IN. They live in data/independent-expenditures.csv, one row per
payment, and appear on the website as "Spending by outside groups".

Run it with:  python3 fetch/outside_spending.py   (checks the file)
"""

import csv
import re
import sys
from collections import defaultdict
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
SPENDING_FILE = REPO_ROOT / "data" / "independent-expenditures.csv"

FIELDS = [
    "city", "spender_name", "source_form", "filing_id", "date", "amount",
    "action", "target", "office", "description", "printed_cumulative", "filing_url",
]
ACTIONS = ("supports", "opposes", "gave-to")
DATE_PATTERN = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def read_rows(csv_path=SPENDING_FILE):
    """All rows of the spending file as dictionaries (empty if the file is missing)."""
    if not Path(csv_path).exists():
        return []
    with Path(csv_path).open(encoding="utf-8") as csv_file:
        reader = csv.DictReader(csv_file)
        if reader.fieldnames != FIELDS:
            raise ValueError(f"the header must be exactly: {','.join(FIELDS)}")
        return list(reader)


# ===== Checking =====

def problems_in_row(row):
    """Plain-English problems with one spending row (empty if fine)."""
    problems = []
    if not row["city"] or not row["spender_name"] or not row["target"]:
        problems.append("city, spender_name and target are required")
    if row["action"] not in ACTIONS:
        problems.append(f"action must be one of {', '.join(ACTIONS)}, not {row['action']!r}")
    if not DATE_PATTERN.match(row["date"]):
        problems.append(f"date should look like 2026-10-12, not {row['date']!r}")
    try:
        if float(row["amount"]) <= 0:
            problems.append("amount should be more than zero")
    except ValueError:
        problems.append(f"amount should be a plain number like 250.00, not {row['amount']!r}")
    if not row["filing_url"].startswith("https://"):
        problems.append("filing_url must link to the original filing (https://...)")
    return problems


def cumulative_mismatches(rows):
    """Filings whose rows don't add up to the "cumulative to date" total they print.

    A filing that prints no cumulative total leaves printed_cumulative blank
    and is skipped. Compared in whole cents so rounding never causes a false alarm.
    """
    typed_cents = defaultdict(int)
    printed_cents = {}
    for row in rows:
        if not row["printed_cumulative"]:
            continue
        typed_cents[row["filing_url"]] += round(float(row["amount"]) * 100)
        printed_cents[row["filing_url"]] = round(float(row["printed_cumulative"]) * 100)

    return [
        f"{url}: typed rows add up to {typed_cents[url] / 100:.2f} but the filing prints {printed / 100:.2f}"
        for url, printed in printed_cents.items()
        if typed_cents[url] != printed
    ]


def all_problems(rows):
    """Every problem in the file, with row numbers (the header is line 1)."""
    problems = []
    for line_number, row in enumerate(rows, start=2):
        problems += [f"line {line_number}: {problem}" for problem in problems_in_row(row)]
    return problems + cumulative_mismatches(rows)


# ===== Summarizing for the website =====

def summarize_for_site(rows):
    """One entry per race target, listing who spent how much for or against.

    Payments by the same spender, with the same action, on the same target are
    added together, so a candidate's card reads "Group X opposed: $12,376".
    """
    entries_by_target = defaultdict(lambda: defaultdict(lambda: {"amount": 0.0, "first_date": "", "last_date": "", "filing_url": ""}))
    offices = {}

    for row in rows:
        target_key = (row["city"], row["target"])
        offices[target_key] = row["office"]
        entry = entries_by_target[target_key][(row["spender_name"], row["action"])]
        entry["amount"] += float(row["amount"])
        if not entry["first_date"] or row["date"] < entry["first_date"]:
            entry["first_date"] = row["date"]
        if row["date"] > entry["last_date"]:
            entry["last_date"] = row["date"]
        entry["filing_url"] = entry["filing_url"] or row["filing_url"]

    targets = []
    for (city, target), by_spender in entries_by_target.items():
        entries = [
            {"spender": spender, "action": action, "amount": round(entry["amount"], 2),
             "first_date": entry["first_date"], "last_date": entry["last_date"],
             "filing_url": entry["filing_url"]}
            for (spender, action), entry in by_spender.items()
        ]
        entries.sort(key=lambda e: (-e["amount"], e["spender"]))
        targets.append({
            "city": city, "target": target, "office": offices[(city, target)],
            "total": round(sum(e["amount"] for e in entries), 2), "entries": entries,
        })
    return sorted(targets, key=lambda t: (t["city"], -t["total"], t["target"]))


def main():
    problems = all_problems(read_rows())
    if problems:
        print(f"{len(problems)} problem(s) found in {SPENDING_FILE.name}:")
        print("\n".join(problems))
        return 1
    print("The independent-expenditures file looks right.")
    return 0


if __name__ == "__main__":
    sys.exit(main())

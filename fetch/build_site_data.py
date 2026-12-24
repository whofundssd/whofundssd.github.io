"""Summarize every city's contributions into one small file for the website.

The full CSVs are too big for a phone to download, so this script adds up,
for each committee, its total raised, its top donors, where its money
came from (this city, elsewhere in California, out of state) and who gave
it (individuals, PACs and committees, businesses and other groups, the
candidate), with donated goods and services (in-kind) kept apart from cash. Individual
donors are never named: they appear only as "Individual contributions".

Run it with:  python3 fetch/build_site_data.py
Reads:        data/contributions/<city>.csv  (any number of cities)
Writes:       site-data.json   (next to index.html, served by GitHub Pages)
"""

import csv
import datetime
import json
import sys
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import contribution_format  # noqa: E402
from contribution_format import DONOR_TYPE_NOT_CLEAR, INDIVIDUAL_CONTRIBUTIONS  # noqa: E402
import outside_spending  # noqa: E402

REPO_ROOT = Path(__file__).resolve().parent.parent
DATA_FOLDER = REPO_ROOT / "data" / "contributions"
MEASURES_FILE = REPO_ROOT / "data" / "measures.csv"                 # official measure titles and summaries
COMMITTEE_MEASURES_FILE = REPO_ROOT / "data" / "committee-measures.csv"  # which committee is for or against which measure
COMMITTEE_NOTES_FILE = REPO_ROOT / "data" / "committee-notes.csv"        # short reader notes, like "includes donated legal work"
OUTPUT_FILE = REPO_ROOT / "site-data.json"

TOP_LIST_LENGTH = 10  # donors shown per committee
HOME_STATE = "CA"


# ===== Reading =====

def read_city_rows(data_folder):
    """Read every data/contributions/<city>.csv into one list of dictionaries."""
    rows = []
    for csv_path in sorted(Path(data_folder).glob("*.csv")):
        with csv_path.open(encoding="utf-8") as csv_file:
            rows += list(csv.DictReader(csv_file))
    return rows


# ===== Adding up =====

def money_origin(row):
    """Sort a contribution into "this city", "elsewhere in CA" or "out of state"."""
    contributor_city = row["contributor_city"].strip().lower()
    contributor_state = row["contributor_state"].strip().upper()
    if contributor_city and contributor_city == row["city"].strip().lower():
        return "this_city"
    if contributor_state == HOME_STATE:
        return "elsewhere_in_ca"
    if contributor_state:
        return "out_of_state"
    return "unknown"


# Who wrote the check, grouped from the state's donor codes (see data/schema.md)
DONOR_GROUPS = {
    "person": "individuals",
    "candidate": "candidate",
    "committee": "committees",
    "party": "committees",
    "small-contributor-committee": "committees",
    "other": "businesses",
    "unclear": "unclear",  # the filing doesn't clearly say what kind of donor it is
}
IN_KIND_FORM = "460-C"  # Schedule C: gifts of goods or services rather than cash


def donor_group(row):
    """Sort a contribution into "individuals", "committees", "businesses", "candidate" or "unclear"."""
    return DONOR_GROUPS.get(row["contributor_type"], "unclear")


def empty_donor_groups():
    """A {group: dollars} dictionary with every donor group at zero."""
    return {group: 0.0 for group in ("individuals", "committees", "businesses", "candidate", "unclear")}


def donor_name(row):
    """The name shown for a donor; every person is shown only as "Individual contributions"."""
    if row["contributor_type"] == "person":
        return INDIVIDUAL_CONTRIBUTIONS
    if donor_group(row) == "unclear":
        return DONOR_TYPE_NOT_CLEAR  # could be a person, so never shown by name
    return row["contributor_name"] or "(name not given)"


def top_entries(totals_by_name, how_many):
    """The largest entries of a {name: dollars} dictionary, as a sorted list."""
    largest = sorted(totals_by_name.items(), key=lambda pair: (-pair[1], pair[0]))
    return [{"name": name, "amount": round(amount, 2)} for name, amount in largest[:how_many]]


def newest_name_first(names_by_filing):
    """A committee's names, newest filing first, leaving out ones that differ only in case or punctuation.

    A committee can rename itself, even from supporting one candidate to
    opposing another, so the card shows the newest name and lists the older ones.
    """
    names, seen = [], set()
    for _filing_id, name in sorted(names_by_filing, reverse=True):
        simplified = "".join(letter for letter in name.lower() if letter.isalnum())
        if simplified not in seen:
            seen.add(simplified)
            names.append(name)
    return names


def summarize_committees(rows):
    """One summary per committee: totals, top donors, origins."""
    committees = {}
    donor_totals = defaultdict(lambda: defaultdict(float))
    names_used = defaultdict(set)  # (filing ID, committee name) pairs

    for row in rows:
        key = contribution_format.committee_key(row)
        amount = float(row["amount"] or 0)

        # Start a committee's summary the first time it appears
        if key not in committees:
            committees[key] = {
                "city": row["city"],
                "committee_id": row["committee_id"],
                "committee_name": row["committee_name"],
                "committee_type": row["committee_type"],
                "filing_url": row["filing_url"],
                "filing_urls": [],  # every distinct filing, so each card can link them all
                "total": 0.0,
                "first_date": "",
                "last_date": "",
                "origins": {"this_city": 0.0, "elsewhere_in_ca": 0.0, "out_of_state": 0.0, "unknown": 0.0},
                "donor_groups": empty_donor_groups(),  # every dollar, cash and in-kind
                "in_kind": empty_donor_groups(),       # the in-kind part of each group
            }
        summary = committees[key]

        # Remember every name the committee filed under, and each filing's link once
        names_used[key].add((row.get("filing_id", ""), row["committee_name"]))
        if row["filing_url"] and row["filing_url"] not in summary["filing_urls"]:
            summary["filing_urls"].append(row["filing_url"])

        # Add this contribution to the running totals
        summary["total"] += amount
        summary["origins"][money_origin(row)] += amount
        summary["donor_groups"][donor_group(row)] += amount
        if row.get("source_form") == IN_KIND_FORM:
            summary["in_kind"][donor_group(row)] += amount
        if row["date"] and (not summary["first_date"] or row["date"] < summary["first_date"]):
            summary["first_date"] = row["date"]
        if row["date"] > summary["last_date"]:
            summary["last_date"] = row["date"]
        donor_totals[key][donor_name(row)] += amount

    # Round the money and attach the top lists
    for key, summary in committees.items():
        summary["total"] = round(summary["total"], 2)
        summary["origins"] = {origin: round(dollars, 2) for origin, dollars in summary["origins"].items()}
        summary["donor_groups"] = {group: round(dollars, 2) for group, dollars in summary["donor_groups"].items()}
        summary["in_kind"] = {group: round(dollars, 2) for group, dollars in summary["in_kind"].items() if dollars}
        summary["top_donors"] = top_entries(donor_totals[key], TOP_LIST_LENGTH)
        summary["filing_urls"].sort()
        summary["committee_name"], *summary["other_names"] = newest_name_first(names_used[key])

    return sorted(committees.values(), key=lambda c: (c["city"], -c["total"]))


def read_csv(csv_path):
    """Read a small CSV into a list of dictionaries (empty if the file is missing)."""
    if not Path(csv_path).exists():
        return []
    with Path(csv_path).open(encoding="utf-8") as csv_file:
        return list(csv.DictReader(csv_file))


def measures_by_committee(measure_rows, link_rows):
    """For each (city, committee ID), the measures it supports or opposes, with their details.

    Committee names like "San Diegans Against Discrimination, Opposing Measure D"
    don't say what Measure D was, so each link carries the measure's official
    title, a plain summary, the result and a link to the official source.
    """
    measures = {row["measure_key"]: row for row in measure_rows}
    linked = defaultdict(list)
    for link in link_rows:
        measure = measures.get(link["measure_key"])
        if measure is None:
            continue  # the tests flag unknown keys; never show a half-filled link
        linked[(link["city"], link["committee_id"])].append({
            "position": link["position"],
            "letter": measure["letter"],
            "election_date": measure["election_date"],
            "official_title": measure["official_title"],
            "summary": measure["summary"],
            "result": measure["result"],
            "source_url": measure["source_url"],
        })
    return linked


def attach_measures(committees, linked_measures):
    """Add a "measures" list (often empty) to every committee summary."""
    for committee in committees:
        committee["measures"] = linked_measures.get((committee["city"], committee["committee_id"]), [])
    return committees


def attach_notes(committees, note_rows):
    """Add a "notes" list (often empty) to every committee summary.

    Notes explain something a reader would otherwise misread from the total,
    such as donated services or a gift the filing itself marks unclearly.
    """
    notes = defaultdict(list)
    for row in note_rows:
        notes[(row["city"], row["committee_id"])].append(row["note"])
    for committee in committees:
        committee["notes"] = notes.get((committee["city"], committee["committee_id"]), [])
    return committees


def read_sources(data_folder):
    """Collect each city's about.json note, so the site can say where data came from."""
    return [
        json.loads(about_path.read_text(encoding="utf-8"))
        for about_path in sorted(Path(data_folder).glob("*.about.json"))
    ]


# ===== Running it =====

def main():
    rows = read_city_rows(DATA_FOLDER)
    site_data = {
        "built_at": datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="minutes"),
        "sources": read_sources(DATA_FOLDER),
        "committees": attach_notes(
            attach_measures(
                summarize_committees(rows),
                measures_by_committee(read_csv(MEASURES_FILE), read_csv(COMMITTEE_MEASURES_FILE)),
            ),
            read_csv(COMMITTEE_NOTES_FILE),
        ),
        # Money groups spent on or gave to other races (Forms 496 and 497)
        "outside_spending": outside_spending.summarize_for_site(outside_spending.read_all_rows()),
    }
    OUTPUT_FILE.write_text(json.dumps(site_data, separators=(",", ":")) + "\n", encoding="utf-8")
    print(f"Summarized {len(rows)} contributions into {len(site_data['committees'])} committees")


if __name__ == "__main__":
    main()

"""Turn San Diego's Form 496 reports into outside-spending rows.

Form 496 is the 24-hour report a group files when it spends $1,000 or more
on its own for or against a candidate or measure in the 90 days before an
election. eFile-SD's yearly Excel files already include these reports, so
fetch/san_diego.py downloads them and this file does the converting, into
the same columns as the hand-entered data/independent-expenditures.csv.

Only City of San Diego races and measures are kept: groups also report
spending on other cities, the County and the state here.
"""

import csv
import re
import unicodedata
from collections import Counter, defaultdict
from pathlib import Path

from contribution_format import clean_text, date_from_state_format
import outside_spending

CITY_NAME = "San Diego"
COMMITTEE_FILINGS_PAGE = "https://efile.sandiego.gov/public/search/campaign?state_id={committee_id}"
SEARCH_PAGE = "https://efile.sandiego.gov/public/search/campaign"  # for a group with no state ID yet

ACTIONS = {"SUPPORT": "supports", "OPPOSE": "opposes"}

# City offices, and the names filers use for the City itself
CITY_OFFICES = {"CCM": "City Council", "MAY": "Mayor", "CAT": "City Attorney"}
CITY_JURISDICTIONS = {"", "san diego", "city of san diego"}

# One candidate typed more than one way
CANDIDATE_NAME_FIXES = {
    "raphaelperez": "Rafael Perez",
    "seanelo": "Sean Elo-Rivera",
    "henryfoster": "Henry Foster III",
    "drjencampbell": "Jen Campbell",
}
# A proposed measure that never got a letter
PROPOSED_MEASURE_NUMBER = "PEN"  # "pending"
TRASH_FEE_REPEAL = "Repeal of the trash collection fee"


# ===== Who or what the money was about =====

def name_key(name):
    """A name with only plain letters, so "Lori Saldaña" and "LORI SALDANA" match."""
    plain = unicodedata.normalize("NFKD", str(name or "")).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z]", "", plain.lower())


def candidate_name(row):
    """The candidate's full name, one spelling per person, or blank when the row names none."""
    full_name = " ".join(f"{clean_text(row.get('Cand_NamF'))} {clean_text(row.get('Cand_NamL'))}".split())
    return CANDIDATE_NAME_FIXES.get(name_key(full_name), full_name)


def is_city_jurisdiction(raw_name):
    """True for the City of San Diego (or blank), False for another city, the County or the state."""
    return clean_text(raw_name).lower() in CITY_JURISDICTIONS


def election_year(row):
    """The year of the election: Form 496 is only filed in the 90 days before one."""
    return date_from_state_format(row.get("Exp_Date"))[:4]


def city_races(rows):
    """Each City candidate's race that year: {(name key, year): (name to show, office)}.

    Some reports leave out the office or type the wrong one, so every report
    on a candidate that year votes, and the most common answer is used.
    """
    office_votes, spelling_votes = defaultdict(Counter), defaultdict(Counter)
    for row in rows:
        name = candidate_name(row)
        office_name = CITY_OFFICES.get(row.get("Office_Cd"))
        if not name or not office_name or not is_city_jurisdiction(row.get("Juris_Dscr")):
            continue
        district = clean_text(row.get("Dist_No")).lstrip("0")
        has_district = office_name == "City Council" and district
        race = f"{office_name}, District {district}" if has_district else office_name
        key = (name_key(name), election_year(row))
        office_votes[key][race] += 1
        # Prefer normal spelling over ALL CAPITALS
        spelling_votes[key][name] += 0 if name.isupper() else 1

    return {
        key: (nice_capitals(spelling_votes[key].most_common(1)[0][0]), f"{votes.most_common(1)[0][0]}, {key[1]}")
        for key, votes in office_votes.items()
    }


def nice_capitals(name):
    """Turn "PAT LEE" into "Pat Lee"; leave normal spelling alone."""
    return name.title() if name.isupper() else name


def measure_target(row, measures):
    """(target, office) for a City ballot measure, or None. Titles come from data/measures.csv."""
    if not is_city_jurisdiction(row.get("Bal_Juris")):
        return None
    letter = clean_text(row.get("Bal_Num")).upper()
    year = election_year(row)
    if letter == PROPOSED_MEASURE_NUMBER and "SOLID WASTE" in clean_text(row.get("Bal_Name")).upper():
        return TRASH_FEE_REPEAL, f"Proposed measure, {year}"
    for measure in measures:
        same_measure = measure["city"] == CITY_NAME and measure["letter"] == letter
        if same_measure and measure["election_date"].startswith(year) and was_before(row, measure["election_date"]):
            return f"Measure {letter}", f"{measure['official_title']}, {measure['election_date'][:4]}"
    return None


def was_before(row, election_date):
    """True when the money was spent by election day (a letter can be reused later the same year)."""
    return date_from_state_format(row.get("Exp_Date")) <= election_date


# ===== Filling in reports that name no one =====

def fill_in_missing_targets(late_reports, schedule_d_rows):
    """Copy the candidate onto a Form 496 row that names no one, from the group's own Form 460.

    The same payment (group, date and amount) is listed again on the 460's
    Schedule D. It is used only when every match there names the same
    candidate and the same side.
    """
    payments = defaultdict(list)
    for row in schedule_d_rows:
        payments[(str(row.get("Filer_ID")), row.get("Expn_Date"), row.get("Amount"))].append(row)

    filled = []
    for row in late_reports:
        names_someone = row.get("Cand_NamL") or row.get("Bal_Num") or row.get("Bal_Name")
        matches = payments.get((str(row.get("Filer_ID")), row.get("Exp_Date"), row.get("Amount")), [])
        answers = {(name_key(candidate_name(match)), match.get("Supp_Opp_Cd")) for match in matches}
        if names_someone or len(answers) != 1:
            filled.append(row)
            continue
        copied = ("Cand_NamF", "Cand_NamL", "Office_Cd", "Dist_No", "Juris_Dscr", "Supp_Opp_Cd")
        filled.append({**row, **{column: matches[0].get(column) for column in copied}})
    return filled


# ===== Converting =====

def newest_spender_names(rows):
    """Each group's name on its newest report, so a renamed group isn't listed twice."""
    newest = {}
    for row in sorted(rows, key=lambda row: int(row.get("e_filing_id") or 0)):
        newest[spender_key(row)] = clean_text(row.get("Filer_NamL"))
    return newest


def spender_key(row):
    """A group's state ID, or its name when it has none yet."""
    filer_id = str(row.get("Filer_ID") or "")
    return filer_id if filer_id.isdigit() else name_key(row.get("Filer_NamL"))


def convert_outside_spending(late_reports, schedule_d_rows, measures):
    """Every City race or measure payment as an outside-spending row, in a stable order.

    Expects rows with amended and refiled copies already dropped (san_diego.py does that).
    """
    late_reports = fill_in_missing_targets(late_reports, schedule_d_rows)
    races = city_races(late_reports)
    spender_names = newest_spender_names(late_reports)

    spending = []
    for row in late_reports:
        amount = float(row.get("Amount") or 0)
        action = ACTIONS.get(row.get("Supp_Opp_Cd"))
        name = candidate_name(row)
        target = races.get((name_key(name), election_year(row))) if name else measure_target(row, measures)
        if amount <= 0 or not action or not target:
            continue  # nothing spent, no side given, or not a City race

        committee_id = str(row.get("Filer_ID") or "")
        has_real_id = committee_id.isdigit()
        spending.append({
            "city": CITY_NAME,
            "spender_name": spender_names[spender_key(row)],
            "source_form": "496",
            "filing_id": str(row.get("e_filing_id") or ""),
            "date": date_from_state_format(row.get("Exp_Date")),
            "amount": f"{amount:.2f}",
            "action": action,
            "target": target[0],
            "office": target[1],
            "description": " ".join(clean_text(row.get("Expn_Dscr")).replace("\\n", "; ").split()),
            "printed_cumulative": "",
            "filing_url": COMMITTEE_FILINGS_PAGE.format(committee_id=committee_id) if has_real_id else SEARCH_PAGE,
        })
    return sorted(spending, key=lambda r: (r["office"], r["target"], r["date"], r["filing_id"], r["amount"], r["description"]))


def write_spending(rows, csv_path):
    """Write the rows with the shared outside-spending columns."""
    with Path(csv_path).open("w", newline="", encoding="utf-8") as csv_file:
        writer = csv.DictWriter(csv_file, fieldnames=outside_spending.FIELDS)
        writer.writeheader()
        writer.writerows(rows)

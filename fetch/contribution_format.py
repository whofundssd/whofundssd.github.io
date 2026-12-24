"""The one shared format every city's contributions are converted into.

Each fetcher (San Diego, Solana Beach, hand-entered PDFs) turns its own
source rows into plain dictionaries with exactly these keys, so the
website only ever has to understand one shape. See data/schema.md.
"""

import csv
import json
import re
from pathlib import Path

# A value starting with a house number, like "5300 Marlborough Drive"
STREET_NUMBER_PATTERN = re.compile(r"^\s*\d+\s+\w")

# Individual donors are never named: their gifts are added up under this name
INDIVIDUAL_CONTRIBUTIONS = "Individual contributions"

# A committee ID that is a real state (FPPC) number is only digits, like "1460125".
# Committees still waiting for one are filed as "Pending" (or blank) and share that value.
REAL_COMMITTEE_ID_PATTERN = re.compile(r"^\d+$")


def committee_key(row):
    """What identifies a committee: (city, committee_id, name when the ID isn't a real number).

    Two committees both filed as "Pending" must stay separate cards, so
    without a real ID the name is part of the key. Real IDs ignore the name,
    so a committee that renames itself stays one card.
    """
    committee_id = str(row["committee_id"]).strip()
    if REAL_COMMITTEE_ID_PATTERN.match(committee_id):
        return (row["city"], committee_id, "")
    return (row["city"], committee_id, row["committee_name"])


# A candidate's gifts to their own campaign are summed under this name instead
CANDIDATES_OWN_MONEY = "Candidate's own money"

# Donors whose filing doesn't clearly say what kind of donor they are could be
# people, so they are summed under this name and never named either
DONOR_TYPE_NOT_CLEAR = "Donor type not clear (name withheld)"

# Name endings left out when matching a donor to a committee's name
NAME_SUFFIXES = {"jr", "sr", "ii", "iii", "iv"}

# ----- The columns, in the order they appear in the CSV -----
FIELDS = [
    "city",               # "San Diego", "Solana Beach", "Encinitas" or "Del Mar"
    "committee_id",       # State (FPPC) committee ID, the most reliable key
    "committee_name",     # Committee name as filed
    "committee_type",     # candidate, measure, general, primarily-formed, or blank
    "source_form",        # "460-A" (regular report) or "497" (late, 24-hour report)
    "filing_id",          # The filing's ID in the city's system
    "contributor_name",   # The group's name; people are summed as "Individual contributions"
    "contributor_type",   # person, candidate (their own money), committee, party, small-contributor-committee, other, unclear
    "contributor_city",
    "contributor_state",
    "contributor_zip",    # First 5 digits only
    "contributor_employer",
    "contributor_occupation",
    "date",               # YYYY-MM-DD
    "amount",             # Dollars, as a number
    "filing_url",         # Link a reader can follow to check the original
]

# ----- Translating the state's codes into plain words -----
CONTRIBUTOR_TYPES = {
    "IND": "person",
    "COM": "committee",
    "PTY": "party",
    "SCC": "small-contributor-committee",
    "OTH": "other",
}

COMMITTEE_TYPES = {
    "C": "candidate",
    "B": "measure",
    "G": "general",
    "P": "primarily-formed",  # formed to support or oppose one candidate or measure
}


def contributor_type_from_code(entity_code):
    """Turn a state entity code like "IND" into a plain word like "person".

    A blank or unknown code becomes "unclear", never "other": it could be a
    person, and a donor typed "other" is named on the site.
    """
    return CONTRIBUTOR_TYPES.get(str(entity_code or "").strip().upper(), "unclear")


def committee_type_from_code(committee_code):
    """Turn a state committee code like "C" into a plain word like "candidate"."""
    return COMMITTEE_TYPES.get((committee_code or "").strip().upper(), "")


def date_from_state_format(raw_date):
    """Turn "20261012" (the state's format) into "2026-10-12". Blank stays blank."""
    text = str(raw_date or "").strip()
    if len(text) != 8 or not text.isdigit():
        return ""
    return f"{text[0:4]}-{text[4:6]}-{text[6:8]}"


def five_digit_zip(raw_zip):
    """Keep only the first 5 digits of a ZIP code ("92129-1234" becomes "92129").

    A ZIP that is too short or not digits (a filer's typo) becomes blank.
    """
    first_five = str(raw_zip or "").strip()[:5]
    if len(first_five) != 5 or not first_five.isdigit():
        return ""
    return first_five


def city_without_street_address(raw_city):
    """Blank a city field that holds a street address ("5300 Main Drive").

    Some filers type their street into the city box. Street addresses must
    never be published, so such a value is dropped rather than shown.
    """
    city = clean_text(raw_city)
    if STREET_NUMBER_PATTERN.match(city):
        return ""
    return city


def clean_text(raw_value):
    """Trim spaces and turn empty or placeholder values into a blank string."""
    text = str(raw_value or "").strip()
    if text.upper() in {"N/A", "NA", "NONE", "FALSE"}:
        return ""
    return text


def person_or_group_name(first_name, last_name):
    """People are filed as last + first; groups use the last-name field alone."""
    first = clean_text(first_name)
    last = clean_text(last_name)
    return f"{first} {last}".strip()


def all_name_words(name):
    """The lower-case words of a name ("Pat Lee Jr." becomes pat, lee, jr)."""
    return re.findall(r"[a-z]+", str(name or "").lower())


def name_words(name):
    """The words of a name without initials or endings like "Jr"."""
    return [word for word in all_name_words(name) if len(word) > 1 and word not in NAME_SUFFIXES]


def is_candidates_own_money(row):
    """True when a person's gift to a candidate committee comes from the candidate.

    Filings don't mark this, so it is matched by name: the donor's first and
    last name must both appear in the committee's name ("Pat Lee" giving to
    "Pat Lee for Council 2026"). A relative who shares only the last name
    does not match, and neither does a "Jr" or "IV" that the committee's
    name doesn't have, since that is usually a parent or child.
    """
    if row["contributor_type"] != "person" or row["committee_type"] != "candidate":
        return False
    donor_words = name_words(row["contributor_name"])
    if len(donor_words) < 2:
        return False

    # A family suffix on the donor ("Jr", "IV") must also be in the committee's name
    donor_suffixes = set(all_name_words(row["contributor_name"])) & NAME_SUFFIXES
    if not donor_suffixes <= set(all_name_words(row["committee_name"])):
        return False

    # First and last name must both be in the committee's name
    committee_words = set(name_words(row["committee_name"]))
    return donor_words[0] in committee_words and donor_words[-1] in committee_words


def mark_candidates_own_money(contributions):
    """Re-type the candidate's own gifts as "candidate", so they aren't counted as other people's."""
    for row in contributions:
        if is_candidates_own_money(row):
            row["contributor_type"] = "candidate"
    return contributions


# Words that show a bracketed part names a group or an account, not a person
NOT_A_PERSON_WORDS = {
    "pac", "llc", "inc", "account", "advisory", "committee", "contributions", "unitemized",
    "member", "members", "federal", "fed", "id", "aka", "group", "association", "union",
    "fund", "party", "company", "corp", "strategies", "council", "issues", "general", "pic",
}
# A trailing "(Pat Lee)" or "(PAT J. LEE, JR.)" after a business's name
TRAILING_BRACKETS = re.compile(r"\s*\(([^()]*)\)\s*$")
PERSON_NAME_WORD = re.compile(r"^[A-Z][A-Za-z'\-]*\.?,?$")


def looks_like_person_name(text):
    """True for "Brad Termini", "SARAH KRUER JAGER" or "Robert J. Lowe, Jr.", not "BIA PAC"."""
    words = text.split()
    if not 2 <= len(words) <= 5:
        return False
    if any(word.strip(".,").lower() in NOT_A_PERSON_WORDS for word in words):
        return False
    return all(PERSON_NAME_WORD.match(word) for word in words)


def group_name_without_person(name):
    """Drop a person's name that a filing put in brackets after a business.

    San Diego filers often write a business as "Midway Rising, LLC(Brad
    Termini)", naming the person behind it. The business stays named; the
    person is left out, like every other individual. Brackets that name a
    group or account ("(BIA PAC)", "(unitemized contributions to the PAC)")
    are kept.
    """
    match = TRAILING_BRACKETS.search(name)
    if not match or not looks_like_person_name(match.group(1)):
        return name
    return name[:match.start()].strip()


def remove_people_from_group_names(contributions):
    """Apply group_name_without_person() to every group's name."""
    for row in contributions:
        if row["contributor_type"] not in SUMMED_TYPES:
            row["contributor_name"] = group_name_without_person(row["contributor_name"])
    return contributions


def mark_people_filed_as_groups(contributions):
    """Re-type a "group" row as a person when it lists an employer or occupation.

    Filers sometimes code a person as "other" (for example a retiree typed
    in with entity code OTH). Businesses and committees never have an
    employer or occupation, so a row with either one is a person and must
    be summed, not named.
    """
    for row in contributions:
        if row["contributor_type"] in SUMMED_TYPES:
            continue
        if row["contributor_employer"] or row["contributor_occupation"]:
            row["contributor_type"] = "person"
    return contributions


# People (and donors who might be people) are summed under a name that never identifies anyone
SUMMED_NAMES = {
    "person": INDIVIDUAL_CONTRIBUTIONS,
    "candidate": CANDIDATES_OWN_MONEY,
    "unclear": DONOR_TYPE_NOT_CLEAR,
}
SUMMED_TYPES = set(SUMMED_NAMES)


def lump_individual_contributions(contributions):
    """Replace each individual donor's row with sums that name no one.

    People's gifts on the same filing, from the same city, state and ZIP, are
    added into one "Individual contributions" row dated with the latest gift.
    The candidate's own gifts get their own "Candidate's own money" row, and
    donors with a missing or unknown type get a "Donor type not clear" row.
    Employer and occupation are dropped, since they can point to one person.
    Groups (businesses, committees, parties, unions) stay named, row by row.
    """
    group_rows = []
    sums = {}
    for row in contributions:
        # Groups are kept exactly as filed
        summed_name = SUMMED_NAMES.get(row["contributor_type"])
        if summed_name is None:
            group_rows.append(row)
            continue

        # Start a sum the first time this filing, place and kind of person appear
        key = (row["city"], row["committee_id"], row["source_form"], row["filing_id"], row["filing_url"],
               row["contributor_city"], row["contributor_state"], row["contributor_zip"], row["contributor_type"])
        if key not in sums:
            sums[key] = dict(row, contributor_name=summed_name,
                             contributor_employer="", contributor_occupation="", date="", amount=0.0)

        # Add this gift to its sum
        lumped = sums[key]
        lumped["amount"] = round(lumped["amount"] + float(row["amount"] or 0), 2)
        lumped["date"] = max(lumped["date"], row["date"])

    return group_rows + list(sums.values())


def write_csv(rows, csv_path):
    """Write rows to a CSV with the shared column order."""
    csv_path = Path(csv_path)
    csv_path.parent.mkdir(parents=True, exist_ok=True)
    with csv_path.open("w", newline="", encoding="utf-8") as csv_file:
        writer = csv.DictWriter(csv_file, fieldnames=FIELDS)
        writer.writeheader()
        writer.writerows(rows)


def write_about(about, json_path):
    """Write a small JSON note saying where the data came from and when."""
    json_path = Path(json_path)
    json_path.parent.mkdir(parents=True, exist_ok=True)
    json_path.write_text(json.dumps(about, indent=2) + "\n", encoding="utf-8")

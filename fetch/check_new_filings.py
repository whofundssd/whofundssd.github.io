"""Spot new campaign filings in cities that post them only as PDFs.

Del Mar and Encinitas post scanned PDFs, so their numbers are read from
the page images with AI and entered one filing at a time. This script finds every Form 460, 496 and 497 they have posted,
remembers them in data/filings-seen.csv, and writes a checklist of the ones
nobody has entered yet to filings-to-enter.md (the daily GitHub Action turns
that file into a GitHub issue).

Run it with:  python3 fetch/check_new_filings.py
When a filing's numbers are entered, change its "entered" column to "yes".
"""

import csv
import json
import re
import time
import urllib.request
from html.parser import HTMLParser
from pathlib import Path

# ----- Settings -----
USER_AGENT = "WhoFundsSD-data/0.1 (non-commercial public-interest project; https://whofundssd.github.io)"
POLITE_PAUSE_SECONDS = 2  # between requests to the same site

DEL_MAR_PAGE = "https://www.delmar.ca.us/858/Campaign-Filings"
DEL_MAR_SITE = "https://www.delmar.ca.us"

ENCINITAS_LISTING_SERVICE = "https://portal.laserfiche.com/Portal/FolderListingService.aspx/GetFolderListing2"
ENCINITAS_REPOSITORY = "r-d8c5c08d"
ENCINITAS_ACTIVE_FOLDER = 843799  # "Current City Council / Active Committees"
ENCINITAS_DOCUMENT_PAGE = "https://portal.laserfiche.com/Portal/DocView.aspx?id={entry_id}&repo=r-d8c5c08d"
LASERFICHE_FOLDER, LASERFICHE_DOCUMENT = 0, -2  # entry "type" codes in the listing

# Where a person can look when the daily check can't read a city's site
CITY_FILING_PAGES = {
    "Del Mar": DEL_MAR_PAGE,
    "Encinitas": "https://portal.laserfiche.com/Portal/Browse.aspx?id=843799&repo=r-d8c5c08d",
}

# Forms that list contributions; 410s, 501s and 700s do not
CONTRIBUTION_FORM_PATTERN = re.compile(r"\b(460|496|497)\b")

REPO_ROOT = Path(__file__).resolve().parent.parent
SEEN_FILINGS_CSV = REPO_ROOT / "data" / "filings-seen.csv"
TO_ENTER_CHECKLIST = REPO_ROOT / "filings-to-enter.md"
SEEN_COLUMNS = ["city", "committee", "filing_name", "url", "entered"]


# ===== Downloading =====

def fetch_text(url, json_body=None):
    """GET a page, or POST a JSON body, and return the response text."""
    headers = {"User-Agent": USER_AGENT}
    data = None
    if json_body is not None:
        headers["Content-Type"] = "application/json"
        data = json.dumps(json_body).encode("utf-8")
    request = urllib.request.Request(url, data=data, headers=headers)
    with urllib.request.urlopen(request, timeout=60) as response:
        return response.read().decode("utf-8", errors="replace")


# ===== Del Mar: one page of links =====

class DelMarPageReader(HTMLParser):
    """Walk Del Mar's page: each <h2> names a candidate, the links below are their filings."""

    def __init__(self):
        super().__init__()
        self.current_committee = ""
        self.inside_heading = False
        self.current_link = None  # {"url": ..., "text": ...} while inside an <a>
        self.links = []

    def handle_starttag(self, tag, attributes):
        if tag == "h2":
            self.inside_heading = True
            self.current_committee = ""
        if tag == "a":
            href = dict(attributes).get("href") or ""
            if "/DocumentCenter/View/" in href:
                self.current_link = {"url": href, "text": "", "committee": self.current_committee}

    def handle_endtag(self, tag):
        if tag == "h2":
            self.inside_heading = False
        if tag == "a" and self.current_link:
            self.links.append(self.current_link)
            self.current_link = None

    def handle_data(self, text):
        if self.inside_heading:
            self.current_committee += text
        if self.current_link:
            self.current_link["text"] += text


def del_mar_filings_from_html(page_html):
    """Pull every contribution-form PDF link, with its candidate, out of Del Mar's page."""
    reader = DelMarPageReader()
    reader.feed(page_html)

    filings = []
    for link in reader.links:
        filing_name = " ".join(link["text"].split())
        if not CONTRIBUTION_FORM_PATTERN.search(filing_name):
            continue
        url = link["url"] if link["url"].startswith("https://") else DEL_MAR_SITE + link["url"]
        committee = " ".join(link["committee"].split())
        filings.append({"city": "Del Mar", "committee": committee, "filing_name": filing_name, "url": url})
    return filings


def find_del_mar_filings():
    return del_mar_filings_from_html(fetch_text(DEL_MAR_PAGE))


# ===== Encinitas: a folder per committee in a Laserfiche portal =====

def list_laserfiche_folder(folder_id):
    """Ask the portal for one folder's entries (folders and documents)."""
    request_body = {
        "repoName": ENCINITAS_REPOSITORY, "folderId": folder_id, "getNewListing": True,
        "start": 0, "end": 500, "sortColumn": "", "sortAscending": True,
    }
    answer = json.loads(fetch_text(ENCINITAS_LISTING_SERVICE, request_body))
    return answer["data"]["results"]


def encinitas_filings_from_listing(committee_name, entries):
    """Turn one committee folder's entries into filings (contribution forms only)."""
    return [
        {
            "city": "Encinitas",
            "committee": committee_name,
            "filing_name": entry["name"],
            "url": ENCINITAS_DOCUMENT_PAGE.format(entry_id=entry["entryId"]),
        }
        for entry in entries
        if entry["type"] == LASERFICHE_DOCUMENT and CONTRIBUTION_FORM_PATTERN.search(entry["name"])
    ]


def find_encinitas_filings():
    filings = []
    for committee_folder in list_laserfiche_folder(ENCINITAS_ACTIVE_FOLDER):
        if committee_folder["type"] != LASERFICHE_FOLDER:
            continue
        time.sleep(POLITE_PAUSE_SECONDS)
        entries = list_laserfiche_folder(committee_folder["entryId"])
        filings += encinitas_filings_from_listing(committee_folder["name"], entries)
    return filings


# ===== Remembering what has been seen and entered =====

def read_seen_filings(csv_path):
    if not Path(csv_path).exists():
        return []
    with Path(csv_path).open(encoding="utf-8") as csv_file:
        return list(csv.DictReader(csv_file))


def merge_new_filings(seen_filings, found_filings):
    """Add filings not seen before (marked entered = "no"); keep the old ones as they are."""
    seen_urls = {filing["url"] for filing in seen_filings}
    new_filings = [dict(filing, entered="no") for filing in found_filings if filing["url"] not in seen_urls]
    return seen_filings + new_filings


def note_about_unchecked_cities(unchecked_cities):
    """Say which cities' sites couldn't be read, so silence is never mistaken for "nothing new"."""
    if not unchecked_cities:
        return ""
    lines = ["The daily check couldn't read these cities' filing pages, so new filings there won't be listed. Look by hand:", ""]
    lines += [f"- {city}: {CITY_FILING_PAGES[city]}" for city in unchecked_cities]
    return "\n".join(lines) + "\n"


def checklist_of_filings_to_enter(all_filings):
    """A Markdown checklist of filings whose numbers are not entered yet."""
    waiting = [filing for filing in all_filings if filing["entered"].strip().lower() != "yes"]
    if not waiting:
        return ""
    lines = ["These filings are posted but their contributions are not entered yet.", ""]
    for filing in sorted(waiting, key=lambda f: (f["city"], f["committee"], f["filing_name"])):
        lines.append(f"- [ ] {filing['city']}: {filing['committee']}, [{filing['filing_name']}]({filing['url']})")
    lines += ["", "After entering one, set its `entered` column to `yes` in `data/filings-seen.csv`."]
    return "\n".join(lines) + "\n"


# ===== Running it =====

def main():
    # Check each city on its own, so one blocked site doesn't hide the other's new filings
    found, unchecked_cities = [], []
    for city, find_filings in (("Del Mar", find_del_mar_filings), ("Encinitas", find_encinitas_filings)):
        try:
            found += find_filings()
        except Exception as error:  # a blocked, changed or unreachable site
            unchecked_cities.append(city)
            print(f"::warning::Could not check {city} for new filings ({error})")  # shows on the Action's page

    all_filings = merge_new_filings(read_seen_filings(SEEN_FILINGS_CSV), found)
    with SEEN_FILINGS_CSV.open("w", newline="", encoding="utf-8") as csv_file:
        writer = csv.DictWriter(csv_file, fieldnames=SEEN_COLUMNS)
        writer.writeheader()
        writer.writerows(all_filings)

    sections = [note_about_unchecked_cities(unchecked_cities), checklist_of_filings_to_enter(all_filings)]
    TO_ENTER_CHECKLIST.write_text("\n".join(section for section in sections if section), encoding="utf-8")
    print(f"Found {len(found)} contribution filings; {len(all_filings)} known in total")


if __name__ == "__main__":
    main()

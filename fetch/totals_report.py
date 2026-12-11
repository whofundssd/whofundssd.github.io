"""One-page report: each committee's total on the site next to the filing's printed total.

Use it when someone reports a wrong number. It writes reports/totals-report.html
(a single page, nothing loaded from other sites) and lists every committee with:

  - Site total:    what the website shows (site-data.json)
  - Data total:    what the contribution CSVs add up to
  - Printed total: the Schedule A total printed on the filing itself, from
                   data/filing-totals.csv (hand-entered Del Mar and Encinitas filings)

Statuses, worst first:
  MISMATCH          typed rows differ from a filing's printed total
  SITE OUT OF DATE  site-data.json differs from the CSVs (run fetch/build_site_data.py)
  NO PRINTED TOTAL  a hand-entered filing has no line in data/filing-totals.csv
  OK                site, data and every filing's printed total agree
  NOT CHECKABLE     Solana Beach (its export has no separate total to compare), and
                    any San Diego committee with no Form 460 summary on file

San Diego is checked against the total each Form 460 reports for itself
(summary page, line 1), saved by fetch/san_diego.py in data/reported-totals/.
That total also counts gifts under $100 that are never itemized, so the
site may be lower than it but never higher: higher is a MISMATCH.

Run it with:  python3 fetch/totals_report.py          (add --open to show it in your browser)
Exit code is 1 when anything is MISMATCH, SITE OUT OF DATE or NO PRINTED TOTAL.
"""

import datetime
import html
import json
import sys
import webbrowser
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import check_filing_totals  # noqa: E402
import contribution_format  # noqa: E402

REPO_ROOT = check_filing_totals.REPO_ROOT
SITE_DATA_FILE = REPO_ROOT / "site-data.json"
REPORT_FILE = REPO_ROOT / "reports" / "totals-report.html"
REPORTED_TOTALS_FOLDER = REPO_ROOT / "data" / "reported-totals"

# Cities whose filings are typed in from PDFs, so each one should have a printed total
HAND_ENTERED_CITIES = {"Del Mar", "Encinitas"}

# Statuses in the order they appear on the page (worst first)
STATUS_ORDER = ["MISMATCH", "SITE OUT OF DATE", "NO PRINTED TOTAL", "OK", "NOT CHECKABLE"]
PROBLEM_STATUSES = {"MISMATCH", "SITE OUT OF DATE", "NO PRINTED TOTAL"}


def same_amount(first, second):
    """True when two dollar amounts match to the cent."""
    return round(first * 100) == round(second * 100)


def read_all_contribution_rows():
    """Every row from every data/contributions/<city>.csv."""
    rows = []
    for csv_path in sorted(check_filing_totals.CONTRIBUTIONS_FOLDER.glob("*.csv")):
        rows += check_filing_totals.read_csv(csv_path)
    return rows


def read_site_totals(site_data_path):
    """The total the website shows for each committee, keyed by (city, committee_id)."""
    if not Path(site_data_path).exists():
        return {}
    site_data = json.loads(Path(site_data_path).read_text(encoding="utf-8"))
    return {contribution_format.committee_key(c): c["total"] for c in site_data["committees"]}


def read_reported_totals():
    """Each committee's reported total (summed over its Form 460s), keyed like site totals.

    Reads every data/reported-totals/<city>.csv. Returns {(city, committee_id, name): total}.
    """
    totals = defaultdict(float)
    for csv_path in sorted(REPORTED_TOTALS_FOLDER.glob("*.csv")):
        for line in check_filing_totals.read_csv(csv_path):
            totals[contribution_format.committee_key(line)] += float(line["reported_total"])
    return dict(totals)


def group_rows_by_committee(contribution_rows):
    """Split the rows into {(city, committee_id): {"name": ..., "rows": [...]}}."""
    committees = {}
    for row in contribution_rows:
        key = contribution_format.committee_key(row)
        committee = committees.setdefault(key, {"name": row["committee_name"], "rows": []})
        committee["rows"].append(row)
    return committees


def check_against_reported_total(committee_rows, reported_total):
    """San Diego: compare the itemized Form 460 rows with the total the filings report.

    Returns (status, itemized_total). Unitemized gifts (under $100) are in the
    reported total but never in the rows, so lower is fine and higher is a mismatch.
    Late-report (497) rows are left out: they are not on a Form 460 yet.
    """
    itemized_total = sum(float(row["amount"]) for row in committee_rows if row["source_form"] == "460-A")
    if reported_total is None:
        return "NOT CHECKABLE", itemized_total
    if round(itemized_total * 100) > round(reported_total * 100):
        return "MISMATCH", itemized_total
    return "OK", itemized_total


def check_one_committee(city, committee_rows, site_total, printed_by_filing, reported_total=None):
    """Compare one committee's totals and name its status.

    printed_by_filing maps filing_url to {"printed_total": ..., "note": ...}.
    reported_total is the sum of the committee's Form 460 reported totals (San Diego), or None.
    Returns a dictionary the report prints as one table row.
    """
    typed_by_filing = check_filing_totals.add_up_rows_by_filing(committee_rows)
    data_total = sum(typed_by_filing.values())

    # Compare each filing that has a printed total
    filing_lines = []
    printed_sum = 0.0
    typed_sum_of_printed_filings = 0.0
    missing_printed = 0
    for filing_url, typed_total in typed_by_filing.items():
        printed = printed_by_filing.get(filing_url)
        if printed is None:
            missing_printed += 1
            filing_lines.append({"url": filing_url, "typed": typed_total, "printed": None, "note": ""})
            continue
        printed_total = float(printed["printed_total"])
        printed_sum += printed_total
        typed_sum_of_printed_filings += typed_total
        filing_lines.append({"url": filing_url, "typed": typed_total, "printed": printed_total, "note": printed["note"]})

    has_filing_mismatch = any(
        line["printed"] is not None and not same_amount(line["typed"], line["printed"])
        for line in filing_lines
    )
    site_is_stale = site_total is None or not same_amount(site_total, data_total)

    # Pick the worst status that applies
    if has_filing_mismatch:
        status = "MISMATCH"
    elif site_is_stale:
        status = "SITE OUT OF DATE"
    elif city in HAND_ENTERED_CITIES and missing_printed:
        status = "NO PRINTED TOTAL"
    elif city in HAND_ENTERED_CITIES:
        status = "OK"
    else:
        status = "NOT CHECKABLE"

    printed_total = printed_sum if printed_sum or not missing_printed else None
    typed_of_printed = typed_sum_of_printed_filings

    # Cities with a reported total (San Diego): use it in place of printed totals,
    # unless the site is out of date, which is the worse problem to show first
    if city not in HAND_ENTERED_CITIES and reported_total is not None:
        reported_status, itemized_total = check_against_reported_total(committee_rows, reported_total)
        if status == "NOT CHECKABLE":
            status = reported_status
        printed_total, typed_of_printed = reported_total, itemized_total
        filing_lines = []  # a San Diego filing has no per-filing link or printed total here

    return {
        "status": status,
        "site_total": site_total,
        "data_total": data_total,
        "printed_total": printed_total,
        "typed_of_printed": typed_of_printed,
        "filings": filing_lines,
    }


def build_report_rows(contribution_rows, site_totals, printed_totals, reported_totals=None):
    """One result per committee, plus a list of printed totals whose filing has no rows at all."""
    printed_by_filing = {p["filing_url"]: p for p in printed_totals}
    committees = group_rows_by_committee(contribution_rows)

    results = []
    for committee_key, committee in committees.items():
        city, committee_id, _name = committee_key
        result = check_one_committee(
            city, committee["rows"], site_totals.get(committee_key), printed_by_filing,
            (reported_totals or {}).get(committee_key),
        )
        result.update({"city": city, "committee_id": committee_id, "name": committee["name"]})
        results.append(result)

    # Printed totals above $0 for filings with no typed rows (a forgotten filing).
    # A filing that prints $0 legitimately has no rows.
    urls_with_rows = {row["filing_url"] for row in contribution_rows}
    orphan_filings = [
        p for p in printed_totals
        if p["filing_url"] not in urls_with_rows and not same_amount(float(p["printed_total"]), 0.0)
    ]

    results.sort(key=lambda r: (STATUS_ORDER.index(r["status"]), r["city"], r["name"]))
    return results, orphan_filings


# ===== Writing the page =====

def money(amount):
    """Dollars for display, or a dash when there is no amount."""
    return "—" if amount is None else f"${amount:,.2f}"


def filing_detail_html(result):
    """A small list of this committee's filings, shown under any committee that needs attention."""
    items = []
    for line in result["filings"]:
        if line["printed"] is None:
            verdict = "no printed total on file"
        elif same_amount(line["typed"], line["printed"]):
            verdict = "matches"
        else:
            verdict = f"differs by {money(line['typed'] - line['printed'])}"
        note = f" <em>{html.escape(line['note'])}</em>" if line["note"] else ""
        items.append(
            f'<li><a href="{html.escape(line["url"])}">filing</a>: typed {money(line["typed"])}, '
            f'printed {money(line["printed"])} — {verdict}.{note}</li>'
        )
    return "<ul>" + "".join(items) + "</ul>"


def filing_links_html(result):
    """Links to this committee's source filings, one per distinct filing address.

    Del Mar and Encinitas link straight to the filing PDF. San Diego links to the
    committee's page on eFile-SD, and Solana Beach to the city's search page
    (its portal has no per-filing address), so those are the best sources available.
    """
    links = []
    for number, line in enumerate(result["filings"], start=1):
        label = f"filing {number}" if len(result["filings"]) > 1 else "filing"
        links.append(f'<a href="{html.escape(line["url"])}">{label}</a>')
    return ", ".join(links)


def build_report_html(results, orphan_filings, built_at):
    """The whole one-page report as an HTML string."""
    counts = defaultdict(int)
    for result in results:
        counts[result["status"]] += 1
    summary = ", ".join(f"{counts[status]} {status.lower()}" for status in STATUS_ORDER if counts[status])

    # One table row per committee; problems also get a detail list
    table_rows = []
    for result in results:
        css_class = "bad" if result["status"] in PROBLEM_STATUSES else "fine"
        difference = ""
        if result["printed_total"] is not None:
            difference = money(result["typed_of_printed"] - result["printed_total"])
        detail = filing_detail_html(result) if result["status"] in PROBLEM_STATUSES else ""
        table_rows.append(
            f'<tr class="{css_class}"><td>{html.escape(result["city"])}</td>'
            f'<td>{html.escape(result["name"])}{detail}</td>'
            f'<td>{filing_links_html(result)}</td>'
            f'<td class="n">{money(result["site_total"])}</td><td class="n">{money(result["data_total"])}</td>'
            f'<td class="n">{money(result["printed_total"])}</td><td class="n">{difference}</td>'
            f'<td><b>{result["status"]}</b></td></tr>'
        )

    orphan_html = ""
    if orphan_filings:
        items = "".join(
            f'<li>{html.escape(p["filing_url"])} prints {money(float(p["printed_total"]))} but has no rows in any contribution file.</li>'
            for p in orphan_filings
        )
        orphan_html = f'<h2 class="bad">Printed totals with no rows</h2><ul>{items}</ul>'

    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><title>Who Funds SD: totals check</title>
<style>
body {{ font: 14px/1.4 system-ui, sans-serif; margin: 1.5em; color: #222; }}
table {{ border-collapse: collapse; width: 100%; }}
th, td {{ border-bottom: 1px solid #ddd; padding: 4px 8px; text-align: left; vertical-align: top; }}
td.n {{ text-align: right; white-space: nowrap; }}
tr.bad {{ background: #fdecea; }}
h2.bad {{ color: #b00020; }}
ul {{ margin: 4px 0; font-size: 12px; }}
@media print {{ body {{ font-size: 10px; }} }}
</style></head><body>
<h1>Totals check</h1>
<p>Built {html.escape(built_at)}. {len(results)} committees: {html.escape(summary)}.</p>
<p>Printed totals are the Schedule A totals printed on hand-entered Del Mar and Encinitas filings.
For San Diego, the "printed" column is the total its Form 460s report (summary page, line 1), which
also counts gifts under $100 that are never itemized, so the typed side may be lower but never higher.
Solana Beach's export has no separate total, so only the site-versus-data check applies to it. Individual donors are lumped into one row, so totals are compared, not donors.</p>
<table>
<tr><th>City</th><th>Committee</th><th>Source filings</th><th>Site total</th><th>Data total</th><th>Printed total</th><th>Typed minus printed</th><th>Status</th></tr>
{"".join(table_rows)}
</table>
{orphan_html}
</body></html>
"""


# ===== Running it =====

def main():
    results, orphan_filings = build_report_rows(
        read_all_contribution_rows(),
        read_site_totals(SITE_DATA_FILE),
        check_filing_totals.read_csv(check_filing_totals.TOTALS_FILE),
        read_reported_totals(),
    )
    built_at = datetime.datetime.now().strftime("%Y-%m-%d %H:%M")

    # Write the page
    REPORT_FILE.parent.mkdir(exist_ok=True)
    REPORT_FILE.write_text(build_report_html(results, orphan_filings, built_at), encoding="utf-8")

    # Print a short summary
    problems = [r for r in results if r["status"] in PROBLEM_STATUSES]
    for result in problems:
        print(f"{result['status']}: {result['city']} / {result['name']}")
    for filing in orphan_filings:
        print(f"PRINTED TOTAL WITH NO ROWS: {filing['filing_url']}")
    print(f"{len(results)} committees checked, {len(problems) + len(orphan_filings)} need attention.")
    print(f"Report: {REPORT_FILE}")

    if "--open" in sys.argv:
        webbrowser.open(REPORT_FILE.as_uri())
    return 1 if problems or orphan_filings else 0


if __name__ == "__main__":
    sys.exit(main())

"""One-page report: each committee's total on the site next to the filing's printed total.

Use it when someone reports a wrong number. It writes reports/totals-report.html
(a single page, nothing loaded from other sites) and lists every committee with:

  - Site total:    what the website shows (site-data.json)
  - Data total:    what the contribution CSVs add up to
  - Printed total: the Schedule A total printed on the filing itself, from
                   data/filing-totals.csv (hand-entered Del Mar and Encinitas filings)

Under each committee is a list of its filings, including ones with no gifts and
ones left out on purpose, with the dates each covers, the total it prints, the
gifts under $100 the site leaves out, and what the site counts. Anything the
source doesn't say is shown as "not stated", never filled in.

Statuses, worst first:
  MISMATCH          entered rows differ from a filing's printed total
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

# Cities whose filings are entered from PDFs, so each one should have a printed total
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


def read_reported_filings():
    """Every San Diego Form 460's own totals, one dictionary per filing."""
    filings = []
    for csv_path in sorted(REPORTED_TOTALS_FOLDER.glob("*.csv")):
        filings += check_filing_totals.read_csv(csv_path)
    return filings


def read_reported_totals():
    """Each committee's reported total (summed over its Form 460s), keyed like site totals.

    Reads every data/reported-totals/<city>.csv. Returns {(city, committee_id, name): total}.
    """
    totals = defaultdict(float)
    for line in read_reported_filings():
        totals[contribution_format.committee_key(line)] += float(line["reported_total"])
    return dict(totals)


def amount_or_none(raw_amount):
    """A dollar amount as a number, or None when the source doesn't state one."""
    return None if raw_amount in ("", None) else float(raw_amount)


def pdf_filing_details(printed_filings, committee_rows):
    """One entry per Del Mar or Encinitas filing, read from data/filing-totals.csv."""
    counted_by_filing = check_filing_totals.add_up_rows_by_filing(committee_rows)
    return [{
        "form": filing["form"],
        "url": filing["filing_url"],
        "from_date": filing["from_date"],
        "thru_date": filing["thru_date"],
        "filing_total": amount_or_none(filing["filing_total"]),
        "small_gifts": amount_or_none(filing["small_gifts"]),
        "repeated_gifts": float(filing["repeated_gifts"] or 0),
        "on_site": counted_by_filing.get(filing["filing_url"], 0.0),
        "is_counted": filing["counted"] != "no",
        "note": filing["note"],
    } for filing in printed_filings]


def portal_filing_details(reported_filings, committee_rows):
    """One entry per San Diego or Solana Beach filing, from the city's own data.

    San Diego's Form 460 total covers money only, so goods and services
    (Schedule C) and late reports (Form 497) get lines of their own. A figure
    the city's data doesn't give stays None.
    """
    # What the site counts, per filing and form
    counted, last_dates, urls = defaultdict(float), defaultdict(str), {}
    for row in committee_rows:
        key = (row.get("filing_id", ""), row.get("source_form", ""))
        counted[key] += float(row["amount"])
        last_dates[key] = max(last_dates[key], row.get("date", ""))
        urls[key] = row["filing_url"]
    committee_url = committee_rows[0]["filing_url"]

    details = []
    # Form 460s with a total of their own, including ones that report no gifts
    for filing in reported_filings:
        details.append({
            "form": "460", "url": committee_url, "from_date": filing["from_date"], "thru_date": filing["thru_date"],
            "filing_total": float(filing["reported_total"]), "small_gifts": amount_or_none(filing.get("small_gifts")),
            "repeated_gifts": float(filing.get("repeated_gifts") or 0),
            "on_site": counted.pop((filing["filing_id"], "460-A"), 0.0), "is_counted": True,
            "note": f"Filing {filing['filing_id']}",
        })

    # Everything else the site counts
    kinds = {"460-A": "Money", "460-C": "Goods and services", "497": "Late report"}
    for (filing_id, source_form), amount in counted.items():
        details.append({
            "form": source_form.split("-")[0], "url": urls[(filing_id, source_form)], "from_date": "",
            "thru_date": last_dates[(filing_id, source_form)], "filing_total": None, "small_gifts": None,
            "repeated_gifts": 0.0,
            "on_site": amount, "is_counted": True,
            "note": f"{kinds.get(source_form, source_form)}, filing {filing_id}. Date shown is the latest gift.",
        })
    return details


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


def build_report_rows(contribution_rows, site_totals, printed_totals, reported_totals=None, reported_filings=()):
    """One result per committee, plus a list of printed totals whose filing has no rows at all."""
    printed_by_filing = {p["filing_url"]: p for p in printed_totals}
    committees = group_rows_by_committee(contribution_rows)

    # Each committee's filings, whether or not the site has rows from them
    filings_by_committee = defaultdict(list)
    for filing in printed_totals:
        filings_by_committee[(filing.get("city"), filing.get("committee_id"), "")].append(filing)
    for filing in reported_filings:
        filings_by_committee[contribution_format.committee_key(filing)].append(filing)

    results = []
    for committee_key, committee in committees.items():
        city, committee_id, _name = committee_key
        result = check_one_committee(
            city, committee["rows"], site_totals.get(committee_key), printed_by_filing,
            (reported_totals or {}).get(committee_key),
        )
        list_filings = pdf_filing_details if city in HAND_ENTERED_CITIES else portal_filing_details
        details = list_filings(filings_by_committee[committee_key], committee["rows"])
        result["filing_details"] = sorted(details, key=lambda d: (d["thru_date"], d["from_date"], d["form"]))
        result.update({"city": city, "committee_id": committee_id, "name": committee["name"]})
        results.append(result)

    # Printed totals above $0 for filings with no entered rows (a forgotten filing).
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
            f'<li><a href="{html.escape(line["url"])}">filing</a>: entered {money(line["typed"])}, '
            f'printed {money(line["printed"])} — {verdict}.{note}</li>'
        )
    return "<ul>" + "".join(items) + "</ul>"


def readable_dates(from_date, thru_date):
    """"2026-01-01" and "2026-06-30" as "Jan 1, 2026 to Jun 30, 2026", or just one date."""
    def readable(iso_date):
        day = datetime.date.fromisoformat(iso_date)
        return f"{day:%b} {day.day}, {day.year}"

    if not thru_date:
        return "not stated"
    if not from_date or from_date == thru_date:
        return readable(thru_date)
    return f"{readable(from_date)} to {readable(thru_date)}"


def unexplained_amount(filing):
    """What's left of a filing's own total after everything counted or knowingly left out (0 when it all adds up)."""
    if not filing["is_counted"] or filing["filing_total"] is None:
        return 0.0
    explained = filing["on_site"] + (filing["small_gifts"] or 0) + filing["repeated_gifts"]
    return round(filing["filing_total"] - explained, 2)


def filing_table_html(result):
    """The committee's filings with dates and amounts, so a reader can add them up and match the site."""
    def stated(amount):
        return "not stated" if amount is None else money(amount)

    table_rows = []
    for filing in result["filing_details"]:
        # A filing left out on purpose keeps its own figures but adds nothing
        on_site = money(filing["on_site"]) if filing["is_counted"] else "not counted"
        note = html.escape(filing["note"])
        if unexplained_amount(filing):
            note += f" <b>{money(unexplained_amount(filing))} of this total isn't itemized in the city's data, so it isn't counted.</b>"
        small_gifts = "none on this form" if filing["form"] == "497" else stated(filing["small_gifts"])
        table_rows.append(
            f'<tr class="{"" if filing["is_counted"] else "left-out"}">'
            f'<td><a href="{html.escape(filing["url"])}">{readable_dates(filing["from_date"], filing["thru_date"])}</a></td>'
            f'<td>Form {html.escape(filing["form"])}</td><td class="n">{stated(filing["filing_total"])}</td>'
            f'<td class="n">{small_gifts}</td><td class="n">{money(filing["repeated_gifts"])}</td>'
            f'<td class="n">{on_site}</td><td>{note}</td></tr>'
        )

    # Small gifts are summed only over filings that state them
    counted = [filing for filing in result["filing_details"] if filing["is_counted"]]
    small_total = sum(filing["small_gifts"] or 0 for filing in counted)
    on_site_total = sum(filing["on_site"] for filing in counted)
    count = len(result["filing_details"])
    return (
        f'<details><summary>{count} filing{"" if count == 1 else "s"}: dates and amounts</summary><table class="filings">'
        "<tr><th>Dates covered</th><th>Form</th><th>Filing's total</th><th>Gifts under $100, left out</th><th>Repeated gifts, left out</th>"
        "<th>Counted on the site</th><th>Note</th></tr>"
        + "".join(table_rows)
        + f'<tr class="sum"><td>Total</td><td></td><td></td><td class="n">{money(small_total)}</td>'
        f'<td class="n">{money(sum(filing["repeated_gifts"] for filing in counted))}</td>'
        f'<td class="n">{money(on_site_total)}</td><td></td></tr></table></details>'
    )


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
            f'<td>{html.escape(result["name"])}{detail}{filing_table_html(result)}</td>'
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
summary {{ cursor: pointer; color: #1f6f68; }}
table.filings {{ width: auto; margin: 6px 0 10px; font-size: 13px; background: #f7f7f5; }}
table.filings td:first-child {{ white-space: nowrap; }}
tr.left-out {{ color: #777; }}
tr.sum td {{ font-weight: bold; }}
@media print {{ body {{ font-size: 10px; }} }}
</style></head><body>
<h1>Totals check</h1>
<p>Built {html.escape(built_at)}. {len(results)} committees: {html.escape(summary)}.</p>
<p>Printed totals are the Schedule A totals printed on hand-entered Del Mar and Encinitas filings.
For San Diego, the "printed" column is the total its Form 460s report (summary page, line 1), which
also counts gifts under $100 that are never itemized, so the entered side may be lower but never higher.
Solana Beach's export has no separate total, so only the site-versus-data check applies to it. Individual donors are lumped into one row, so totals are compared, not donors.</p>
<p><b>To check a committee by hand,</b> open its list of filings. On each Form 460's summary page, use Column A (this period), line 1 plus line 4.
Don't use Column B, the year so far, because it repeats earlier filings. "Filing's total" is that Column A figure (for San Diego, line 1 only: goods and services are listed separately).
Loans aren't counted. The site also leaves out gifts under $100, which a filing reports only as one sum, and repeated gifts: ones a filing lists twice, or that a newer filing covering the same dates lists again (they count once, there). "Not stated" means the city's data doesn't give the figure.</p>
<table>
<tr><th>City</th><th>Committee and its filings</th><th>Site total</th><th>Data total</th><th>Printed total</th><th>Entered minus printed</th><th>Status</th></tr>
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
        read_reported_filings(),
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

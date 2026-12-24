"""Tests for the fetchers. Run with:  python3 tests/run_tests.py

No installs needed: the tests feed small hand-made rows straight into the
conversion code, without downloading or opening any Excel file.
"""

import sys
from pathlib import Path

# Let the tests import the fetchers from the fetch/ folder
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "fetch"))

import contribution_format  # noqa: E402
import san_diego  # noqa: E402
import build_site_data  # noqa: E402
import check_new_filings  # noqa: E402
import check_filing_totals  # noqa: E402
import totals_report  # noqa: E402
import solana_beach  # noqa: E402
import outside_spending  # noqa: E402
import san_diego_outside_spending  # noqa: E402

failures = []


def check(description, actual, expected):
    """Record a failure when actual differs from expected."""
    if actual != expected:
        failures.append(f"{description}\n    expected: {expected!r}\n    actual:   {actual!r}")


# ===== Sample rows, shaped like eFile-SD's Excel sheets =====

def regular_row(**changes):
    """A Form 460 Schedule A row; pass keyword arguments to change fields."""
    row = {
        "Filer_ID": "1460125", "Filer_NamL": "Pat Lee for Council 2026",
        "e_filing_id": "300072408", "orig_e_filing_id": "300072408",
        "Cmtte_Type": "C", "From_Date": "20260920", "Thru_Date": "20261017",
        "Entity_Cd": "IND", "Ctrib_NamF": "Amit", "Ctrib_NamL": "Agarwal",
        "Ctrib_City": "San Diego", "Ctrib_ST": "CA", "Ctrib_ZIP4": "92129-1234",
        "Ctrib_Emp": "SmallBoard.com", "Ctrib_Occ": "CEO",
        "Rcpt_Date": "20261012", "Amount": "500.00",
    }
    row.update(changes)
    return row


def late_row(**changes):
    """A Form 497 row (a contribution received, unless Form_Type says otherwise)."""
    row = {
        "Filer_ID": "1460125", "Filer_NamL": "Pat Lee for Council 2026",
        "e_filing_id": "300072500", "orig_e_filing_id": "300072500",
        "Form_Type": "F497P1", "Entity_Cd": "COM",
        "Enty_NamF": None, "Enty_NamL": "Builders PAC",
        "Enty_City": "Encinitas", "Enty_ST": "CA", "Enty_ZIP4": "92024",
        "Ctrib_Emp": "N/A", "Ctrib_Occ": None,
        "Ctrib_Date": "20261025", "Amount": "2000.00",
    }
    row.update(changes)
    return row


def one_year(regular=(), late=(), summary=(), in_kind=()):
    return {"regular": list(regular), "in_kind": list(in_kind), "late": list(late), "summary": list(summary)}


# ===== Shared format helpers =====

check("state dates become YYYY-MM-DD",
      contribution_format.date_from_state_format("20261012"), "2026-10-12")
check("a blank date stays blank", contribution_format.date_from_state_format(None), "")
check("ZIP+4 is cut to 5 digits", contribution_format.five_digit_zip("92129-1234"), "92129")
check("a 4-digit ZIP typo becomes blank", contribution_format.five_digit_zip("9210"), "")
check("a street typed as a city is dropped",
      contribution_format.city_without_street_address("5300 Marlborough Drive"), "")
check("a real city is kept", contribution_format.city_without_street_address(" Del Mar "), "Del Mar")
check("N/A is treated as blank", contribution_format.clean_text(" N/A "), "")
check("people are named first then last",
      contribution_format.person_or_group_name("Amit", "Agarwal"), "Amit Agarwal")
check("groups keep their full name",
      contribution_format.person_or_group_name(None, "Builders PAC"), "Builders PAC")
check("IND means a person", contribution_format.contributor_type_from_code("IND"), "person")
for unclear_code in ("XYZ", "", None, " "):
    check(f"donor code {unclear_code!r} is unclear, not a group that gets named",
          contribution_format.contributor_type_from_code(unclear_code), "unclear")

# ===== Individual donors are summed, never named =====

def person_row(**changes):
    """A shared-format row for one person's gift."""
    row = {"city": "Encinitas", "committee_id": "1", "committee_name": "Pat Lee for Council",
           "committee_type": "candidate", "source_form": "460-A", "filing_id": "f1",
           "contributor_name": "Jo Park", "contributor_type": "person",
           "contributor_city": "Encinitas", "contributor_state": "CA", "contributor_zip": "92024",
           "contributor_employer": "Self", "contributor_occupation": "Dentist",
           "date": "2026-10-01", "amount": 100.0, "filing_url": "https://example.gov/f1"}
    row.update(changes)
    return row


lumped = contribution_format.lump_individual_contributions([
    person_row(amount=100.0, date="2026-10-01"),
    person_row(contributor_name="Ann Lee", amount=50.5, date="2026-10-09"),
    person_row(contributor_zip="92075", contributor_city="Solana Beach", amount=25.0),
    person_row(filing_id="f2", amount=10.0),
    person_row(contributor_name="Builders PAC", contributor_type="committee", amount=500.0),
])
people = [row for row in lumped if row["contributor_type"] == "person"]
check("people are summed per filing and place", sorted(row["amount"] for row in people), [10.0, 25.0, 150.5])
check("no person is named", {row["contributor_name"] for row in people}, {"Individual contributions"})
check("employer and occupation are dropped",
      {(row["contributor_employer"], row["contributor_occupation"]) for row in people}, {("", "")})
check("a sum is dated with its latest gift",
      [row["date"] for row in people if row["amount"] == 150.5], ["2026-10-09"])
check("groups stay named", [row["contributor_name"] for row in lumped if row["contributor_type"] != "person"],
      ["Builders PAC"])
check("the total is unchanged", round(sum(row["amount"] for row in lumped), 2), 685.5)

# ===== The candidate's own money is told apart from other people's =====

own = contribution_format.is_candidates_own_money
check("the candidate giving to their own committee matches",
      own(person_row(contributor_name="Pat Lee", committee_name="Pat Lee for Council")), True)
check("a middle name or initial doesn't stop a match",
      own(person_row(contributor_name="Pat Q. Lee", committee_name="Pat Lee for Council")), True)
check("case doesn't matter", own(person_row(contributor_name="PAT LEE", committee_name="Pat Lee for Council")), True)
check("a relative with only the same last name doesn't match",
      own(person_row(contributor_name="Sam Lee", committee_name="Pat Lee for Council")), False)
check("a Jr or IV the committee name lacks doesn't match (often a parent or child)",
      own(person_row(contributor_name="Pat Lee IV", committee_name="Pat Lee for Council")), False)
check("a suffix the committee name has does match",
      own(person_row(contributor_name="Pat Lee III", committee_name="Friends of Pat Lee III")), True)
check("a one-word name never matches", own(person_row(contributor_name="Lee", committee_name="Pat Lee for Council")), False)
check("only candidate committees count",
      own(person_row(contributor_name="Pat Lee", committee_name="Pat Lee for Council", committee_type="general")), False)
check("groups never count",
      own(person_row(contributor_name="Pat Lee", committee_name="Pat Lee for Council", contributor_type="other")), False)

lumped = contribution_format.lump_individual_contributions(contribution_format.mark_candidates_own_money([
    person_row(contributor_name="Pat Lee", amount=1000.0),
    person_row(contributor_name="Pat Lee", amount=500.0),
    person_row(contributor_name="Jo Park", amount=100.0),
]))
check("the candidate's own gifts get their own summed row",
      sorted((row["contributor_name"], row["contributor_type"], row["amount"]) for row in lumped),
      [("Candidate's own money", "candidate", 1500.0), ("Individual contributions", "person", 100.0)])

# ===== A donor with no clear type is never named =====

result = san_diego.build_contributions([one_year(
    regular=[regular_row(Entity_Cd=None), regular_row(Entity_Cd="XYZ", Tran_ID="unclear-2")],
    in_kind=[regular_row(Entity_Cd="", Tran_ID="unclear-3")],
)])
check("donors with a blank or unknown code are summed without a name, on Schedules A and C",
      sorted((row["contributor_name"], row["contributor_type"], row["source_form"], row["amount"]) for row in result),
      [("Donor type not clear (name withheld)", "unclear", "460-A", 1000.0),
       ("Donor type not clear (name withheld)", "unclear", "460-C", 500.0)])
check("their name, employer and occupation appear nowhere",
      any(word in str(result) for word in ("Agarwal", "Amit")) or any(
          row["contributor_employer"] or row["contributor_occupation"] for row in result), False)

# ===== San Diego: a regular contribution is converted fully =====

result = san_diego.build_contributions([one_year(regular=[regular_row()])])
check("one regular row gives one contribution", len(result), 1)
check("regular row in shared format, with the person summed and unnamed", result[0], {
    "city": "San Diego", "committee_id": "1460125",
    "committee_name": "Pat Lee for Council 2026", "committee_type": "candidate",
    "source_form": "460-A", "filing_id": "300072408",
    "contributor_name": "Individual contributions", "contributor_type": "person",
    "contributor_city": "San Diego", "contributor_state": "CA", "contributor_zip": "92129",
    "contributor_employer": "", "contributor_occupation": "",
    "date": "2026-10-12", "amount": 500.0,
    "filing_url": "https://efile.sandiego.gov/public/search/campaign?state_id=1460125",
})

# ===== San Diego: amendments replace the original =====

original = regular_row(e_filing_id="100", orig_e_filing_id="100", Amount="500.00")
amended = regular_row(e_filing_id="105", orig_e_filing_id="100", Amount="450.00")
result = san_diego.build_contributions([one_year(regular=[original]), one_year(regular=[amended])])
check("only the amended version is kept", [c["amount"] for c in result], [450.0])

# ===== San Diego: a transaction on two overlapping filings counts once =====

business = dict(Entity_Cd="OTH", Ctrib_NamF="", Ctrib_NamL="Acme Paving", Ctrib_Emp="", Ctrib_Occ="")
first_filing = regular_row(e_filing_id="200", orig_e_filing_id="200", Tran_ID="abc", Amount="200.00", **business)
second_filing = regular_row(e_filing_id="210", orig_e_filing_id="210", Tran_ID="abc", Amount="200.00", **business)
other_gift = regular_row(e_filing_id="210", orig_e_filing_id="210", Tran_ID="xyz", Amount="75.00", **business)
result = san_diego.build_contributions([one_year(regular=[first_filing, second_filing, other_gift])])
check("a refiled transaction counts once", sorted(c["amount"] for c in result), [75.0, 200.0])
check("the newest filing's copy is kept",
      [c["filing_id"] for c in result if c["amount"] == 200.0], ["210"])

# ===== San Diego: 497 late contributions are not counted twice =====

# Dated after the latest 460 (ends Oct 17): kept, with the type taken from the 460
result = san_diego.build_contributions([one_year(regular=[regular_row()], late=[late_row()])])
check("a 497 after the last 460 is kept", len(result), 2)
late_result = [c for c in result if c["source_form"] == "497"][0]
check("the 497 committee type comes from its 460", late_result["committee_type"], "candidate")
check("a 497 group contributor is named", late_result["contributor_name"], "Builders PAC")
check("N/A employer becomes blank", late_result["contributor_employer"], "")

# Dated on or before the latest 460's end: already on that 460, so dropped
result = san_diego.build_contributions(
    [one_year(regular=[regular_row()], late=[late_row(Ctrib_Date="20261015")])])
check("a 497 already covered by a 460 is dropped", len(result), 1)

# A 460 with no Schedule A rows still covers the 497 (found on the summary sheet)
summary = {"Filer_ID": "1460125", "e_filing_id": "9", "orig_e_filing_id": "9",
           "From_Date": "20261018", "Thru_Date": "20261031", "Cmtte_Type": "C"}
result = san_diego.build_contributions([one_year(late=[late_row()], summary=[summary])])
check("the summary sheet's end date also covers a 497", len(result), 0)

# 497 Part 2 rows are money the committee gave away, not received
result = san_diego.build_contributions([one_year(late=[late_row(Form_Type="F497P2")])])
check("497 contributions made are ignored", len(result), 0)

# ===== Website summary =====

def shared_row(**changes):
    """A row already in the shared format, as read back from a city CSV."""
    row = {"city": "Encinitas", "committee_id": "1", "committee_name": "Pat Lee for Council",
           "committee_type": "candidate", "filing_url": "https://example.gov/1",
           "contributor_name": "Builders Inc", "contributor_type": "other", "contributor_city": "Encinitas",
           "contributor_state": "CA", "contributor_employer": "", "contributor_occupation": "",
           "date": "2026-10-12", "amount": "100"}
    row.update(changes)
    return row


check("same city counts as this city", build_site_data.money_origin(shared_row()), "this_city")
check("city names match regardless of case",
      build_site_data.money_origin(shared_row(contributor_city="ENCINITAS")), "this_city")
check("another CA city is elsewhere in CA",
      build_site_data.money_origin(shared_row(contributor_city="Carlsbad")), "elsewhere_in_ca")
check("another state is out of state",
      build_site_data.money_origin(shared_row(contributor_city="Reno", contributor_state="NV")), "out_of_state")
check("no city or state is unknown",
      build_site_data.money_origin(shared_row(contributor_city="", contributor_state="")), "unknown")

summaries = build_site_data.summarize_committees([
    shared_row(amount="100", date="2026-10-12"),
    shared_row(amount="250", date="2026-03-01", contributor_city="Reno", contributor_state="NV"),
    shared_row(amount="50", date="", contributor_name="Individual contributions", contributor_type="person"),
])
committee = summaries[0]
check("one committee summary", len(summaries), 1)
check("each distinct filing is listed once", build_site_data.summarize_committees([
    shared_row(filing_url="https://example.gov/b"), shared_row(filing_url="https://example.gov/a"),
    shared_row(filing_url="https://example.gov/b"),
])[0]["filing_urls"], ["https://example.gov/a", "https://example.gov/b"])
check("total adds every contribution", committee["total"], 400.0)
check("first and last dates ignore blanks", (committee["first_date"], committee["last_date"]),
      ("2026-03-01", "2026-10-12"))
check("origins add up by place", committee["origins"],
      {"this_city": 150.0, "elsewhere_in_ca": 0.0, "out_of_state": 250.0, "unknown": 0.0})
check("top donors are combined and sorted", committee["top_donors"],
      [{"name": "Builders Inc", "amount": 350.0}, {"name": "Individual contributions", "amount": 50.0}])

grouped = build_site_data.summarize_committees([
    shared_row(amount="100", contributor_type="person"),
    shared_row(amount="40", contributor_type="candidate"),
    shared_row(amount="30", contributor_type="committee"),
    shared_row(amount="20", contributor_type="party"),
    shared_row(amount="10", contributor_type="small-contributor-committee"),
    shared_row(amount="5", contributor_type="other"),
    shared_row(amount="300", contributor_type="person", source_form="460-C"),
])[0]
check("donor groups follow who wrote the check", grouped["donor_groups"],
      {"individuals": 400.0, "committees": 60.0, "businesses": 5.0, "candidate": 40.0, "unclear": 0.0})
check("donor groups add up to the total", sum(grouped["donor_groups"].values()), grouped["total"])
check("in-kind gifts are kept apart, by group", grouped["in_kind"], {"individuals": 300.0})
check("a missing donor type is its own group, not a business",
      build_site_data.donor_group(shared_row(contributor_type="")), "unclear")
check("a donor with a missing type is never shown by name",
      build_site_data.donor_name(shared_row(contributor_type="", contributor_name="Pat Lee")),
      "Donor type not clear (name withheld)")
check("a person row is never shown by name, even if a name slipped in",
      build_site_data.donor_name(shared_row(contributor_name="Jo Park", contributor_type="person")),
      "Individual contributions")

# ===== Website summary: measures linked to committees =====

measure_rows = [{"measure_key": "sd-2022-D", "city": "San Diego", "election_date": "2022-11-08", "letter": "D",
                 "official_title": "Project labor agreements", "summary": "Allows project labor agreements.",
                 "result": "Passed, 57.8% yes", "source_url": "https://www.sandiego.gov/x.pdf"}]
link_rows = [{"city": "San Diego", "committee_id": "9", "measure_key": "sd-2022-D", "position": "opposes"},
             {"city": "San Diego", "committee_id": "9", "measure_key": "no-such-measure", "position": "supports"}]
linked = build_site_data.measures_by_committee(measure_rows, link_rows)
check("a committee gets its measure's letter, position and source",
      [(m["letter"], m["position"], m["source_url"]) for m in linked[("San Diego", "9")]],
      [("D", "opposes", "https://www.sandiego.gov/x.pdf")])
committees = build_site_data.attach_measures(
    [{"city": "San Diego", "committee_id": "9"}, {"city": "San Diego", "committee_id": "10"}], linked)
check("committees without a measure get an empty list", committees[1]["measures"], [])

# The real measure files must fit together
real_measures = build_site_data.read_csv(build_site_data.MEASURES_FILE)
real_links = build_site_data.read_csv(build_site_data.COMMITTEE_MEASURES_FILE)
known_keys = {row["measure_key"] for row in real_measures}
check("every committee link names a known measure",
      [link["measure_key"] for link in real_links if link["measure_key"] not in known_keys], [])
check("every position is supports or opposes",
      [link["position"] for link in real_links if link["position"] not in ("supports", "opposes")], [])
check("every measure links an official https source",
      [row["measure_key"] for row in real_measures if not row["source_url"].startswith("https://")], [])

# ===== New-filing checker: Del Mar page =====

DEL_MAR_SAMPLE = (
    '<h2 class="subhead1">Terry Gaasterland&nbsp;</h2><ul>'
    '<li><a href="https://www.delmar.ca.us/DocumentCenter/View/8213/T-Gaasterland-Form-501-redacted">Form 501&nbsp;</a></li>'
    '<li><a href="/DocumentCenter/View/8283/T-Gaasterland-Form-460-Redacted">Form 460 September Filing</a></li></ul>'
    '<h2 class="subhead1">Steve Quirk</h2><ul>'
    '<li><a href="/DocumentCenter/View/9001/S-Quirk-Form-497">Form 497 <b>Late</b> Report</a></li></ul>'
    '<a href="/858/Other-Page">Form 460 guide</a>'
)
found = check_new_filings.del_mar_filings_from_html(DEL_MAR_SAMPLE)
check("Del Mar: only 460/496/497 document links are kept", found, [
    {"city": "Del Mar", "committee": "Terry Gaasterland", "filing_name": "Form 460 September Filing",
     "url": "https://www.delmar.ca.us/DocumentCenter/View/8283/T-Gaasterland-Form-460-Redacted"},
    {"city": "Del Mar", "committee": "Steve Quirk", "filing_name": "Form 497 Late Report",
     "url": "https://www.delmar.ca.us/DocumentCenter/View/9001/S-Quirk-Form-497"},
])

# ===== New-filing checker: Encinitas folder listing =====

entries = [
    {"name": "Form 410 - Initial - Ehlers", "entryId": 1, "type": -2},
    {"name": "Form 460 09-20-2026 to 10-17-2026 Ehlers", "entryId": 2, "type": -2},
    {"name": "Old 460s", "entryId": 3, "type": 0},
]
check("Encinitas: only contribution-form documents are kept",
      check_new_filings.encinitas_filings_from_listing("Ehlers, Bruce - Mayor", entries),
      [{"city": "Encinitas", "committee": "Ehlers, Bruce - Mayor",
        "filing_name": "Form 460 09-20-2026 to 10-17-2026 Ehlers",
        "url": "https://portal.laserfiche.com/Portal/DocView.aspx?id=2&repo=r-d8c5c08d"}])

# ===== New-filing checker: remembering and listing =====

seen = [{"city": "Del Mar", "committee": "A", "filing_name": "Form 460", "url": "u1", "entered": "yes"}]
found = [{"city": "Del Mar", "committee": "A", "filing_name": "Form 460", "url": "u1"},
         {"city": "Del Mar", "committee": "B", "filing_name": "Form 497", "url": "u2"}]
merged = check_new_filings.merge_new_filings(seen, found)
check("known filings keep their entered mark", merged[0]["entered"], "yes")
check("new filings start as not entered", [f["url"] for f in merged if f["entered"] == "no"], ["u2"])
checklist = check_new_filings.checklist_of_filings_to_enter(merged)
check("checklist lists only filings not entered", ("u2" in checklist, "u1" in checklist), (True, False))
check("nothing to enter gives an empty checklist",
      check_new_filings.checklist_of_filings_to_enter(seen), "")

# ===== People filed under a group code =====
miscoded = [shared_row(contributor_type="other", contributor_name="Jo Park", contributor_occupation="Retired"),
            shared_row(contributor_type="other", contributor_name="Acme Paving")]
contribution_format.mark_people_filed_as_groups(miscoded)
check("a 'group' with an occupation is re-typed as a person, a business is not",
      [row["contributor_type"] for row in miscoded], ["person", "other"])

# ===== A person's name in brackets after a business =====
check("a person in brackets is dropped", contribution_format.group_name_without_person("Midway Rising, LLC(Brad Termini)"),
      "Midway Rising, LLC")
check("an all-caps person with a suffix is dropped",
      contribution_format.group_name_without_person("Hotel Co (Robert J. Lowe, Jr.)"), "Hotel Co")
for kept_name in ["Building Industry Association PAC (BIA PAC)", "California Community Foundation (CCF)",
                  "Juniper Group, Inc. (Juniper Strategic Advisory)", "Encore Capital Group PAC (Federal committee)",
                  "Police Officers Association Inc. (unitemized contributions to the PAC)", "Acme Paving"]:
    check(f"a group's own brackets are kept: {kept_name}", contribution_format.group_name_without_person(kept_name),
          kept_name)
named_rows = [shared_row(contributor_name="Acme, LLC(Pat Lee)"),
              shared_row(contributor_type="person", contributor_name="Individual contributions")]
contribution_format.remove_people_from_group_names(named_rows)
check("only group names are changed", [row["contributor_name"] for row in named_rows],
      ["Acme, LLC", "Individual contributions"])

# ===== Contribution file checker =====

import check_contribution_files  # noqa: E402

good_row = shared_row(committee_name="A", contributor_zip="92014", filing_url="https://example.gov/1")
check("a good row has no problems", check_contribution_files.problems_in_row(good_row), [])
bad_row = dict(good_row, date="10/12/2026", amount="$250", contributor_zip="92014-1234",
               contributor_city="12 Camino Del Mar", filing_url="")
check("a bad row lists each problem", len(check_contribution_files.problems_in_row(bad_row)), 5)
named_person = dict(good_row, contributor_type="person", contributor_name="Jo Park")
check("a named person is rejected", len(check_contribution_files.problems_in_row(named_person)), 1)
person_with_job = dict(good_row, contributor_type="person", contributor_name="Individual contributions",
                       contributor_occupation="Dentist")
check("a summed person row with an occupation is rejected",
      len(check_contribution_files.problems_in_row(person_with_job)), 1)
summed_people = dict(good_row, contributor_type="person", contributor_name="Individual contributions")
check("a summed person row passes", check_contribution_files.problems_in_row(summed_people), [])
candidate_money = dict(good_row, contributor_type="candidate", contributor_name="Candidate's own money")
unclear_donor = dict(summed_people, contributor_name="Donor type not clear (name withheld)", contributor_type="unclear")
check("a summed unclear-type row passes", check_contribution_files.problems_in_row(unclear_donor), [])
check("a named donor of unclear type is rejected",
      len(check_contribution_files.problems_in_row(dict(unclear_donor, contributor_name="Pat Lee"))), 1)
check("a candidate's own money row passes", check_contribution_files.problems_in_row(candidate_money), [])
check("a candidate's own money row can't carry a name",
      len(check_contribution_files.problems_in_row(dict(candidate_money, contributor_name="Pat Lee"))), 1)
retiree_as_group = dict(good_row, contributor_type="other", contributor_name="Jo Park",
                        contributor_occupation="Retired")
check("a group row with an occupation is rejected",
      len(check_contribution_files.problems_in_row(retiree_as_group)), 1)
check("a group name with a person in brackets is rejected",
      len(check_contribution_files.problems_in_row(dict(good_row, contributor_name="Acme, LLC(Pat Lee)"))), 1)
check("an unknown donor type is rejected",
      len(check_contribution_files.problems_in_row(dict(good_row, contributor_type="business"))), 1)

# Every real data file must pass too
for real_file in sorted(check_contribution_files.CONTRIBUTIONS_FOLDER.glob("*.csv")):
    check(f"{real_file.name} passes the checks", check_contribution_files.problems_in_file(real_file), [])

# ===== Filing totals: typed rows must add up to the printed total =====

typed_rows = [
    {"filing_url": "u1", "amount": "100.10"},
    {"filing_url": "u1", "amount": "200.20"},
    {"filing_url": "u2", "amount": "50"},
]
check("rows that add up give no problems",
      check_filing_totals.total_mismatches(typed_rows, [{"filing_url": "u1", "printed_total": "300.30"}]), [])
check("a wrong total is flagged",
      len(check_filing_totals.total_mismatches(typed_rows, [{"filing_url": "u2", "printed_total": "60"}])), 1)
check("a filing with no typed rows is flagged",
      len(check_filing_totals.total_mismatches(typed_rows, [{"filing_url": "u3", "printed_total": "10"}])), 1)

# Each filing's own total must be fully explained: counted + under $100 + listed twice
def totals_line(**changes):
    line = {"filing_url": "u1", "city": "Del Mar", "committee_id": "1", "form": "460", "from_date": "2026-01-01",
            "thru_date": "2026-06-30", "filing_total": "325.30", "small_gifts": "25.00", "repeated_gifts": "0.00",
            "printed_total": "300.30", "counted": "yes", "note": ""}
    line.update(changes)
    return line

check("a filing explained by its small gifts has no gap", check_filing_totals.filing_total_gaps([totals_line()]), [])
check("year-to-date used by mistake leaves a gap",
      len(check_filing_totals.filing_total_gaps([totals_line(filing_total="8325.30")])), 1)
check("a filing left out on purpose isn't checked against rows",
      check_filing_totals.total_mismatches([], [totals_line(counted="no")]), [])
real_totals = check_filing_totals.read_csv(check_filing_totals.TOTALS_FILE)
check("every real filing's own total is explained", check_filing_totals.filing_total_gaps(real_totals), [])
check("filing-totals.csv has the documented columns", list(real_totals[0]), check_filing_totals.TOTALS_FIELDS)
accounted_for = {line["filing_url"] for line in real_totals} | {
    row["filing_url"] for row in check_filing_totals.read_csv(check_filing_totals.REPO_ROOT / "data" / "independent-expenditures.csv")}
check("every filing marked entered is in filing-totals.csv or outside spending", [
    row["url"] for row in check_filing_totals.read_csv(check_filing_totals.REPO_ROOT / "data" / "filings-seen.csv")
    if row["entered"] == "yes" and row["url"] not in accounted_for], [])

# Every real filing with a printed total must add up
real_rows = []
for real_file in sorted(check_contribution_files.CONTRIBUTIONS_FOLDER.glob("*.csv")):
    real_rows += check_filing_totals.read_csv(real_file)
check("every real filing adds up to its printed total",
      check_filing_totals.total_mismatches(real_rows, check_filing_totals.read_csv(check_filing_totals.TOTALS_FILE)), [])

# ===== Totals report: site vs data vs printed =====

def report_row(city, committee_id, filing_url, amount):
    return {"city": city, "committee_id": committee_id, "committee_name": "C" + committee_id,
            "filing_url": filing_url, "amount": amount}

report_rows = [
    report_row("Del Mar", "1", "f1", "100"), report_row("Del Mar", "2", "f2", "50"),
    report_row("Del Mar", "3", "f3", "70"), report_row("San Diego", "4", "f4", "5"),
    report_row("Del Mar", "5", "f5", "10"),
]
report_site = {("Del Mar", "1", ""): 100.0, ("Del Mar", "2", ""): 50.0, ("Del Mar", "3", ""): 70.0,
               ("San Diego", "4", ""): 5.0, ("Del Mar", "5", ""): 99.0}
report_printed = [
    {"filing_url": "f1", "printed_total": "100", "note": ""},
    {"filing_url": "f2", "printed_total": "60", "note": ""},
    {"filing_url": "f5", "printed_total": "10", "note": ""},
    {"filing_url": "f6", "printed_total": "0", "note": ""},
    {"filing_url": "f7", "printed_total": "25", "note": ""},
]
report_results, report_orphans = totals_report.build_report_rows(report_rows, report_site, report_printed)
report_status = {r["committee_id"]: r["status"] for r in report_results}
check("matching totals are OK", report_status["1"], "OK")
check("a printed-total difference is a mismatch", report_status["2"], "MISMATCH")
check("a hand-entered filing without a printed total is flagged", report_status["3"], "NO PRINTED TOTAL")
check("San Diego cannot be checked against a printed total", report_status["4"], "NOT CHECKABLE")
check("a stale site total is flagged", report_status["5"], "SITE OUT OF DATE")
check("worst status sorts first", report_results[0]["status"], "MISMATCH")
check("only a nonzero printed total with no rows is an orphan", [o["filing_url"] for o in report_orphans], ["f7"])
filing_page = totals_report.build_report_html(*totals_report.build_report_rows(
    [report_row("Del Mar", "1", "u1", "300.30")], {("Del Mar", "1", ""): 300.30},
    [totals_line(), totals_line(filing_url="u2", from_date="2026-07-01", thru_date="2026-09-19", filing_total="0",
                                small_gifts="0", printed_total="0"),
     totals_line(filing_url="u3", counted="no", small_gifts="", note="Replaced by its amendment")]), "now")
check("each filing links to its source with its dates", '<a href="u1">Jan 1, 2026 to Jun 30, 2026</a>' in filing_page, True)
check("a filing's total and small gifts are shown", "$325.30" in filing_page and "$25.00" in filing_page, True)
check("a filing with no gifts is listed", '<a href="u2">Jul 1, 2026 to Sep 19, 2026</a>' in filing_page, True)
check("a filing left out on purpose says so", "not counted" in filing_page and "Replaced by its amendment" in filing_page, True)
check("a figure the source doesn't give is never filled in", "not stated" in filing_page, True)
check("the report page builds", "MISMATCH" in totals_report.build_report_html(report_results, report_orphans, "now"), True)

# ===== San Diego: each Form 460's own reported total =====

def summary_row(**changes):
    """A Form 460 summary-page row (line 1 is monetary contributions)."""
    row = {"Filer_ID": "1460125", "Filer_NamL": "Pat Lee for Council 2026", "e_filing_id": "300000002",
           "orig_e_filing_id": "300000001", "Form_Type": "F460", "Line_Item": "1",
           "From_Date": "20260101", "Thru_Date": "20260418", "Amount_A": "9920.00"}
    row.update(changes)
    return row

reported_lines = san_diego.build_reported_totals([
    summary_row(),
    summary_row(e_filing_id="300000001", Amount_A="1.00"),               # an older version: dropped
    summary_row(Line_Item="2", Amount_A="5.00"),                         # not line 1: ignored
    summary_row(Form_Type="F497P1", e_filing_id="300000009", orig_e_filing_id="300000009"),  # not a 460: ignored
])
check("only the newest 460's line 1 is kept", [(l["filing_id"], l["reported_total"]) for l in reported_lines], [("300000002", 9920.0)])
check("small gifts are blank when the City's file has no such line", reported_lines[0]["small_gifts"], "")
check("small gifts come from Schedule A line 2", san_diego.build_reported_totals([
    summary_row(), summary_row(Form_Type="A", Line_Item="2", Amount_A="120.00")])[0]["small_gifts"], 120.0)
refiled_twice = [regular_row(e_filing_id="1", orig_e_filing_id="1", Tran_ID="T1"), regular_row(e_filing_id="2", orig_e_filing_id="2", Tran_ID="T1")]
check("gifts repeated on a newer filing are noted on the older one", san_diego.refiled_gifts_by_filing(refiled_twice), {"1": 500.0})
check("a total that adds up leaves nothing unexplained", totals_report.unexplained_amount(
    {"is_counted": True, "filing_total": 100.0, "on_site": 60.0, "small_gifts": 30.0, "repeated_gifts": 10.0}), 0.0)
check("a total that doesn't add up is not hidden", totals_report.unexplained_amount(
    {"is_counted": True, "filing_total": 85.0, "on_site": 0.0, "small_gifts": None, "repeated_gifts": 0.0}), 85.0)
check("a reported total has the report period", (reported_lines[0]["from_date"], reported_lines[0]["thru_date"]), ("2026-01-01", "2026-04-18"))

sd_key = ("San Diego", "9", "")
sd_rows = [
    {"city": "San Diego", "committee_id": "9", "committee_name": "C9", "filing_url": "p", "amount": "90", "source_form": "460-A"},
    {"city": "San Diego", "committee_id": "9", "committee_name": "C9", "filing_url": "p", "amount": "500", "source_form": "497"},
]
sd_site = {sd_key: 590.0}
check("lower than the reported total is fine (unitemized gifts)",
      totals_report.build_report_rows(sd_rows, sd_site, [], {sd_key: 100.0})[0][0]["status"], "OK")
check("equal to the reported total is fine",
      totals_report.build_report_rows(sd_rows, sd_site, [], {sd_key: 90.0})[0][0]["status"], "OK")
check("above the reported total is a mismatch",
      totals_report.build_report_rows(sd_rows, sd_site, [], {sd_key: 80.0})[0][0]["status"], "MISMATCH")
check("late 497 rows are not compared with the 460 total",
      totals_report.build_report_rows(sd_rows, sd_site, [], {sd_key: 90.0})[0][0]["typed_of_printed"], 90.0)
check("no 460 summary on file means not checkable",
      totals_report.build_report_rows(sd_rows, sd_site, [], {})[0][0]["status"], "NOT CHECKABLE")

# ===== Solana Beach: hand-saved Excel exports =====

def sb_row(**changes):
    """A row shaped like the eRetrieval Advanced Search export."""
    row = {"Filer Name": "Pat Lee for Solana Beach City Council 2026",
           "Form Type": "460  Recipient Committee Campaign Statement, Form 460", "Amendment #": "0",
           "Filing Date": 46288.5, "Filing Period Covered": "7/1/2026 - 9/19/2026",
           "Entity Name": "Seaside Bakery Inc", "Transaction Type": "Monetary Contributions Received",
           "Transaction Date": "07/01/2026", "Amount": 250.0}
    row.update(changes)
    return row


check("US dates become ISO", solana_beach.us_date_to_iso("08/16/2022"), "2022-08-16")
check("a date range is not a date", solana_beach.us_date_to_iso("06/18/2024 - 12/31/2024"), "")
check("a period's end date", solana_beach.period_end("7/1/2024 - 9/21/2024"), "2024-09-21")
check("Excel day numbers become dates", solana_beach.excel_date_to_iso(46288.5), "2026-09-23")
check("a blank filing date stays blank", solana_beach.excel_date_to_iso(""), "")
check("a plain name is a person", solana_beach.contributor_type_from_name("G. Darrel Macey"), "person")
check("a family trust is treated as people", solana_beach.contributor_type_from_name("Barrett Family Trust"), "person")
for group_name in ["Belly Up Tavern, Inc.", "Fenway Asset Management LLC", "City of Solana Beach",
                   "Mission Capital Properties"]:
    check(f"{group_name!r} is a group", solana_beach.contributor_type_from_name(group_name), "other")
for committee_name in ["Tasha Boerner Horvath for Assembly 2022", "Builders PAC", "Yes on Measure S",
                       "Kristi Becker for Solana Beach CC District 2 2022 Campaign"]:
    check(f"{committee_name!r} is a committee", solana_beach.contributor_type_from_name(committee_name), "committee")
check("committee IDs come from the name",
      solana_beach.committee_id_from_name("Yes on Measure S"), "sb-yes-on-measure-s")
check("measure committees are recognized", solana_beach.committee_type_from_name("Yes on Measure S"), "measure")
check("other committees are candidates",
      solana_beach.committee_type_from_name("Lesa Heebner for Mayor 2024"), "candidate")

result = solana_beach.build_contributions([sb_row(**{"Entity Name": "Amanda Wallace"})])
check("a Solana Beach contribution in shared format", result[0], {
    "city": "Solana Beach", "committee_id": "sb-pat-lee-for-solana-beach-city-council-2026",
    "committee_name": "Pat Lee for Solana Beach City Council 2026", "committee_type": "candidate",
    "source_form": "460-A", "filing_id": "2026-09-23", "contributor_name": "Individual contributions",
    "contributor_type": "person",
    "contributor_city": "", "contributor_state": "", "contributor_zip": "",
    "contributor_employer": "", "contributor_occupation": "", "date": "2026-07-01", "amount": 250.0,
    "filing_url": solana_beach.SOURCE_PAGE,
})

result = solana_beach.build_contributions([
    sb_row(),
    sb_row(**{"Transaction Type": "Payments Made", "Entity Name": "Print Shop"}),
    sb_row(**{"Transaction Type": "Loans Received", "Entity Name": "Pat Lee"}),
])
check("payments and loans are not contributions", len(result), 1)

result = solana_beach.build_contributions([
    sb_row(Amount=250.0),
    sb_row(**{"Form Type": "460-A  Recipient Committee Campaign Statement - Amendment", "Amendment #": "1",
              "Filing Date": 46300.0, "Amount": 200.0}),
])
check("the newest amendment of a report replaces the original", [c["amount"] for c in result], [200.0])

late = {"Form Type": "497  24-hour Contribution Report", "Filing Period Covered": "",
        "Transaction Type": "Contribution Received", "Filing Date": 46280.0}
result = solana_beach.build_contributions([sb_row(), sb_row(**late, **{"Transaction Date": "09/08/2026"})])
check("a 497 already covered by a 460 is dropped", [c["source_form"] for c in result], ["460-A"])
result = solana_beach.build_contributions([sb_row(), sb_row(**late, **{"Transaction Date": "10/01/2026"})])
check("a 497 after the last 460 is kept", sorted(c["source_form"] for c in result), ["460-A", "497"])

older_file = [sb_row(Amount=100.0)]
newer_file = [sb_row(Amount=100.0), sb_row(**{"Filing Date": 46400.0, "Amount": 75.0})]
combined = solana_beach.combine_exports([newer_file, older_file])
check("a filing in two exports is taken once", sorted(r["Amount"] for r in combined), [75.0, 100.0])

# ===== Outside spending (Forms 496 and 497) =====

def spend_row(**changes):
    row = {"city": "Encinitas", "spender_name": "Some PAC", "source_form": "496", "filing_id": "1",
           "date": "2026-10-17", "amount": "100.00", "action": "supports", "target": "Jo Candidate",
           "office": "Mayor", "description": "Mailer", "printed_cumulative": "",
           "filing_url": "https://example.org/filing-1"}
    row.update(changes)
    return row

check("a good spending row has no problems", outside_spending.problems_in_row(spend_row()), [])
check("an unknown action is flagged", len(outside_spending.problems_in_row(spend_row(action="loves"))), 1)
check("a bad date is flagged", len(outside_spending.problems_in_row(spend_row(date="10/17/2026"))), 1)
check("an amount with a dollar sign is flagged", len(outside_spending.problems_in_row(spend_row(amount="$100"))), 1)

matching = [spend_row(amount="60.10", printed_cumulative="100.00"), spend_row(amount="39.90", printed_cumulative="100.00")]
check("rows that match the printed cumulative total pass", outside_spending.cumulative_mismatches(matching), [])
check("rows that miss the printed cumulative total are flagged",
      len(outside_spending.cumulative_mismatches([spend_row(amount="60.10", printed_cumulative="100.00")])), 1)
check("a filing with no printed cumulative total is skipped",
      outside_spending.cumulative_mismatches([spend_row(amount="5.00")]), [])

summary = outside_spending.summarize_for_site([
    spend_row(amount="100.00", date="2026-10-17"),
    spend_row(amount="50.00", date="2026-10-21"),
    spend_row(spender_name="Other PAC", action="opposes", amount="500.00"),
])
check("payments by one spender on one target are added together",
      [(e["spender"], e["amount"]) for e in summary[0]["entries"]], [("Other PAC", 500.0), ("Some PAC", 150.0)])
check("a target's total adds every spender", summary[0]["total"], 650.0)
check("the real spending file passes its own checks", outside_spending.all_problems(outside_spending.read_all_rows()), [])

# The same person in two elections gets two cards
two_races = outside_spending.summarize_for_site([spend_row(office="Mayor, 2022"), spend_row(office="Mayor, 2026")])
check("two elections stay separate", len(two_races), 2)

# ===== San Diego outside spending, from Form 496 =====

def spending_row(**changes):
    row = {"Filer_ID": "1400000", "Filer_NamL": "Builders PAC", "e_filing_id": "10", "orig_e_filing_id": "10", "Tran_ID": "E1",
           "Amount": "1500.00", "Exp_Date": "20261005", "Expn_Dscr": "Mailer", "Supp_Opp_Cd": "SUPPORT",
           "Cand_NamF": None, "Cand_NamL": "Pat Lee", "Office_Cd": "CCM", "Dist_No": "2",
           "Juris_Dscr": "City of San Diego", "Bal_Num": None, "Bal_Name": None, "Bal_Juris": None}
    row.update(changes)
    return row

convert_spending = san_diego_outside_spending.convert_outside_spending
no_one = {"Cand_NamL": None, "Office_Cd": None, "Dist_No": None, "Juris_Dscr": None, "Supp_Opp_Cd": None}

result = convert_spending([spending_row(), spending_row(Cand_NamF="PAT", Cand_NamL="LEE", Dist_No="02", Supp_Opp_Cd="OPPOSE")], [], [])
check("spellings of one candidate become one target",
      {(r["target"], r["office"]) for r in result}, {("Pat Lee", "City Council, District 2, 2026")})
check("support and opposition stay apart", sorted(r["action"] for r in result), ["opposes", "supports"])
check("spending on another city's race is left out",
      convert_spending([spending_row(Juris_Dscr="City of Poway")], [], []), [])

schedule_d = spending_row(Expn_Date="20261005", Supp_Opp_Cd="OPPOSE")
result = convert_spending([spending_row(Cand_NamL="Pat Lee", Amount="9.00"), spending_row(**no_one)], [schedule_d], [])
check("a 496 naming no one gets its candidate from Schedule D",
      [(r["target"], r["action"]) for r in result if r["amount"] == "1500.00"], [("Pat Lee", "opposes")])
check("a 496 naming no one is left out when Schedule D has no match", convert_spending([spending_row(**no_one)], [], []), [])

measure_a = {"city": "San Diego", "letter": "A", "election_date": "2026-06-02", "official_title": "Homes tax"}
on_measure = {**no_one, "Supp_Opp_Cd": "OPPOSE", "Bal_Num": "A", "Bal_Juris": "San Diego"}
result = convert_spending([spending_row(**on_measure, Exp_Date="20260501"), spending_row(**on_measure)], [], [measure_a])
check("a measure gets its title, and spending after its election day isn't matched to it",
      [(r["target"], r["office"], r["date"]) for r in result], [("Measure A", "Homes tax, 2026", "2026-05-01")])

# ===== Committee notes =====

noted = build_site_data.attach_notes(
    [{"city": "Encinitas", "committee_id": "1"}, {"city": "Encinitas", "committee_id": "2"}],
    [{"city": "Encinitas", "committee_id": "1", "note": "Includes donated legal work."}],
)
check("a committee with a note gets it", noted[0]["notes"], ["Includes donated legal work."])
check("a committee without a note gets an empty list", noted[1]["notes"], [])

# ===== Committees without a real ID =====

garcia = {"city": "San Diego", "committee_id": "Pending", "committee_name": "Garcia for Council 2024"}
dang = {"city": "San Diego", "committee_id": "Pending", "committee_name": "Dang for Council 2026"}
check("committees both filed as Pending get different keys",
      contribution_format.committee_key(garcia) != contribution_format.committee_key(dang), True)
check("a real ID ignores the committee name",
      contribution_format.committee_key(dict(garcia, committee_id="1460125")),
      contribution_format.committee_key(dict(dang, committee_id="1460125")))
pending_rows = [
    dict(garcia, committee_type="", amount="100", city_note="", contributor_type="committee", contributor_name="A PAC",
         contributor_city="", contributor_state="", contributor_zip="", date="2024-01-01", filing_url="u1", origin=""),
    dict(dang, committee_type="", amount="200", contributor_type="committee", contributor_name="B PAC",
         contributor_city="", contributor_state="", contributor_zip="", date="2026-01-01", filing_url="u2"),
]
pending_cards = build_site_data.summarize_committees(pending_rows)
check("two Pending committees stay two cards with their own totals",
      sorted((c["committee_name"], c["total"]) for c in pending_cards),
      [("Dang for Council 2026", 200.0), ("Garcia for Council 2024", 100.0)])
refiled = [
    {"Filer_ID": "Pending", "Filer_NamL": "Garcia for Council 2024", "Tran_ID": "1", "e_filing_id": "1"},
    {"Filer_ID": "Pending", "Filer_NamL": "Dang for Council 2026", "Tran_ID": "1", "e_filing_id": "2"},
]
check("same transaction number on two Pending committees is not a duplicate",
      len(san_diego.drop_refiled_duplicates(refiled)), 2)

# ===== San Diego: reports filed before a committee had its state ID =====

# The same gift on a "Pending" 497 and on the real ID's 460 is counted once
pending_late = late_row(Filer_ID="Pending", Filer_NamL="PAT LEE for Council, 2026", Ctrib_Date="20261012")
result = san_diego.build_contributions([one_year(regular=[regular_row()], late=[pending_late])])
check("a Pending 497 joins its real committee and isn't counted twice", len(result), 1)

# A name filed under two real IDs is ambiguous, so nothing is guessed
two_ids = [regular_row(Filer_ID="1"), regular_row(Filer_ID="2"), regular_row(Filer_ID=None)]
san_diego.fill_in_missing_committee_ids([one_year(regular=two_ids)])
check("an ambiguous name keeps its blank ID", two_ids[2]["Filer_ID"], None)

# A 497 dated in a stretch with no Form 460 is kept, even when a later 460 exists
later_report = regular_row(From_Date="20261101", Thru_Date="20261231", e_filing_id="300072900", orig_e_filing_id="300072900")
result = san_diego.build_contributions([one_year(regular=[regular_row(), later_report], late=[late_row()])])
check("a 497 in a gap between 460s is kept", [c["source_form"] for c in result].count("497"), 1)

# ===== San Diego: donated goods and services (Schedule C) =====

gift_of_food = regular_row(Entity_Cd="OTH", Ctrib_NamF=None, Ctrib_NamL="Corner Cafe", Ctrib_Emp=None, Ctrib_Occ=None,
                           Amount="75.00", Memo_Code=False)
memo_line = dict(gift_of_food, Ctrib_NamL="Corner Cafe Supplier", Memo_Code=True)
result = san_diego.build_contributions([one_year(in_kind=[gift_of_food, memo_line])])
check("Schedule C gifts count as 460-C and memo lines don't",
      [(c["contributor_name"], c["source_form"], c["amount"]) for c in result], [("Corner Cafe", "460-C", 75.0)])

# ===== Website summary: renamed committees =====

check("the newest name comes first and look-alikes are dropped",
      build_site_data.newest_name_first({("1", "For Lee 2024"), ("2", "FOR LEE, 2024"), ("3", "Against Kim 2026")}),
      ["Against Kim 2026", "FOR LEE, 2024"])

# ===== New filings check: a blocked city is reported, not hidden =====

check("a city that couldn't be checked is named",
      "Encinitas: https://" in check_new_filings.note_about_unchecked_cities(["Encinitas"]), True)
check("no note when every city was checked", check_new_filings.note_about_unchecked_cities([]), "")

# ===== Report =====

if failures:
    print(f"{len(failures)} test(s) failed:\n")
    print("\n\n".join(failures))
    sys.exit(1)
print("All tests passed.")

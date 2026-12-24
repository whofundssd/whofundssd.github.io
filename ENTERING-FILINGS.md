# Entering a PDF filing

Del Mar and Encinitas post scanned PDFs, so their contributions are read
from the page images with AI (Claude) and entered one filing at a time. The daily update opens a GitHub issue called **Filings to
enter** that lists every new Form 460, 496 or 497.

1. Open the filing from the issue. Contributions are on **Schedule A**
   (and on the 497 itself for late reports).
2. Add one row per contribution to `data/contributions/del-mar.csv` or
   `data/contributions/encinitas.csv`, in the columns described in
   `data/schema.md`. Paste the PDF's address into `filing_url`.
3. Never type a street address. City, state and 5-digit ZIP only.
   Sum people's gifts into one `Individual contributions` row (type
   `person`), but put any gift from the candidate in its own
   `Candidate's own money` row (type `candidate`). Type party committees
   `party`, other PACs and campaign committees `committee`, and businesses,
   unions and other groups `other`. Gifts of goods or services (Schedule C)
   use `source_form` `460-C`.
4. In `data/filings-seen.csv`, change that filing's `entered` to `yes`.
5. Add a line for the filing to `data/filing-totals.csv`, even if it had no gifts (columns in
   `data/schema.md`; use Column A of its summary page, never Column B), then run
   `python3 fetch/check_filing_totals.py` to confirm your rows add up.
   For a one-page report of every committee's site total next to its printed
   total (e.g. when someone reports an error), run `python3 fetch/totals_report.py --open`
   or, on Windows, double-click `check-totals.bat`.
6. Run `python3 fetch/check_contribution_files.py`. It points to any typo
   by file and line.

7. Set `fetched_at` in `data/contributions/del-mar.about.json` or
   `encinitas.about.json` to today's date. The site shows it as the city's
   "last updated" date, so only change it after every listed filing is entered.

To avoid counting twice: if a 497 late contribution also appears on the
committee's next Form 460, enter it only once, from the 460.

Form 496 (independent expenditures) and 497 "contributions made" report money
going out, so they go in `data/independent-expenditures.csv` instead (see
`data/schema.md`), and `python3 fetch/outside_spending.py` checks them.

## Solana Beach

Solana Beach's portal forbids robots, so after each filing deadline:

1. Open [Advanced Search](https://www.southtechhosting.com/SolanaBeachCity/CampaignDocsWebRetrieval/Search/SearchByAdvanced.aspx),
   leave the fields blank, tick **Show Transactions** and click **Search**.
2. Click **Export Search Results To Excel**.
3. Save the file in `data/solana-beach-exports/` named with the date, like
   `2027-01-31-export.xls`. **Don't commit it:** the export names every
   donor, so that folder is ignored by git. Older exports can stay: each
   filing is taken from the newest file that has it.
4. Run `python3 fetch/solana_beach.py` (or send the export to Claude), and
   commit only the updated `data/contributions/solana-beach.csv`, which sums
   individual donors instead of naming them.

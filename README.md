# Who Funds SD

Who funds candidates and ballot measures in Del Mar, Solana Beach and
Encinitas, California, with the City of San Diego as a reference. One
clean, auto-updating dataset and a simple website.

Federal and state money is already covered by sites like OpenSecrets and
Cal-Access. Small-city filings are not: they sit in PDFs and city portals.

## What is here

| Folder | What it holds |
| --- | --- |
| `fetch/` | One script per source, each converting to the shared format |
| `data/contributions/` | The dataset: `<city>.csv` plus `<city>.about.json` (see `data/schema.md`) |
| `data/filings-seen.csv` | Every Del Mar and Encinitas PDF filing found, and whether it is entered yet |
| `tests/` | `python3 tests/run_tests.py`, no installs needed |
| `index.html` + `site-data.json` | The website, and the small summary it reads |
| `ENTERING-FILINGS.md` | How to enter a PDF filing or add a Solana Beach export |

## Sources

| City | Where filings live | How they get here |
| --- | --- | --- |
| San Diego | [eFile-SD bulk export](https://efile.sandiego.gov/public/search/campaign/bulk-export) | `fetch/san_diego.py`, automatic |
| Solana Beach | [CampaignDocs eRetrieval](https://www.southtechhosting.com/SolanaBeachCity/CampaignDocsWebRetrieval/) | Excel export saved by hand in `data/solana-beach-exports/` (the host's robots.txt forbids robots; not committed, since it names donors), read by `fetch/solana_beach.py` |
| Encinitas | [Laserfiche portal](https://portal.laserfiche.com/Portal/Browse.aspx?id=695891&repo=r-d8c5c08d) | Scanned PDFs, read and entered with AI (Claude), then checked against each printed total |
| Del Mar | [Campaign Filings page](https://www.delmar.ca.us/858/Campaign-Filings) | Scanned PDFs, read and entered with AI (Claude), then checked against each printed total |
| Carlsbad, Oceanside, Escondido, Poway | NetFile public portal | Not on the site yet: the site links to each city's portal and invites requests by email (northcountymoney@gmail.com). NetFile blocks automated downloads (Cloudflare challenge), so adding them needs NetFile's or the cities' permission, or exports saved by hand |

## Running it

```
pip install -r requirements.txt
python3 fetch/san_diego.py          # download San Diego
python3 fetch/check_new_filings.py  # list new Del Mar and Encinitas PDFs
python3 fetch/build_site_data.py    # rebuild site-data.json
python3 -m http.server              # then open localhost:8000
```

A GitHub Action (`.github/workflows/update-data.yml`) runs these every
morning and keeps a "Filings to enter" issue up to date.

These are public records. Figures are as filed with each city and may be
amended later; always check the linked original filing.

# CLAUDE.md

Guidance for Claude Code when working in this repository.

## What this is

Who Funds SD (https://whofundssd.github.io): a dataset and static website showing who funds candidates and measures in
Del Mar, Solana Beach and Encinitas (CA), with the City of San Diego as a
reference. Personal, non-commercial side project.

## Layout and commands

- `fetch/contribution_format.py` defines the shared format (`FIELDS`) and small
  helpers; `data/schema.md` documents it. Every source converts into it.
- `fetch/san_diego.py` downloads eFile-SD's yearly CAL-format XLSX files and
  writes `data/contributions/san-diego.csv`. Only `openpyxl` is needed (`requirements.txt`).
- `fetch/solana_beach.py` reads the hand-saved eRetrieval exports in
  `data/solana-beach-exports/*.xls` (gitignored; needs `xlrd`) and writes
  `data/contributions/solana-beach.csv`. The export has no donor location,
  employer or committee ID.
- San Diego counts Schedule A, Schedule C (in-kind, without memo lines) and
  497s that no Form 460 covers. Reports filed before a committee had a state
  ID are joined to its real ID by name (`fill_in_missing_committee_ids()`).
- `fetch/build_site_data.py` shrinks all city CSVs into `site-data.json`, which
  `index.html` (the whole site, one file) reads.
- `fetch/check_new_filings.py` lists Del Mar and Encinitas PDF filings in
  `data/filings-seen.csv`; `fetch/check_contribution_files.py` checks every
  contribution CSV, including hand-entered ones. See `ENTERING-FILINGS.md`.
  When a city's site refuses the check, the "Filings to enter" issue says so;
  never work around the block, look by hand.
- `data/measures.csv` holds each measure's official title, a plain neutral
  summary, the result and an official source link (City Clerk or Registrar);
  `data/committee-measures.csv` links committees to measures they support or
  oppose. Only link a committee when its name or filings name the measure, and
  only write summaries from the official ballot text, never from news or memory.
- `data/committee-notes.csv` adds a short note under a committee's total on
  the site, for something a reader could misread (donated services, a gift
  the filing marks unclearly). Write notes only from the filing itself.
- Run tests with `python3 tests/run_tests.py` (no installs). Keep conversion
  logic in plain functions that take lists of dictionaries so tests need no
  network or Excel files. Add a test for every rule change or bug fix.
- The cloud sandbox cannot reach efile.sandiego.gov but can reach the S3 file
  links; GitHub Actions can reach both.

## Rules for this project

- **Privacy:** never publish street addresses (Gov. Code 84616). Never name
  individual donors: `lump_individual_contributions()` sums people into
  "Individual contributions" rows (per filing, city, state and ZIP, no
  employer or occupation) before any CSV is written, and the checker rejects
  a named person. Groups stay named. Raw exports that name people (Solana
  Beach `.xls`) are gitignored and never committed. The website loads nothing from other
  domains: no analytics, fonts, maps or CDNs.
- **Polite fetching:** obey each site's robots.txt and crawl delay, fetch at
  most daily, and send the plain `USER_AGENT`. Solana Beach's host forbids all
  robots, so its data comes from a manual Excel export.
- **Accuracy:** never count a contribution twice (see the 497 rule in
  `data/schema.md`), keep only the newest version of amended filings, and give
  every row a link to its original filing.
- **Readable code (the owner's standing preference):** intuitive names, a
  comment on each logical block, early returns instead of nesting, no
  frameworks or build steps.
- **Reviews:** send changes as pull requests, one topic each, so the owner
  can review them one at a time.

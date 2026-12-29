# SAFER Bot

Scrapes the FMCSA SAFER website for a range of MC numbers and writes every **authorized motor carrier** it finds to a Google Sheet: MC number, USDOT number, legal name, address, phone, email and officer names.

It runs several headless browsers in parallel, remembers which MC numbers it has already handled (so you can stop and restart freely), and retries failures automatically.

## What you need

- A Mac, Linux or Windows machine with **Google Chrome** (Edge or Firefox also work as fallbacks).
- **Python 3** (developed on 3.14).
- A Google **service-account key** saved as `creds.json` in the project folder, and the target Google Sheet **shared with the service account's email** (the `client_email` value inside `creds.json`) as an Editor.
- Never share or commit `creds.json`. It is already in `.gitignore`.

## One-time setup

```bash
cd safer_bot
python3 -m venv botsenv
botsenv/bin/pip install -r requirements.txt
```

(On Windows use `botsenv\Scripts\pip` and `botsenv\Scripts\python`.)

By default the bot writes to the sheet ID built into `bot.py`, in the tab named `Sheet1`. To use your own sheet, set `SAFER_BOT_SHEET_ID` (and `SAFER_BOT_SHEET_NAME` if the tab has another name) before running.

## Running it

Interactive (it asks for the range):

```bash
botsenv/bin/python bot.py
```

```
Enter MC Range(Ex: 0000000-9999999): 1425444-1425543
```

Or give the range directly:

```bash
botsenv/bin/python bot.py --range 1425444-1425543
```

| Flag | What it does |
| --- | --- |
| `--range START-END` | MC range to scan (inclusive). Skips the prompt. |
| `--workers N` | Number of parallel browsers. Default is chosen from your CPU and free RAM, never more than 5. |
| `--retry-failed` | Re-run MC numbers that failed on a previous run. |

You'll see progress like `[w2] MC 1425459 -> BLACKSHEAR TRUCKING LLC`, and at the end a summary: how many were done, skipped, failed or pending.

**How long does it take?** Roughly 50 MC numbers in 75 seconds with 5 workers, so about 25 minutes per 1,000. Most MC numbers aren't authorized carriers and are skipped, so only a small fraction become rows.

## What ends up in the sheet

Row 1 is the header (filled in automatically if blank):

| MC Number | USDOT Number | Legal Name | Address | Phone Number | Email | Officer(s) |
| --- | --- | --- | --- | --- | --- | --- |

- Only carriers whose operating authority is `AUTHORIZED` are written. Inactive records, brokers and "not authorized" carriers are skipped.
- Rows arrive in batches from several workers, so they **are not in MC order**. Sort the sheet if you need that.
- Name, address, phone, email and officers come from the Motus DOT API. If Motus can't be reached for a carrier, name, address and phone fall back to SAFER, and email and officers are left empty. The row is still written.

## Stopping and resuming

Progress is saved in `safer_progress.db` (next to the code), one status per MC number: `done`, `skipped`, `failed` or `pending`.

- **Stop any time** with Ctrl+C. Workers finish or release their current MC and everything already scraped is written before exit. Even a crash or power loss is safe.
- **Resume** by running the same command again. Finished MC numbers are not repeated, and any MC already in the sheet's first column is skipped, so you won't get duplicates.
- **Retry failures** (after a network problem, for example):

  ```bash
  botsenv/bin/python bot.py --range 1425444-1425543 --retry-failed
  ```

- To force one MC number to be scraped again, it has to be removed from the sheet **and** reset to pending in `safer_progress.db`.

## Settings (environment variables)

All optional. Set them in the same command, e.g. `SAFER_BOT_MC_DELAY=8 botsenv/bin/python bot.py --range ...`.

| Variable | Default | Meaning |
| --- | --- | --- |
| `SAFER_BOT_SHEET_ID` | built-in sheet | Google Sheet to write to |
| `SAFER_BOT_SHEET_NAME` | `Sheet1` | Tab name |
| `SAFER_BOT_CREDS_FILE` | `creds.json` | Service-account key file |
| `SAFER_BOT_OUTPUT` | `google` | `google`, `local` (Excel file only) or `both` |
| `SAFER_BOT_LOCAL_SHEET` | `safer_carriers.xlsx` | Excel file used in `local`/`both` mode |
| `SAFER_BOT_PROGRESS_DB` | `safer_progress.db` | Progress database path |
| `SAFER_BOT_HEADLESS` | `1` | Set `0` to watch the browsers |
| `SAFER_BOT_STEP_DELAY` | `2` | Seconds to wait between page steps |
| `SAFER_BOT_MC_DELAY` | `4` | Seconds to wait between MC numbers (raise it if the site starts failing) |
| `SAFER_BOT_RETRY_ATTEMPTS` | `5` | Attempts per MC before it's marked `failed` |
| `SAFER_BOT_BATCH_SIZE` | `10` | Rows written to the sheet per batch |
| `SAFER_BOT_BATCH_SECONDS` | `5` | Max wait before a partial batch is written |

## Trying it without touching your sheet

The defaults write to your real sheet and real progress file. For a test run, send everything to scratch files:

```bash
SAFER_BOT_OUTPUT=local \
SAFER_BOT_LOCAL_SHEET=/tmp/test.xlsx \
SAFER_BOT_PROGRESS_DB=/tmp/test.db \
botsenv/bin/python bot.py --range 1425444-1425463 --workers 2
```

In `local` mode Google is never contacted, so no `creds.json` is needed.

## Troubleshooting

| Symptom | What to do |
| --- | --- |
| `No supported browser available` | Install Google Chrome (or Edge/Firefox). Selenium downloads the matching driver itself. |
| Google `403` / permission error | Share the sheet with the service account's `client_email` as an Editor. |
| Google `404` / worksheet not found | Check `SAFER_BOT_SHEET_ID` and that the tab is named `Sheet1` (or set `SAFER_BOT_SHEET_NAME`). |
| Many `failed` MCs | Usually a network or site hiccup. Wait a bit, then rerun with `--retry-failed`. Raise `SAFER_BOT_MC_DELAY` if it keeps happening. |
| Emails and officers are empty | The Motus API refused or failed the request for those carriers; the rest of the row is still saved. Rerunning later won't refill rows already written. |
| Fans spinning / machine slow | Lower the load with `--workers 2`. |
| Nothing happens, "0 to do" | Everything in that range is already done or in the sheet. That's the resume working. |

## Project files

| File | Purpose |
| --- | --- |
| `bot.py` | Entry point: scraping, parallel workers, batch writer, command line |
| `motus.py` | Motus DOT API lookup (name, address, phone, email, officers) |
| `gsheets.py` | Google Sheets access and batch append |
| `xlsx_local.py` | Local Excel output (`local`/`both` mode) |
| `progress.py` | Per-MC progress database |
| `retry.py` | Retries with backoff, Ctrl+C handling |
| `resources.py` | Picks how many workers your machine can run |
| `test_*.py` | Unit tests: `botsenv/bin/python -m pytest -q` |
| `AGENTS.md` | Notes for AI coding agents working on this repo |

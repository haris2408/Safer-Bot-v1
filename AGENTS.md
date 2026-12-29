# AGENTS.md

Parallel Selenium scraper (`bot.py`) that queries FMCSA SAFER (safer.fmcsa.dot.gov) for MC numbers in a range and writes authorized carriers to a Google Sheet. Entity type, authority status and USDOT come from the SAFER snapshot; legal name, address, phone, email and officers come from the Motus DOT API (`motus.py`) with the SAFER snapshot as fallback for name/address/phone. There is no SMS popup step any more. End-user usage instructions live in `README.md`.

## Run

- `botsenv/bin/python bot.py` — prompts for an MC range (e.g. `1425443-1425500`). Or pass flags: `--range START-END` (skips the prompt), `--workers N` (override auto, max 5), `--retry-failed` (re-run MCs marked `failed`).
- Tests: `botsenv/bin/python -m pytest -q`.
- Deps: `pip install -r requirements.txt` (a venv exists at `botsenv/`, not committed).
- Config via env vars with defaults: `SAFER_BOT_CREDS_FILE` (`creds.json`), `SAFER_BOT_SHEET_ID`, `SAFER_BOT_SHEET_NAME` (`Sheet1`), `SAFER_BOT_OUTPUT` (`google`|`local`|`both`, default `google`), `SAFER_BOT_LOCAL_SHEET` (`.xlsx` path, default `safer_carriers.xlsx`; written only in `local`/`both` modes), `SAFER_BOT_STEP_DELAY` (`2`), `SAFER_BOT_MC_DELAY` (`4`), `SAFER_BOT_HEADLESS` (`1`; `0` shows the browsers), `SAFER_BOT_RETRY_ATTEMPTS` (`5`), `SAFER_BOT_BATCH_SIZE` (`10`), `SAFER_BOT_BATCH_SECONDS` (`5`), `SAFER_BOT_PROGRESS_DB` (`safer_progress.db`).
- In `local` mode Google is never contacted, so no creds are needed; `google`/`both` connect via `gsheets.py`.
- **When testing, always set `SAFER_BOT_OUTPUT=local`, `SAFER_BOT_LOCAL_SHEET` and `SAFER_BOT_PROGRESS_DB` to scratch paths** — the defaults write to the real sheet and the real progress DB.

## How it works

- `run_range()` (bot.py) seeds `safer_progress.db`, marks MCs already present in the sheet (column A; in `local` mode the xlsx) as `done`, then splits the still-pending MCs into equal contiguous slices, one per worker. Worker count = `min(cpu-1, free RAM / 600 MB, 5)` via `resources.pick_workers()`.
- Each worker process (`worker_main`/`process_chunk`) owns one headless browser (`DriverHolder`) and wraps `scrape_one()` in `retry.with_retries()` (5 attempts, 2s doubling to 60s, jitter). A dead browser session is recreated from the `on_retry` hook. Skipped MCs are marked `skipped`; scraped rows go to a queue; MCs that still fail are marked `failed`.
- One writer process (`writer_main`/`flush_rows`) owns all output: it batches rows (10 or 5s), appends them with one `append_rows` call, and only then marks the MCs `done`. Rows can land in the sheet out of MC order across batches.
- Re-running the same range resumes: `done`/`skipped`/`failed` MCs are not redone (failed need `--retry-failed`). Ctrl+C / SIGTERM lets workers finish or release the current MC and the writer drain the queue.

## Gotchas

- `creds.json` is a live Google service-account private key (project `sonic-column-439717-i9`) and is `.gitignore`d. Never print its contents or commit it.
- Browser is auto-selected by `create_driver()` in `bot.py`: preference order by OS is Edge→Chrome→Firefox (Windows), Chrome→Edge→Firefox (macOS), Chrome→Firefox→Edge (Linux); it tries each until one launches (Selenium Manager auto-downloads the driver). Do not hardcode `webdriver.Edge()` — pick `Edge` over the legacy `ChromiumEdge` alias if adding one.
- Inactive/unknown MC numbers return a `query.asp` page with "Record Inactive"/"No record" and no snapshot table — `scrape_one()` detects this and returns `skipped`; don't rely on the snapshot-table wait for those.
- SAFER fields are read by label (`//th[a[normalize-space()='Legal Name:']]/following-sibling::td[1]`), not absolute XPaths. A carrier counts as authorized only if `Operating Authority Status:` starts with `AUTHORIZED`.
- The old SMS "Carrier Registration Details" panel is gone (the link now just opens motus.dot.gov). Do not reintroduce the SMS popup scraping.
- `motus.py` is the only module that talks to the Motus DOT API (`https://motus.dot.gov/api/carriers/<usdot>`); `get_carrier_info()` returns name/address/phone/email/officers from one call. It needs its browser-like request headers: a bare curl gets `403 Access Denied` (Akamai). Do not try to bypass that block. A Motus failure is caught per carrier: name/address/phone fall back to SAFER, email/officers stay empty, and the row is still written. Do not add other Motus HTTP calls elsewhere.
- `gsheets.py` is the single source of truth for Google auth and sheet access: `connect_to_google_sheet()`, `get_existing_mcs()`, `ensure_headers()` (fills blank header cells A–G), `insert_rows()` (batch append) and the older single-row `insert_data()`.
- `progress.py` (SQLite, WAL) is the only place that tracks per-MC status; `retry.py` holds retry/backoff/signal handling; keep browser and database code out of `retry.py`.
- `xlsx_local.py` handles the local `.xlsx` fallback (`append_to_excel()`). It appends to the next available row (creating the file + header row on first use) and wraps the whole load→append→save cycle in a `filelock.FileLock`, so multiple writers can use the same file concurrently without lost/corrupt rows. Keep the lock; do not switch to plain openpyxl writes. (Goes to `Sheet1`-style first/active worksheet like gsheets, not named tabs.)
- The sheet may contain older duplicate rows (e.g. MC 1425443 appears several times from earlier runs); the bot never deletes rows.

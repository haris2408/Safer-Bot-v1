# Plan: safer-bot-parallel-resume

Make `bot.py` fast (parallel sub-ranges sized to system resources), resumable (per-MC progress, no duplicates), and resilient (graceful errors, retries with backoff), with all rows going to the Google Sheet.

## Decisions (from sanity questions)

| # | Decision |
| - | -------- |
| Data source | Fix the SMS page selectors (legal name, address, phone, email). |
| Officer(s) | Motus returns 403 (Akamai). Leave `Officer(s)` empty on failure; row is still inserted. Do not try to evade bot detection. |
| Progress | SQLite file `safer_progress.db` (one row per MC) plus a sheet MC-column read at startup to dedupe. Rerun of the same range resumes automatically. |
| Workers | `min(cpu_cores - 1, free_ram / ~600MB, 5)`, minimum 1, computed at startup. |
| Browser | Headless Chrome (verify it works with FMCSA/SMS in Phase 1; fall back to visible if blocked). |
| Sheet writes | Single batch-writer process using `append_rows`; workers send rows via a queue. |
| Retries | 5 attempts per MC, exponential backoff 2s to 60s with jitter; restart Chrome if the session dies; then mark `failed` and continue. |
| Interface | Interactive range prompt plus optional flags `--range`, `--workers`, `--retry-failed`. `bot.py` handles everything; `multi_run.py` is removed. |

## Current state (found while debugging, 2026-11-10)

- A 100-MC run (1425444-1425543) wrote 0 rows: SAFER scraping works, but the SMS "Carrier Registration Details" step times out (`//*[@id="regBox"]/ul[1]/li[N]/span` no longer matches). The button `//*[@id="CarrierRegistration"]/a[1]` was found when arriving through the SAFER link in the bot flow but not on a direct load or via the `safer_xfr.aspx` URL; investigate the page, panel and any iframe or modal.
- `mc_date` XPath printed empty; verify the SAFER snapshot XPaths still match.
- Sheet `Sheet1` has 6 rows (last MC 1425443); header row A-F is blank (only col G gets a header). Write full headers.
- Intermittent `NoSuchWindowException` after the first failures: Chrome session died; needs driver restart logic.

---

### Phase 1: Fix the scraper (SMS selectors) and verify headless

**Assigned to**: senior-backend-engineer
**Date Started**: 2026-11-10
**Status**: [ ] Not Started | [ ] In Progress | [x] Completed

- [x] Reproduce on a known authorized MC (e.g. 1425445 / USDOT 3865099) and dump the SMS page DOM after clicking Carrier Registration Details
- [x] Update selectors in `bot.py` for legal name, address, phone, email (prefer stable ids/labels over absolute XPaths)
- [x] Re-verify the SAFER snapshot XPaths (entity type, operating status, USDOT, MC date)
- [x] Confirm the whole flow works headless (`--headless=new`); note any FMCSA behavior difference
- [x] Extract scrape logic into a function `scrape_one(driver, mc)` returning a row list or a skip reason, no side effects
- [x] Keep popup-window switch/cleanup in `finally` (not applicable: the SMS popup step was removed)
- [x] Keep Motus failure non-fatal (`Officer(s)` empty)
- [x] Write the full header row (A-G) if missing, in `gsheets.py`

#### Phase 1 Completion Report

| Question                                 | Response |
| ---------------------------------------- | -------- |
| What was implemented?                    | SMS step removed. `scrape_one(driver, mc)` reads entity type, authority and USDOT from the SAFER snapshot using label-based selectors. `motus.get_carrier_info()` supplies legal name, address, phone, email and officers in one call; SAFER snapshot name/address/phone are the fallback. Headless Chrome (env `SAFER_BOT_HEADLESS`, default on). `insert_data` fills blank header cells A-G. |
| Were there any deviations from the plan? | Yes: the SMS "Carrier Registration Details" button now only opens motus.dot.gov, so there was nothing to re-select. Per user instruction the SMS step was dropped and Motus is the data source. Old authorized check was wrong (it compared a different cell); now uses `Operating Authority Status` text starting with `AUTHORIZED`. |
| Issues/blockers encountered?             | A bare curl to the Motus API returns 403 (Akamai); `motus.py` with its request headers works. The bot's old run (before this fix) wrote 0 rows. |
| How were issues resolved?                | Used `motus.py` as-is for the API call. Live test on MCs 1425444-1425448 (headless, local xlsx): 1 authorized row with all 7 fields, 4 correctly skipped. 42 unit tests pass (2 new for `get_carrier_info`). |
| Any technical debt introduced?           | `scrape_mc_range` still runs a single sequential browser with no retries or progress tracking (Phases 2-4). Motus phone comes as raw digits (SAFER fallback is formatted). Not yet run against the real sheet. |
| Recommendations for next phase?          | Phases 2 and 3 can run in parallel. Retry layer should treat Motus 403/429 as retryable with backoff, and leave email/officers empty after final failure. |

**Completed by**: Claude
**Date Completed**: 2026-11-10

---

### Phase 2: Progress store (SQLite) and sheet dedupe

**Assigned to**: senior-backend-engineer
**Date Started**: 2026-11-10
**Status**: [ ] Not Started | [ ] In Progress | [x] Completed

- [x] New `progress.py`: SQLite table `mc_progress(mc PRIMARY KEY, status, attempts, last_error, updated_at)`; statuses `pending`, `done`, `skipped`, `failed`
- [x] WAL mode and a per-call connection so multiple worker processes can write safely
- [x] `seed(start, end)` creates pending rows; `pending(start, end)` returns MCs still `pending` (done/skipped/failed excluded)
- [x] Mark `done` only after the row is confirmed written to the sheet (API: `mark`/`mark_many`; the Phase 4 writer calls it after `append_rows` succeeds)
- [x] On startup read the sheet's MC column and mark those MCs `done` (`gsheets.get_existing_mcs` + `ProgressStore.mark_done_from_sheet`)
- [x] `--retry-failed` support: `reset_failed(start, end)` resets `failed` rows to `pending`
- [x] Unit tests (`test_progress.py`): resume, dedupe, concurrent writers (4 spawned processes), `split_range`

#### Phase 2 Completion Report

| Question                                 | Response |
| ---------------------------------------- | -------- |
| What was implemented?                    | `progress.py` (`ProgressStore`: seed, pending, mark, mark_many, mark_done_from_sheet, reset_failed, release, counts, failed; plus `split_range` for equal sub-ranges). `gsheets.get_existing_mcs()` reads column A. |
| Were there any deviations from the plan? | `claim_range`/`next_pending` became `seed`/`pending`. `split_range` lives in `progress.py` (it replaces the copy in `multi_run.py`, which is removed in Phase 5). |
| Issues/blockers encountered?             | None. |
| How were issues resolved?                | n/a |
| Any technical debt introduced?           | Nothing is wired into `bot.py` yet (Phase 4). Default DB path `safer_progress.db` is relative to the working directory (override with `SAFER_BOT_PROGRESS_DB`). |
| Recommendations for next phase?          | Phase 4 should seed the whole range once in the orchestrator, then give each worker its own sub-range, and have only the writer call `mark(mc, DONE)` after `append_rows`. Skipped MCs can be marked by workers directly. |

**Completed by**: Claude
**Date Completed**: 2026-11-10

---

### Phase 3: Retry and backoff, graceful error handling

**Assigned to**: senior-backend-engineer
**Date Started**: 2026-11-10
**Status**: [ ] Not Started | [ ] In Progress | [x] Completed

- [x] New `retry.py`: `with_retries(fn, attempts=5, base=2, cap=60, jitter=True)`
- [x] Classify errors: retryable (Timeout, NoSuchElement on load, connection, 5xx, 429, Google API 429/5xx) vs permanent (`PermanentError`; skips like inactive/not authorized are return values, not exceptions, so they never retry)
- [x] Detect dead Chrome (`is_dead_driver`: `NoSuchWindowException`, `InvalidSessionIdException`, disconnected/not reachable): callers recreate the driver from the `on_retry` hook
- [x] Google Sheets writes: `APIError` 429/5xx classified retryable (wired in Phase 4)
- [x] After final failure: the last error is re-raised unchanged; the Phase 4 worker marks `failed` with `last_error` and continues
- [x] Handle SIGINT/SIGTERM cleanly: `install_signal_handlers()` sets `stop_event`; `with_retries` raises `Stopped` instead of sleeping or retrying (worker releases the MC to `pending`, quits drivers in Phase 4)
- [x] Unit tests (`test_retry.py`) with fake sleep

#### Phase 3 Completion Report

| Question                                 | Response |
| ---------------------------------------- | -------- |
| What was implemented?                    | `retry.py`: `with_retries`, `backoff_delay` (2s doubling, 60s cap, equal jitter), `is_retryable`, `is_dead_driver`, `PermanentError`, `Stopped`, `stop_event`, `install_signal_handlers`. 24 tests. |
| Were there any deviations from the plan? | Driver recreation and marking `failed` are done by the caller (Phase 4) through `on_retry` and the exception, not inside `retry.py`, so the module stays free of browser and database code. |
| Issues/blockers encountered?             | None. |
| How were issues resolved?                | n/a |
| Any technical debt introduced?           | Not yet wired into `bot.py`. Motus 403 is classified non-retryable (a 403 is usually a block, not a transient fault); revisit in Phase 4 if Motus 403s turn out to be intermittent. |
| Recommendations for next phase?          | Wrap `scrape_one` in `with_retries` with an `on_retry` that recreates the driver when `is_dead_driver(exc)`. Wrap the Motus call separately so a Motus failure still yields a row. Call `install_signal_handlers()` in each worker and the orchestrator. |

**Completed by**: Claude
**Date Completed**: 2026-11-10

---

### Phase 4: Resource-aware parallel orchestrator and batch writer

**Assigned to**: senior-backend-engineer
**Date Started**: 2026-11-10
**Status**: [ ] Not Started | [ ] In Progress | [x] Completed

- [x] New `resources.py`: `pick_workers(requested=None, cap=5)` = `min(cpu_count - 1, free_ram // 600MB, cap)`, minimum 1 (`psutil` installed in `botsenv/`)
- [x] Orchestrator in `bot.py` (`run_range`): split the pending MCs into equal contiguous sub-ranges (remainder spread across the first workers), one `multiprocessing` spawn-context process per worker
- [x] Each worker (`worker_main`/`process_chunk`): own headless Chrome via `DriverHolder`, loops over its pending MCs, uses `with_retries`, sends rows to a queue
- [x] Single writer process (`writer_main`/`flush_rows`): drains the queue, batches rows (10 rows or 5s), one `append_rows` call per batch, then acks the MCs as `done` in `progress.py`
- [x] If a worker dies, the orchestrator logs it and its MCs stay `pending` (no respawn; a rerun resumes them)
- [x] Rows are sorted by MC within each batch; across batches/workers they can arrive out of MC order (accepted, documented)
- [x] Keep `SAFER_BOT_OUTPUT` modes (`google`, `local`, `both`); `local` still uses `xlsx_local.py` with its lock
- [x] Keep step and MC delays configurable (`SAFER_BOT_STEP_DELAY`, `SAFER_BOT_MC_DELAY`); added `SAFER_BOT_RETRY_ATTEMPTS`, `SAFER_BOT_BATCH_SIZE`, `SAFER_BOT_BATCH_SECONDS`, `SAFER_BOT_PROGRESS_DB`

#### Phase 4 Completion Report

| Question                                 | Response |
| ---------------------------------------- | -------- |
| What was implemented?                    | `resources.pick_workers`; `gsheets.ensure_headers` and `insert_rows` (batch `append_rows`); in `bot.py`: `DriverHolder`, `process_chunk`, `worker_main`, `flush_rows`, `writer_main`, `run_range`. `scrape_mc_range`/`main` keep their old signatures. Sheet dedupe at startup, then skipped/done/failed tracking per MC. Graceful SIGINT/SIGTERM: workers finish or release the current MC, the writer ignores signals and drains the queue. 97 tests pass (22 new). |
| Were there any deviations from the plan? | No respawn of dead workers (MCs stay pending for the next run). The writer exits if the orchestrator dies. `--workers`/`--retry-failed` exist as `run_range` arguments but the CLI flags come in Phase 5. |
| Issues/blockers encountered?             | My first live test script aborted on a zsh glob (`rm -f live.*`), so the env overrides never applied and the run used the real defaults: it scraped MCs 1425444-1425463 into the real sheet (3 new rows: 1425452, 1425453, 1425459; 16 skipped; 0 failed) and created `safer_progress.db` in the project folder. No duplicates were added. |
| How were issues resolved?                | Verified the sheet (9 rows, header complete, new rows have email and officers) and reran the same range: "0 to do", sheet unchanged. The pre-existing 4 rows for MC 1425443 are older duplicates of the user's earlier data and were left untouched. |
| Any technical debt introduced?           | `multi_run.py` is now obsolete (it calls `scrape_mc_range` once per chunk, which would now each start their own workers); remove in Phase 5. `safer_progress.db` must be added to `.gitignore`. Failed MCs are only retried with `--retry-failed` (Phase 5 flag). No kill/crash test yet (Phase 6). |
| Recommendations for next phase?          | Phase 5: add `--range/--workers/--retry-failed`, remove `multi_run.py`, update `AGENTS.md`, `.gitignore`, `requirements.txt`. Phase 6: kill -9 mid-run and resume, simulate network and Chrome failures. |

**Completed by**: Claude
**Date Completed**: 2026-11-10

---

### Phase 5: CLI, cleanup, tests and docs

**Assigned to**: senior-backend-engineer
**Date Started**: 2026-11-10
**Status**: [ ] Not Started | [ ] In Progress | [x] Completed

- [x] Flags: `--range START-END` (skips the prompt), `--workers N` (override auto), `--retry-failed`; keep the interactive prompt when no range is given
- [x] Print a summary at the end: done, skipped, failed counts and failed MC list (already printed by `run_range`)
- [x] Remove `multi_run.py`; update `test_bot.py` and existing tests for the new structure
- [x] Update `AGENTS.md` (run command, new modules, env vars, gotchas such as headless and progress DB; do not print creds)
- [x] Add `safer_progress.db` and logs to `.gitignore`
- [x] Add `requirements.txt` (selenium, gspread, google-auth, openpyxl, filelock, requests, psutil, pytest)

#### Phase 5 Completion Report

| Question                                 | Response |
| ---------------------------------------- | -------- |
| What was implemented?                    | `parse_range`, `parse_args`, `main(argv=None)` in `bot.py`; `scrape_mc_range(start, end, workers, retry_failed)` forwards to `run_range`. Invalid `--range` or `--workers < 1` exits with code 2 and a message. `multi_run.py` deleted. `.gitignore` now covers the progress DB (+ WAL/SHM) and `*.log`. `requirements.txt` added. `AGENTS.md` rewritten for the new flow, modules, env vars and gotchas (including a warning to use scratch paths when testing). 108 tests pass (11 new/updated in `test_bot.py`). |
| Were there any deviations from the plan? | `main()` now takes an optional `argv` (tests pass `[]`). Existing `main()` tests were updated to expect the new keyword arguments. |
| Issues/blockers encountered?             | None. |
| How were issues resolved?                | n/a. Live CLI check ran in `local` mode with scratch DB/xlsx (env verified before running): `--range 1425450-1425461 --workers 2` gave two equal slices, 3 rows written, 9 skipped, 0 failed. The real sheet was not touched. |
| Any technical debt introduced?           | `requirements.txt` uses `>=` bounds, not pins. No Windows/Linux run of the spawn-based workers yet. |
| Recommendations for next phase?          | Phase 6: always use scratch env vars for destructive tests (kill -9, simulated failures); only the final full-range run should target the real sheet. |

**Completed by**: Claude
**Date Completed**: 2026-11-10

---

### Phase 6: End-to-end verification

**Assigned to**: senior-backend-engineer
**Date Started**: 2026-11-10
**Status**: [ ] Not Started | [ ] In Progress | [x] Completed (one open item: see report)

- [x] Run a small range (about 50 MCs) with parallel workers; confirm authorized carriers appear (scratch xlsx), no duplicates
- [x] Kill the process mid-run (`kill -9`), rerun the same range: confirm it resumes, no duplicates, nothing skipped
- [x] Simulate failures (kill Chrome/chromedriver; network-off was not simulated): confirm retries, driver restart, `failed` marking
- [x] Run `--retry-failed` and confirm failed MCs are reprocessed
- [x] Confirm worker count chosen matches the machine's resources and respects the cap
- [x] Run the full requested range (1425444-1425543) and report the row count

#### Phase 6 Completion Report

| Question                                 | Response |
| ---------------------------------------- | -------- |
| What was implemented?                    | Verification only, plus two fixes found by it. All destructive tests ran in `local` mode with scratch DB/xlsx and kills scoped to the test's own process tree. Results: (A) 50 MCs, 5 workers (8 CPUs, ~6 GB free -> 5), 77s, 9 rows, 0 failed, 0 duplicates. (B) `kill -9` at 3 rows/15 skipped/32 pending; resume did only the 32 pending MCs and ended identical to A, no duplicates. (C1) browsers killed with 5 retries: each worker retried once, recreated Chrome, 0 failed. (C2) browsers killed with 1 attempt: 5 MCs failed (those in flight), `--retry-failed` recovered all, 0 failed. Final real run 1425444-1425543: 16 done (12 new rows written), 84 skipped, 0 failed, 5 workers. |
| Were there any deviations from the plan? | Network-off was not simulated (would affect the whole machine); browser/chromedriver kills and unit tests with fake HTTP and Google API errors cover the retry paths instead. |
| Issues/blockers encountered?             | (1) First C run: a killed chromedriver surfaces as urllib3 `MaxRetryError`/`ProtocolError`, which were neither retryable nor treated as a dead driver, so each worker kept the dead browser and failed every later MC (21 failed). (2) In `local` mode a crash between write and ack could duplicate a row on resume (only Google mode deduped). (3) **Open:** between a "before" check and the end of the final real run, the 8 older rows in the real sheet (MC 1425443 x4, 1425445, 1425452, 1425453, 1425459) disappeared; the sheet now holds the header plus the 12 newly written rows. The bot code contains no delete/clear calls (`append_rows` only appends), so it was most likely a manual edit, but this could not be confirmed: the Drive API is disabled for the project so revision history was unreadable. |
| How were issues resolved?                | (1) `retry.py` now treats `urllib3.exceptions.HTTPError` as retryable and as a dead driver (+3 tests). (2) `xlsx_local.get_existing_mcs()` and `run_range` dedupe against the xlsx in `local` mode (+2 tests). 113 tests pass. (3) Left untouched; reported to the user. Version history in Google Sheets (File > Version history) can restore the old rows. |
| Any technical debt introduced?           | Progress DB still marks 1425445/1425452/1425453/1425459 as `done` although they are no longer in the sheet, so a resume will not re-scrape them (re-adding needs those MCs reset to pending). `both` mode dedupes only against the sheet. |
| Recommendations for next phase?          | None (last phase). Optional: enable the Drive API on the service account's project to allow revision checks; re-scrape the 4 missing MCs if wanted; pin dependency versions. |

**Completed by**: Claude
**Date Completed**: 2026-11-10

---

#### Notes for Future Phases

- **Config changes**: new optional flags `--workers`, `--range`, `--retry-failed`; `safer_progress.db` created in the project directory. Existing `SAFER_BOT_*` env vars unchanged.
- **New dependencies**: `psutil`, `requests` (already imported by `motus.py`); install into `botsenv/`.
- **API changes**: none (no HTTP service). Motus calls stay only in `motus.py`.
- **Database changes**: local SQLite `mc_progress` table only.
- **Documentation updates needed**: `AGENTS.md` (Phase 5). `docs-claude/core/backend-routes.md` and `webui-templates-index.md` not applicable (no routes or UI).
- **Risks**: FMCSA rate limiting at 5 parallel Chromes (tune `SAFER_BOT_MC_DELAY`); Google quota (mitigated by the batch writer); headless detection by FMCSA (verified in Phase 1).

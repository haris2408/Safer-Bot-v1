from selenium import webdriver
from selenium.webdriver.common.by import By
from selenium.webdriver.support.wait import WebDriverWait
import argparse
import multiprocessing
import os
import platform
import queue
import signal
import sys
import threading
import time

from gsheets import connect_to_google_sheet, ensure_headers, get_existing_mcs, insert_rows
from motus import get_carrier_info
from progress import DONE, FAILED, SKIPPED, ProgressStore, split_range
from resources import pick_workers
from retry import Stopped, install_signal_handlers, is_dead_driver, stop_event, with_retries
from xlsx_local import append_to_excel, get_existing_mcs as get_local_mcs

SNAPSHOT_URL = 'https://safer.fmcsa.dot.gov/CompanySnapshot.aspx'
NO_RECORD_MARKERS = ('Record Inactive', 'No record')


def _browser_preference():
    system = platform.system()
    if system == 'Windows':
        return ['edge', 'chrome', 'firefox']
    if system == 'Darwin':
        return ['chrome', 'edge', 'firefox']
    return ['chrome', 'firefox', 'edge']


def _make_driver(name, headless):
    if name == 'chrome':
        options = webdriver.ChromeOptions()
        if headless:
            options.add_argument('--headless=new')
        return webdriver.Chrome(options=options)
    if name == 'edge':
        options = webdriver.EdgeOptions()
        if headless:
            options.add_argument('--headless=new')
        return webdriver.Edge(options=options)
    options = webdriver.FirefoxOptions()
    if headless:
        options.add_argument('-headless')
    return webdriver.Firefox(options=options)


def create_driver(headless=None):
    if headless is None:
        headless = headless_default
    errors = []
    for name in _browser_preference():
        try:
            return _make_driver(name, headless)
        except Exception as e:
            errors.append(f'{name}: {e}')
    raise RuntimeError(
        'No supported browser available. Tried: ' + '; '.join(errors)
    )


creds_file = os.environ.get('SAFER_BOT_CREDS_FILE', 'creds.json')
sheet_id = os.environ.get(
    'SAFER_BOT_SHEET_ID',
    '1qPrUzboa7MI8Ixhi9SA4FIxG1u7AYWw76RMEXTC0wHk',
)
sheet_name = os.environ.get('SAFER_BOT_SHEET_NAME', 'Sheet1')
output_mode = os.environ.get('SAFER_BOT_OUTPUT', 'google').strip().lower()
local_sheet = os.environ.get('SAFER_BOT_LOCAL_SHEET', 'safer_carriers.xlsx')
step_delay = float(os.environ.get('SAFER_BOT_STEP_DELAY', '2'))
mc_delay = float(os.environ.get('SAFER_BOT_MC_DELAY', '4'))
headless_default = os.environ.get('SAFER_BOT_HEADLESS', '1').strip() not in ('0', 'false', 'no')
retry_attempts = int(os.environ.get('SAFER_BOT_RETRY_ATTEMPTS', '5'))
batch_size = int(os.environ.get('SAFER_BOT_BATCH_SIZE', '10'))
batch_seconds = float(os.environ.get('SAFER_BOT_BATCH_SECONDS', '5'))

if output_mode not in ('google', 'local', 'both'):
    print(f'Invalid SAFER_BOT_OUTPUT: {output_mode} (use google, local, or both)')
    sys.exit(1)


def log(message):
    print(message, flush=True)


def _error_text(exc):
    first_line = str(exc).splitlines()[0] if str(exc) else ''
    return f'{type(exc).__name__}: {first_line}'


def _field(driver, label):
    # Snapshot rows look like: <TH><A>Label:</A></TH><TD class="queryfield">value</TD>
    xpath = f"//th[a[normalize-space()='{label}']]/following-sibling::td[1]"
    elements = driver.find_elements(By.XPATH, xpath)
    return elements[0].text.strip() if elements else ''


def _one_line(text):
    return ', '.join(part.strip() for part in text.splitlines() if part.strip())


def scrape_one(driver, mc):
    """Scrape one MC from the SAFER snapshot.

    Returns ('ok', row) for an authorized carrier, or ('skipped', reason).
    Raises on page/driver errors so the caller can retry.
    """
    driver.get(SNAPSHOT_URL)
    time.sleep(step_delay)

    driver.find_element(By.XPATH, "//input[@id='2']").click()
    driver.find_element(By.XPATH, "//input[@id='4']").send_keys(str(mc))
    driver.find_element(By.XPATH, "//input[@type='SUBMIT']").click()
    time.sleep(step_delay)

    entity_xpath = "//th[a[normalize-space()='Entity Type:']]/following-sibling::td[1]"
    WebDriverWait(driver, 20).until(
        lambda d: d.find_elements(By.XPATH, entity_xpath)
        or any(
            marker in d.find_element(By.TAG_NAME, 'body').text
            for marker in NO_RECORD_MARKERS
        )
    )
    if not driver.find_elements(By.XPATH, entity_xpath):
        return 'skipped', 'no record'

    entity_type = _field(driver, 'Entity Type:')
    if 'CARRIER' not in entity_type or 'BROKER' in entity_type:
        return 'skipped', f'entity type {entity_type}'

    authority = _field(driver, 'Operating Authority Status:')
    if not authority.startswith('AUTHORIZED'):
        return 'skipped', 'not authorized'

    usdot = _field(driver, 'USDOT Number:')

    # No SMS step: contact details come from the Motus API (one call). If Motus
    # fails, name/address/phone fall back to the SAFER snapshot; email and
    # officers stay empty and the row is still inserted.
    info = {}
    try:
        info = get_carrier_info(usdot)
    except Exception as e:
        log(f'Motus lookup failed for USDOT {usdot}: {_error_text(e)}')

    legal_name = info.get('legal_name') or _field(driver, 'Legal Name:')
    address = info.get('address') or _one_line(_field(driver, 'Physical Address:'))
    phone = info.get('phone') or _field(driver, 'Phone:')
    email = info.get('email', '')
    officers = info.get('officers', '')

    return 'ok', [mc, usdot, legal_name, address, phone, email, officers]


class DriverHolder:
    """Owns one browser; creates it lazily and can recreate it after the session dies."""

    def __init__(self, factory=None):
        self.factory = factory or create_driver
        self.driver = None

    def get(self):
        if self.driver is None:
            self.driver = with_retries(
                self.factory,
                attempts=retry_attempts,
                retryable=lambda exc: True,
            )
        return self.driver

    def restart(self):
        self.close()

    def close(self):
        driver, self.driver = self.driver, None
        if driver is not None:
            try:
                driver.quit()
            except Exception:
                pass


def process_chunk(mcs, store, holder, out, label='w', scrape=None, stop=None, delay=None):
    """Scrape each MC with retries; skipped -> progress, ok -> queue for the writer, error -> failed."""
    scrape = scrape or scrape_one
    stop = stop or stop_event
    delay = mc_delay if delay is None else delay
    for mc in mcs:
        if stop.is_set():
            break
        log(f'[{label}] MC {mc}')

        def on_retry(exc, attempt, wait, mc=mc):
            log(f'[{label}] MC {mc} attempt {attempt} failed ({_error_text(exc)}); retry in {wait:.0f}s')
            if is_dead_driver(exc):
                holder.restart()

        try:
            status, result = with_retries(
                lambda mc=mc: scrape(holder.get(), mc),
                attempts=retry_attempts,
                on_retry=on_retry,
                stop=stop,
            )
        except Stopped:
            store.release(mc)
            break
        except Exception as exc:
            store.mark(mc, FAILED, _error_text(exc))
            log(f'[{label}] MC {mc} FAILED after retries: {_error_text(exc)}')
            if is_dead_driver(exc):
                holder.restart()
        else:
            if status == 'skipped':
                store.mark(mc, SKIPPED, result)
                log(f'[{label}] MC {mc} skipped: {result}')
            else:
                out.put(('row', mc, result))
                log(f'[{label}] MC {mc} -> {result[2] if len(result) > 2 else "ok"}')
        if delay and not stop.is_set():
            stop.wait(delay)


def worker_main(worker_id, lo, hi, out_queue, db_path):
    install_signal_handlers()
    store = ProgressStore(db_path)
    holder = DriverHolder()
    try:
        stop_event.wait(worker_id * 1.5)  # stagger browser launches
        process_chunk(store.pending(lo, hi), store, holder, out_queue, label=f'w{worker_id}')
    finally:
        holder.close()


def flush_rows(batch, sheet, store, mode=None, local_path=None):
    """Write a batch of (mc, row) to the configured outputs, then mark those MCs done."""
    if not batch:
        return
    mode = mode or output_mode
    local_path = local_path or local_sheet
    batch = sorted(batch, key=lambda item: item[0])
    mcs = [mc for mc, _ in batch]
    rows = [row for _, row in batch]
    never_stop = threading.Event()  # keep retrying writes even during shutdown
    try:
        if mode in ('google', 'both'):
            with_retries(
                lambda: insert_rows(sheet, sheet_name, rows),
                attempts=retry_attempts,
                stop=never_stop,
                on_retry=lambda exc, attempt, wait: log(
                    f'[writer] sheet write attempt {attempt} failed ({_error_text(exc)}); retry in {wait:.0f}s'
                ),
            )
        if mode in ('local', 'both'):
            for row in rows:
                with_retries(
                    lambda row=row: append_to_excel(local_path, row),
                    attempts=retry_attempts,
                    stop=never_stop,
                )
    except Exception as exc:
        for mc in mcs:
            store.mark(mc, FAILED, f'write failed: {_error_text(exc)}')
        log(f'[writer] FAILED to write MCs {mcs}: {_error_text(exc)}')
        return
    store.mark_many(mcs, DONE)
    log(f'[writer] wrote {len(rows)} row(s): MCs {mcs[0]}..{mcs[-1]}')


def writer_main(out_queue, db_path):
    """Single process that owns all output: batches rows from workers and acks them as done."""
    signal.signal(signal.SIGINT, signal.SIG_IGN)  # workers stop first; the writer drains the queue
    signal.signal(signal.SIGTERM, signal.SIG_IGN)
    store = ProgressStore(db_path)
    sheet = None
    if output_mode in ('google', 'both'):
        never_stop = threading.Event()
        sheet = with_retries(
            lambda: connect_to_google_sheet(creds_file, sheet_id),
            attempts=retry_attempts,
            stop=never_stop,
        )
        with_retries(lambda: ensure_headers(sheet, sheet_name), attempts=retry_attempts, stop=never_stop)

    parent = os.getppid()
    batch = []
    batch_started = None
    while True:
        try:
            message = out_queue.get(timeout=1)
        except queue.Empty:
            message = None
        if message is not None:
            if message[0] == 'stop':
                break
            if not batch:
                batch_started = time.monotonic()
            batch.append((message[1], message[2]))
        due = len(batch) >= batch_size or (batch and time.monotonic() - batch_started >= batch_seconds)
        if due:
            flush_rows(batch, sheet, store)
            batch = []
        if message is None and os.getppid() != parent:
            break  # orchestrator died; flush what we have and exit
    flush_rows(batch, sheet, store)


def run_range(mc_start, mc_end, workers=None, retry_failed=False, db_path=None):
    """Scrape [mc_start, mc_end] with resource-sized parallel workers; resumable and duplicate-free."""
    install_signal_handlers()
    store = ProgressStore(db_path)
    store.seed(mc_start, mc_end)
    if retry_failed:
        log(f'Reset {store.reset_failed(mc_start, mc_end)} failed MC(s) to pending')

    if output_mode in ('google', 'both'):
        sheet = with_retries(
            lambda: connect_to_google_sheet(creds_file, sheet_id),
            attempts=retry_attempts,
            stop=threading.Event(),
        )
        existing = with_retries(
            lambda: get_existing_mcs(sheet, sheet_name),
            attempts=retry_attempts,
            stop=threading.Event(),
        )
        already = store.mark_done_from_sheet(existing, mc_start, mc_end)
        if already:
            log(f'{already} MC(s) already in the sheet; skipping them')
    elif output_mode == 'local':
        already = store.mark_done_from_sheet(get_local_mcs(local_sheet), mc_start, mc_end)
        if already:
            log(f'{already} MC(s) already in {local_sheet}; skipping them')

    pending = store.pending(mc_start, mc_end)
    counts = store.counts(mc_start, mc_end)
    log(f'Range {mc_start}-{mc_end}: {len(pending)} to do, {counts["done"]} done, {counts["skipped"]} skipped, {counts["failed"]} failed')
    if not pending:
        return counts

    n_workers = min(pick_workers(workers), len(pending))
    slices = [(pending[a], pending[b]) for a, b in split_range(0, len(pending) - 1, n_workers)]
    log(f'Starting {len(slices)} worker(s): {slices}')

    ctx = multiprocessing.get_context('spawn')
    out_queue = ctx.Queue()
    writer = ctx.Process(target=writer_main, args=(out_queue, store.path))
    writer.start()
    procs = [
        ctx.Process(target=worker_main, args=(i, lo, hi, out_queue, store.path))
        for i, (lo, hi) in enumerate(slices)
    ]
    for p in procs:
        p.start()

    forwarded = False
    while any(p.is_alive() for p in procs):
        for p in procs:
            p.join(timeout=1)
        if stop_event.is_set() and not forwarded:
            log('Shutdown requested; asking workers to finish their current MC...')
            for p in procs:
                if p.is_alive():
                    p.terminate()  # SIGTERM -> worker's handler sets its stop event
            forwarded = True
    for i, p in enumerate(procs):
        if p.exitcode not in (0, None):
            log(f'Worker w{i} exited with code {p.exitcode}; its unfinished MCs stay pending')

    out_queue.put(('stop',))
    writer.join()
    if writer.exitcode not in (0, None):
        log(f'Writer exited with code {writer.exitcode}')

    counts = store.counts(mc_start, mc_end)
    log(
        f'Finished: {counts["done"]} done, {counts["skipped"]} skipped, '
        f'{counts["failed"]} failed, {counts["pending"]} pending'
    )
    for mc, error in store.failed(mc_start, mc_end)[:20]:
        log(f'  failed MC {mc}: {error}')
    return counts


def scrape_mc_range(mc_start, mc_end, workers=None, retry_failed=False):
    return run_range(mc_start, mc_end, workers=workers, retry_failed=retry_failed)


def parse_range(text):
    """Parse 'START-END' into two ints; raises ValueError with a user-facing message."""
    try:
        start, end = (int(x) for x in text.split('-'))
    except ValueError:
        raise ValueError('Invalid MC Range')
    if start > end:
        raise ValueError('Invalid Range')
    return start, end


def parse_args(argv=None):
    parser = argparse.ArgumentParser(
        description='Scrape FMCSA SAFER for authorized carriers in an MC range and write them to the sheet.',
    )
    parser.add_argument('--range', dest='mc_range', metavar='START-END',
                        help='MC range, e.g. 1425443-1425500 (skips the interactive prompt)')
    parser.add_argument('--workers', type=int, metavar='N',
                        help='parallel browsers (default: chosen from CPU/RAM, max 5)')
    parser.add_argument('--retry-failed', action='store_true',
                        help='re-run MCs marked failed in the progress database')
    args = parser.parse_args(argv)
    if args.workers is not None and args.workers < 1:
        parser.error('--workers must be at least 1')
    if args.mc_range:
        try:
            parse_range(args.mc_range)
        except ValueError as e:
            parser.error(f'--range: {e} (expected START-END with START <= END)')
    return args


def main(argv=None):
    args = parse_args(argv)
    if args.mc_range:
        mc_range_start, mc_range_end = parse_range(args.mc_range)
    else:
        while True:
            try:
                mc_range_start, mc_range_end = parse_range(input('Enter MC Range(Ex: 0000000-9999999): '))
            except ValueError as e:
                print(e)
                continue
            break

    scrape_mc_range(mc_range_start, mc_range_end, workers=args.workers, retry_failed=args.retry_failed)
    print('COMPLETED')


if __name__ == '__main__':
    main()

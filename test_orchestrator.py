import queue
import threading
from unittest.mock import MagicMock, patch

import pytest
from selenium.common.exceptions import NoSuchWindowException, TimeoutException

import bot
from progress import DONE, FAILED, PENDING, SKIPPED, ProgressStore


class FakeHolder:
    def __init__(self):
        self.restarts = 0

    def get(self):
        return 'driver'

    def restart(self):
        self.restarts += 1


@pytest.fixture(autouse=True)
def no_backoff_wait():
    with patch('retry.backoff_delay', return_value=0):
        yield


@pytest.fixture
def store(tmp_path):
    s = ProgressStore(str(tmp_path / 'p.db'))
    s.seed(1, 5)
    return s


def _run_chunk(store, scrape, mcs=None, stop=None, holder=None):
    out = queue.Queue()
    holder = holder or FakeHolder()
    bot.process_chunk(
        mcs if mcs is not None else store.pending(1, 5),
        store, holder, out, label='t', scrape=scrape, stop=stop or threading.Event(), delay=0,
    )
    items = []
    while not out.empty():
        items.append(out.get())
    return items, holder


class TestProcessChunk:
    def test_ok_goes_to_queue_and_skipped_is_recorded(self, store):
        def scrape(driver, mc):
            return ('ok', [mc, 'dot', 'name']) if mc % 2 else ('skipped', 'not authorized')

        items, _ = _run_chunk(store, scrape)
        assert [i[1] for i in items] == [1, 3, 5]
        assert store.counts(1, 5)[SKIPPED] == 2
        assert store.pending(1, 5) == [1, 3, 5]  # done only after the writer acks

    def test_retries_transient_error_then_succeeds(self, store):
        calls = {'n': 0}

        def scrape(driver, mc):
            calls['n'] += 1
            if calls['n'] < 3:
                raise TimeoutException('slow')
            return 'ok', [mc]

        items, _ = _run_chunk(store, scrape, mcs=[1])
        assert calls['n'] == 3
        assert [i[1] for i in items] == [1]

    def test_dead_driver_is_restarted_on_retry(self, store):
        calls = {'n': 0}

        def scrape(driver, mc):
            calls['n'] += 1
            if calls['n'] == 1:
                raise NoSuchWindowException('gone')
            return 'ok', [mc]

        _, holder = _run_chunk(store, scrape, mcs=[1])
        assert holder.restarts == 1

    def test_final_failure_marks_failed_and_continues(self, store):
        def scrape(driver, mc):
            if mc == 2:
                raise TimeoutException('always')
            return 'ok', [mc]

        with patch.object(bot, 'retry_attempts', 3):
            items, _ = _run_chunk(store, scrape, mcs=[1, 2, 3])
        assert [i[1] for i in items] == [1, 3]
        assert store.failed(1, 5)[0][0] == 2
        assert 'TimeoutException' in store.failed(1, 5)[0][1]

    def test_unexpected_error_fails_that_mc_only(self, store):
        def scrape(driver, mc):
            if mc == 1:
                raise ValueError('bug')
            return 'ok', [mc]

        items, _ = _run_chunk(store, scrape, mcs=[1, 2])
        assert [i[1] for i in items] == [2]
        assert store.failed(1, 5)[0][0] == 1

    def test_stop_requested_leaves_remaining_pending(self, store):
        stop = threading.Event()

        def scrape(driver, mc):
            stop.set()
            return 'ok', [mc]

        items, _ = _run_chunk(store, scrape, stop=stop)
        assert len(items) == 1
        assert store.counts(1, 5)[PENDING] == 5

    def test_stop_during_retry_releases_mc(self, store):
        stop = threading.Event()

        def scrape(driver, mc):
            stop.set()
            raise TimeoutException('slow')

        with patch('retry.backoff_delay', return_value=0.01):
            _run_chunk(store, scrape, mcs=[1], stop=stop)
        assert 1 in store.pending(1, 5)
        assert store.counts(1, 5)[FAILED] == 0


class TestFlushRows:
    def test_google_success_marks_done_in_mc_order(self, store):
        with patch('bot.insert_rows') as insert:
            bot.flush_rows([(3, ['r3']), (1, ['r1'])], 'sheet', store, mode='google')
        insert.assert_called_once_with('sheet', bot.sheet_name, [['r1'], ['r3']])
        assert store.counts(1, 5)[DONE] == 2

    def test_google_failure_marks_failed_after_retries(self, store):
        with patch('bot.insert_rows', side_effect=ConnectionError('down')) as insert, \
                patch.object(bot, 'retry_attempts', 2):
            bot.flush_rows([(1, ['r1'])], 'sheet', store, mode='google')
        assert insert.call_count == 2
        assert store.counts(1, 5)[FAILED] == 1
        assert 'write failed' in store.failed(1, 5)[0][1]

    def test_local_mode_appends_each_row_without_touching_sheet(self, store):
        with patch('bot.append_to_excel') as append, patch('bot.insert_rows') as insert:
            bot.flush_rows([(1, ['r1']), (2, ['r2'])], None, store, mode='local', local_path='x.xlsx')
        assert append.call_count == 2
        insert.assert_not_called()
        assert store.counts(1, 5)[DONE] == 2

    def test_empty_batch_is_noop(self, store):
        with patch('bot.insert_rows') as insert:
            bot.flush_rows([], 'sheet', store, mode='google')
        insert.assert_not_called()


class TestDriverHolder:
    def test_creates_lazily_once_and_recreates_after_restart(self):
        first, second = MagicMock(), MagicMock()
        factory = MagicMock(side_effect=[first, second])
        holder = bot.DriverHolder(factory)
        assert holder.get() is first
        assert holder.get() is first
        holder.restart()
        first.quit.assert_called_once()
        assert holder.get() is second

    def test_close_ignores_quit_errors(self):
        driver = MagicMock()
        driver.quit.side_effect = RuntimeError('already dead')
        holder = bot.DriverHolder(lambda: driver)
        holder.get()
        holder.close()  # must not raise
        assert holder.driver is None


class TestRunRange:
    def test_nothing_pending_when_sheet_already_has_everything(self, tmp_path):
        with patch.object(bot, 'output_mode', 'google'), \
                patch('bot.connect_to_google_sheet', return_value='sheet'), \
                patch('bot.get_existing_mcs', return_value={10, 11, 12}), \
                patch('bot.install_signal_handlers'), \
                patch('bot.multiprocessing') as mp:
            counts = bot.run_range(10, 12, db_path=str(tmp_path / 'p.db'))
        assert counts[DONE] == 3
        mp.get_context.assert_not_called()  # no workers started

    def test_sheet_dedupe_only_applies_inside_range(self, tmp_path):
        db = str(tmp_path / 'p.db')
        with patch.object(bot, 'output_mode', 'google'), \
                patch('bot.connect_to_google_sheet', return_value='sheet'), \
                patch('bot.get_existing_mcs', return_value={11, 999}), \
                patch('bot.install_signal_handlers'), \
                patch('bot.multiprocessing') as mp:
            mp.get_context.side_effect = RuntimeError('stop here')
            with pytest.raises(RuntimeError, match='stop here'):
                bot.run_range(10, 12, db_path=db)
        assert ProgressStore(db).pending(10, 12) == [10, 12]

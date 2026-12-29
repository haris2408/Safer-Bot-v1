import multiprocessing

from progress import DONE, FAILED, PENDING, SKIPPED, ProgressStore, split_range


def _store(tmp_path):
    return ProgressStore(str(tmp_path / 'progress.db'))


def _mark_worker(path, mcs):
    store = ProgressStore(path)
    for mc in mcs:
        store.mark(mc, DONE)


class TestProgressStore:
    def test_seed_creates_pending_and_is_idempotent(self, tmp_path):
        store = _store(tmp_path)
        store.seed(100, 104)
        store.mark(102, DONE)
        store.seed(100, 104)
        assert store.pending(100, 104) == [100, 101, 103, 104]
        assert store.counts(100, 104)[DONE] == 1

    def test_resume_skips_done_and_skipped(self, tmp_path):
        store = _store(tmp_path)
        store.seed(1, 5)
        store.mark(1, DONE)
        store.mark(2, SKIPPED)
        reopened = ProgressStore(store.path)
        assert reopened.pending(1, 5) == [3, 4, 5]

    def test_failed_increments_attempts_and_keeps_error(self, tmp_path):
        store = _store(tmp_path)
        store.seed(1, 1)
        store.mark(1, FAILED, 'TimeoutException')
        store.mark(1, FAILED, 'TimeoutException again')
        assert store.failed(1, 1) == [(1, 'TimeoutException again')]
        assert store.pending(1, 1) == []

    def test_reset_failed_returns_them_to_pending(self, tmp_path):
        store = _store(tmp_path)
        store.seed(1, 3)
        store.mark(2, FAILED, 'boom')
        store.mark(3, DONE)
        assert store.reset_failed(1, 3) == 1
        assert store.pending(1, 3) == [1, 2]

    def test_mark_done_from_sheet_dedupes_within_range(self, tmp_path):
        store = _store(tmp_path)
        store.seed(10, 14)
        marked = store.mark_done_from_sheet([11, 13, 999, 11], 10, 14)
        assert marked == 2
        assert store.pending(10, 14) == [10, 12, 14]

    def test_mark_done_from_sheet_works_without_seed(self, tmp_path):
        store = _store(tmp_path)
        assert store.mark_done_from_sheet([5], 1, 10) == 1
        assert store.counts(1, 10)[DONE] == 1

    def test_release_returns_to_pending_but_not_done(self, tmp_path):
        store = _store(tmp_path)
        store.seed(1, 2)
        store.mark(1, FAILED, 'x')
        store.mark(2, DONE)
        store.release(1)
        store.release(2)
        assert store.pending(1, 2) == [1]
        assert store.counts(1, 2)[DONE] == 1

    def test_counts_cover_all_statuses(self, tmp_path):
        store = _store(tmp_path)
        store.seed(1, 4)
        store.mark(1, DONE)
        store.mark(2, SKIPPED)
        store.mark(3, FAILED, 'e')
        assert store.counts(1, 4) == {PENDING: 1, DONE: 1, SKIPPED: 1, FAILED: 1}

    def test_concurrent_processes_do_not_lose_rows(self, tmp_path):
        store = _store(tmp_path)
        store.seed(1, 200)
        ctx = multiprocessing.get_context('spawn')
        chunks = split_range(1, 200, 4)
        procs = [
            ctx.Process(target=_mark_worker, args=(store.path, list(range(s, e + 1))))
            for s, e in chunks
        ]
        for p in procs:
            p.start()
        for p in procs:
            p.join()
            assert p.exitcode == 0
        assert store.counts(1, 200)[DONE] == 200
        assert store.pending(1, 200) == []


class TestSplitRange:
    def test_equal_split(self):
        assert split_range(1, 10, 5) == [(1, 2), (3, 4), (5, 6), (7, 8), (9, 10)]

    def test_remainder_goes_to_first_chunks(self):
        assert split_range(1, 7, 3) == [(1, 3), (4, 5), (6, 7)]

    def test_more_parts_than_items(self):
        assert split_range(5, 6, 5) == [(5, 5), (6, 6)]

    def test_single_item_and_zero_parts(self):
        assert split_range(9, 9, 0) == [(9, 9)]

    def test_chunks_are_contiguous_and_cover_range(self):
        chunks = split_range(1425444, 1425543, 7)
        assert chunks[0][0] == 1425444 and chunks[-1][1] == 1425543
        for (_, prev_end), (next_start, _) in zip(chunks, chunks[1:]):
            assert next_start == prev_end + 1

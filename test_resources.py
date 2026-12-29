from resources import pick_workers


class TestPickWorkers:
    def test_capped_at_five_on_big_machine(self):
        assert pick_workers(cpus=16, available_mb=32000) == 5

    def test_limited_by_cpu_leaving_one_core_free(self):
        assert pick_workers(cpus=4, available_mb=32000) == 3

    def test_limited_by_free_ram(self):
        assert pick_workers(cpus=16, available_mb=1300) == 2

    def test_never_below_one(self):
        assert pick_workers(cpus=1, available_mb=100) == 1
        assert pick_workers(cpus=2, available_mb=0) == 1

    def test_requested_overrides_auto_but_respects_cap(self):
        assert pick_workers(requested=3, cpus=2, available_mb=100) == 3
        assert pick_workers(requested=20) == 5
        assert pick_workers(requested=0) == 1

    def test_custom_cap(self):
        assert pick_workers(cap=2, cpus=16, available_mb=32000) == 2

    def test_auto_uses_real_machine_without_error(self):
        assert 1 <= pick_workers() <= 5

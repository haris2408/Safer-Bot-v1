import psutil

DEFAULT_CAP = 5
RAM_PER_WORKER_MB = 600


def pick_workers(requested=None, cap=DEFAULT_CAP, ram_per_worker_mb=RAM_PER_WORKER_MB, cpus=None, available_mb=None):
    """Decide how many parallel browser workers this machine can run.

    auto = min(cpu_count - 1, free_ram / ram_per_worker, cap), never below 1.
    `requested` (e.g. --workers) overrides the auto value but is still limited by the cap.
    cpus / available_mb can be injected for tests.
    """
    if requested is not None:
        return max(1, min(int(requested), cap))
    if cpus is None:
        cpus = psutil.cpu_count(logical=True) or 1
    if available_mb is None:
        available_mb = psutil.virtual_memory().available // (1024 * 1024)
    by_cpu = cpus - 1
    by_ram = int(available_mb // ram_per_worker_mb)
    return max(1, min(by_cpu, by_ram, cap))

"""Measure the release hasher in Linux. Run each concurrency in a fresh container."""
import json
import os
import resource
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from multiprocessing import get_context
from statistics import median, quantiles

import django
from django.contrib.auth.hashers import get_hasher, make_password


def peak_mib():
    return resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024


def worker(threads, start, output):
    baseline = peak_mib()

    def measure(_):
        samples = []
        for _ in range(12):
            start.wait(timeout=60)
            before = time.perf_counter()
            make_password("synthetic benchmark passphrase")
            samples.append((time.perf_counter() - before) * 1000)
        return samples

    with ThreadPoolExecutor(threads) as pool:
        samples = [elapsed for series in pool.map(measure, range(threads)) for elapsed in series]
    output.put((samples, peak_mib() - baseline))


if __name__ == "__main__":
    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
    django.setup()
    get_hasher().params()  # Load the native backend before measuring.
    concurrency = int(sys.argv[1])
    if concurrency not in (1, 2, 4):
        raise SystemExit("Pass 1, 2 or 4 simultaneous hashes.")
    context = get_context("fork")
    gate, output = context.Barrier(concurrency), context.Queue()
    count = min(concurrency, 2)  # Match the release's two Gunicorn workers.
    workers = [context.Process(target=worker, args=(concurrency // count, gate, output)) for _ in range(count)]
    for process in workers:
        process.start()
    for process in workers:
        process.join(120)
        if process.exitcode != 0:
            raise SystemExit("Benchmark worker failed or timed out")
    results = [output.get(timeout=5) for _ in workers]
    times = [elapsed for series, _ in results for elapsed in series]
    print(json.dumps({"concurrent": concurrency, "samples": len(times), "median_ms": round(median(times), 1),
                      "p95_ms": round(quantiles(times, n=20, method="inclusive")[18], 1),
                      "workers_peak_rss_increase_mib": round(sum(delta for _, delta in results), 1)}))

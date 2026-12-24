"""Offline original-download simulation. Workers never open the database."""

import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
from statistics import median
from threading import Lock, Semaphore

from experiments.gate_a import INTERVAL
from metron.ingestion.garmin import details, fit
from metron.persistence import activities, store
from metron.persistence.archive import read_verified


def fixtures(root):
    with closing(store.open_existing(root / store.DATABASE, read_only=True)) as db:
        rows = db.execute("""SELECT c.state,s.artifact_id,epoch(e.occurred_at-a.started_at)
            FROM metron.metron.api_attempt a JOIN metron.metron.source_artifact s USING(run_id)
            JOIN metron.metron.import_status_event e ON e.subject_id=a.run_id AND e.state='archived'
            JOIN metron.metron.import_status_event c ON c.operation_id=a.batch_id
            AND c.kind='calibration' WHERE a.kind='original' ORDER BY a.started_at""").fetchall()
        lanes = {}
        for name, artifact, latency in rows:
            source = activities.artifact(db, artifact)
            payload = read_verified(
                root, source.path, source.digest, source.size, limit=fit.MAX_BYTES
            )
            lanes.setdefault(name, []).append((latency, payload))
        return list(lanes.values())


def trial(lanes, workers, slots, interval=INTERVAL):
    network, clock, writer = Semaphore(slots), Lock(), Lock()
    next_start = 0.0

    def process(lane):
        nonlocal next_start
        results = []
        for delay, payload in lane:
            with network:
                with clock:
                    time.sleep(max(0, next_start - time.monotonic()))
                    next_start = time.monotonic() + interval
                time.sleep(delay)
            with writer:
                results.append(details.decode(fit.member(payload, "zip").data))
        return results

    start = time.monotonic()
    with ThreadPoolExecutor(max_workers=workers) as pool:
        output = list(pool.map(process, lanes))
    return output, time.monotonic() - start


def benchmark(lanes):
    if len(lanes) != 2:
        raise ValueError("expected two populated windows")
    reference = None
    for workers, slots in [(1, 1), (2, 1), (2, 2)]:
        times = []
        for _ in range(3):
            output, elapsed = trial(lanes, workers, slots)
            if reference is None:
                reference = output
            if output != reference:
                raise ValueError("decode drift")
            times.append(elapsed)
        print(
            workers,
            slots,
            "median_seconds",
            round(median(times), 3),
            "trials",
            [round(t, 3) for t in times],
            flush=True,
        )


if __name__ == "__main__":
    benchmark(fixtures(Path.home() / "metron-dev-m0043b"))

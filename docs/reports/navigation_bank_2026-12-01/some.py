"""Run chosen landers, cases, controllers and arms from closed.py (development seeds only).

Usage: some.py OUT.json LANDERS CASES SEEDS CONTROLLERS ARMS     (each is a comma-separated list)
"""
import json
import os
import sys
from multiprocessing import get_context

sys.path.insert(0, "/nav")
import closed  # noqa: E402

if __name__ == "__main__":
    out, landers, cases, seeds, controllers, arms = [sys.argv[1]] + [a.split(",") for a in sys.argv[2:7]]
    seeds = [int(s) for s in seeds]
    assert all(1101 <= s <= 1130 for s in seeds)
    jobs = [(x, c, s, k, a) for x in landers for c in cases for s in seeds for k in controllers for a in arms
            if not ("laser" in c and x != "vikram") and not ("cam" in c and not x.startswith("vikram"))]
    print(len(jobs), "missions", flush=True)
    with get_context("spawn").Pool(int(os.environ.get("WORKERS", "4"))) as pool:
        rows = list(pool.imap_unordered(closed.run, jobs, chunksize=1))
    json.dump(rows, open(out, "w"))
    closed.report(rows, len(jobs))

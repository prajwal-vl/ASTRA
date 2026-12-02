"""Check the Vikram demo with LiDAR on fixed seeds. Prints every result, including failures. Changes no settings.

Run from the project folder:  python -m scripts.check_vikram --seeds 101 102 103 104 105
LiDAR replaces Vikram's real hazard camera here, so these results say nothing about the camera.
"""
from __future__ import annotations

import argparse
import json
import time

from simulation import presets as P
from simulation.touchdown.mission import TouchdownConfig, TouchdownMission


def run(seed: int, controller: str) -> dict:
    _, d = P.build_config_dict("vikram", {"seed": seed, "controller": controller, "lidar": {"sensor": "lidar"}})
    P.check_config("touchdown", d)
    mission = TouchdownMission(TouchdownConfig.from_dict(d))
    t0 = time.perf_counter()
    mission.run()
    r = mission.result or {}
    touchdown = r.get("touchdown") or {}
    return {"seed": seed, "outcome": r.get("outcome", "no result"), "abort": touchdown.get("aborted"),
            "site_changes": mission.diversions, "landing_error_m": r.get("landing_error_m"),
            "fuel_left_kg": r.get("fuel_remaining_kg"), "simulated_s": r.get("mission_time_s"),
            "real_s": round(time.perf_counter() - t0, 1)}


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--seeds", type=int, nargs="+", default=[101, 102, 103, 104, 105])
    ap.add_argument("--controller", choices=["pid", "mpc"], default="pid")
    args = ap.parse_args()
    rows = []
    for seed in args.seeds:
        try:
            row = run(seed, args.controller)
        except Exception as e:  # noqa: BLE001 - report a failed run instead of hiding it
            row = {"seed": seed, "outcome": "error", "error": repr(e)}
        rows.append(row)
        print(json.dumps(row), flush=True)
    landed = sum(r["outcome"] == "landed" for r in rows)
    # count an ABORT only where the run says so; runs that never touched down have no ABORT result
    aborts = sum(r.get("abort") is True for r in rows)
    print(json.dumps({"runs": len(rows), "landed": landed, "aborts": aborts,
                      "max_site_changes": max((r.get("site_changes", 0) for r in rows), default=0),
                      "sensor": "lidar (replaces Vikram's camera)", "controller": args.controller}))


if __name__ == "__main__":
    main()

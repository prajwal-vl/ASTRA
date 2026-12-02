"""Vikram camera missions. Development seeds 1201-1230 only. Usage: camera_test.py OUT.json FIRST LAST [arms] [cases]

Arms: new = camera evidence, old = the old camera logic, lidar = LiDAR. All use the navigation bank and PID.
Rules, written before the first run:
  1. no errors, and every planned mission has a result
  2. no added hazard: every mission lands, 0 ABORT, and at most 2 site changes in each
  3. late hazards at 100 m and 60 m: every mission lands, and none touches down on the added hazard
  4. every landing is at most 4 m from its final site, with at least 25 kg of fuel left
Hazards at 25 m are reported but don't count towards passing, because there may not be time to avoid them.
"""
import json
import os
import sys
from multiprocessing import get_context

for k in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"):
    os.environ[k] = "1"

CASES = {"clean": None, "hazard100": 100.0, "hazard60": 60.0, "hazard25": 25.0}
ARMS = {"new": {"lidar": {"sensor": "camera", "camera_evidence": True}},
        "old": {"lidar": {"sensor": "camera", "camera_evidence": False}}, "lidar": {"lidar": {"sensor": "lidar"}}}


def run(job):
    arm, case, seed = job
    row = {"arm": arm, "case": case, "seed": seed}
    try:
        import numpy as np
        from simulation import presets as P
        from simulation.touchdown.mission import TouchdownConfig, TouchdownMission
        _, d = P.build_config_dict("vikram", {"seed": seed, "controller": os.environ.get("CTRL", "pid"), "navigation": "bank",
                                              "sensors": {"velocity_camera": True}, **ARMS[arm]})
        P.check_config("touchdown", d)
        m = TouchdownMission(TouchdownConfig.from_dict(d))
        verdicts, last, agl0, spot, before = {}, None, CASES[case], None, 0
        while m.result is None:
            if agl0 and spot is None and m._agl_true() <= agl0:
                spot = (float(m.target[0]), float(m.target[1]))
                m.inject_hazard(*spot, 6.0)
                before = m.diversions
            m.step()
            if m.last_scan is not last:
                last = m.last_scan
                s = m.site_status or {}
                v = s.get("verdict") or ("SAFE" if s.get("safe") else "unsafe" if s.get("covered") else "unseen")
                agl = m._agl_true()
                band = ">150" if agl > 160 else "80-160" if agl > 80 else "30-80" if agl > 30 else "<30"
                verdicts.setdefault(band, {}).setdefault(v, 0)
                verdicts[band][v] += 1
        r, td = m.result, m.result.get("touchdown") or {}
        pos = td.get("touchdown_position") or [0, 0, 0]
        row.update(landed=r["success"], outcome=r["outcome"], abort=bool(td.get("aborted")), changes=r["diversions"],
                   changes_after=r["diversions"] - before if spot else 0, miss=round(r["landing_error_m"], 2),
                   fuel=round(r["fuel_remaining_kg"], 1), time=r["mission_time_s"], rock=td.get("max_rock_height_under_footprint"),
                   failed=[k for k, v in (td.get("checks") or {}).items() if not v], verdicts=verdicts,
                   on_hazard=bool(spot and np.hypot(pos[0] - spot[0], pos[1] - spot[1]) < 6.0 + m.cfg.lander.footprint_radius),
                   final=(m.site_status or {}).get("verdict"), reasons=(m.site_status or {}).get("reasons"))
    except Exception as e:  # noqa: BLE001
        import traceback
        row["error"] = repr(e) + traceback.format_exc()[-600:]
    return row


if __name__ == "__main__":
    out, a, b = sys.argv[1], int(sys.argv[2]), int(sys.argv[3])
    assert 1201 <= a <= b <= 1230
    arms = (sys.argv[4] if len(sys.argv) > 4 else "new,old,lidar").split(",")
    cases = (sys.argv[5] if len(sys.argv) > 5 else ",".join(CASES)).split(",")
    jobs = [(x, c, s) for c in cases for x in arms for s in range(a, b + 1)]
    with get_context("spawn").Pool(int(os.environ.get("WORKERS", "4"))) as pool:
        rows = list(pool.imap_unordered(run, jobs, chunksize=1))
    json.dump(rows, open(out, "w"))
    print("results", len(rows), "of", len(jobs), "errors", [r["error"] for r in rows if "error" in r][:2])
    for c in cases:
        for x in arms:
            g = [r for r in rows if r["case"] == c and r["arm"] == x and "error" not in r]
            print(f"{c:10s} {x:6s} landed {sum(r['landed'] for r in g)}/{len(g)} abort {sum(r['abort'] for r in g)} on hazard "
                  f"{sum(r['on_hazard'] for r in g)} | changes {sorted(r['changes'] for r in g)} | worst error {max(r['miss'] for r in g)} m "
                  f"| least fuel {min(r['fuel'] for r in g)} kg")
    for r in sorted(rows, key=lambda r: (r["case"], r["arm"], r["seed"])):
        if r["arm"] == "new":
            print(r["case"], r["seed"], r.get("outcome"), r.get("failed"), "changes", r.get("changes"), "after", r.get("changes_after"),
                  "ABORT" if r.get("abort") else "", "ON HAZARD" if r.get("on_hazard") else "", "fuel", r.get("fuel"), "err", r.get("miss"),
                  "final", r.get("final"), r.get("reasons"), r.get("verdicts"))

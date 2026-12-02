"""Matched test of `velocimeter_reset` with the app's current sensor rules. Its pass rules were set before any mission with it ran.

1. Seed 605 (the known crash) must land.
2. Velocimeter fault only, new seeds 701-710: at least as many landings, no more wrong isolations, and no mission that
   lands without the fix may crash with it.
3. Two faults, new seeds 701-705 (velocimeter + radar, laser or TRN at 45 s or 80 s): at least as many landings and no
   more wrong isolations.
4. No errors.
"""
import json
import os
import sys
from multiprocessing import get_context

for k in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"):
    os.environ[k] = "1"


def F(ch, at, v):
    return {"channel": ch, "kind": "drift", "trigger": "time", "at": at, "value": v}


V = F("velocimeter", 20.0, 0.05)
H = {"radar": ("altimeter", 1.0), "laser": ("altimeter_laser", 1.0), "trn": ("position", 0.6)}
CASES = {"velo": [V], **{f"velo+{n}{int(t)}": [V, F(c, t, v)] for n, (c, v) in H.items() for t in (45.0, 80.0)}}
JOBS = [("velo", s) for s in (605, *range(701, 711))] + [(c, s) for c in CASES if c != "velo" for s in range(701, 706)]


def work(job):
    fix, case, seed = job
    row = {"fix": fix, "case": case, "seed": seed}
    try:
        from simulation import presets as P
        from simulation.touchdown.mission import TouchdownConfig, TouchdownMission
        _, d = P.build_config_dict("vikram", {"seed": seed, "controller": "pid", "lidar": {"sensor": "lidar"},
                                              "fault_schedule": [dict(f) for f in CASES[case]], "velocimeter_reset": fix})
        P.check_config("touchdown", d)
        m = TouchdownMission(TouchdownConfig.from_dict(d))
        assert m.cfg.velocimeter_reset is fix and not m.cfg.health_rules.robust
        m.run()
        start = {f["channel"]: f["at"] for f in CASES[case]}
        iso = {c: f["isolated"] for c, f in m.health.first.items() if "isolated" in f}
        r = m.result
        row.update(outcome=r["outcome"], abort=any(h["to"] == "ABORT" for h in r["phase_history"]),
                   isolated={c: round(t, 1) for c, t in iso.items()},
                   wrong=sorted(c for c, t in iso.items() if c not in start or t < start[c]),
                   fuel=round(r["fuel_remaining_kg"], 1), nav_error=round(r["final_position_estimation_error_m"], 1),
                   vz=round((r.get("touchdown") or {}).get("vertical_speed", float("nan")), 2))
    except Exception as e:  # noqa: BLE001
        row.update(outcome="ERROR", wrong=[], error=repr(e)[:200])
    return row


if __name__ == "__main__":
    with get_context("spawn").Pool(9) as pool:
        rows = pool.map(work, [(f, c, s) for c, s in JOBS for f in (False, True)], chunksize=1)
    for r in rows:
        print(json.dumps(r))
    by = {(r["fix"], r["case"], r["seed"]): r for r in rows}

    def total(fix, cases, seeds):
        g = [r for (f, c, s), r in by.items() if f == fix and c in cases and s in seeds]
        return len(g), sum(r["outcome"] == "landed" for r in g), sum(bool(r["wrong"]) for r in g)
    new, two = range(701, 711), [c for c in CASES if c != "velo"]
    print("\nCASE           landed now/fixed   missions with a wrong isolation now/fixed")
    for c in CASES:
        (n, a, w), (_, b, x) = total(False, [c], new), total(True, [c], new)
        print(f"{c:14s} {a}/{n} -> {b}/{n}          {w} -> {x}")
    n1, l1, w1 = total(False, ["velo"], new)
    _, l2, w2 = total(True, ["velo"], new)
    n3, l3, w3 = total(False, two, new)
    _, l4, w4 = total(True, two, new)
    worse = [s for s in new if by[(False, "velo", s)]["outcome"] == "landed" and by[(True, "velo", s)]["outcome"] != "landed"]
    checks = {"1. seed 605 lands": by[(True, "velo", 605)]["outcome"] == "landed",
              f"2. velocimeter only: landed {l1} -> {l2} of {n1}, wrong {w1} -> {w2}, newly crashed {worse}":
                  n1 == 10 and l2 >= l1 and w2 <= w1 and not worse,
              f"3. two faults: landed {l3} -> {l4} of {n3}, wrong {w3} -> {w4}": n3 == 30 and l4 >= l3 and w4 <= w3,
              "4. no errors": all(r["outcome"] != "ERROR" for r in rows)}
    for k, ok in checks.items():
        print("PASS" if ok else "FAIL", k)
    print("seed 605 now:", by[(False, "velo", 605)], "\nseed 605 fixed:", by[(True, "velo", 605)])
    print("RESULT:", "PASS" if all(checks.values()) else "FAIL")
    sys.exit(0 if all(checks.values()) else 1)

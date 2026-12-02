"""Matched test of the current app and the combined fix: velocimeter_reset + single_slowdown (one response, with a fuel check).

All missions use Vikram, PID, LiDAR, the laser and the app's current sensor rules. Every mission runs once each way:
162 missions (81 setups). Seeds 911-920 are new. Seed 605 is the known crash, so it isn't new evidence.

PASS RULES, written before any missions with the combined fix ran. Don't change them, and don't tune the fix afterwards.
  1. Seed 605 lands. Its current-app run must match the earlier replay (13.42 m/s), so the default behaviour hasn't changed.
  2. No fault, or one radar, laser or TRN fault (20 missions): no mission that is good now may become bad. Good means it
     lands without ABORT, has at least 25 kg of fuel and isolates only the faulty sensor (none if there's no fault).
  3. Velocimeter fault only (10): at least 9 land, no fewer than now, and no mission that lands now may crash. No more
     missions may have a wrong isolation, and every landing has at least 25 kg of fuel.
  4. Velocimeter + radar, laser or TRN at 30, 45 or 80 s (45): at least as many landings as now, no more missions with a
     wrong isolation, and none may run out of fuel.
  5. Velocimeter, then the laser stops at 45 s (5): at least as many landings as now, and no more missions with a wrong
     isolation.
  6. Every mission is present, with no errors.
Passing doesn't cover every fault. Even if every rule passes, each crash must be compared with its matching run. A serious
safety problem still stops the fix from being used.
"""
import hashlib
import json
import os
import pathlib
import sys
from multiprocessing import get_context

for k in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"):
    os.environ[k] = "1"


def F(ch, at, v, kind="drift"):
    return {"channel": ch, "kind": kind, "trigger": "time", "at": at, **({"value": v} if kind == "drift" else {})}


V = F("velocimeter", 20.0, 0.05)
H = {"radar": ("altimeter", 1.0), "laser": ("altimeter_laser", 1.0), "trn": ("position", 0.6)}
SINGLE = {"clean": [], **{n: [F(c, 20.0, v)] for n, (c, v) in H.items()}}
TWO = {f"velo+{n}{t}": [V, F(c, float(t), v)] for n, (c, v) in H.items() for t in (30, 45, 80)}
CASES = {**SINGLE, "velo": [V], **TWO, "velo+laser_off45": [V, F("altimeter_laser", 45.0, None, "dropout")]}
JOBS = [("velo", 605)] + [("velo", s) for s in range(911, 921)] + [(c, s) for c in CASES if c != "velo" for s in range(911, 916)]
assert len(JOBS) == len(set(JOBS)) == 81


def work(job):
    fix, case, seed = job
    row = {"fix": fix, "case": case, "seed": seed}
    try:
        from simulation import presets as P
        from simulation.touchdown.mission import TouchdownConfig, TouchdownMission
        _, d = P.build_config_dict("vikram", {
            "seed": seed, "controller": "pid", "lidar": {"sensor": "lidar"}, "fault_schedule": [dict(f) for f in CASES[case]],
            "velocimeter_reset": fix, "single_slowdown": fix})
        P.check_config("touchdown", d)
        m = TouchdownMission(TouchdownConfig.from_dict(d))
        assert m.cfg.velocimeter_reset is fix and m.cfg.single_slowdown is fix and not m.cfg.health_rules.robust
        assert m.cfg.sensors.laser_altimeter and m.cfg.health_aware_guidance
        m.run()
        start = {f["channel"]: f["at"] for f in CASES[case]}
        drift = {f["channel"] for f in CASES[case] if f["kind"] == "drift"}
        iso = {c: f["isolated"] for c, f in m.health.first.items() if "isolated" in f}
        r, td = m.result, m.result.get("touchdown") or {}
        row.update(outcome=r["outcome"], abort=any(h["to"] == "ABORT" for h in r["phase_history"]),
                   isolated={c: round(t, 1) for c, t in iso.items()},
                   wrong=sorted(c for c, t in iso.items() if c not in start or t < start[c]),
                   missed=sorted(c for c in drift if c not in iso),
                   fuel=round(float(r["fuel_remaining_kg"]), 2), time=r["mission_time_s"], changes=r["diversions"],
                   responses=len(m.guidance_adaptations), no_fuel_for_slowdown=any("Not enough fuel" in e["message"] for e in m.events),
                   nav_error=round(float(r["final_position_estimation_error_m"]), 1),
                   vz=round(float(td.get("vertical_speed", "nan")), 3), vh=round(float(td.get("horizontal_speed", "nan")), 3),
                   tilt=round(float(td.get("tilt_deg", "nan")), 1),
                   failed=[k for k, ok in (td.get("checks") or {}).items() if not ok])
    except Exception as e:  # noqa: BLE001 - report it, don't hide it
        row.update(outcome="ERROR", abort=False, wrong=[], missed=[], isolated={}, fuel=-1.0, vz=0.0, error=repr(e)[:250])
    return row


def good(r):
    return (r["outcome"] == "landed" and not r["abort"] and r["fuel"] >= 25.0 and not r["wrong"] and not r["missed"])


def main():
    here = pathlib.Path("/src")
    h = hashlib.sha256()
    for p in sorted(p for d in ("autonomy", "simulation", "shared") for p in (here / d).rglob("*.py")):
        h.update(p.relative_to(here).as_posix().encode() + p.read_bytes())
    print("code fingerprint", h.hexdigest(), "\ntest fingerprint", hashlib.sha256(pathlib.Path(__file__).read_bytes()).hexdigest(), flush=True)
    rows = []
    with get_context("spawn").Pool(9) as pool:
        for r in pool.imap_unordered(work, [(f, c, s) for c, s in JOBS for f in (False, True)]):
            rows.append(r)
            print(json.dumps(r), flush=True)
    by = {(r["fix"], r["case"], r["seed"]): r for r in rows}

    def pairs(cases, new_only=True):
        return [(by[(False, c, s)], by[(True, c, s)]) for c, s in JOBS if c in cases and (s != 605 or not new_only)]

    def land(g, i):
        return sum(p[i]["outcome"] == "landed" for p in g)

    def wrong(g, i):
        return sum(bool(p[i]["wrong"]) for p in g)

    def name(p):
        return f"{p[0]['case']}/{p[0]['seed']}"

    print("\nCASE               landed now -> fix | missions with a wrong isolation | ABORT | out of fuel | lowest fuel")
    for c in CASES:
        g = pairs([c])
        print(f"{c:18s} {land(g, 0)}/{len(g)} -> {land(g, 1)}/{len(g)} | {wrong(g, 0)} -> {wrong(g, 1)} | "
              f"{sum(p[0]['abort'] for p in g)} -> {sum(p[1]['abort'] for p in g)} | "
              f"{sum(p[0]['fuel'] <= 0 for p in g)} -> {sum(p[1]['fuel'] <= 0 for p in g)} | "
              f"{min(p[0]['fuel'] for p in g)} -> {min(p[1]['fuel'] for p in g)}")
    k0, k1 = by[(False, "velo", 605)], by[(True, "velo", 605)]
    s, v, t, o = pairs(SINGLE), pairs(["velo"]), pairs(TWO), pairs(["velo+laser_off45"])
    worse = [name(p) for p in s if good(p[0]) and not good(p[1])]
    crash = [name(p) for p in v if p[0]["outcome"] == "landed" and p[1]["outcome"] != "landed"]
    low = [name(p) for p in v if p[1]["outcome"] == "landed" and p[1]["fuel"] < 25.0]
    dry = [name(p) for p in t if p[1]["fuel"] <= 0]
    checks = [
        (f"1. seed 605 lands; current run matches the replay ({k0['vz']})", k1["outcome"] == "landed" and abs(k0["vz"] + 13.417) < 0.001),
        (f"2. no fault or one radar/laser/TRN fault: good {sum(good(p[0]) for p in s)} -> {sum(good(p[1]) for p in s)} of {len(s)}, "
         f"got worse {worse}", len(s) == 20 and not worse),
        (f"3. velocimeter only: landed {land(v, 0)} -> {land(v, 1)} of {len(v)}, wrong {wrong(v, 0)} -> {wrong(v, 1)}, "
         f"newly crashed {crash}, low fuel {low}",
         len(v) == 10 and land(v, 1) >= 9 and land(v, 1) >= land(v, 0) and wrong(v, 1) <= wrong(v, 0) and not crash and not low),
        (f"4. two faults: landed {land(t, 0)} -> {land(t, 1)} of {len(t)}, wrong {wrong(t, 0)} -> {wrong(t, 1)}, out of fuel {dry}",
         len(t) == 45 and land(t, 1) >= land(t, 0) and wrong(t, 1) <= wrong(t, 0) and not dry),
        (f"5. velocimeter + laser off: landed {land(o, 0)} -> {land(o, 1)} of {len(o)}, wrong {wrong(o, 0)} -> {wrong(o, 1)}",
         len(o) == 5 and land(o, 1) >= land(o, 0) and wrong(o, 1) <= wrong(o, 0)),
        (f"6. all {len(rows)} missions present, no errors",
         len(rows) == len(by) == 162 and all(r["outcome"] != "ERROR" for r in rows)),
    ]
    print("\nRULES")
    for text, ok in checks:
        print("PASS" if ok else "FAIL", text)
    print("\nMISSIONS THAT LAND NOW BUT NOT WITH THE FIX (review each one)")
    for p in pairs(CASES, new_only=False):
        if p[0]["outcome"] == "landed" and p[1]["outcome"] != "landed":
            print("now:", json.dumps(p[0]), "\nfix:", json.dumps(p[1]))
    print("\nRESULT:", "PASS" if all(ok for _, ok in checks) else "FAIL")
    return 0 if all(ok for _, ok in checks) else 1


if __name__ == "__main__":
    sys.exit(main())

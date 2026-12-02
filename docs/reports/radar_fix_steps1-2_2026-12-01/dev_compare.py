"""Development comparison for RADAR_FIX_PLAN.md steps 1-2. Development seeds only (501-510 are not used)."""
import json
import os
import statistics as st
from multiprocessing import get_context

for k in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"):
    os.environ[k] = "1"


def F(ch, at, v):
    return {"channel": ch, "kind": "drift", "trigger": "time", "at": at, "value": v}


V = F("velocimeter", 20.0, 0.05)
CASES = {"clean": [], "radar": [F("altimeter", 20.0, 1.0)], "laser": [F("altimeter_laser", 20.0, 1.0)],
         "trn": [F("position", 20.0, 0.6)], "velo": [V],
         "velo+radar45": [V, F("altimeter", 45.0, 1.0)], "velo+laser45": [V, F("altimeter_laser", 45.0, 1.0)],
         "velo+trn45": [V, F("position", 45.0, 0.6)], "velo+radar80": [V, F("altimeter", 80.0, 1.0)]}
RULES = {"old": {}, "vote": {"robust": True}, "vote+ekf": {"robust": True, "ekf_tiebreak": True}}
JOBS = [(r, c, s, True) for r in RULES for c in ("clean", "radar", "laser", "trn", "velo") for s in (401, 402, 403, 404, 405)]
JOBS += [(r, "velo", s, True) for r in RULES for s in (301, 302, 303)]
JOBS += [(r, c, s, True) for r in RULES for c in list(CASES)[5:] for s in (301, 401, 402)]
JOBS += [(r, "velo", s, False) for r in ("old", "vote") for s in (301, 302, 303)]
JOBS += [(r, "velo+radar45", 301, False) for r in ("old", "vote")]


def work(job):
    rule, case, seed, laser = job
    row = {"rule": rule, "case": case, "seed": seed, "laser": laser}
    try:
        from simulation import presets as P
        from simulation.touchdown.mission import TouchdownConfig, TouchdownMission
        over = {"seed": seed, "lidar": {"sensor": "lidar"}, "fault_schedule": [dict(f) for f in CASES[case]],
                "sensors": {"laser_altimeter": laser}}
        if RULES[rule]:
            over["health_rules"] = RULES[rule]
        _, d = P.build_config_dict("vikram", over)
        P.check_config("touchdown", d)
        m = TouchdownMission(TouchdownConfig.from_dict(d))
        m.run()
        faulty = {f["channel"]: f["at"] for f in CASES[case]}
        iso = {c: f["isolated"] for c, f in m.health.first.items() if "isolated" in f}
        r = m.result
        row.update(outcome=r["outcome"], abort=(r.get("touchdown") or {}).get("aborted"),
                   isolated={c: round(t, 1) for c, t in iso.items()},
                   # isolating a sensor before its own fault starts is wrong too
                   wrong=sorted(c for c, t in iso.items() if c not in faulty or t < faulty[c]),
                   missed=sorted(c for c in faulty if c not in iso or iso[c] < faulty[c]),
                   delays={c: round(t - faulty[c], 1) for c, t in iso.items() if c in faulty and t >= faulty[c]},
                   unclear=sum(e["status"] == "CANNOT_IDENTIFY" for e in m.health.events),
                   fuel=round(r["fuel_remaining_kg"], 1), time=round(r["mission_time_s"]),
                   nav=round(r["final_position_estimation_error_m"], 1))
    except Exception as e:  # noqa: BLE001 - report it, don't hide it
        row.update(outcome="ERROR", error=repr(e)[:200])
    return row


if __name__ == "__main__":
    rows = []
    with get_context("spawn").Pool(8) as pool:
        for row in pool.imap_unordered(work, JOBS):
            rows.append(row)
            print(json.dumps(row), flush=True)
    print("SUMMARY")
    groups = {}
    for x in rows:
        groups.setdefault((x["case"], x["laser"], x["rule"]), []).append(x)
    for (case, laser, rule), g in sorted(groups.items()):
        ok = [x for x in g if x["outcome"] != "ERROR"]
        d = [v for x in ok for c, v in x["delays"].items() if c == (CASES[case][-1]["channel"] if CASES[case] else None)]
        print(f"{case:13s} laser={int(laser)} {rule:8s} n={len(g)} landed={sum(x['outcome'] == 'landed' for x in g)} "
              f"aborts={sum(bool(x.get('abort')) for x in ok)} wrong={sum(bool(x['wrong']) for x in ok)} "
              f"missed={sum(bool(x['missed']) for x in ok)} unclear={sum(x['unclear'] > 0 for x in ok)} "
              f"last-fault delay={'%.1f (max %.1f)' % (st.mean(d), max(d)) if d else '-'} "
              f"min fuel={min((x['fuel'] for x in ok), default=None)} errors={len(g) - len(ok)}")
    print("DONE")

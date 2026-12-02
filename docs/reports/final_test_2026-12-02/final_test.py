"""ASTRA's unseen final test. It's run ONCE, on frozen code, with seeds 501-510 and rover terrains 4-5.

No ASTRA code or setting was chosen using these seeds or terrains. Nothing is tuned after the results are seen. If a rule
fails, that is reported. A fix would need new unseen seeds. All flights use the shipped presets' own settings.

RULES, written before the first final flight
Landers (Vikram, InSight, Mars lander), every fault case for that lander:
  L1  Every planned flight has a result, and none has an error.
  L2  No fault: every flight with the new navigation lands and isolates nothing.
  L3  The new navigation isolates a working sensor in 0 flights (PID and MPC).
  L4  PID: each lander lands at least as many flights in total as with the old filter.
  L5  PID: in each fault case, each lander lands at least as many flights as with the old filter.
  L6  PID: across all landers, the new navigation uses ABORT and runs out of fuel in no more flights than the old filter.
  L7  Vikram lands at least 98 % of its PID fault flights, and at least 98 % of its MPC fault flights.
  L8  MPC: no flight runs out of fuel, and every landing that isn't a crash is within 10 degrees of tilt.
Vikram's camera:
  C1  No hazard: every flight lands, with 0 ABORT and at most 2 site changes.
  C2  Hazard added at 100 m or 60 m: every flight lands, and none touches down on the hazard.
  C3  Every landing is within 4 m of its final site, with at least 25 kg of fuel left.
  (Hazards added at 25 m are reported, but don't decide the result.)
Rovers (Pragyan, Perseverance; simple drives and surface missions):
  R1  Every planned mission has a result, and none has an error.
  R2  No rollovers anywhere, including terrains 4-5.
  R3  No collisions on terrains 1-3.
  R4  Success: Pragyan at least 80 % on terrains 1-3, and Perseverance at least 90 % on terrains 1-2.
  (Perseverance on terrain 3 is expected to stop safely. Terrains 4-5 have never been used for tuning, so their successes and
   collisions are reported without a target.)

Usage: final.py OUT_FOLDER landers|mpc|camera|rovers
"""
import json
import os
import sys
from multiprocessing import get_context

for k in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"):
    os.environ[k] = "1"
sys.path.insert(0, "/nav")

# the shipped settings: only the seed, controller, navigation, faults and hazards change
SHIPPED = {"vikram": ("vikram", {}, {}), "insight": ("insight", {}, {}), "mars": ("astra_default_mars", {}, {})}
PID_SEEDS, MPC_SEEDS, ROVER_SEEDS = range(501, 511), range(501, 506), range(501, 504)
MPC_OTHER = ("clean", "vel_z+", "vel20_radar30", "radar20_trn30")


def cases(lander):
    import closed
    return [c for c in closed.CASES if lander == "vikram" or not ("laser" in c or "cam" in c)]


def fly(job):
    import closed
    closed.LANDERS = SHIPPED
    return closed.run(job)


def camera(job):
    import camera_test
    camera_test.ARMS = {"shipped": {}}
    os.environ["CTRL"] = job[0]
    return {**camera_test.run(("shipped", job[1], job[2])), "controller": job[0]}


def drive(job):
    import rover_ops
    key, (ok, hits, text), pid = rover_ops.run(job)
    return {"mode": job[0], "rover": pid, "terrain": job[2], "seed": job[3], "success": ok, "collisions": hits, "text": text,
            "rollover": text.startswith("rollover"), "error": hits < 0}


def jobs_for(part):
    if part == "landers":
        return fly, [(x, c, s, "pid", a) for x in SHIPPED for c in cases(x) for s in PID_SEEDS for a in ("ekf", "bank")]
    if part == "mpc":
        return fly, ([("vikram", c, s, "mpc", "bank") for c in cases("vikram") for s in MPC_SEEDS]
                     + [(x, c, s, "mpc", "bank") for x in ("insight", "mars") for c in MPC_OTHER for s in MPC_SEEDS])
    if part == "camera":
        return camera, ([("pid", c, s) for c in ("clean", "hazard100", "hazard60", "hazard25") for s in PID_SEEDS]
                        + [("mpc", c, s) for c in ("clean", "hazard100", "hazard60", "hazard25") for s in MPC_SEEDS])
    return drive, [(mode, r, t, s) for mode in ("drive", "ops") for r in ("pragyan", "perseverance") for t in (1, 2, 3, 4, 5) for s in ROVER_SEEDS]


def rule(name, ok, text=""):
    print(f"{'PASS' if ok else 'FAIL'} {name} {text}")
    return bool(ok)


def check(part, rows, planned):
    out = [rule("all results, no errors", len(rows) == planned and not any(r.get("error") for r in rows), f"{len(rows)}/{planned}")]
    good = [r for r in rows if not r.get("error")]
    if part in ("landers", "mpc"):
        new = [r for r in good if r["arm"] == "bank"]
        old = [r for r in good if r["arm"] == "ekf"]
        clean = [r for r in new if r["case"] == "clean"]
        out.append(rule("L2 no fault: all land, nothing isolated", all(r["landed"] and not r["isolated"] for r in clean), f"{sum(r['landed'] for r in clean)}/{len(clean)}"))
        wrong = [r for r in new if r["wrong"]]
        out.append(rule("L3 working sensor isolated in 0 flights", not wrong, f"{len(wrong)} of {len(new)}"))
        land = lambda g: sum(r["landed"] for r in g)
        if part == "landers":
            for x in SHIPPED:
                a, b = [r for r in old if r["lander"] == x], [r for r in new if r["lander"] == x]
                out.append(rule(f"L4 {x}: at least as many landings", land(b) >= land(a), f"old {land(a)}/{len(a)}, new {land(b)}/{len(b)}"))
            worse = []
            for x in SHIPPED:
                for c in cases(x):
                    a, b = ([r for r in g if r["lander"] == x and r["case"] == c] for g in (old, new))
                    if land(b) < land(a):
                        worse.append(f"{x}/{c}: old {land(a)}, new {land(b)} of {len(b)}")
            out.append(rule("L5 no case lands fewer", not worse, "; ".join(worse)))
            for key in ("aborted", "out_of_fuel"):
                a, b = sum(r[key] for r in old), sum(r[key] for r in new)
                out.append(rule(f"L6 {key}: no more flights", b <= a, f"old {a}, new {b}"))
        else:
            tilts = [r["tilt"] for r in new if r["landed"] and r["tilt"] is not None]
            out.append(rule("L8 no MPC flight runs out of fuel", not any(r["out_of_fuel"] for r in new), f"least fuel {min(r['fuel'] for r in new)} kg"))
            out.append(rule("L8 MPC tilt at landing at most 10 degrees", max(tilts) <= 10.0, f"worst {max(tilts):.1f}"))
        v = [r for r in new if r["lander"] == "vikram"]
        out.append(rule("L7 Vikram lands at least 98 %", land(v) >= 0.98 * len(v), f"{land(v)}/{len(v)}"))
        print(f"new navigation: landed {land(new)}/{len(new)}, used ABORT {sum(r['aborted'] for r in new)}, out of fuel {sum(r['out_of_fuel'] for r in new)}, "
              f"couldn't identify the fault {sum(bool(r['unclear']) for r in new)}")
        if old:
            print(f"old filter: landed {land(old)}/{len(old)}, working sensor isolated {sum(bool(r['wrong']) for r in old)}, ABORT {sum(r['aborted'] for r in old)}, "
                  f"out of fuel {sum(r['out_of_fuel'] for r in old)}")
        for r in new:
            if not r["landed"] or r["wrong"]:
                print("  ", r["lander"], r["controller"], r["case"], r["seed"], r["outcome"], r["failed"], "vz", r["vz"], "vh", r["vh"], "tilt", r["tilt"],
                      "fuel", r["fuel"], "nav error", r["nav_err"], "isolated", r["isolated"], "WRONG" if r["wrong"] else "")
    elif part == "camera":
        g = lambda *c: [r for r in good if r["case"] in c]
        out.append(rule("C1 no hazard", all(r["landed"] and not r["abort"] and r["changes"] <= 2 for r in g("clean")), f"{sum(r['landed'] for r in g('clean'))}/{len(g('clean'))}"))
        late = g("hazard100", "hazard60")
        out.append(rule("C2 late hazards", all(r["landed"] and not r["on_hazard"] for r in late), f"landed {sum(r['landed'] for r in late)}/{len(late)}, on hazard {sum(r['on_hazard'] for r in late)}"))
        # like the development test, hazards at 25 m are only reported
        counted = g("clean", "hazard100", "hazard60")
        out.append(rule("C3 within 4 m, at least 25 kg of fuel", all(r["miss"] <= 4.0 and r["fuel"] >= 25.0 for r in counted),
                        f"worst {max(r['miss'] for r in counted)} m, least fuel {min(r['fuel'] for r in counted)} kg"))
        for ctrl in ("pid", "mpc"):
            q = [r for r in g("hazard25") if r["controller"] == ctrl]
            print(f"hazard at 25 m ({ctrl}, reported only): landed {sum(r['landed'] for r in q)}/{len(q)}, on hazard {sum(r['on_hazard'] for r in q)}, ABORT {sum(r['abort'] for r in q)}")
        for r in good:
            if not r["landed"] or r["on_hazard"] or r["abort"]:
                print("  ", r)
    else:
        out.append(rule("R2 no rollovers anywhere", not any(r["rollover"] for r in good)))
        out.append(rule("R3 no collisions on terrains 1-3", not any(r["collisions"] for r in good if r["terrain"] <= 3)))
        for x, terrains, share in (("pragyan", (1, 2, 3), 0.8), ("perseverance", (1, 2), 0.9)):
            q = [r for r in good if r["rover"] == x and r["terrain"] in terrains]
            out.append(rule(f"R4 {x} success on terrains {terrains}", sum(r["success"] for r in q) >= share * len(q), f"{sum(r['success'] for r in q)}/{len(q)}"))
        for x in ("pragyan", "perseverance"):
            for t in (1, 2, 3, 4, 5):
                for mode in ("drive", "ops"):
                    q = [r for r in good if (r["rover"], r["terrain"], r["mode"]) == (x, t, mode)]
                    print(f"  {x:13s} terrain {t} {mode:5s}: success {sum(r['success'] for r in q)}/{len(q)}, missions with collisions {sum(r['collisions'] > 0 for r in q)}"
                          + (" (held out: never used for tuning)" if t > 3 else ""))
        for r in good:
            if not r["success"] or r["collisions"]:
                print("  ", r["mode"], r["rover"], "terrain", r["terrain"], r["seed"], r["text"][:200])
    print(f"=== {part}: {'PASSED every rule' if all(out) else 'DID NOT PASS every rule'}")


if __name__ == "__main__":
    folder, part = sys.argv[1], sys.argv[2]
    path = f"{folder}/{part}.json"
    if os.path.exists(path):
        raise SystemExit("This part has already been run. The final test runs only once.")
    open(path, "x").close()
    f, jobs = jobs_for(part)
    print(part, len(jobs), "planned", flush=True)
    rows = []
    with get_context("spawn").Pool(int(os.environ.get("WORKERS", "10"))) as pool:
        for i, r in enumerate(pool.imap_unordered(f, jobs, chunksize=1), 1):
            rows.append(r)
            if i % 100 == 0:
                print(i, "done", flush=True)
    with open(path, "w") as out:
        json.dump(rows, out)
    check(part, rows, len(jobs))

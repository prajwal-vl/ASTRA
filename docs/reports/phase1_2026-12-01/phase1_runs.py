"""Phase 1 missions and fixed checks (PHASE_1_PLAN.md, section 5). Written before any Phase 1 mission was run.

    freeze      print SHA-256 hashes of the code, this script and the plan's targets
    dev         76 development missions (seeds 301-303 and 401-405) + 1 repeated mission
    final-new   100 final missions with the new rules (seeds 501-510)
    final-old   the same 100 missions with the old rules
    check dev|final    apply the required targets to the saved rows

Everything except `freeze` stops if a frozen file has changed.
"""
import hashlib
import json
import math
import os
import pathlib
import statistics as st
import sys
from multiprocessing import get_context

for k in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"):
    os.environ[k] = "1"

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parents[2]
EARLIER = HERE.parent / "radar_fix_steps1-2_2026-12-01" / "dev_runs_and_summary.txt"
HEIGHT = ("altimeter", "altimeter_laser", "position")
FRESH = {"altimeter": 0.5, "altimeter_laser": 0.5, "position": 1.6}      # checked separately from ASTRA's own code
NEW = {"robust": True, "ekf_tiebreak": True}


def F(ch, at, v):
    return {"channel": ch, "kind": "drift", "trigger": "time", "at": at, "value": v}


RATE = {"radar": ("altimeter", 1.0), "laser": ("altimeter_laser", 1.0), "trn": ("position", 0.6)}
V = F("velocimeter", 20.0, 0.05)
SINGLE = ("radar", "laser", "trn", "velo")
CASES = {"clean": [], "velo": [V], **{n: [F(c, 20.0, v)] for n, (c, v) in RATE.items()},
         **{f"velo+{n}{int(at)}": [V, F(c, at, v)] for n, (c, v) in RATE.items() for at in (45.0, 80.0)}}
TWO = [c for c in CASES if "+" in c]
RADAR2 = ["velo+radar45", "velo+radar80"]


def jobs(stage):
    """(case, seed, laser, controller)"""
    if stage == "dev":
        s = range(401, 406)
        out = [(c, 401, True, "mpc") for c in ("clean", "radar", "velo")]
        out += [(c, x, True, "pid") for c in ("clean", *SINGLE) for x in s] + [("velo", x, True, "pid") for x in (301, 302, 303)]
        out += [(c, x, True, "pid") for c in TWO for x in s] + [(c, x, False, "pid") for c in ("velo", *RADAR2) for x in s]
        assert len(out) == len(set(out)) == 76
        return out
    s, s5 = range(501, 511), range(501, 506)
    out = [(c, x, True, "pid") for c in ("clean", *SINGLE) for x in s] + [("velo", x, False, "pid") for x in s]
    out += [(c, x, True, "pid") for c in TWO for x in s5] + [(c, x, False, "pid") for c in RADAR2 for x in s5]
    assert len(out) == len(set(out)) == 100
    return out


def hashes():
    files = [p for d in ("simulation", "autonomy", "shared") for p in (ROOT / d).rglob("*.py")]
    out = {p.relative_to(ROOT).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(files)}
    out["runner"] = hashlib.sha256(pathlib.Path(__file__).read_bytes()).hexdigest()
    plan = (ROOT / "PHASE_1_PLAN.md").read_text(encoding="utf-8")
    out["plan section 5"] = hashlib.sha256(plan[plan.index("## 5."):plan.index("## 6.")].encode()).hexdigest()
    return out


def work(job):
    rule, case, seed, laser, controller = job
    row = {"rule": rule, "case": case, "seed": seed, "laser": laser, "controller": controller}
    try:
        from simulation import presets as P
        from simulation.touchdown.mission import TouchdownConfig, TouchdownMission
        over = {"seed": seed, "lidar": {"sensor": "lidar"}, "fault_schedule": [dict(f) for f in CASES[case]],
                "sensors": {"laser_altimeter": laser}, "controller": controller}
        if rule == "new":
            over["health_rules"] = dict(NEW)
        _, d = P.build_config_dict("vikram", over)
        P.check_config("touchdown", d)
        m = TouchdownMission(TouchdownConfig.from_dict(d))
        assert m.cfg.controller == controller and m.cfg.health_aware_guidance and m.cfg.health_rules.robust == (rule == "new")

        seen, last_height, inner = {}, [], m.health.update

        def update(t, ch, *a):
            seen[ch] = t
            before = dict(m.health.status)
            changes = inner(t, ch, *a)
            for c, s in m.health.status.items():
                if c in HEIGHT and s == "ISOLATED" and before[c] != "ISOLATED":
                    if not any(o != c and o in before and m.health.status[o] != "ISOLATED" and t - seen.get(o, -1e9) <= FRESH[o]
                               for o in HEIGHT):
                        last_height.append([c, round(t, 2)])
            return changes
        m.health.update = update
        m.run()

        faulty = {f["channel"]: f["at"] for f in CASES[case]}
        iso = {c: f["isolated"] for c, f in m.health.first.items() if "isolated" in f}
        r, td = m.result, m.result.get("touchdown") or {}
        resp = [[a["t"], a.get("state"), a.get("reason")] for a in m.guidance_adaptations]
        nav = m.navigation_status() or {}
        row.update(
            outcome=r["outcome"], abort=bool(td.get("aborted")) or any(h["to"] == "ABORT" for h in r["phase_history"]),
            isolated={c: round(t, 2) for c, t in iso.items()},
            wrong=sorted(c for c, t in iso.items() if c not in faulty or t < faulty[c]),
            missed=sorted(c for c in faulty if c not in iso or iso[c] < faulty[c]),
            delays={c: t - faulty[c] for c, t in iso.items() if c in faulty and t >= faulty[c]},
            unclear=sum(e["status"] == "CANNOT_IDENTIFY" for e in m.health.events),
            last_height=last_height, sideways_lost=any(x[1] == "sideways_lost" for x in resp),
            no_safe=nav.get("no_safe_option"), responses=resp, fuel=float(r["fuel_remaining_kg"]),
            time=float(r["mission_time_s"]), nav_error=float(r["final_position_estimation_error_m"]),
            diversions=r["diversions"], touchdown=json.loads(json.dumps(td, default=str)))
        key = [[[e["t"], e["channel"], e["status"]] for e in m.health.events], resp, m.lander.pos.tolist(),
               m.lander.vel.tolist(), row["fuel"], row["time"], row["outcome"], len(m.telemetry)]
        row["digest"] = hashlib.sha256(json.dumps(key).encode()).hexdigest()
        row["valid"] = all(math.isfinite(row[k]) for k in ("fuel", "time", "nav_error")) \
            and all(math.isfinite(float(x)) for x in (*m.lander.pos, *m.lander.vel)) and bool(row["outcome"])
    except Exception as e:  # noqa: BLE001 - report it, don't hide it
        row.update(outcome="ERROR", error=repr(e)[:300])
    return row


def load(name):
    return [json.loads(x) for x in (HERE / name).read_text(encoding="utf-8-sig").splitlines() if x.startswith("{")]


def key(x):
    return x["case"], x["seed"], x["laser"], x.get("controller", "pid")


def check(stage):
    raw = load("dev_rows.txt" if stage == "dev" else "final_new_rows.txt")
    rep = [x for x in raw if x.get("repeat")]
    rows = [x for x in raw if not x.get("repeat")]
    old = [x for x in load("final_old_rows.txt")] if stage == "final" else \
        [x for x in (json.loads(y) for y in EARLIER.read_text(encoding="utf-8-sig").splitlines() if y.startswith("{")) if x["rule"] == "old"]
    old = {key(x): x for x in old}
    results = []

    def need(name, ok, detail):
        results.append(ok)
        print(f"{'PASS' if ok else 'FAIL'}  {name}: {detail}")

    def ids(g):
        return [f"{x['case']}/{x['seed']}/{'laser' if x['laser'] else 'no laser'}/{x['controller']}" for x in g] or "none"

    need("all missions present, once each", sorted(map(key, rows)) == sorted(jobs(stage)), f"{len(rows)} rows")
    bad = [x for x in rows + rep if x["outcome"] == "ERROR" or not x.get("valid")]
    need("0 program errors or invalid results", not bad, ids(bad))
    ok = [x for x in rows if x not in bad]
    pid = [x for x in ok if x["controller"] == "pid"]

    def pick(cases, laser):
        return [x for x in pid if x["case"] in cases and x["laser"] is laser]

    def landed(g):
        return sum(x["outcome"] == "landed" for x in g)

    g = [x for x in pid if x["wrong"]]
    need("0 wrong isolations (PID)", not g, [(i, x["wrong"], x["isolated"]) for i, x in zip(ids(g), g)] if g else "none")
    g = [x for x in ok if x["last_height"]]
    need("last fresh height sensor never isolated (PID and MPC)", not g, ids(g))
    g = [x for x in pick(("clean", *SINGLE), True)
         if x["outcome"] != "landed" or x["abort"] or x["fuel"] < 25.0 or x["wrong"] or x["missed"]]
    need("laser, no fault or one fault: landed, no ABORT, >= 25 kg, only the faulty sensor isolated", not g, ids(g))
    for names, limit in ((("radar",), 6.4), (("laser",), 6.4), (("trn",), 20.2)):
        d = [v for x in pick(names, True) for v in x["delays"].values()]
        need(f"average time to isolate {names[0]} <= {limit} s (single fault)", bool(d) and st.mean(d) <= limit,
             f"{st.mean(d):.2f} s, slowest {max(d):.2f} s, n={len(d)}" if d else "no isolations")
    g = [x for x in pick(("velo",), False) if x["outcome"] != "landed" or set(x["isolated"]) != {"velocimeter"} or x["wrong"]]
    need("no laser, velocimeter only: all landed, only the velocimeter isolated", not g, ids(g))
    g = pick([c for c in TWO if "trn" not in c], True)
    need("velocimeter + radar/laser: at least 80% landed", bool(g) and landed(g) >= 0.8 * len(g), f"{landed(g)}/{len(g)}")
    b = [x for x in g if x["wrong"] or (x["missed"] and not x["unclear"])]
    need("velocimeter + radar/laser: correct sensors isolated, or can't identify", not b, ids(b))

    def matched(g, name):
        m = [x for x in g if key(x) in old and old[key(x)]["outcome"] != "ERROR"]
        new_n, old_n = landed(m), landed([old[key(x)] for x in m])
        complete = len(m) == len(g)
        if stage == "dev" and not m:
            print(f"N/A   {name}: no matching old-rule runs at this stage (checked in the final run)")
        else:
            need(f"{name}: matched landings not fewer than old rules", new_n >= old_n and (stage == "dev" or complete),
                 f"new {new_n}, old {old_n}, matched {len(m)}/{len(g)}")

    g = pick([c for c in TWO if "trn" in c], True)
    b = [x for x in g if x["wrong"] or not (x["sideways_lost"] if not x["missed"] else x["unclear"])]
    need("velocimeter + TRN: sideways_lost if both isolated, otherwise can't identify; none wrong", not b, ids(b))
    matched(g, "velocimeter + TRN")
    g = pick(RADAR2, False)
    b = [x for x in g if x["wrong"] or (x["missed"] and not x["unclear"])]
    need("no laser, velocimeter + radar: only faulty sensors isolated, or can't identify", not b, ids(b))
    matched(g, "no laser, velocimeter + radar")
    if stage == "dev":
        same = [x for x in rows if rep and key(x) == key(rep[0])]
        need("repeated mission gives the same result", len(rep) == 1 and bool(same) and same[0].get("digest") == rep[0].get("digest"),
             ids(rep))
    print("\nGROUPS (all results)")
    groups = {}
    for x in rows:
        groups.setdefault((x["controller"], x["laser"], x["case"]), []).append(x)
    for (ctl, laser, case), a in sorted(groups.items()):
        g = [x for x in a if x in ok]
        o = [old[key(x)] for x in a if key(x) in old]
        last = CASES[case][-1]["channel"] if CASES[case] else None
        d = [x["delays"][last] for x in g if last in x["delays"]]
        print(f"{ctl} {case:13s} laser={int(laser)} n={len(a)} landed={landed(g)} abort={sum(x['abort'] for x in g)} "
              f"wrong={sum(bool(x['wrong']) for x in g)} missed={sum(bool(x['missed']) for x in g)} "
              f"unclear={sum(x['unclear'] > 0 for x in g)} delay={f'{st.mean(d):.1f} (max {max(d):.1f})' if d else '-'} "
              f"min_fuel={min((round(x['fuel'], 1) for x in g), default=None)} errors={len(a) - len(g)} "
              f"| old matched n={len(o)} landed={landed(o)} wrong={sum(bool(x.get('wrong')) for x in o)}")
    print("\nNEW-RULE RUNS THAT DID NOT LAND, OR HAD AN ABORT (each must be reviewed)")
    for x in ok:
        if x["outcome"] != "landed" or x["abort"]:
            o = old.get(key(x))
            print(json.dumps({k: x[k] for k in ("case", "seed", "laser", "controller", "outcome", "abort", "isolated", "unclear",
                                                "no_safe", "fuel", "nav_error", "touchdown", "responses")}
                             | {"old": {k: o.get(k) for k in ("outcome", "abort", "isolated", "fuel")} if o else "no matching run"}))
    print("\nRESULT:", "every automatic check passed (crash review still needed)" if all(results) else "NOT READY: a required check failed")


if __name__ == "__main__":
    mode = sys.argv[1]
    if mode == "freeze":
        print(json.dumps(hashes(), indent=1))
        sys.exit()
    frozen = json.loads((HERE / "frozen.json").read_text(encoding="utf-8-sig"))
    changed = sorted(k for k in frozen.keys() | hashes().keys() if frozen.get(k) != hashes().get(k))
    if changed:
        sys.exit(f"STOPPED: changed since the freeze: {changed}")
    if mode == "check":
        check(sys.argv[2])
        sys.exit()
    rule, stage = ("old", "final") if mode == "final-old" else ("new", "dev" if mode == "dev" else "final")
    todo = [(rule, *j) for j in jobs(stage)]
    with get_context("spawn").Pool(8) as pool:
        again = pool.apply_async(work, ((rule, "velo+radar45", 402, True, "pid"),)) if stage == "dev" else None
        for n, row in enumerate(pool.imap_unordered(work, todo), 1):
            print(json.dumps(row), flush=True)
        if again:
            print(json.dumps({**again.get(), "repeat": True}), flush=True)
    print("DONE", n)

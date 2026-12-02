"""Full-mission test for finishing Phase 1. Its targets are fixed in this file before any of its missions are run.

    python -m experiments.runners.phase1_finish freeze OUT      save code fingerprints first
    python -m experiments.runners.phase1_finish dev OUT         110 new-rule + 110 old-rule missions, seeds 601-605
    python -m experiments.runners.phase1_finish final OUT --crashes-reviewed
                                                                140 + 140 missions, seeds 501-510 (use them only once)

Setup: Vikram, PID, LiDAR and the laser altimeter. New rules: robust + direct_only. Each stage runs once, and its
checks run at the end. The final stage starts only if development passed, every development crash was reviewed, and
nothing has changed since the freeze. If any check fails, keep the rules off. Don't tune them and try again.

This is a smaller goal, chosen after the wider Phase 1 test failed. direct_only is slower, so its radar and laser
time limit is 15 s instead of 6.4 s. Always include both points when reporting the result.
"""
from __future__ import annotations

import hashlib
import json
import math
import os
import statistics as st
import sys
from multiprocessing import get_context
from pathlib import Path

for _k in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"):
    os.environ[_k] = "1"

ROOT = Path(__file__).resolve().parents[2]
NEW_RULES = {"robust": True, "direct_only": True}
HEIGHT = ("altimeter", "altimeter_laser", "position")
FRESH = {"altimeter": 0.5, "altimeter_laser": 0.5, "position": 1.6}      # checked separately from ASTRA's own code
RATE = {"radar": ("altimeter", 1.0), "laser": ("altimeter_laser", 1.0), "trn": ("position", 0.6)}


def _drift(ch, at, v):
    return {"channel": ch, "kind": "drift", "trigger": "time", "at": at, "value": v}


def _off(at):
    return {"channel": "altimeter_laser", "kind": "dropout", "trigger": "time", "at": at}


def _velo(at=20.0):
    return _drift("velocimeter", at, 0.05)


def _height(name, at):
    return _drift(RATE[name][0], at, RATE[name][1])


SINGLE = {"clean": [], "velo": [_velo()], "laser_off45": [_off(45.0)], **{n: [_height(n, 20.0)] for n in RATE}}
# second faults start 10 s, 25 s or 60 s after the velocimeter fault
PAIR = {f"velo+{n}{int(at)}": [_velo(), _height(n, at)] for n in ("radar", "laser") for at in (30.0, 45.0, 80.0)}
PAIR_TRN = {f"velo+trn{int(at)}": [_velo(), _height("trn", at)] for at in (30.0, 45.0, 80.0)}
OFF_HEIGHT = {f"laser_off45+{n}80": [_off(45.0), _height(n, 80.0)] for n in ("radar", "trn")}
OFF_VELO = {"velo+laser_off45": [_velo(), _off(45.0)], "velo+laser_off80": [_velo(), _off(80.0)],
            "laser_off20+velo45": [_off(20.0), _velo(45.0)]}
THREE = {f"velo+laser_off45+{n}80": [_velo(), _off(45.0), _height(n, 80.0)] for n in ("radar", "trn")}
CASES = {**SINGLE, **PAIR, **PAIR_TRN, **OFF_HEIGHT, **OFF_VELO, **THREE}


def jobs(stage: str) -> list[tuple[str, int]]:
    if stage == "dev":
        return [(c, s) for c in CASES for s in range(601, 606)]
    return [(c, s) for c in CASES for s in (range(501, 511) if c in SINGLE else range(501, 506))]


def fingerprints() -> dict:
    files = [p for d in ("simulation", "autonomy", "shared") for p in (ROOT / d).rglob("*.py")] + [Path(__file__)]
    return {p.resolve().relative_to(ROOT).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(files)}


def work(job) -> dict:
    rule, case, seed = job
    row = {"rule": rule, "case": case, "seed": seed}
    try:
        from simulation import presets as P
        from simulation.touchdown.mission import TouchdownConfig, TouchdownMission
        over = {"seed": seed, "controller": "pid", "lidar": {"sensor": "lidar"},
                "fault_schedule": [dict(f) for f in CASES[case]],
                "health_rules": dict(NEW_RULES) if rule == "new" else {"robust": False}}
        _, d = P.build_config_dict("vikram", over)
        P.check_config("touchdown", d)
        m = TouchdownMission(TouchdownConfig.from_dict(d))
        assert m.cfg.sensors.laser_altimeter and m.cfg.health_aware_guidance and m.cfg.health_rules.robust == (rule == "new")
        seen, last_height, inner = {}, [], m.health.update

        def update(t, ch, *a):
            seen[ch], before = t, dict(m.health.status)
            changes = inner(t, ch, *a)
            for c in HEIGHT:
                if m.health.status[c] == "ISOLATED" and before[c] != "ISOLATED" and not any(
                        o != c and m.health.status[o] != "ISOLATED" and t - seen.get(o, -1e9) <= FRESH[o] for o in HEIGHT):
                    last_height.append([c, round(t, 2)])
            return changes
        m.health.update = update
        m.run()
        start = {f["channel"]: f["at"] for f in CASES[case]}
        drift = {f["channel"]: f["at"] for f in CASES[case] if f["kind"] == "drift"}
        iso = {c: f["isolated"] for c, f in m.health.first.items() if "isolated" in f}
        r, td = m.result, m.result.get("touchdown") or {}
        row.update(outcome=r["outcome"], abort=any(h["to"] == "ABORT" for h in r["phase_history"]),
                   isolated={c: round(t, 2) for c, t in iso.items()},
                   wrong=sorted(c for c, t in iso.items() if c not in start or t < start[c]),
                   missed=sorted(c for c in drift if c not in iso or iso[c] < drift[c]),
                   delays={c: round(iso[c] - drift[c], 2) for c in drift if c in iso and iso[c] >= drift[c]},
                   unclear=sum(e["status"] == "CANNOT_IDENTIFY" for e in m.health.events), last_height=last_height,
                   sideways_lost=any(a.get("state") == "sideways_lost" for a in m.guidance_adaptations),
                   fuel=float(r["fuel_remaining_kg"]), time=float(r["mission_time_s"]),
                   nav_error=float(r["final_position_estimation_error_m"]),
                   touchdown={k: td.get(k) for k in ("vertical_speed", "horizontal_speed", "tilt_deg")})
        row["valid"] = all(math.isfinite(row[k]) for k in ("fuel", "time", "nav_error"))
    except Exception as e:  # noqa: BLE001 - report it, don't hide it
        row.update(outcome="ERROR", valid=False, error=repr(e)[:300])
    return row


def check(stage: str, rows: list[dict]) -> bool:
    """Apply every target. Missing missions or old-rule matches fail the test."""
    todo, results = jobs(stage), []
    new = {(r["case"], r["seed"]): r for r in rows if r["rule"] == "new"}
    old = {(r["case"], r["seed"]): r for r in rows if r["rule"] == "old"}

    def need(name, ok, detail):
        results.append(bool(ok))
        print(f"{'PASS' if ok else 'FAIL'}  {name}: {detail}")

    def ids(g):
        return [f"{r['case']}/{r['seed']}" for r in g] or "none"

    def pick(cases, src=new):
        return [r for (c, _), r in sorted(src.items()) if c in cases and r["valid"]]

    def landed(g):
        return sum(r["outcome"] == "landed" for r in g)

    need("every mission is present once", len(rows) == 2 * len(todo) and set(new) == set(old) == set(todo), f"{len(rows)} rows")
    bad = [r for r in rows if not r["valid"]]
    need("no errors or invalid results", not bad, [(r["rule"], r["case"], r["seed"], r.get("error")) for r in bad] or "none")
    good = pick(CASES)
    need("new rules: no wrong isolations", not [r for r in good if r["wrong"]], ids([r for r in good if r["wrong"]]))
    need("new rules: last fresh height sensor never isolated", not [r for r in good if r["last_height"]],
         ids([r for r in good if r["last_height"]]))
    b = [r for r in pick(SINGLE) if r["outcome"] != "landed" or r["abort"] or r["fuel"] < 25.0 or r["missed"] or r["wrong"]]
    need("no fault or one fault: landed, no ABORT, at least 25 kg of fuel, right sensor", not b, ids(b))
    for name, limit in (("radar", 15.0), ("laser", 15.0), ("trn", 20.2)):
        v = [x for r in pick([name]) for x in r["delays"].values()]
        need(f"average {name} isolation time is at most {limit} s", bool(v) and st.mean(v) <= limit,
             f"{st.mean(v):.1f} s (slowest {max(v):.1f})" if v else "none isolated")
    for title, cases, share in (("velocimeter + radar or laser", PAIR, 0.8), ("laser off + radar or TRN", OFF_HEIGHT, 0.8),
                                ("velocimeter + laser off", OFF_VELO, 0.8), ("velocimeter + TRN", PAIR_TRN, None),
                                ("three faults", THREE, None)):
        g, o = pick(cases), pick(cases, old)
        expected = sum(c in cases for c, _ in todo)
        text = f"new {landed(g)}/{len(g)}, old {landed(o)}/{len(o)}"
        if share is not None:
            need(f"{title}: at least {share:.0%} landed", len(g) == expected and landed(g) >= share * expected, text)
        if cases is not THREE:
            need(f"{title}: landings not fewer than the old rules", len(g) == len(o) == expected and landed(g) >= landed(o), text)
        else:
            print(f"INFO  {title}: {text}. No landing target: ASTRA doesn't claim to handle three faults.")
        if cases is OFF_VELO:
            b = [r for r in g if r["missed"]]
        elif cases is PAIR_TRN:
            b = [r for r in g if not (r["sideways_lost"] if not r["missed"] else r["unclear"])]
        else:
            b = [r for r in g if r["missed"] and not r["unclear"]]
        need(f"{title}: right sensors isolated, or the problem shown clearly", not b, ids(b))
    print("\nALL GROUPS")
    for c in CASES:
        g, o = pick([c]), pick([c], old)
        print(f"{c:26s} new: landed {landed(g)}/{len(g)} abort={sum(r['abort'] for r in g)} unclear={sum(r['unclear'] > 0 for r in g)} "
              f"min_fuel={min((round(r['fuel'], 1) for r in g), default=None)} | old: landed {landed(o)}/{len(o)} "
              f"wrong={sum(bool(r['wrong']) for r in o)}")
    print("\nNEW-RULE CRASHES, TIMEOUTS AND ABORTS: compare each one with its old-rule run")
    for r in good:
        if r["outcome"] != "landed" or r["abort"]:
            o = old.get((r["case"], r["seed"]), {})
            print(json.dumps({**r, "old": {k: o.get(k) for k in ("outcome", "abort", "isolated", "fuel", "touchdown")}}))
    print("\nRESULT:", "every automatic check passed; now review every crash" if all(results) else "NOT READY: keep the rules off")
    return all(results)


def main(argv: list[str]) -> int:
    if len(argv) < 2 or argv[0] not in ("freeze", "dev", "final"):
        print(__doc__)
        return 2
    stage, out = argv[0], Path(argv[1])
    out.mkdir(parents=True, exist_ok=True)
    frozen = out / "frozen.json"
    if stage == "freeze":
        if frozen.exists():
            print("STOPPED: this folder is already frozen. Use a new, empty folder.")
            return 1
        frozen.write_text(json.dumps(fingerprints(), indent=1))
        print("frozen", len(fingerprints()), "files")
        return 0
    if not frozen.exists() or json.loads(frozen.read_text()) != fingerprints():
        print("STOPPED: run `freeze` first, or the code has changed since the freeze.")
        return 1
    rows_file, result_file = out / f"{stage}_rows.jsonl", out / f"{stage}_result.json"
    if rows_file.exists():
        print("STOPPED: this stage has already been run. Each stage runs only once.")
        return 1
    if stage == "final":
        dev = out / "dev_result.json"
        if not dev.exists() or json.loads(dev.read_text()).get("passed") is not True or "--crashes-reviewed" not in argv:
            print("STOPPED: development must pass, and every crash must be reviewed (--crashes-reviewed).")
            return 1
    rows = []
    with rows_file.open("x") as f, get_context("spawn").Pool(min(8, max(1, (os.cpu_count() or 2) - 2))) as pool:
        for rule in ("new", "old"):              # new rules first, so old results can't influence them
            for row in pool.imap_unordered(work, [(rule, c, s) for c, s in jobs(stage)]):
                rows.append(row)
                f.write(json.dumps(row) + "\n")
                f.flush()
            print(f"{rule} rules finished", flush=True)
    passed = check(stage, rows)
    result_file.write_text(json.dumps({"stage": stage, "passed": passed, "missions": len(rows)}))
    return 0 if passed else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

"""Automatic tuning: look for better flight settings for one lander, then check them on different missions.

The backend runs this as a separate process: python -m experiments.runners.tune_lander JOB_DIR
It changes only the settings in TUNING_LIMITS. It never changes safety limits, site checks, hovers, sensors or the vehicle.
The best settings are offered only if, on missions not used for the search, they're at least as safe as the original
settings and clearly better. This isn't a certification or proof of real-world safety.
"""
from __future__ import annotations

import copy
import json
import os
import sys
from multiprocessing import get_context
from pathlib import Path

for _k in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"):
    os.environ[_k] = "1"

import numpy as np

from experiments.runners.report_card import save
from simulation.touchdown.tuning import DEFAULTS, TUNING_LIMITS

SEARCH_SEEDS, CHECK_SEEDS = (2001, 2002), (2101, 2102, 2103, 2104)      # only for this tool
SEARCH_CASES, CHECK_CASES = ("clean", "late_hazard"), ("clean", "late_hazard", "radar", "velocimeter")
DRIFT = {"radar": ("altimeter", 1.0), "velocimeter": ("velocimeter", 0.05)}
ROUNDS, PER_ROUND = 3, 8
HAZARD_AGL, HAZARD_RADIUS = 120.0, 6.0
NOTICE = ("Tuned and checked only in a small set of ASTRA simulations. This isn't a certification or proof of "
          "real-world safety.")


def fly(job: tuple[int, dict, str, int, dict]) -> dict:
    """One mission. `number` says which settings were used."""
    number, tuning, case, seed, config = job
    row = {"number": number, "case": case, "seed": seed}
    try:
        from simulation.touchdown.mission import TouchdownConfig, TouchdownMission
        d = copy.deepcopy(config)
        d.update(seed=seed, tuning=tuning, fault_schedule=[])
        if case in DRIFT:
            channel, rate = DRIFT[case]
            d["fault_schedule"] = [{"channel": channel, "kind": "drift", "trigger": "time", "at": 20.0, "value": rate}]
        m = TouchdownMission(TouchdownConfig.from_dict(d))
        if case == "late_hazard":
            while not m.supervisor.terminal and m._agl_true() > HAZARD_AGL:
                m.step()
            if not m.supervisor.terminal:
                m.inject_hazard(float(m.target[0]), float(m.target[1]), HAZARD_RADIUS)
        m.run()
        r, limits = m.result, m.cfg.limits
        td = r.get("touchdown") or {}
        landed = bool(r["success"])
        row.update(landed=landed, abort=any(h["to"] == "ABORT" for h in r["phase_history"]), outcome=r["outcome"],
                   fuel_kg=float(r["fuel_remaining_kg"]), fuel_share=float(r["fuel_remaining_kg"] / max(m.cfg.lander.fuel_mass, 1e-6)),
                   error_m=float(r["landing_error_m"]))
        if landed:      # the fraction of each landing limit that was used (1 = at the limit)
            row["use"] = float(max(abs(td["vertical_speed"]) / limits.max_vertical_speed,
                                   td["horizontal_speed"] / limits.max_horizontal_speed, td["tilt_deg"] / limits.max_tilt_deg))
    except Exception as e:  # noqa: BLE001 - an error counts as a failed mission
        row.update(error=repr(e)[:300], landed=False, abort=False)
    return row


def summary(rows: list[dict]) -> dict:
    good = [r for r in rows if r["landed"]]

    def mean(key):
        return round(float(np.mean([r[key] for r in good])), 3) if good else None
    return {"missions": len(rows), "landed": len(good), "aborts": sum(r["abort"] for r in rows),
            "errors": sum("error" in r for r in rows), "fuel_kg": mean("fuel_kg"), "fuel_share": mean("fuel_share"),
            "error_m": mean("error_m"), "limit_use": mean("use"),
            "worst_limit_use": round(max(r["use"] for r in good), 3) if good else None,
            "least_fuel_kg": round(min(r["fuel_kg"] for r in good), 2) if good else None}


def score(rows: list[dict]) -> float:
    """Lower is better. A crash or ABORT matters far more than fuel or accuracy."""
    total = 0.0
    for r in rows:
        total += 100.0 * (not r["landed"]) + 30.0 * r["abort"]
        if r["landed"]:
            total += 3.0 * (1.0 - r["fuel_share"]) + r["use"] + 0.1 * min(r["error_m"], 20.0)
    return total / max(len(rows), 1)


def verdict(old: list[dict], new: list[dict]) -> tuple[bool, list[str]]:
    """The rules for offering new settings, using only missions that weren't part of the search."""
    a, b = summary(old), summary(new)
    before = {(r["case"], r["seed"]): r for r in old}
    reasons = []
    if any("error" in r for r in (*old, *new)):
        reasons.append("a check mission had an error")
    lost = [f"{r['case']} seed {r['seed']}" for r in new if before[(r["case"], r["seed"])]["landed"] and not r["landed"]]
    if lost:
        reasons.append("it crashed where the original settings landed: " + ", ".join(lost))
    if any(r["abort"] and not before[(r["case"], r["seed"])]["abort"] for r in new):
        reasons.append("it used ABORT in a new mission")
    if b["landed"] == 0:
        reasons.append("it never landed")
    elif a["landed"]:
        if b["worst_limit_use"] > max(a["worst_limit_use"] + 0.05, 0.8):
            reasons.append("its worst landing was too close to a landing limit")
        if b["least_fuel_kg"] < a["least_fuel_kg"] * 0.9:
            reasons.append("it had less fuel left in its worst mission")
        better = (b["landed"] > a["landed"] or b["fuel_share"] >= a["fuel_share"] + 0.02
                  or (b["error_m"] <= a["error_m"] * 0.8 and b["fuel_share"] >= a["fuel_share"] - 0.005))
        if not better:
            reasons.append("it wasn't clearly better than the original settings")
    return not reasons, reasons


def propose(rng, centre: dict, width: float) -> dict:
    """Random settings near `centre`, always inside the limits."""
    out = {}
    for k, (lo, hi) in TUNING_LIMITS.items():
        v = centre[k] * float(np.exp(rng.normal(0, width)))
        out[k] = round(float(np.clip(v, lo, hi)), 4)
    return out


def run(folder: Path, workers: int | None = None) -> dict:
    job = json.loads((folder / "job.json").read_text())
    config = job["config"]
    start = {**DEFAULTS, **(config.get("tuning") or {})}
    search = [(c, s) for c in SEARCH_CASES for s in SEARCH_SEEDS]
    check = [(c, s) for c in CHECK_CASES for s in CHECK_SEEDS]
    status = {**{k: job[k] for k in ("id", "preset", "name", "unchecked", "created")}, "status": "running", "notice": NOTICE,
              "done": 0, "total": (1 + ROUNDS * PER_ROUND) * len(search) + 2 * len(check), "stage": "search", "start": start,
              "limits": {k: list(v) for k, v in TUNING_LIMITS.items()}, "error": None}
    save(folder, status)
    rng = np.random.default_rng(12345)          # the same settings are tried every time
    tried: list[dict] = [start]
    results: dict[int, list[dict]] = {}

    def fly_all(pool, jobs) -> list[dict]:
        rows = []
        for row in pool.imap_unordered(fly, jobs):
            rows.append(row)
            status["done"] += 1
            save(folder, status)
        return rows

    try:
        with get_context("spawn").Pool(workers or min(4, max(1, (os.cpu_count() or 2) - 2))) as pool:
            for k in range(ROUNDS + 1):
                if k:
                    best = min(results, key=lambda i: score(results[i]))
                    tried += [propose(rng, tried[best], 0.35 / k) for _ in range(PER_ROUND)]
                new = [i for i in range(len(tried)) if i not in results]
                rows = fly_all(pool, [(i, tried[i], c, s, config) for i in new for c, s in search])
                for i in new:
                    results[i] = [r for r in rows if r["number"] == i]
            best = min(results, key=lambda i: score(results[i]))
            status.update(search={"original": summary(results[0]), "best": summary(results[best]), "tried": len(tried)},
                          proposal=tried[best], stage="check")
            if best == 0:
                status.update(accepted=False, reasons=["no other settings did better in the search"], done=status["total"])
            else:
                rows = fly_all(pool, [(i, tried[i], c, s, config) for i in (0, best) for c, s in check])
                old, new_rows = [r for r in rows if r["number"] == 0], [r for r in rows if r["number"] == best]
                ok, reasons = verdict(old, new_rows)
                status.update(check={"original": summary(old), "best": summary(new_rows)}, accepted=ok, reasons=reasons,
                              rows=sorted(rows, key=lambda r: (r["case"], r["seed"], r["number"])))
        status["status"] = "completed"
    except Exception as e:  # noqa: BLE001
        status.update(status="failed", error=repr(e)[:300])
    save(folder, status)
    return status


if __name__ == "__main__":
    sys.exit(0 if run(Path(sys.argv[1]))["status"] == "completed" else 1)

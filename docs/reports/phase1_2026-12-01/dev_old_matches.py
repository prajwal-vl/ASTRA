"""Old-rule runs missing from the development comparison (PHASE_1_PLAN.md: check every crash against its matching run).

Runs whole groups, not just the crashed seeds. It uses the frozen runner's work() unchanged, development seeds only.
"""
import json
import sys
from multiprocessing import get_context

import phase1_runs as R

if __name__ == "__main__":
    frozen = json.loads((R.HERE / "frozen.json").read_text(encoding="utf-8-sig"))
    now = R.hashes()
    if frozen != now:
        sys.exit(f"STOPPED: changed since the freeze: {sorted(k for k in frozen.keys() | now.keys() if frozen.get(k) != now.get(k))}")
    have = {R.key(x) for x in (json.loads(y) for y in R.EARLIER.read_text(encoding="utf-8-sig").splitlines() if y.startswith("{"))
            if x["rule"] == "old"}
    todo = [j for j in R.jobs("dev") if j not in have
            and (j[3] == "mpc" or "trn" in j[0] and "+" in j[0] or (j[0] in R.RADAR2 and not j[2]))]
    assert len(todo) == 21, len(todo)
    new = {R.key(x): x for x in R.load("dev_rows.txt") if not x.get("repeat")}
    rows = []
    with get_context("spawn").Pool(8) as pool:
        for row in pool.imap_unordered(R.work, [("old", *j) for j in todo]):
            rows.append(row)
            print(json.dumps(row), flush=True)
    print("COMPARISON (same case, seed, laser and controller)")
    for o in sorted(rows, key=R.key):
        n = new[R.key(o)]
        print(R.key(o), "| OLD", {k: o.get(k) for k in ("outcome", "abort", "isolated", "wrong", "error")},
              "fuel", round(o.get("fuel", -1), 1), "| NEW", {k: n.get(k) for k in ("outcome", "abort", "isolated", "unclear")},
              "fuel", round(n["fuel"], 1))
        if o["controller"] == "mpc":
            for name, x in (("old", o), ("new", n)):
                t = x.get("touchdown") or {}
                print("   ", name, "touchdown:", {k: t.get(k) for k in ("vertical_speed", "horizontal_speed", "tilt_deg")},
                      "nav error", x.get("nav_error"))
    print("DONE", len(rows))

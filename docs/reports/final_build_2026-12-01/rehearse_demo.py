"""Runs the recommended demo 5 times on the running app, using its API. Uses only Python's standard library.

It checks the missions and features, but doesn't replace practising the speech or clicking through the app.
Pass rules, set before the first run. Every step must pass in every run:
  1. Lander import: passes the checks and crash warning, saves, can be set up, and is deleted afterwards
  2. Impossible start: the warning says "impossible" (it isn't flown)
  3. Radar fault: only the radar is isolated. It lands without ABORT, within 2 m, with at least 25 kg of fuel.
  4. Saved report card: it opens with a full Vikram result. Its total matches its missions, and failures are shown.
  5. AI guard: the guard switches to PID, and it lands within 2 m without ABORT
It stops if a mission is already running or paused. When it finishes, the Radar fault demo is loaded.
"""
import json
import pathlib
import sys
import time
import urllib.error
import urllib.request

API = "http://127.0.0.1:8000"
HERE = pathlib.Path(__file__).resolve().parent
RADAR = {"seed": 401, "lidar": {"sensor": "lidar"},
         "fault_schedule": [{"channel": "altimeter", "kind": "drift", "trigger": "time", "at": 20, "value": 1}]}
IMPOSSIBLE = {"seed": 101, "lidar": {"sensor": "lidar"}, "initial_position": [0, 0, 1500], "initial_velocity": [0, 0, -82.4]}
AI_GUARD = {"seed": 777, "controller": "ppo", "ppo_guard": "fallback"}


def call(method, path, body=None):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(API + path, data, {"Content-Type": "application/json"}, method=method)
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            return json.loads(r.read())
    except urllib.error.HTTPError as e:
        raise RuntimeError(f"{method} {path}: {e.code} {e.read().decode()[:200]}") from e


def fly(preset, overrides):
    call("POST", f"/api/presets/{preset}/apply", {"overrides": overrides})
    call("POST", "/api/touchdown/start", {"speed": 10})
    end = time.time() + 180
    while time.time() < end:
        t = call("GET", "/api/touchdown/telemetry")
        if t.get("result"):
            return t
        if t.get("status") == "error":
            raise RuntimeError(f"mission error: {t.get('error')}")
        time.sleep(1)
    raise RuntimeError("the mission didn't finish in 3 minutes")


def landed(r):
    return r["outcome"] == "landed" and not any(h["to"] == "ABORT" for h in r["phase_history"]) and r["landing_error_m"] <= 2.0


def lander_import(n):
    p = json.loads((HERE.parent / "build_2026-12-01" / "tested_settings.json").read_text(encoding="utf-8"))["moon"]
    p = {**p, "id": f"rehearsal_lander_{n}", "name": f"Rehearsal lander {n}"}
    if any(x["id"] == p["id"] for x in call("GET", "/api/presets")):
        raise RuntimeError(f"{p['id']} already exists, so it wasn't replaced")
    verdict = call("POST", "/api/touchdown/preflight", {"config": p["config"]})["verdict"]
    call("POST", "/api/presets/import", p)
    try:
        used = call("POST", f"/api/presets/{p['id']}/apply", {"overrides": {}})["preset"]
        summary = next(x for x in call("GET", "/api/presets") if x["id"] == p["id"])
        call("POST", "/api/presets/vikram/apply", {"overrides": RADAR})
    finally:
        call("DELETE", f"/api/presets/{p['id']}")
    gone = not any(x["id"] == p["id"] for x in call("GET", "/api/presets"))
    return verdict == "no_problem_found" and used == p["id"] and summary["custom"] and gone, f"warning={verdict}, saved, set up and deleted={gone}"


def impossible(n):
    r = call("POST", "/api/touchdown/preflight", {"preset": "vikram", "config": IMPOSSIBLE})
    return r["verdict"] == "impossible", f"warning={r['verdict']}, best-case impact={r['landing_envelope']['best_case_impact_mps']:.1f} m/s"


def radar(n):
    t = fly("vikram", RADAR)
    r = t["result"]
    isolated = sorted(c for c, v in t["sensor_health"]["channels"].items() if v["status"] == "ISOLATED")
    ok = landed(r) and isolated == ["altimeter"] and r["fuel_remaining_kg"] >= 25.0
    return ok, f"{r['outcome']}, isolated={isolated}, error={r['landing_error_m']:.2f} m, fuel={r['fuel_remaining_kg']:.1f} kg"


def report_card(n):
    c = call("GET", "/api/report-card/latest?preset=vikram")
    if not c:
        return False, "no saved report card"
    ok = c["status"] == "completed" and len(c["rows"]) == c["total"] == sum(g["runs"] for g in c["groups"]) > 0
    passed = sum(r["passed"] for r in c["rows"])
    failures = [r["label"] for r in c["rows"] if not r["passed"]]
    return ok and passed + len(failures) == c["total"], f"{passed}/{c['total']} passed; shows failures: {failures}"


def ai_guard(n):
    r = fly("astra_default_mars", AI_GUARD)["result"]
    g = r.get("ppo_guard") or {}
    return landed(r) and g.get("action") == "handed control to PID", f"{r['outcome']}, guard={g.get('action')}, error={r['landing_error_m']:.2f} m"


STEPS = [("Lander import", lander_import), ("Impossible start", impossible), ("Radar fault", radar),
         ("Saved report card", report_card), ("AI guard", ai_guard)]


def main():
    for m in ("touchdown", "rover", "moon"):
        if call("GET", f"/api/{m}/telemetry").get("status") in ("running", "paused"):
            sys.exit(f"STOPPED: a {m} mission is running or paused.")
    total = good = 0
    for n in range(1, 6):
        t0 = time.time()
        for name, step in STEPS:
            total += 1
            try:
                ok, text = step(n)
            except Exception as e:  # noqa: BLE001 - report it, don't hide it
                ok, text = False, f"error: {e}"
            good += ok
            print(f"run {n}  {'PASS' if ok else 'FAIL'}  {name}: {text}", flush=True)
        print(f"run {n} took {time.time() - t0:.0f} s", flush=True)
    call("POST", "/api/presets/vikram/apply", {"overrides": RADAR})
    print(f"RESULT: {good}/{total} steps passed. {'All 5 rehearsals passed.' if good == total else 'NOT READY.'}")
    return 0 if good == total else 1


if __name__ == "__main__":
    sys.exit(main())

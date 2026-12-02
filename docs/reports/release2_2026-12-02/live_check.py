"""Run every demo once in the real app, then save, fly and delete one custom mission. Usage: live_check.py"""
import json
import time
import urllib.error
import urllib.request

API = "http://127.0.0.1:8000"


def call(method, path, body=None):
    r = urllib.request.Request(API + path, method=method, data=None if body is None else json.dumps(body).encode(),
                               headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(r, timeout=90) as x:
            return json.loads(x.read())
    except urllib.error.HTTPError as e:
        raise SystemExit(f"{method} {path}: {e.code} {e.read()[:400]}")


def velo(rate=0.15):
    return {"channel": "velocimeter", "kind": "drift", "trigger": "time", "at": 20, "value": rate, "axis": 2}


def radar(at, rate):
    return {"channel": "altimeter", "kind": "drift", "trigger": "time", "at": at, "value": rate}


def fly(name, pid, overrides, hazard=False):
    if call("GET", "/api/touchdown/config")["status"] in ("running", "paused"):
        raise SystemExit("A mission is running, so this check stopped without changing it.")
    call("POST", f"/api/presets/{pid}/apply", {"overrides": overrides})
    call("POST", "/api/touchdown/start", {"speed": 10})
    began, added = time.time(), None
    while time.time() - began < 240:
        t = call("GET", "/api/touchdown/telemetry")
        if t.get("result"):
            break
        agl = ((t.get("frame") or {}).get("estimate") or {}).get("agl") or ((t.get("frame") or {}).get("agl"))
        if hazard and added is None and agl is not None and agl <= 118:
            added = agl
            call("POST", "/api/touchdown/inject/hazard", {"radius": 22})
        time.sleep(0.1 if hazard and added is None else 1)
    else:
        return print(f"{name}: did not finish in 4 minutes", flush=True)
    q, health = t["result"], (t.get("sensor_health") or {}).get("channels") or {}
    found = {c: round(v["first"]["isolated"], 1) for c, v in health.items() if (v.get("first") or {}).get("isolated") is not None}
    pilot = ((t.get("frame") or {}).get("controller") or {}).get("ppo") or {}
    print(f"{name}: {q['outcome']} | error {q['landing_error_m']:.2f} m | fuel {q['fuel_remaining_kg']:.1f} kg | {q['mission_time_s']:.1f} s | "
          f"site changes {q['diversions']} | isolated {found}" + (f" | hazard at {added:.0f} m" if added else "")
          + (f" | in control {pilot.get('in_control')}" if pilot else ""), flush=True)


if __name__ == "__main__":
    fly("Normal landing", "vikram", {"seed": 101})
    fly("Speed sensor fault", "vikram", {"seed": 402, "fault_schedule": [velo()]})
    fly("Two faults", "vikram", {"seed": 403, "fault_schedule": [velo(), radar(30, 0.5)]})
    fly("Radar fault", "vikram", {"seed": 401, "fault_schedule": [radar(20, 1)]})
    fly("Late hazard", "vikram", {"seed": 301}, hazard=True)
    fly("Impossible start", "vikram", {"seed": 101, "initial_position": [0, 0, 1500], "initial_velocity": [0, 0, -82.4]})
    fly("AI guard", "astra_default_mars", {"seed": 777, "controller": "ppo", "ppo_guard": "fallback"})

    doc = call("GET", "/api/missions/from/vikram")
    doc.update(id="release2_check", name="Release 2 check", faults=[{"sensor": "radar", "kind": "drift", "trigger": "time", "at": 20, "value": 1}])
    doc["environment"].update(gravity=2.0, craters=50, slope_deg=2.5)
    doc["sensors"]["laser"] = False
    doc["landing"]["seed"] = 1002
    pid = call("POST", "/api/missions", {"mission": doc})["id"]
    same = call("POST", "/api/missions/check", {"mission": call("GET", f"/api/missions/from/{pid}")})
    print("custom mission saved; only its used id stops it being saved again:", [p["path"] for p in same["problems"]] == ["id"], flush=True)
    fly("Custom mission (gravity 2.0, no laser, radar fault)", pid, {})
    call("POST", "/api/presets/vikram/apply", {"overrides": {"seed": 101}})
    print("deleted:", call("DELETE", f"/api/presets/{pid}"), flush=True)
    print("vehicles:", [p["id"] for p in call("GET", "/api/presets")])

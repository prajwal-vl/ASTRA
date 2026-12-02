"""Diagnosis only: replay the seed 605 crash (velocimeter drift) with the app's current rules. Changes nothing."""
from simulation import presets as P
from simulation.touchdown.mission import TouchdownConfig, TouchdownMission

_, d = P.build_config_dict("vikram", {"seed": 605, "controller": "pid", "lidar": {"sensor": "lidar"}, "fault_schedule": [
    {"channel": "velocimeter", "kind": "drift", "trigger": "time", "at": 20.0, "value": 0.05}]})
m = TouchdownMission(TouchdownConfig.from_dict(d))
counts = {}
update = m.ekf._update


def count(name, *a, **k):
    ok = update(name, *a, **k)
    if not k.get("dry"):
        c = counts.setdefault(name, [0, 0])
        c[0] += 1
        c[1] += not ok
    return ok


m.ekf._update = count
print("   t  phase                trueAGL  estAGL  zErr   vzErr  hErr  sigmaZ | rejected since last line: radar laser TRN velo")
last, nxt = {}, 20.0
while not m.supervisor.terminal and m.t < 200:
    m.step()
    if m.t >= nxt or m.supervisor.terminal:
        nxt += 5.0
        e, L = m.estimate(), m.lander
        rej = []
        for c in ("altimeter", "altimeter_laser", "position", "velocimeter"):
            n, r = counts.get(c, [0, 0])
            n0, r0 = last.get(c, (0, 0))
            rej.append(f"{r - r0}/{n - n0}")
            last[c] = (n, r)
        print(f"{m.t:5.1f}  {m.supervisor.phase.value:18s} {m._agl_true():8.1f} {e['agl']:8.1f} {e['p'][2] - L.pos[2]:6.1f} "
              f"{e['v'][2] - L.vel[2]:6.2f} {((e['p'][0] - L.pos[0]) ** 2 + (e['p'][1] - L.pos[1]) ** 2) ** 0.5:6.1f} {e['sigma'][2]:6.2f} | {'  '.join(rej)}")
print("\nEVENTS")
for ev in m.events:
    if ev["kind"] in ("sensor_health", "guidance", "abort", "diversion", "phase", "touchdown", "assessment"):
        print(f"{ev['t']:6.1f} {ev['kind']:13s} {ev['message'][:150]}")
print("\nRESULT", m.result["outcome"], m.result["touchdown"])

from simulation import presets as P
from simulation.rover.mission import RoverConfig, RoverMission
from simulation.touchdown.mission import TouchdownConfig, TouchdownMission

_, d = P.build_config_dict("vikram", {"seed": 301, "lidar": {"sensor": "lidar"}, "fault_schedule": [
    {"channel": "velocimeter", "kind": "drift", "trigger": "time", "at": 20.0, "value": 0.05}]})
m = TouchdownMission(TouchdownConfig.from_dict(d)); m.run()
print("VIKRAM velocimeter drift, seed 301: mission", m.result["mission_time_s"], "s")
for e in m.health.events:
    print("  ", {k: (round(v, 1) if isinstance(v, float) else v) for k, v in e.items() if k in ("t", "channel", "status", "confirmed_by", "direction")})
print("   hovers:", [(h["t0"], h["t1"], h["agl"]) for h in m.hover_log])

_, d = P.build_config_dict("perseverance", {"seed": 301, "terrain": 1})
r = RoverMission(RoverConfig.from_dict(d))
try:
    while not r.terminal:
        r.step()
    print("PERSEVERANCE seed 301:", r.result["outcome"], "| battery capacity", r.cfg.battery_capacity_wh, "Wh | energy used",
          round(r.result["energy_used_wh"], 1), "Wh | battery left", round(r.battery.soc, 3))
    for e in r.events[-5:]:
        print("  ", round(e["t"], 1), e["kind"], e["message"][:170])
finally:
    r.close()

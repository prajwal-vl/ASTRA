from simulation import presets as P
from simulation.touchdown.mission import TouchdownConfig, TouchdownMission


def F(ch, at, v):
    return {"channel": ch, "kind": "drift", "trigger": "time", "at": at, "value": v}


for seed, second in ((402, F("altimeter", 45.0, 1.0)), (301, F("position", 45.0, 0.6))):
    _, d = P.build_config_dict("vikram", {"seed": seed, "lidar": {"sensor": "lidar"}, "health_rules": {"robust": True},
                                          "fault_schedule": [F("velocimeter", 20.0, 0.05), second]})
    m = TouchdownMission(TouchdownConfig.from_dict(d))
    m.run()
    r = m.result
    td = r["touchdown"]
    print(f"\nseed {seed}, velocimeter + {second['channel']}: {r['outcome']} | failed checks:",
          [k for k, v in td["checks"].items() if not v])
    print("  vertical", round(td["vertical_speed"], 2), "horizontal", round(td["horizontal_speed"], 2), "tilt", round(td["tilt_deg"], 1),
          "slope", round(td["site_slope_deg"], 1), "rock", round(td["max_rock_height_under_footprint"], 2),
          "| site changes", m.diversions, "| landing error", round(r["landing_error_m"], 1), "m")
    print("  position error (east, north, up):", [round(float(x), 1) for x in (m.ekf.x[:3] - m.lander.pos)],
          "velocity error:", [round(float(x), 2) for x in (m.ekf.x[3:6] - m.lander.vel)])
    for a in m.guidance_adaptations:
        print("  cautious change at", a["t"], a["channel"], "descent", round(a["before"]["k_low"], 3), "->", round(a["after"]["k_low"], 3),
              "margin", a["after"]["uncertainty_k"], "slope", a["after"]["max_slope_deg"], "rock", round(a["after"]["max_rock_height"], 2))
    s = m.site_status or {}
    print("  last site check:", {k: s.get(k) for k in ("safe", "slope_deg", "max_rock_h", "relief_m", "reasons")})
    for e in [e for e in m.events if e["kind"] in ("diversion", "abort", "hover")][-5:]:
        print("   ", e["t"], e["kind"], e["message"][:120])

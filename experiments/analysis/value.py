"""Mission value calculator: is the autonomy worth its mass?

expected gain   = (p_success_astra - p_success_baseline) x mission value
mass cost       = (added hardware mass + extra propellant to land it) x cost per kg delivered
extra propellant per kg of payload from the rocket equation: (exp(Δv / (Isp g0)) - 1)
break-even      = the success-rate improvement at which gain equals mass cost
Software-only features (sensor-health monitor, guard, audit) add ~0 kg, so any improvement is net positive.
"""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np

from simulation.touchdown.environment import G0


def mission_value(mission_cost_usd: float, cost_per_kg_usd: float, added_mass_kg: float,
                  p_baseline: float, p_astra: float, descent_delta_v: float = 2000.0, isp: float = 300.0) -> dict:
    if not (0.0 <= p_baseline <= 1.0 and 0.0 <= p_astra <= 1.0):
        raise ValueError("success probabilities must be in [0, 1]")
    fuel_per_kg = float(np.exp(descent_delta_v / (isp * G0)) - 1.0)
    extra_fuel = added_mass_kg * fuel_per_kg
    mass_cost = (added_mass_kg + extra_fuel) * cost_per_kg_usd
    dp = p_astra - p_baseline
    gain = dp * mission_cost_usd
    breakeven_dp = mass_cost / mission_cost_usd if mission_cost_usd > 0 else float("inf")
    return {"success_rate_gain": round(dp, 4), "expected_gain_usd": round(gain, 2),
            "added_mass_kg": added_mass_kg, "extra_propellant_kg": round(extra_fuel, 2),
            "propellant_per_kg_added": round(fuel_per_kg, 3), "mass_cost_usd": round(mass_cost, 2),
            "net_value_usd": round(gain - mass_cost, 2), "breakeven_success_gain": round(breakeven_dp, 4),
            "worth_it": gain > mass_cost}


def evidence_success_rates(summary_path: Path) -> dict | None:
    """Monitor-on vs monitor-off landing success from the sensor-drift dataset (data/sensor_drift_dataset)."""
    if not summary_path.exists():
        return None
    s = json.loads(summary_path.read_text())
    cases = s.get("cases") or []
    n = sum(c["n"] for c in cases)
    if not n:
        return None
    on = sum(c["success_monitor_on"] * c["n"] for c in cases) / n
    off = sum(c["success_monitor_off"] * c["n"] for c in cases) / n
    return {"p_astra": round(on, 4), "p_baseline": round(off, 4), "runs": n, "source": str(summary_path)}

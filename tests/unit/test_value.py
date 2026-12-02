from pathlib import Path

import pytest

from experiments.analysis.value import evidence_success_rates, mission_value


def test_value_math_and_breakeven():
    r = mission_value(100e6, 1e6, 10.0, 0.6, 0.75, descent_delta_v=2000.0, isp=300.0)
    assert r["expected_gain_usd"] == pytest.approx(15e6)
    assert r["extra_propellant_kg"] == pytest.approx(10 * 0.973, abs=0.05)      # exp(2000/2942)-1
    assert not r["worth_it"]                       # ~19.7 kg delivered at $1M/kg costs more than the $15M gain
    cheap = mission_value(100e6, 0.5e6, 10.0, 0.6, 0.75)
    assert cheap["worth_it"] and cheap["net_value_usd"] == pytest.approx(15e6 - cheap["mass_cost_usd"])
    soft = mission_value(100e6, 1e6, 0.0, 0.6, 0.61)
    assert soft["mass_cost_usd"] == 0 and soft["worth_it"]
    with pytest.raises(ValueError):
        mission_value(1, 1, 0, 1.5, 0.5)


def test_evidence_rates_from_repo_dataset():
    ev = evidence_success_rates(Path("data/sensor_drift_dataset/summary.json"))
    assert ev is not None and ev["p_astra"] >= ev["p_baseline"]

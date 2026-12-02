import pytest

from simulation import presets as P
from simulation.touchdown.mission import TouchdownConfig, TouchdownLimits


def test_default_config_unchanged_by_limits_field():
    c = TouchdownConfig.from_dict({})
    assert c.limits == TouchdownLimits()
    assert c.preset is None


def test_vikram_preset_builds_lunar_lander():
    module, d = P.build_config_dict("vikram")
    assert module == "touchdown"
    c = TouchdownConfig.from_dict(d)
    assert c.environment == "moon" and c.planet.gravity == pytest.approx(1.625)
    assert c.lander.max_thrust == 3200.0
    assert c.limits.max_vertical_speed == 2.0 and c.limits.max_horizontal_speed == 0.5
    assert c.preset == "vikram"
    assert 1.0 < P.thrust_to_weight(d) < 3.0


def test_overrides_merge_deeply():
    _, d = P.build_config_dict("insight", {"lander": {"fuel_mass": 99.0}})
    c = TouchdownConfig.from_dict(d)
    assert c.lander.fuel_mass == 99.0 and c.lander.max_thrust == 3624.0


def test_rover_presets_scale_torque_and_time():
    p = P.get_preset("pragyan")
    assert p["config"]["wheel_torque"] == pytest.approx(8.0 * 26 / 64 * 0.09 / 0.16, abs=0.01)      # scaled by mass and wheel size
    assert p["time_scale"] == pytest.approx(40.0)


def test_custom_preset_roundtrip(tmp_path):
    p = {"id": "my_lander", "module": "touchdown", "name": "Mine",
         "config": {"environment": "moon", "lander": {"dry_mass": 500.0, "fuel_mass": 100.0, "max_thrust": 2500.0}}}
    saved = P.save_custom(p, tmp_path)
    assert saved["custom"] and P.get_preset("my_lander", tmp_path)["config"]["lander"]["dry_mass"] == 500.0
    assert P.delete_custom("my_lander", tmp_path)
    with pytest.raises(ValueError):
        P.validate_preset({**p, "id": "vikram"})
    with pytest.raises(ValueError):
        P.validate_preset({**p, "config": {"lander": {"max_thrust": -1}}})

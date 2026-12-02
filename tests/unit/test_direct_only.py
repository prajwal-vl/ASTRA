"""Phase 1 finish: height sensors are judged only by direct comparison, and only for the tested Vikram setup."""
import pytest

from autonomy.fault_detection.robust_health import HealthRules, RobustSensorHealthMonitor
from autonomy.fault_detection.sensor_health import MONITORED
from simulation import presets as P
from tests.unit.test_robust_health import Feed, _drift


def feed(bias=lambda s, t: 0.0, direct=True, channels=None):
    f = Feed(bias)
    f.m.rules.ekf_tiebreak, f.m.rules.direct_only = True, direct
    if channels:
        f.m = RobustSensorHealthMonitor(HealthRules(robust=True, ekf_tiebreak=True, direct_only=direct), channels)
    return f


def test_off_by_default():
    assert HealthRules().direct_only is False


def test_unnoticed_velocimeter_drift_cannot_make_a_working_sensor_look_wrong():
    # The radar drifts. An unnoticed velocimeter fault has pulled the EKF off, so the working laser and TRN
    # disagree with the EKF, but the radar seems to agree with it.
    lean = {"altimeter_laser": -4.0, "position": -4.0}
    assert "altimeter_laser" in feed(_drift("altimeter", 1.0), direct=False).run(35, lean=lean).isolated      # the problem
    assert feed(_drift("altimeter", 1.0)).run(35, lean=lean).isolated == ["altimeter"]


@pytest.mark.parametrize("sign", [1.0, -1.0])
@pytest.mark.parametrize("sensor", ["altimeter", "altimeter_laser", "position"])
def test_three_sensors_still_find_the_faulty_one(sensor, sign):
    assert feed(_drift(sensor, sign)).run(45).isolated == [sensor]


@pytest.mark.parametrize("missing", ["altimeter", "altimeter_laser", "position"])
def test_two_sensors_never_lead_to_a_guess(missing):
    for faulty in {"altimeter", "altimeter_laser", "position"} - {missing}:
        f = feed(_drift(faulty, 1.0)).run(45, lean={faulty: 4.0}, silent=(missing,))
        assert f.isolated == [] and f.m.unclear, (missing, faulty)


def test_no_laser_never_leads_to_a_guess():
    f = feed(_drift("altimeter", 1.0), channels=MONITORED).run(45, lean={"altimeter": 4.0}, silent=("altimeter_laser",))
    assert f.isolated == [] and f.m.unclear


# ------------------------------------------------------------------ which missions use the rules
LIDAR = {"navigation": "ekf", "lidar": {"sensor": "lidar"}}      # these rules are only for the old filter


def test_the_switch_is_off():
    assert P.VIKRAM_RULES_READY is False
    assert "health_rules" not in P.build_config_dict("vikram", LIDAR)[1]


def test_only_the_tested_vikram_setup_gets_the_rules(monkeypatch):
    monkeypatch.setattr(P, "VIKRAM_RULES_READY", True)
    fault = {"channel": "altimeter", "kind": "drift", "trigger": "time", "at": 20.0, "value": 1.0}
    same = {**LIDAR, "seed": 7, "fault_schedule": [fault], "controller": "pid", "initial_velocity": [8, -4, -30],
            "terrain": {"hazard_at_target": False}, "enable_diversion": True}
    for over in (LIDAR, same):
        _, d = P.build_config_dict("vikram", over)
        assert d["health_rules"] == P.VIKRAM_RULES
        P.check_config("touchdown", d)
    for over in ({}, {"lidar": {"sensor": "camera"}}, {**LIDAR, "controller": "mpc"}, {**LIDAR, "controller": "ppo"},
                 {**LIDAR, "sensors": {"laser_altimeter": False}}, {**LIDAR, "initial_velocity": [0, 0, -40]},
                 {**LIDAR, "lander": {"fuel_mass": 150.0}}, {**LIDAR, "terrain": {"hazard_at_target": True}},
                 {**LIDAR, "site": {"max_slope_deg": 15.0}}, {**LIDAR, "health_aware_guidance": False},
                 {**LIDAR, "lander": "wrong type"}):
        assert "health_rules" not in P.build_config_dict("vikram", over)[1], over
    assert "health_rules" not in P.build_config_dict("insight", LIDAR)[1]
    mine = {**LIDAR, "health_rules": {"robust": False}}
    assert P.build_config_dict("vikram", mine)[1]["health_rules"] == {"robust": False}      # the user's choice is kept
    assert "health_rules" not in P.BUILTIN["vikram"]["config"]                              # the preset isn't changed


def test_bad_direct_only_value_is_rejected():
    with pytest.raises(ValueError, match="direct_only"):
        P.check_config("touchdown", {"health_rules": {"direct_only": "yes"}})

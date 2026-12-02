"""Optional recovery and three-sensor rules (RADAR_FIX_PLAN.md, steps 1 and 2)."""
import numpy as np
import pytest

from autonomy.fault_detection.robust_health import HealthRules, RobustSensorHealthMonitor
from autonomy.fault_detection.sensor_health import MONITORED, SensorHealthMonitor
from simulation import presets as P
from simulation.touchdown.mission import TouchdownConfig, TouchdownMission

CHANNELS = MONITORED + ("altimeter_laser",)
SIGMA = {"altimeter": 1.0, "altimeter_laser": 1.0, "position": 6.2}


class Feed:
    """Feeds made-up height readings. `bias(sensor, t)` is that sensor's error in metres."""

    def __init__(self, bias=lambda s, t: 0.0, seed=1, start=0.0):
        self.m = RobustSensorHealthMonitor(HealthRules(robust=True), CHANNELS)
        self.rng, self.bias, self.t = np.random.default_rng(seed), bias, start

    def update(self, ch, e=0.0):
        n = 3 if ch in ("position", "velocimeter") else 1
        v = np.zeros(n)
        v[-1] = e
        return self.m.update(self.t, ch, v, np.ones(n), np.zeros(n), np.zeros(n))

    def run(self, seconds, lean=None, silent=()):
        """`lean` adds a constant normalised EKF innovation, e.g. {"altimeter": -3.0}."""
        for _ in range(int(seconds * 20)):
            self.t = round(self.t + 0.05, 4)
            step = int(round(self.t * 20))
            err = {s: self.bias(s, self.t) + self.rng.normal(0, SIGMA[s]) for s in SIGMA}
            for ch in ("altimeter", "altimeter_laser"):
                if ch not in silent:
                    self.update(ch, (lean or {}).get(ch, 0.0))
            if not {"altimeter", "altimeter_laser"} & set(silent):
                self.m.cross_check_altimeters(self.t, err["altimeter"], SIGMA["altimeter"],
                                              err["altimeter_laser"], SIGMA["altimeter_laser"])
            if step % 10 == 0 and "position" not in silent:
                var = SIGMA["position"] ** 2 + 1.0
                if "altimeter" not in silent:
                    self.m.cross_check(self.t, err["altimeter"], 1.0, err["position"], SIGMA["position"])
                if "altimeter" in silent:
                    self.m.compare_laser(self.t, err["altimeter_laser"] - err["position"], var)
                elif "altimeter_laser" not in silent:
                    self.m.compare_heights(self.t, err["altimeter"] - err["position"],
                                           err["altimeter_laser"] - err["position"], var, var)
                self.update("position", (lean or {}).get("position", 0.0))
            if step % 2 == 0 and "velocimeter" not in silent:
                self.update("velocimeter", (lean or {}).get("velocimeter", 0.0))
        return self

    @property
    def isolated(self):
        return sorted(c for c, s in self.m.status.items() if s == "ISOLATED")


def _drift(sensor, rate, at=5.0):
    return lambda s, t: rate * max(t - at, 0.0) if s == sensor else 0.0


# ------------------------------------------------------------------ three-sensor comparison
@pytest.mark.parametrize("sign", [1.0, -1.0])
@pytest.mark.parametrize("sensor", ["altimeter", "altimeter_laser", "position"])
def test_only_the_faulty_height_sensor_is_isolated(sensor, sign):
    f = Feed(_drift(sensor, sign * 1.0)).run(45)
    assert f.isolated == [sensor]
    assert "three-sensor comparison" in [e for e in f.m.events if e["status"] == "ISOLATED"][0]["confirmed_by"]


@pytest.mark.parametrize("seed", range(8))
def test_honest_sensors_are_never_isolated(seed):
    f = Feed(seed=seed).run(120)
    assert f.isolated == [] and not f.m.unclear


def test_ekf_disagreement_alone_cannot_isolate_a_height_sensor():
    f = Feed().run(5).run(20, lean={"altimeter": -4.0, "position": 2.0})
    assert f.m.status["altimeter"] == "SUSPECT" and f.isolated == []


def test_unclear_evidence_is_reported_not_guessed():
    # TRN is halfway between radar and laser, so it supports neither
    f = Feed(lambda s, t: {"altimeter": 6.0, "altimeter_laser": -6.0}.get(s, 0.0) if t > 5 else 0.0)
    f.m.rules.evidence = 1e9                       # make the score impossible to reach, so only "unclear" is left
    f.run(30)
    assert f.isolated == [] and f.m.unclear
    ev = [e for e in f.m.events if e["status"] == "CANNOT_IDENTIFY"]
    assert len(ev) == 1 and ev[0]["comparison"]["samples"] >= 6


def test_radar_and_laser_wrong_together_is_not_blamed_on_them():
    # a shared fault looks the same as a TRN fault; a vote can't tell them apart
    f = Feed(lambda s, t: (t - 5.0 if t > 5 else 0.0) if s != "position" else 0.0).run(45)
    assert "altimeter" not in f.isolated and "altimeter_laser" not in f.isolated


@pytest.mark.parametrize("map_error", [3.0, -3.0])
@pytest.mark.parametrize("sensor", ["altimeter", "altimeter_laser"])
def test_fixed_map_error_does_not_blame_the_wrong_altimeter(sensor, map_error):
    for seed in range(6):
        for rate in (1.0, -1.0):
            drift = _drift(sensor, rate)
            f = Feed(lambda s, t: map_error if s == "position" else drift(s, t), seed=100 + seed).run(40)
            assert f.isolated == [sensor], (seed, rate)


def test_ekf_tiebreak_is_off_by_default_and_never_used_after_the_velocimeter_is_isolated():
    assert HealthRules().ekf_tiebreak is False

    def split(tiebreak, velocimeter="OK", recovering=False):
        f = Feed().run(5)
        f.m.rules.ekf_tiebreak, f.m.status["velocimeter"] = tiebreak, velocimeter
        if recovering:
            f.m.recovery["position"] = {"start": f.t, "until": f.t + 25.0, "state": "recovering"}
        f.m.cross_alt.gp[:] = 1000.0
        for _ in range(20):
            f.t = round(f.t + 0.05, 4)
            f.update("altimeter_laser")
            f.update("position")
            f.update("altimeter", 4.0)
        return f.m.status["altimeter"]
    assert split(False) == "SUSPECT"
    assert split(True) == "ISOLATED"
    assert split(True, velocimeter="ISOLATED") == "SUSPECT"
    assert split(True, recovering=True) == "SUSPECT"


# ------------------------------------------------------------------ recovery
def _isolate_velocimeter(f):
    f.run(3, lean={"velocimeter": 5.0})
    assert f.isolated == ["velocimeter"]
    return f


def test_every_height_sensor_recovers_and_ekf_evidence_waits():
    f = _isolate_velocimeter(Feed())
    assert set(f.m.recovery) == {"altimeter", "altimeter_laser", "position"}
    f.run(15, lean={"altimeter": -4.0, "altimeter_laser": -4.0, "position": 2.0})
    assert f.isolated == ["velocimeter"]
    assert f.m.cusum["altimeter"].value == 0.0 and f.m.status["altimeter"] == "OK"
    f.run(30)
    assert f.m.recovery == {}


def test_recovery_stays_uncertain_until_innovations_settle():
    f = _isolate_velocimeter(Feed()).run(30, lean={"altimeter": -4.0})
    assert f.m.recovery["altimeter"]["state"] == "uncertain" and "altimeter" not in f.isolated
    f.run(10)
    assert "altimeter" not in f.m.recovery


@pytest.mark.parametrize("sensor", ["altimeter", "altimeter_laser"])
def test_second_fault_is_found_during_recovery(sensor):
    f = _isolate_velocimeter(Feed(_drift(sensor, 1.0)))
    t0 = f.t
    f.run(22)
    assert f.isolated == sorted([sensor, "velocimeter"])
    assert f.m.first[sensor]["isolated"] - t0 < 22


def test_only_comparisons_with_the_isolated_sensor_restart():
    f = Feed().run(10)
    f.m.cross.gp[:] = f.m.cross_alt.gp[:] = f.m.cross_laser.gp[:] = 5.0
    f.m._start_recovery(f.t, "velocimeter")
    assert f.m.cross.value == f.m.cross_alt.value == f.m.cross_laser.value == 5.0 and len(f.m.samples) > 0
    f.m.status["altimeter_laser"] = "ISOLATED"
    f.m._start_recovery(f.t, "altimeter_laser")
    assert f.m.cross.value == 5.0 and f.m.cross_alt.value == 0.0 and f.m.cross_laser.value == 0.0
    assert len(f.m.samples) == 0 and "altimeter_laser" not in f.m.recovery


def test_velocimeter_is_not_blamed_while_heights_disagree():
    f = Feed().run(5)
    f.m.cross_alt.gp[:] = 100.0
    for _ in range(20):
        f.t = round(f.t + 0.05, 4)
        for ch in ("altimeter", "altimeter_laser", "position"):
            f.update(ch)
        f.update("velocimeter", 5.0)
    assert f.m.cusum["velocimeter"].value > 1.6 * 14 and f.isolated == []


def test_stale_sensor_stops_three_way_voting():
    f = Feed(_drift("altimeter", 1.0, at=12.0)).run(10)
    assert f.m.three_fresh(f.t)
    f.run(3, silent=("altimeter_laser",))
    assert not f.m.three_fresh(f.t) and len(f.m.samples) == 0


# ------------------------------------------------------------------ settings and full missions
def test_off_by_default_and_settings_reach_the_mission():
    m = TouchdownMission(TouchdownConfig())
    assert type(m.health) is SensorHealthMonitor and m.cfg.health_rules.robust is False
    assert "robust" not in m.health.snapshot()
    for p in P.BUILTIN.values():
        assert "health_rules" not in p["config"]
    m = TouchdownMission(TouchdownConfig.from_dict({"health_rules": {"robust": True, "recovery_s": 30.0}}))
    assert isinstance(m.health, RobustSensorHealthMonitor) and m.health.rules.recovery_s == 30.0
    assert m.cfg.to_dict()["health_rules"]["robust"] is True


@pytest.mark.parametrize("bad", [{"robust": "yes"}, {"recovery_s": 0.0}, {"min_samples": 2}, {"made_up": 1.0}])
def test_bad_rule_settings_are_rejected(bad):
    with pytest.raises(ValueError, match="health_rules"):
        P.check_config("touchdown", {"health_rules": bad})


def test_trn_delay_and_altimeter_age_are_handled_correctly():
    m = TouchdownMission(TouchdownConfig.from_dict({"health_rules": {"robust": True}, "sensors": {"laser_altimeter": True}}))
    m.t = 50.0
    m.ekf.x[3:6] = [0.0, 0.0, -50.0]
    delay = m.sensors.channels["position"].spec.delay_s
    now = 1000.0                                   # height now, above flat ground at 0 m
    m.dem = type("Flat", (), {"height": staticmethod(lambda x, y: 0.0)})()
    # each reading is exact for its own time: TRN is `delay` old, radar 0.04 s old, laser 0.01 s old
    for ch, age in (("altimeter", 0.04), ("altimeter_laser", 0.01)):
        m._alt_pair[ch] = (m.t - age, now + 50.0 * age, 1.0)
    m._compare_heights(np.array([0.0, 0.0, now + 50.0 * delay]), 0.0, 0.0)
    _, radar, laser, var_r, _ = m.health.samples[-1]
    assert radar == pytest.approx(0.0, abs=1e-6) and laser == pytest.approx(0.0, abs=1e-6)
    assert var_r > 1.0 + m.cfg.ekf.meas_std["position"][2] ** 2 - 1e-9


def _vikram(seed, **over):
    _, d = P.build_config_dict("vikram", {"seed": seed, "lidar": {"sensor": "lidar"}, **over})
    m = TouchdownMission(TouchdownConfig.from_dict(d))
    m.run()
    return m


def test_velocimeter_drift_does_not_isolate_the_working_radar():
    m = _vikram(301, health_rules={"robust": True},
                fault_schedule=[{"channel": "velocimeter", "kind": "drift", "trigger": "time", "at": 20.0, "value": 0.05}])
    isolated = [c for c, f in m.health.first.items() if "isolated" in f]
    assert isolated == ["velocimeter"], m.health.events
    assert m.result["outcome"] == "landed", m.result.get("touchdown")

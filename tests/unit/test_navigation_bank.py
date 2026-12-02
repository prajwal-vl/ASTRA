"""The fault-tolerant navigation bank, and how missions use it."""
import numpy as np
import pytest

from autonomy.estimation.bank_ekf import BankEKF
from autonomy.estimation.lander_ekf import EKFConfig, LanderEKF
from autonomy.estimation.navigation_bank import SENSORS, NavigationBank
from autonomy.fault_detection.bank_health import BankHealthMonitor
from simulation import presets as P
from simulation.touchdown.mission import TouchdownConfig, TouchdownMission

G = 1.62


class Flat:
    """A flat map with the same grid fields as the onboard map."""
    res, origin = 10.0, -500.0
    h = np.zeros((101, 101))

    def height(self, x, y):
        return 0.0

    def gradient(self, x, y):
        return 0.0, 0.0


def fly(bank, seconds, fault=None, seed=1, start=0.0, sensors=SENSORS):
    """A hovering lander with perfect attitude: feed readings (plus a fault) and collect events."""
    rng, out, dt = np.random.default_rng(seed), [], 0.01
    pos = np.array([0.0, 0.0, 500.0])
    for i in range(int(seconds / dt)):
        t = start + i * dt
        z = {}
        if i % 5 == 0:
            z["altimeter"] = np.array([pos[2]]) + rng.normal(0, 0.6, 1)
            z["altimeter_laser"] = np.array([pos[2]]) + rng.normal(0, 0.3, 1)
        if i % 10 == 0:
            z["velocimeter"] = rng.normal(0, 0.12, 3)
        if i % 20 == 0:
            z["velocity_camera"] = rng.normal(0, 0.1, 2)
        if i % 50 == 0:
            z["position"] = pos + rng.normal(0, [4.0, 4.0, 6.0])
        for s, v in z.items():
            if s in sensors:
                bank.update(s, fault(s, t, v) if fault else v)
        bank.update_attitude(np.zeros(3))
        bank.predict(np.array([0.0, 0.0, G]) + rng.normal(0, 0.03, 3), np.zeros(3), dt)
        out += bank.step()
    return out


def make(sensors=SENSORS):
    return NavigationBank(np.array([0, 0, 500.0, 0, 0, 0]), (30.0, 2.0, 0.05), np.zeros(3), G, Flat(), sensors)


def test_no_fault_isolates_nothing():
    bank = make()
    assert [e for e in fly(bank, 60) if e["status"] != "RESOLVED"] == []
    assert bank.trusted == bank.full and bank.imu_ok
    assert abs(bank.x[bank.main, 2] - 500.0) < 1.0


@pytest.mark.parametrize("sensor,axis,rate", [("altimeter", 0, 0.5), ("altimeter_laser", 0, -0.5), ("velocimeter", 2, 0.15)])
def test_drifting_sensor_is_found(sensor, axis, rate):
    def fault(s, t, v):
        v = v.copy()
        if s == sensor and t > 20:
            v[axis] += rate * (t - 20)
        return v
    bank = make()
    events = [e for e in fly(bank, 60, fault) if e["status"] == "ISOLATED"]
    assert [e["sensor"] for e in events] == [sensor]
    assert sensor not in bank.names(bank.trusted)
    assert abs(bank.x[bank.main, 2] - 500.0) < 2.0


def test_two_faults_ten_seconds_apart_with_laser():
    def fault(s, t, v):
        v = v.copy()
        if s == "velocimeter" and t > 20:
            v[2] += 0.15 * (t - 20)
        if s == "altimeter" and t > 30:
            v[0] += 0.5 * (t - 30)
        return v
    bank = make()
    found = {e["sensor"] for e in fly(bank, 70, fault) if e["status"] == "ISOLATED"}
    assert found == {"velocimeter", "altimeter"}


def test_wild_reading_does_not_lock_sensors_out():
    bank = make(("altimeter", "position", "velocimeter"))
    fly(bank, 20, sensors=bank.sensors)
    bank.update("altimeter", np.array([900.0]))            # one 400 m wrong reading
    assert abs(bank.x[bank.main, 2] - 500.0) < 5.0
    fly(bank, 10, seed=2, start=20.0, sensors=bank.sensors)
    assert abs(bank.x[bank.main, 2] - 500.0) < 1.5 and bank.trusted == bank.full


def test_adapter_has_the_same_layout_as_the_old_filter():
    x0 = np.array([1, 2, 500.0, 0.1, 0.2, -3, 0.01, 0.02, 0.03, 0, 0, 0])
    new, old = BankEKF(EKFConfig(), x0, G, Flat(), SENSORS), LanderEKF(EKFConfig(), x0.copy(), G, dem=Flat())
    assert new.x.shape == old.x.shape and new.P.shape == old.P.shape and new.sigma().shape == old.sigma().shape
    assert np.allclose(new.x, old.x)
    new.update_altimeter(np.array([500.0]))
    new.update_velocity_camera(np.zeros(2))
    for ch in ("altimeter", "velocity_camera"):
        assert {"innovation", "S_diag", "nis", "accepted"} <= set(new.last_innovation[ch])
    assert np.allclose(new.P, new.P.T)


def test_health_monitor_reports_isolation_and_lost_sensors():
    ekf = BankEKF(EKFConfig(), np.r_[0, 0, 500.0, np.zeros(9)], G, Flat(), ("altimeter", "position", "velocimeter", "velocity_camera"))
    h = BankHealthMonitor(ekf, ("altimeter", "position", "velocimeter", "velocity_camera"))
    for ch in h.channels:
        h.seen[ch] = 10.0
    h.t = 10.0
    assert h.problems() == [] and h.nav_state() == "normal"
    ekf.events = [{"t": 10.0, "status": "ISOLATED", "sensor": "velocimeter", "evidence": 12.0, "statistic": 9.0, "after": 1.5,
                   "next_best": 8.0, "remaining": ["altimeter", "position", "velocity_camera"]}]
    out = h.poll(10.0)
    assert out[0]["channel"] == "velocimeter" and h.isolated("velocimeter") and "12" not in h.status.values()
    assert h.problems() == ["speed_lost"]                   # the camera still measures sideways speed
    h.t = 20.0                                              # every other sensor has gone quiet
    assert h.problems()[0] == "sideways_lost"
    assert set(h.missing(20.0)) == {"altimeter", "position", "velocity_camera"}
    ekf.events = [{"t": 20.0, "status": "CANNOT_IDENTIFY", "sensors": ["altimeter", "velocimeter"]}]
    h.poll(20.0)
    assert h.unclear and h.unclear_sensors == ["altimeter"]
    ekf.events = [{"t": 21.0, "status": "RESOLVED", "sensors": ["altimeter"]}]
    h.poll(21.0)
    assert not h.unclear
    ekf.events = [{"t": 22.0, "status": "IMU_FAULT", "sensor": "imu_accel", "statistic": 9.0, "after": 2.0, "next_best": 8.0,
                   "remaining": ["altimeter"]}]
    assert h.poll(22.0)[0]["channel"] == "imu_accel"
    assert h.status["imu_accel"] == "ISOLATED" and "reduced" in h.problems()
    assert h.snapshot()["bank"]["limit_sigma"] == 7


def mission(**over):
    _, d = P.build_config_dict("vikram", {"seed": 1101, **over})
    P.check_config("touchdown", d)
    return TouchdownMission(TouchdownConfig.from_dict(d))


def test_bank_is_optional_and_never_used_by_the_network_or_fast_runs():
    assert not mission(navigation="ekf").bank_nav
    m = mission(navigation="bank", sensors={"velocity_camera": True})
    assert m.bank_nav and "velocity_camera" in m.sensors.channels
    assert "velocity_camera" in m.ekf.bank.sensors and "velocity_camera" in m.health.channels
    _, d = P.build_config_dict("vikram", {"seed": 1101, "navigation": "bank"})
    assert not TouchdownMission(TouchdownConfig.from_dict(d), fast=True).bank_nav


def test_camera_does_not_change_other_sensors_random_numbers():
    a, b = mission(navigation="ekf"), mission(navigation="ekf", sensors={"velocity_camera": True})
    for _ in range(300):
        a.step(); b.step()
    assert np.array_equal(a.ekf.x, b.ekf.x)                 # the old filter ignores the camera


def test_camera_faults_and_checks():
    m = mission(navigation="bank", sensors={"velocity_camera": True})
    assert m.inject_drift("velocity_camera", 0.1)["axis"] == 0
    with pytest.raises(ValueError):
        m.sensors.set_drift("velocity_camera", 0.1, 0.0, 2)
    m.sensors.set_degradation("velocity_camera", 4.0)
    m.step()
    assert m.sensors.channels["velocity_camera"].spec.degradation == 4.0
    for bad in ({"navigation": "magic"}, {"sensors": {"velocity_camera": "yes"}}):
        with pytest.raises(ValueError):
            mission(**bad)


def test_mission_runs_and_reports_the_bank():
    m = mission(navigation="bank", sensors={"velocity_camera": True})
    for _ in range(1500):
        m.step()
    s = m.snapshot()
    assert s["sensor_health"]["bank"]["trusted"] and s["navigation"]["state"] == "normal"
    assert abs(m.estimate()["agl"] - m._agl_true()) < 5.0

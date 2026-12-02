import pytest

from simulation.touchdown.mission import TouchdownConfig, TouchdownMission


def _run_until(m, cond, max_steps=40000):
    for _ in range(max_steps):
        if cond(m) or m.supervisor.terminal:
            return
        m.step()


def test_time_and_altitude_triggers_and_clearing():
    cfg = TouchdownConfig.from_dict({"fault_schedule": [
        {"channel": "altimeter", "kind": "drift", "trigger": "time", "at": 0.0, "value": 0.4},
        {"channel": "velocimeter", "kind": "dropout", "trigger": "time", "at": 1.0, "duration": 2.0},
        {"channel": "position", "kind": "degradation", "trigger": "agl", "at": 2500.0, "value": 3.0}]})
    m = TouchdownMission(cfg, fast=True)
    drift, drop, deg = m.faults.entries
    m.step()
    assert drift.state == "active" and "altimeter" in m.sensors.drift           # fires at t = 0
    _run_until(m, lambda m: m.t >= 1.05)
    assert drop.state == "active" and m.sensors.channels["velocimeter"].forced_dropout
    _run_until(m, lambda m: m.t >= 3.1)
    assert drop.state == "cleared" and not m.sensors.channels["velocimeter"].forced_dropout
    _run_until(m, lambda m: deg.state == "active")
    assert deg.state == "active" and m._agl_true() <= 2500.0
    assert m.sensors.channels["position"].spec.degradation == 3.0


def test_invalid_entries_rejected():
    with pytest.raises(ValueError):
        TouchdownMission(TouchdownConfig.from_dict({"fault_schedule": [{"channel": "nope"}]}), fast=True)
    with pytest.raises(ValueError):
        TouchdownMission(TouchdownConfig.from_dict({"fault_schedule": [
            {"channel": "altimeter", "kind": "degradation", "value": 0.5}]}), fast=True)

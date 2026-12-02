import pytest

from backend.orchestration.hardware import HardwareBridge
from simulation.touchdown.mission import TouchdownConfig, TouchdownMission


def test_ingest_applies_and_watchdog_clears_stale_device():
    t = [0.0]
    b = HardwareBridge(timeout_s=5.0, clock=lambda: t[0])
    m = TouchdownMission(TouchdownConfig(), fast=True)
    b.ingest(m, "esp32", [{"channel": "altimeter", "kind": "drift", "value": 0.8},
                          {"channel": "velocimeter", "kind": "dropout", "value": True},
                          {"channel": "position", "kind": "degradation", "value": 2.0}])
    s = m.sensors
    assert "altimeter" in s.drift and s.channels["velocimeter"].forced_dropout
    assert s.channels["position"].spec.degradation == 2.0
    t[0] = 3.0
    b.ingest(m, "esp32", [])                                   # heartbeat keeps it alive
    t[0] = 7.0
    assert b.check_stale(m) == []
    t[0] = 9.0
    assert b.check_stale(m) == ["esp32"]
    assert "altimeter" not in s.drift and not s.channels["velocimeter"].forced_dropout
    assert s.channels["position"].spec.degradation == 1.0
    assert b.status()[0]["stale"] and b.status()[0]["active_faults"] == {}


def test_bad_commands_rejected():
    b = HardwareBridge()
    m = TouchdownMission(TouchdownConfig(), fast=True)
    with pytest.raises(ValueError):
        b.ingest(m, "x", [{"channel": "nope", "kind": "drift", "value": 1}])
    with pytest.raises(ValueError):
        b.ingest(m, "x", [{"channel": "altimeter", "kind": "melt", "value": 1}])

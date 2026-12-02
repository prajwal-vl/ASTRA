import pytest

from simulation import presets as P
from simulation.touchdown.mission import TouchdownConfig, TouchdownMission


def _fly(liar: str):
    d = P.build_config_dict("vikram", {"fault_schedule": [
        {"channel": liar, "kind": "drift", "trigger": "time", "at": 20.0, "value": 1.0}]})[1]
    m = TouchdownMission(TouchdownConfig.from_dict(d))
    for _ in range(60000):
        if m.supervisor.terminal:
            break
        m.step()
    return m


def test_default_has_no_laser_channel():
    m = TouchdownMission(TouchdownConfig())
    assert "altimeter_laser" not in m.sensors.channels and "altimeter_laser" not in m.health.cusum


@pytest.mark.parametrize("liar,honest", [("altimeter", "altimeter_laser"), ("altimeter_laser", "altimeter")])
def test_lying_altimeter_isolated_by_its_twin(liar, honest):
    m = _fly(liar)
    st = m.health.status
    assert st[liar] == "ISOLATED", (st, m.health.events[-3:])
    assert st[honest] != "ISOLATED", st
    assert m.result["outcome"] == "landed", m.result.get("touchdown")

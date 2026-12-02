from simulation import presets as P
from simulation.touchdown.mission import TouchdownConfig, TouchdownMission


def test_off_by_default():
    assert TouchdownConfig().health_aware_guidance is False


def test_isolation_makes_guidance_conservative_and_still_lands():
    d = P.build_config_dict("vikram", {"fault_schedule": [
        {"channel": "altimeter", "kind": "drift", "trigger": "time", "at": 20.0, "value": 1.0}]})[1]
    m = TouchdownMission(TouchdownConfig.from_dict(d))
    k0 = m.controller.cfg.profile_k_low
    for _ in range(80000):
        if m.supervisor.terminal:
            break
        m.step()
    ad = m.guidance_adaptations
    assert len(ad) == 1 and ad[0]["channel"] == "altimeter", ad
    assert ad[0]["after"]["k_low"] < k0 and ad[0]["after"]["uncertainty_k"] > ad[0]["before"]["uncertainty_k"]
    assert any(e["kind"] == "guidance" for e in m.events)
    assert m.result["outcome"] == "landed", m.result.get("touchdown")

from simulation import presets as P
from simulation.touchdown.mission import TouchdownConfig, TouchdownMission


def test_default_single_stage_unchanged():
    m = TouchdownMission(TouchdownConfig())
    assert m.hover_stages() == [{"agl": 80.0, "duration": 4.0}]


def test_vikram_two_stage_hover_then_lands():
    m = TouchdownMission(TouchdownConfig.from_dict(P.build_config_dict("vikram")[1]))
    assert [s["agl"] for s in m.hover_stages()] == [800.0, 150.0]
    for _ in range(60000):
        if m.supervisor.terminal:
            break
        m.step()
    assert len(m.hover_log) >= 2, m.hover_log
    stable = [float(e["message"].split("at ")[1].split(" m")[0]) for e in m.events
              if e["kind"] == "hover" and e["message"].startswith("Hovering at")]
    assert 700 < stable[0] < 880 and 120 < stable[1] < 190, stable          # Vikram: ~800 m, then ~150 m
    assert m.result["outcome"] == "landed", m.result.get("touchdown")

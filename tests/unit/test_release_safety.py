"""Release safety: the neural network stays within its limits, and other websites can't use the API."""
import pytest
from fastapi.testclient import TestClient

from backend.api.main import create_app
from backend.api.ppo_limits import check_network, outside_training
from simulation import presets as P
from simulation.touchdown.mission import TouchdownConfig

INSIDE = {"controller": "ppo", "initial_position": [150, -100, 1200], "initial_velocity": [8, -5, -30]}


def config(**over):
    return TouchdownConfig.from_dict({**INSIDE, **over})


def test_inside_its_training_range_it_can_fly_with_the_guard_on():
    for guard in ("monitor", "fallback"):
        check_network(config(ppo_guard=guard))


@pytest.mark.parametrize("change", [
    {"initial_position": [0, 0, 2900]}, {"initial_position": [0, 0, 300]}, {"initial_position": [301, 0, 1000]},
    {"initial_velocity": [0, 0, -62]}, {"initial_velocity": [0, 0, -10]}, {"initial_velocity": [21, 0, -30]},
    {"initial_velocity": [0, 0, 30]}, {"initial_euler_deg": [6, 0, 0]}, {"environment": "moon"}, {"planet": {"gravity": 3.0}},
    {"planet": {"wind": [7, 0, 0]}}, {"lander": {"dry_mass": 1200.0}}, {"lander": {"thrust_efficiency": 0.8}},
    {"sensors": {"overrides": {"altimeter": {"noise_std": 5}}}}])
def test_outside_its_training_range_pid_must_be_able_to_take_over(change):
    cfg = config(**change, ppo_guard="monitor")
    assert outside_training(cfg)
    with pytest.raises(ValueError, match="Use PID"):
        check_network(cfg)
    check_network(config(**change, ppo_guard="fallback"))


def test_the_guard_cannot_be_turned_off_and_other_controllers_are_not_limited():
    with pytest.raises(ValueError, match="can't be turned off"):
        check_network(config(ppo_guard="off"))
    for controller in ("pid", "mpc"):
        check_network(config(controller=controller, initial_position=[0, 0, 2900], ppo_guard="off"))


def test_vikram_and_the_ai_guard_demo():
    _, vikram = P.build_config_dict("vikram", {"controller": "ppo", "ppo_guard": "monitor"})
    with pytest.raises(ValueError, match="default lander"):
        check_network(TouchdownConfig.from_dict(vikram))
    _, demo = P.build_config_dict("astra_default_mars", {"seed": 777, "controller": "ppo", "ppo_guard": "fallback"})
    check_network(TouchdownConfig.from_dict(demo))


def test_other_websites_cannot_use_the_api():
    client = TestClient(create_app())
    ask = {"Access-Control-Request-Method": "POST", "Access-Control-Request-Headers": "content-type"}
    bad = client.options("/api/touchdown/start", headers={"Origin": "https://example.com", **ask})
    assert bad.status_code == 400 and "access-control-allow-origin" not in bad.headers
    for origin in ("http://127.0.0.1:5173", "http://localhost:5173"):
        ok = client.options("/api/touchdown/start", headers={"Origin": origin, **ask})
        assert ok.status_code == 200 and ok.headers["access-control-allow-origin"] == origin


def test_the_unreleased_sensor_rules_are_off():
    assert P.VIKRAM_RULES_READY is False
    assert not any("health_rules" in p["config"] for p in P.BUILTIN.values())

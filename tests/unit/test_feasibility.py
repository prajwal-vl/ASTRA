from autonomy.planning.feasibility import preflight
from simulation import presets as P
from simulation.touchdown.mission import TouchdownConfig


def _status(res, name):
    return next(c["status"] for c in res["checks"] if c["name"] == name)


def test_vikram_on_moon_feasible_but_on_mars_cannot_hover():
    _, moon = P.build_config_dict("vikram")
    res = preflight(TouchdownConfig.from_dict(moon))
    assert _status(res, "thrust_to_weight") != "red" and _status(res, "delta_v_budget") != "red"
    _, mars = P.build_config_dict("vikram", {"environment": "mars"})
    res = preflight(TouchdownConfig.from_dict(mars))
    assert _status(res, "thrust_to_weight") == "red" and res["overall"] == "red"


def test_default_lander_passes_and_empty_tank_fails_budget():
    assert preflight(TouchdownConfig())["overall"] in ("green", "amber")
    res = preflight(TouchdownConfig.from_dict({"lander": {"fuel_mass": 5.0}}))
    assert _status(res, "delta_v_budget") == "red"

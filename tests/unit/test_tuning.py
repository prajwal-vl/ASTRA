"""Tuning changes only allowed settings, and offers only clearly better and equally safe ones."""
import json

import numpy as np
import pytest
from fastapi import HTTPException

from experiments.runners import tune_lander as T
from simulation import presets as P
from simulation.touchdown.mission import TouchdownConfig, TouchdownMission
from simulation.touchdown.tuning import DEFAULTS, TUNING_LIMITS


def config(**over):
    _, d = P.build_config_dict("astra_default_mars", over)      # InSight already has its own tuning
    return d


def test_defaults_match_the_real_controllers():
    a, b = TouchdownConfig.from_dict(config()), TouchdownConfig.from_dict(config(tuning=dict(DEFAULTS)))
    assert a.pid == b.pid and a.mpc == b.mpc
    assert set(DEFAULTS) == set(TUNING_LIMITS) and all(lo <= DEFAULTS[k] <= hi for k, (lo, hi) in TUNING_LIMITS.items())


def test_tuning_reaches_the_controllers_and_the_predictor():
    t = {"profile_accel": 2.0, "profile_k_low": 0.12, "side_kp": 0.6, "attitude_wn": 2.8}
    c = TouchdownConfig.from_dict(config(tuning=t))
    assert c.pid.profile_accel == c.mpc.profile_accel == 2.0 and c.pid.vel_h["kp"] == 0.6 and c.pid.vel_h["ki"] == 0.04
    assert c.mpc.allocation.att_wn == c.pid.allocation.att_wn == 2.8
    assert TouchdownConfig().pid.profile_accel == 1.0                    # other missions aren't changed
    m = TouchdownMission(c)
    assert m.predictor.a_prof == 2.0 and m.predictor.k_low == 0.12
    assert TouchdownConfig.from_dict(c.to_dict()).pid == c.pid           # it survives saving and reopening


@pytest.mark.parametrize("bad", [{"max_tilt": 1.0}, {"profile_accel": 9.0}, {"profile_k_low": 0.5}, {"side_kp": True}, [1]])
def test_other_settings_and_values_are_refused(bad):
    with pytest.raises(ValueError):
        P.check_config("touchdown", config(tuning=bad))
    P.check_config("touchdown", config(tuning=dict(DEFAULTS)))


def test_proposals_stay_inside_the_limits():
    rng = np.random.default_rng(0)
    for _ in range(200):
        P.check_config("touchdown", config(tuning=T.propose(rng, DEFAULTS, 1.0)))
    assert not set(T.SEARCH_SEEDS) & set(T.CHECK_SEEDS)


def rows(**over):
    base = {"landed": True, "abort": False, "fuel_kg": 16.0, "fuel_share": 0.2, "error_m": 2.0, "use": 0.5}
    return [{**base, "case": c, "seed": s, "number": 0, **over} for c in T.CHECK_CASES for s in T.CHECK_SEEDS]


def test_only_clearly_better_and_safe_settings_are_offered():
    old, better = rows(), rows(fuel_kg=24.0, fuel_share=0.3)
    assert T.verdict(old, better) == (True, [])
    assert not T.verdict(old, rows())[0]                                  # no improvement
    for change in ({"landed": False, "outcome": "crash"}, {"abort": True}, {"error": "x"}, {"use": 0.95}, {"fuel_kg": 5.0}):
        one = rows(fuel_kg=24.0, fuel_share=0.3)
        one[3].update(change)
        ok, why = T.verdict(old, one)
        assert not ok and why, change
    assert T.score(rows(landed=False)) > T.score(rows(abort=True)) > T.score(old) > T.score(better)


def test_only_accepted_results_can_be_saved(tmp_path, monkeypatch):
    from backend.api import routes_tuning as R
    from backend.core.config import settings
    monkeypatch.setattr(settings, "data_dir", tmp_path)
    folder = R._folder() / "0123456789ab"
    folder.mkdir()
    _, cfg = R._checked_config("insight")
    (folder / "job.json").write_text(json.dumps({"config": cfg}))
    status = {"status": "completed", "accepted": False, "preset": "insight", "proposal": {"profile_accel": 1.5},
              "notice": T.NOTICE, "created": 1.0}
    req = R.SaveIn(id="insight_tuned", name="InSight (tuned)")

    def save(**change):
        (folder / "status.json").write_text(json.dumps({**status, **change}))
        return R.save("0123456789ab", req)
    for change in ({}, {"accepted": True, "status": "running"}):
        with pytest.raises(HTTPException) as e:
            save(**change)
        assert e.value.status_code == 409
    assert save(accepted=True)["id"] == "insight_tuned"
    with pytest.raises(HTTPException):                                   # never replaces a vehicle
        save(accepted=True)
    _, d = P.build_config_dict("insight_tuned", {}, tmp_path)
    assert TouchdownConfig.from_dict(d).pid.profile_accel == 1.5
    original = P.get_preset("insight", tmp_path)["config"]["tuning"]
    assert original == P.BUILTIN["insight"]["config"]["tuning"] and original["profile_accel"] != 1.5      # the original is unchanged
    (folder / "job.json").write_text(json.dumps({"config": {**cfg, "hover_s": 1.0}}))
    req = R.SaveIn(id="other_id", name="x")
    with pytest.raises(HTTPException):                                   # the vehicle changed after tuning
        save(accepted=True)
    with pytest.raises(HTTPException):
        R.save("../../etc", req)


def test_one_real_mission():
    r = T.fly((1, {"profile_accel": 1.5}, "late_hazard", 2001, config(controller="pid", lidar={"sensor": "lidar"})))
    assert "error" not in r and r["number"] == 1 and r["outcome"] in ("landed", "crash", "timeout")


def test_the_whole_api_loads_with_every_new_route():
    from backend.api.main import app
    paths = set(app.openapi()["paths"])
    assert {"/api/cad/inspect", "/api/tuning", "/api/tuning/{job_id}/save", "/api/report-card", "/api/presets"} <= paths


def test_the_shipped_defaults():
    """Landers use the new navigation, except PPO. Vikram has its own cameras, and InSight has its checked tuning."""
    from shared.schemas.api import TouchdownConfigRequest
    for pid in ("vikram", "insight", "astra_default_mars"):
        _, d = P.build_config_dict(pid, {"seed": 1})
        P.check_config("touchdown", d)
        assert TouchdownMission(TouchdownConfig.from_dict(d)).bank_nav
    assert TouchdownConfigRequest().navigation == "bank"                  # custom landers too
    assert not P.build_config_dict("vikram", {"navigation": "ekf"})[1]["navigation"] == "bank"      # the user's choice is kept
    v = TouchdownMission(TouchdownConfig.from_dict(P.build_config_dict("vikram", {})[1]))
    assert v.hmap.evidence and "velocity_camera" in v.sensors.channels and "altimeter_laser" in v.sensors.channels
    i = TouchdownConfig.from_dict(P.build_config_dict("insight", {})[1])
    assert i.pid.profile_accel == 2.1291 and i.hover_scan and i.enable_diversion and i.diversion.fuel_reserve_kg == 25.0

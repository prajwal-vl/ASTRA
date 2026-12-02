"""Tests for the combined fix: recover the estimate, be cautious once and check the fuel first."""
import numpy as np
import pytest

from autonomy.estimation.lander_ekf import EKFConfig, LanderEKF
from simulation import presets as P
from simulation.touchdown.mission import TouchdownConfig, TouchdownMission


def mission(**over):
    _, d = P.build_config_dict("vikram", {"seed": 1, "lidar": {"sensor": "lidar"}, **over})
    P.check_config("touchdown", d)
    m = TouchdownMission(TouchdownConfig.from_dict(d))
    m.t = 50.0
    return m


def settings(m):
    s = m.assessor.c
    return m.controller.cfg.profile_k_low, m._hover_scale, s.uncertainty_k, s.max_slope_deg


def test_both_are_off_by_default_and_the_old_response_still_repeats():
    assert not TouchdownConfig().single_slowdown and not TouchdownConfig().velocimeter_reset
    m = mission()
    k = settings(m)[0]
    for ch in ("velocimeter", "altimeter"):
        m._adapt_guidance(ch)
    assert len(m.guidance_adaptations) == 2 and settings(m)[0] == pytest.approx(k * 0.36) and settings(m)[1] == 2.25


def test_the_cautious_response_happens_once():
    m = mission(single_slowdown=True)
    k, scale, u, slope = settings(m)
    m._hovered = {((0.0, 0.0), 0)}
    m._adapt_guidance("velocimeter")
    once = settings(m)
    assert once == (pytest.approx(k * 0.6), 1.5, u + 1.0, slope - 2.0) and m._hovered == set()
    m._adapt_guidance("altimeter")
    assert settings(m) == once and len(m.guidance_adaptations) == 1


def test_without_enough_fuel_only_the_site_rules_change(monkeypatch):
    m = mission(single_slowdown=True)
    k, scale, u, slope = settings(m)
    m._hovered = {((0.0, 0.0), 0)}
    seen = []
    monkeypatch.setattr(m, "_fuel_needed", lambda est, k_low, hs, hovers: seen.append((k_low, hs, set(m._hovered))) or 1e9)
    m._adapt_guidance("velocimeter")
    assert settings(m) == (k, scale, u + 1.0, slope - 2.0)
    assert seen == [(pytest.approx(k * 0.6), 1.5, set())]             # the repeated hovers are counted
    assert m._hovered == {((0.0, 0.0), 0)}                            # no extra hovers


def test_the_fuel_limit_includes_10_percent_and_the_reserve(monkeypatch):
    m = mission(single_slowdown=True)
    budget = m.estimate()["fuel"] - 25.0
    for need, ok in ((budget / 1.1 - 0.01, True), (budget / 1.1 + 0.01, False)):
        monkeypatch.setattr(m, "_fuel_needed", lambda *a, need=need: need)
        assert m._can_afford_slowdown(0.6) is ok
    monkeypatch.undo()
    assert np.isfinite(m._fuel_needed(m.estimate(), 0.048, 1.5, True))      # also works with the standard monitor


class Flat:
    def height(self, x, y): return 0.0
    def gradient(self, x, y): return 0.0, 0.0


def test_the_estimate_can_recover():
    e = LanderEKF(EKFConfig(), np.array([0, 0, 815.0] + [0] * 9, float), 1.625, dem=Flat())
    e.P = np.diag([0.5, 0.5, 0.15, 0.05, 0.05, 0.05, *[0.01] * 6]) ** 2
    assert not e.update_altimeter([800.0])
    e.widen_after_velocity_fault()
    assert e.update_altimeter([800.0]) and abs(e.x[2] - 800.0) < 1.0


@pytest.mark.parametrize("key", ["single_slowdown", "velocimeter_reset"])
def test_bad_values_are_rejected(key):
    with pytest.raises(ValueError, match=key):
        P.check_config("touchdown", {key: "yes"})

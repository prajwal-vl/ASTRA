"""Add the one-time cautious response and fuel check to a copy that already has velo_reset_apply.py. Both are off by default."""
import ast
import pathlib
import sys

root, out = pathlib.Path(sys.argv[1]), {}
assert "scratchpad" in str(root), "only use this on a separate copy"


def edit(name, pairs):
    p = root / name
    b = p.read_bytes()
    bom, n = b.startswith(b"\xef\xbb\xbf"), "\r\n" if b"\r\n" in b else "\n"
    t = b.decode("utf-8-sig").replace("\r\n", "\n")
    for a, c in pairs:
        assert t.count(a) == 1, (name, t.count(a), a[:90])
        t = t.replace(a, c)
    ast.parse(t)
    out[p] = (b"\xef\xbb\xbf" if bom else b"") + t.replace("\n", n).encode("utf-8")


edit("simulation/touchdown/mission.py", [
    ("    velocimeter_reset: bool = False ",
     "    single_slowdown: bool = False           # be more cautious only once, and slow down only if there's enough fuel\n"
     "    velocimeter_reset: bool = False "),
    ("        if not self.health.unclear:\n            return {}\n        working = self.health.fresh(self.t)\n",
     "        if not getattr(self.health, \"unclear\", False):      # the standard monitor doesn't have this\n"
     "            return {}\n        working = self.health.fresh(self.t)\n"),
    ('''        if any(a["channel"] == channel for a in self.guidance_adaptations):
            return
        f = float(np.clip(self.cfg.degraded_slowdown, 0.2, 1.0))
        ccfg = getattr(self.controller, "cfg", None)
''', '''        if any(a["channel"] == channel for a in self.guidance_adaptations):
            return
        if self.cfg.single_slowdown and self.guidance_adaptations:
            self._event("guidance", f"{channel} isolated: guidance is already cautious, so it isn't slowed down again")
            return
        f = float(np.clip(self.cfg.degraded_slowdown, 0.2, 1.0))
        ccfg = getattr(self.controller, "cfg", None)
        slow = not self.cfg.single_slowdown or self._can_afford_slowdown(f)
'''),
    ('''        if ccfg is not None and hasattr(ccfg, "profile_k_low"):
            ccfg.profile_k_low *= f
            self.predictor.k_low = ccfg.profile_k_low
        self._hover_scale = min(self._hover_scale * 1.5, 3.0)
        if self.hovering:
            self._hover_dur *= 1.5
        key = (round(float(self.target[0]), 1), round(float(self.target[1]), 1))
        self._hovered = {h for h in self._hovered if h[0] != key}          # re-scan the current pad
''', '''        if slow:
            if ccfg is not None and hasattr(ccfg, "profile_k_low"):
                ccfg.profile_k_low *= f
                self.predictor.k_low = ccfg.profile_k_low
            self._hover_scale = min(self._hover_scale * 1.5, 3.0)
            if self.hovering:
                self._hover_dur *= 1.5
            key = (round(float(self.target[0]), 1), round(float(self.target[1]), 1))
            self._hovered = {h for h in self._hovered if h[0] != key}      # re-scan the current pad
        else:
            self._event("guidance", "Not enough fuel to slow down or hover longer: only the landing-site rules are stricter")
'''),
    ("    def _adapt_guidance(self, channel: str) -> None:\n", '''    def _can_afford_slowdown(self, f: float) -> bool:
        """Fuel needed to slow down, hover for longer and scan this pad again, plus 10 % extra and the reserve."""
        if not self.classic:
            return True
        est, hovered = self.estimate(), self._hovered
        key = (round(float(self.target[0]), 1), round(float(self.target[1]), 1))
        self._hovered = {h for h in hovered if h[0] != key}               # slowing down repeats these hovers
        try:
            need = FUEL_EXTRA * self._fuel_needed(est, self.controller.cfg.profile_k_low * f,
                                                  min(self._hover_scale * 1.5, 3.0), True)
        finally:
            self._hovered = hovered
        return bool(need <= est["fuel"] - self.cfg.diversion.fuel_reserve_kg)

    def _adapt_guidance(self, channel: str) -> None:
'''),
])
edit("simulation/presets.py", [
    ('    if not isinstance(c.velocimeter_reset, bool):\n        raise ValueError("velocimeter_reset must be true or false")\n',
     '    for k in ("velocimeter_reset", "single_slowdown"):\n        if not isinstance(getattr(c, k), bool):\n'
     '            raise ValueError(f"{k} must be true or false")\n'),
])
for p, b in out.items():
    p.write_bytes(b)
    print("updated", p.relative_to(root))

(root / "tests/unit/test_combined_fix.py").write_bytes(b'''"""Tests for the combined fix: recover the estimate, be cautious once and check the fuel first."""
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
''')
print("added tests/unit/test_combined_fix.py")

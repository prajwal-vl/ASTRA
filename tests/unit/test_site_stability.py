"""Camera landing decisions: noise isn't a hazard, real hazards are found, and unseen ground is never called safe."""
import numpy as np
import pytest

from autonomy.planning.landing_perception import LidarConfig, PerceivedHazardMap
from autonomy.planning.landing_site import LandingSiteAssessor, SiteCriteria
from simulation import presets as P
from simulation.touchdown import mission as M
from simulation.touchdown.mission import TouchdownConfig, TouchdownMission


class Ground:
    """Test ground on a 1 m grid, with the fields used by the sensor."""
    res, origin, n = 1.0, -150.0, 301

    def __init__(self, height=lambda x, y: 0.0 * x, rocks=()):
        g = self.origin + np.arange(self.n) * self.res
        X, Y = np.meshgrid(g, g, indexing="ij")
        self.heights = height(X, Y)
        self.rocks = np.array(rocks, float).reshape(-1, 4)

    def rocks_near(self, x, y, r):
        return self.rocks[np.hypot(self.rocks[:, 0] - x, self.rocks[:, 1] - y) < r + self.rocks[:, 2]]


def scan(ground, n=44, agl=150.0, seed=0, hmap=None, **cfg):
    hmap = hmap or PerceivedHazardMap(LidarConfig(**{"sensor": "camera", "camera_evidence": True, "sun_elevation_deg": 30.0, **cfg}))
    rng = np.random.default_rng(seed)
    for _ in range(n):
        hmap.scan(ground, np.array([0.0, 0, agl]), np.array([0.0, 0, agl]), agl, np.zeros(2), rng)
    return hmap


def assess(hmap, x=0.0, y=0.0, sigma=0.5):
    return LandingSiteAssessor(SiteCriteria()).assess(x, y, hmap, sigma)


def test_noise_on_flat_ground_is_never_unsafe():
    for seed in range(30):
        for n, agl in ((2, 450.0), (10, 150.0), (44, 150.0), (10, 20.0)):
            assert assess(scan(Ground(), n, agl, seed)).verdict != "UNSAFE"
    assert all(assess(scan(Ground(), 44, 150.0, seed)).verdict == "SAFE" for seed in range(20))
    old = [assess(scan(Ground(), 2, 450.0, s, camera_evidence=False)).safe for s in range(20)]
    assert sum(old) < 5                                                 # the old logic calls this flat ground a hazard


@pytest.mark.parametrize("ground", [Ground(lambda x, y: np.tan(np.radians(20)) * x * -1),
                                    Ground(lambda x, y: 1.5 * np.sin(x * np.pi / 4) * np.cos(y * np.pi / 4))])
def test_real_slopes_and_bumps_are_unsafe(ground):
    assert all(assess(scan(ground, 44, 150.0, seed)).verdict == "UNSAFE" for seed in range(10))


def test_rocks():
    for seed in range(10):
        a = assess(scan(Ground(rocks=[(1.0, 0.5, 0.8, 0.8)]), 10, 150.0, seed))
        assert a.verdict == "UNSAFE" and a.rock_evidence
        assert assess(scan(Ground(rocks=[(1.0, 0.5, 0.13, 0.12)]), 44, 150.0, seed)).verdict == "SAFE"
    # a medium rock isn't strong evidence either way
    assert "SAFE" not in {assess(scan(Ground(rocks=[(0.5, 0.5, 0.32, 0.33)]), 6, 150.0, s)).verdict for s in range(10)}


def test_a_missed_detection_does_not_hide_a_rock():
    rocky = Ground(rocks=[(1.0, 0.5, 0.8, 0.8)])
    hmap = scan(rocky, 5)
    for k in range(3):                                                  # three scans in a row miss it
        scan(Ground(), 1, hmap=hmap, seed=k)
        assert assess(hmap).verdict == "UNSAFE"
    scan(rocky, 1, hmap=hmap, seed=9)                                   # seen again: the count restarts
    scan(Ground(), 3, hmap=hmap, seed=10)
    assert assess(hmap).verdict == "UNSAFE" and len(hmap.tracks) == 1
    scan(Ground(), 1, hmap=hmap, seed=11)
    assert hmap.tracks == []


def test_unseen_ground_and_low_detail_are_never_safe():
    assert assess(PerceivedHazardMap(LidarConfig(sensor="camera", camera_evidence=True))).verdict == "UNCERTAIN"
    # a steep wall facing away from a low sun is dark
    dark = Ground(lambda x, y: np.where(np.abs(y) < 3, 0.6 * y, np.sign(y) * 1.8))
    a = assess(scan(dark, 44, 150.0, sun_elevation_deg=10.0))
    assert a.verdict != "SAFE" and not a.covered and "not seen" in " ".join(a.reasons)
    high = assess(scan(Ground(), 400, 450.0))                           # small but dangerous rocks can't be seen from here
    assert high.verdict == "UNCERTAIN" and "detailed" in " ".join(high.reasons)
    assert assess(scan(Ground()), x=39.0).verdict != "SAFE"             # the edge of the image


def test_the_map_reacts_when_the_ground_changes():
    hmap = scan(Ground(), 40, 60.0)
    assert assess(hmap).verdict == "SAFE"
    changed = Ground(lambda x, y: np.where((x > -1) & (x < 3), 4.0, 0.0))
    scan(changed, 2, 60.0, seed=5, hmap=hmap)
    assert assess(hmap).verdict == "UNSAFE"


def test_lidar_is_unchanged():
    ground = Ground(lambda x, y: 0.05 * x, [(1.0, 0.5, 0.6, 0.5)])
    for sensor in ("lidar",):
        a, b = (assess(scan(ground, 4, 100.0, 3, sensor=sensor, camera_evidence=on)) for on in (False, True))
        assert a == b and b.verdict is None


def make(**over):
    _, d = P.build_config_dict("vikram", {"seed": 1230, **over})
    P.check_config("touchdown", d)
    return TouchdownMission(TouchdownConfig.from_dict(d))


def test_preset_uses_the_new_logic_only_with_its_camera():
    assert make().hmap.evidence and not make(lidar={"sensor": "lidar"}).hmap.evidence
    assert not PerceivedHazardMap(LidarConfig(sensor="camera")).evidence     # off by default
    with pytest.raises(ValueError):
        make(lidar={"camera_evidence": "yes"})


class Result:
    def __init__(self, verdict, rock=False):
        self.verdict, self.rock_evidence, self.safe = verdict, rock, verdict == "SAFE"

    def to_dict(self):
        return {"verdict": self.verdict}


def decide(m, verdict, agl, found=True, rock=False, t=100.0):
    """Run one decision. Returns True if it would change site (or use ABORT if there isn't a safe one)."""
    calls = []
    m.t = t
    m.planner.plan = lambda *a: {"selected": {"x": 1.0} if found else None, "candidates_safe": int(found)}
    m._divert = lambda est, a, s, plan: calls.append(plan)
    m._camera_decision({**m.estimate(), "agl": agl}, Result(verdict, rock), 0.5)
    return bool(calls)


def test_decision_rules():
    m = make()
    assert not decide(m, "UNSAFE", 150.0)                               # the first scan waits for a second
    assert decide(m, "UNSAFE", 150.0)
    assert not decide(m, "UNSAFE", 150.0, rock=True, t=101.0)           # too soon after the last change, and not urgent
    assert decide(m, "UNSAFE", 150.0, rock=True, t=110.0)               # a rock doesn't wait for a second scan
    assert decide(m, "UNSAFE", 35.0, t=110.5)                           # when low, nothing waits
    m = make()
    assert not decide(m, "UNCERTAIN", M.CAMERA_DECIDE_AGL + 20)         # keep scanning
    assert decide(m, "UNCERTAIN", M.CAMERA_DECIDE_AGL - 10)             # change only if there's a SAFE site
    for agl in (90.0, 35.0, 12.0):
        assert not decide(make(), "UNCERTAIN", agl, found=False)        # UNCERTAIN never causes an ABORT
    m = make()
    assert not decide(m, "UNSAFE", 150.0, found=False, rock=True)       # high up: keep scanning instead of using ABORT
    assert not decide(m, "UNSAFE", 150.0, found=False, rock=True, t=120.0)
    assert sum("no safe site" in e["message"] for e in m.events) == 1   # recorded once
    assert decide(m, "UNSAFE", 30.0, found=False, rock=True, t=130.0)   # low down, a real hazard needs a response
    assert not decide(make(), "UNSAFE", 5.0, rock=True)                 # too low to change site

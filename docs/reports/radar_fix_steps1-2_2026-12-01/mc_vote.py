"""Monte Carlo with made-up readings: how often does the three-sensor rule blame the wrong altimeter, and how fast is it?"""
import os
import sys
from multiprocessing import get_context

for k in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"):
    os.environ[k] = "1"
sys.path.insert(0, "/src/tests/unit")
import numpy as np  # noqa: E402

N = 400


def trial(job):
    import test_robust_health as T
    use_start, evidence, rate, trn_bias, i = job
    rng = np.random.default_rng(10_000 + i)
    sensor = ("altimeter", "altimeter_laser")[i % 2]
    sign = 1.0 if (i // 2) % 2 else -1.0
    off = trn_bias * (1.0 if rng.random() < 0.5 else -1.0)          # constant map error shared by all TRN fixes

    def bias(s, t):
        return off if s == "position" else (sign * rate * max(t - 5.0, 0.0) if s == sensor else 0.0)
    f = T.Feed(bias, seed=20_000 + i)
    f.m.rules.evidence = evidence
    if not use_start:
        original = f.m.cross_check_altimeters

        def no_start(*a):
            original(*a)
            f.m._split_start = -1.0
        f.m.cross_check_altimeters = no_start
    for _ in range(80):
        f.run(0.5)
        if f.isolated:
            break
    iso = f.isolated
    return (use_start, evidence, rate, trn_bias), ("none" if not iso else "right" if iso == [sensor] else "wrong"), f.t - 5.0


if __name__ == "__main__":
    grid = [(True, e, r, b) for e in (4.6, 6.9) for r, b in ((1.0, 0.0), (1.0, 3.0), (0.5, 3.0))]
    grid += [(True, 6.9, 1.0, 4.5)]      # worse than the rule allows for
    jobs = [(*g, i) for g in grid for i in range(N)]
    res = {}
    with get_context("spawn").Pool(10) as pool:
        for key, what, delay in pool.imap_unordered(trial, jobs, chunksize=8):
            res.setdefault(key, []).append((what, delay))
    print("since split | evidence | drift m/s | map error m | right wrong none of", N, "| delay when right: mean, 95%")
    for key in grid:
        r = res[key]
        d = [x[1] for x in r if x[0] == "right"]
        c = {w: sum(x[0] == w for x in r) for w in ("right", "wrong", "none")}
        print(f"{str(key[0]):11s} | {key[1]:8.1f} | {key[2]:9.1f} | {key[3]:11.1f} | {c['right']:5d} {c['wrong']:5d} {c['none']:4d} | "
              f"{np.mean(d):.1f} s, {np.percentile(d, 95):.1f} s")

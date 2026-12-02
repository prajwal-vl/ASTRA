"""Train a small neural network to copy PID, then test it on new seeds. It doesn't use reinforcement learning.

Why: in both logged PPO runs, landing accuracy got worse after the model had copied PID. This keeps only the copying
stage. The network uses the existing PPO controller and guard in the app, so call it a "PID-copying network", not
"PPO trained with reinforcement learning".

Pass rules, set before training:
  - at least 90% of the test flights land safely within 10 m of the target
  - the average landing error is at most 5 m
The app loads only runs marked "completed". A run gets that status only if both rules pass and its guard file is
saved. Otherwise, it's marked "not_passed" or "failed", and the app won't use it. PID stays the default.

It's trained for ASTRA's default Mars lander only, not Vikram, the Moon or imported landers.

Usage: python -m machine_learning.training.train_pid_clone [--workers 6] [--seed 11] [--run-id NAME]
       python -m machine_learning.training.train_pid_clone --resume NAME

--resume finishes a run that was interrupted after its model was saved. It uses the same model, test flights and
rules. If test scores are already saved, it doesn't test again, so it can't be used to get a better score.
"""
from __future__ import annotations

import argparse
import json
import math
import platform
import time
from datetime import datetime

import numpy as np

from machine_learning.training.checkpoints import CheckpointManager
from machine_learning.training.train_touchdown_ppo import GAMMA, _now, behaviour_clone, collect_demonstrations, evaluate

PREFIX = "touchdown_ppo_clone_"            # the app's PPO loader looks for names starting with "touchdown_ppo"
DEMO_FLIGHTS, TEST_FLIGHTS = 150, 50
TEST_SEED0 = 40_000_000                    # never used for training or for choosing a model
MIN_SUCCESS, MAX_ERROR_M = 0.90, 5.0


def passes(test: dict) -> bool:
    error = test.get("mean_landing_error_m")
    return (test.get("episodes") == TEST_FLIGHTS and test.get("success_rate", 0.0) >= MIN_SUCCESS
            and error is not None and math.isfinite(error) and error <= MAX_ERROR_M)


def demo_seeds(seed: int) -> set[int]:
    return {seed * 1_000_003 + 7919 * k for k in range(DEMO_FLIGHTS)}      # same rule as collect_demonstrations()


def fly_pid(flights: int, seed0: int) -> dict:
    """PID on the same test flights, through the same inputs and outputs, for a fair comparison."""
    from autonomy.control.lander_pid import LanderPIDConfig, LanderPIDController
    from machine_learning.environments.touchdown_env import POLICY_DT, TouchdownEnv, accel_to_action
    env, success, errors = TouchdownEnv(seed=0), [], []
    for k in range(flights):
        pid = LanderPIDController(LanderPIDConfig(profile_k_low=0.15))
        env.reset(seed=seed0 + k)
        done, info = False, {}
        while not done:
            est = env.mission.estimate()
            a_cmd, _ = pid.guidance(est, env.mission.target, POLICY_DT)
            _, _, term, trunc, info = env.step(accel_to_action(a_cmd, est["g"]))
            done = term or trunc
        success.append(bool(info.get("is_success", False)))
        errors.append(info.get("landing_error", np.nan))
    return {"episodes": flights, "success_rate": float(np.mean(success)), "mean_landing_error_m": float(np.nanmean(errors))}


def _test_and_finish(model, mgr: CheckpointManager, run_id: str, meta: dict, workers: int) -> None:
    """Test once, save the scores straight away, then make the guard file. Only then can the app use the model."""
    from machine_learning.evaluation import policy_envelope
    if "test" not in meta:
        meta["test"] = evaluate(model, episodes=TEST_FLIGHTS, seed0=TEST_SEED0)
        meta["pid_on_the_same_flights"] = fly_pid(TEST_FLIGHTS, TEST_SEED0)
        mgr.write_meta(run_id, meta)
    ok = passes(meta["test"])
    if ok:
        envelope = policy_envelope.build(str(mgr.root / run_id / "model.zip"), workers=workers)      # needed by the guard
        meta["guard_samples"] = envelope["samples"]
    meta.pop("error", None)
    meta.update(status="completed" if ok else "not_passed", finished_at=_now())


def resume(run_id: str, workers: int = 6) -> dict:
    """Finish an interrupted run using the same model, test flights and rules."""
    from stable_baselines3 import PPO
    mgr = CheckpointManager()
    meta = mgr.read_meta(run_id) if run_id.startswith(PREFIX) and run_id.replace("_", "").isalnum() else None
    if meta is None or not (mgr.root / run_id / "model.zip").exists() or "training" not in meta:
        raise ValueError("this run has no saved, fully trained model to finish")
    if meta.get("status") not in ("running", "failed"):
        raise ValueError(f"this run has already finished ({meta.get('status')})")
    rules = {"test_flights": TEST_FLIGHTS, "first_test_seed": TEST_SEED0, "min_success_rate": MIN_SUCCESS,
             "max_mean_landing_error_m": MAX_ERROR_M}
    if meta.get("pass_rules") != rules:
        raise ValueError("the pass rules have changed since this model was trained")
    meta["resumed"] = "The guard step was interrupted. This run finished with the same model, test flights and rules."
    meta["status"] = "running"
    mgr.write_meta(run_id, meta)
    try:
        _test_and_finish(PPO.load(mgr.root / run_id / "model.zip", device="cpu"), mgr, run_id, meta, workers)
    except BaseException as e:
        meta.update(status="failed", finished_at=_now(), error=repr(e))
        raise
    finally:
        mgr.write_meta(run_id, meta)
    return {"run_id": run_id, **meta}


def train(run_id: str | None = None, seed: int = 11, workers: int = 6) -> dict:
    import stable_baselines3
    import torch
    from stable_baselines3 import PPO

    from machine_learning.environments.touchdown_env import TouchdownEnv

    run_id = run_id or PREFIX + datetime.now().strftime("%Y%m%d_%H%M%S")
    if not run_id.startswith(PREFIX) or not run_id.replace("_", "").isalnum():
        raise ValueError(f"the run name must start with {PREFIX} and use only letters, numbers and _")
    if demo_seeds(seed) & set(range(TEST_SEED0, TEST_SEED0 + TEST_FLIGHTS)):
        raise ValueError("training and test flights share a seed; choose another --seed")
    mgr = CheckpointManager()
    if (mgr.root / run_id).exists():
        raise ValueError(f"{run_id} already exists; use a new name")
    folder = mgr.run_dir(run_id)
    hp = dict(learning_rate=1e-4, n_steps=1024, batch_size=512, gamma=GAMMA,
              policy_kwargs={"net_arch": [128, 128], "log_std_init": -1.6})
    meta = {"status": "running", "started_at": _now(), "seed": seed, "reinforcement_learning_steps": 0,
            "method": "Behaviour cloning of PID demonstrations only (no reinforcement learning)",
            "trained_for": "ASTRA default Mars lander", "demo_flights": DEMO_FLIGHTS, "hyperparameters": hp,
            "pass_rules": {"test_flights": TEST_FLIGHTS, "first_test_seed": TEST_SEED0, "min_success_rate": MIN_SUCCESS,
                           "max_mean_landing_error_m": MAX_ERROR_M},
            "versions": {"python": platform.python_version(), "torch": torch.__version__,
                         "stable_baselines3": stable_baselines3.__version__, "numpy": np.__version__}}
    mgr.write_meta(run_id, meta)
    try:
        t0 = time.time()
        model = PPO("MlpPolicy", TouchdownEnv(seed=seed), seed=seed, device="cpu", verbose=0, **hp)
        demos = collect_demonstrations(DEMO_FLIGHTS, workers, seed)
        meta["training"] = {"demo_success_rate": demos["demo_success_rate"], **behaviour_clone(model, demos),
                            "seconds": round(time.time() - t0, 1)}
        model.save(folder / "model.zip")
        mgr.write_meta(run_id, meta)          # after saving the model, so this run can be resumed
        _test_and_finish(model, mgr, run_id, meta, workers)
    except BaseException as e:
        meta.update(status="failed", finished_at=_now(), error=repr(e))
        raise
    finally:
        mgr.write_meta(run_id, meta)
    return {"run_id": run_id, **meta}


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--run-id")
    ap.add_argument("--seed", type=int, default=11)
    ap.add_argument("--workers", type=int, default=6)
    ap.add_argument("--resume", metavar="NAME", help="finish an interrupted run with its saved model")
    a = ap.parse_args()
    result = resume(a.resume, a.workers) if a.resume else train(a.run_id, a.seed, a.workers)
    print(json.dumps(result, indent=2, default=str))

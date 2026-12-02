"""The PID-copying network can be used in the app only if it passes its test on new seeds."""
import json

import pytest

from machine_learning.training import train_pid_clone as T
from machine_learning.training.checkpoints import CheckpointManager

GOOD = {"episodes": 50, "success_rate": 0.9, "mean_landing_error_m": 5.0}


@pytest.mark.parametrize("change, ok", [({}, True), ({"success_rate": 0.88}, False), ({"mean_landing_error_m": 5.01}, False),
                                        ({"mean_landing_error_m": float("nan")}, False), ({"mean_landing_error_m": None}, False),
                                        ({"episodes": 6}, False)])
def test_pass_rules(change, ok):
    assert T.passes({**GOOD, **change}) is ok


def test_default_training_and_test_flights_are_separate():
    assert len(T.demo_seeds(11)) == T.DEMO_FLIGHTS
    assert not T.demo_seeds(11) & set(range(T.TEST_SEED0, T.TEST_SEED0 + T.TEST_FLIGHTS))


@pytest.mark.parametrize("result, status, usable", [(GOOD, "completed", True), ({**GOOD, "success_rate": 0.5}, "not_passed", False)])
def test_only_a_passing_model_can_be_loaded(tmp_path, monkeypatch, result, status, usable):
    sb3 = pytest.importorskip("stable_baselines3")
    from machine_learning.evaluation import policy_envelope

    class Model:
        def __init__(self, *a, **k): pass
        def save(self, path): path.write_bytes(b"model")
    monkeypatch.setattr(sb3, "PPO", Model)
    monkeypatch.setattr(T, "CheckpointManager", lambda: CheckpointManager(tmp_path))
    monkeypatch.setattr(T, "collect_demonstrations", lambda *a: {"demo_success_rate": 0.95})
    monkeypatch.setattr(T, "behaviour_clone", lambda *a: {"bc_epochs": 40})
    monkeypatch.setattr(T, "evaluate", lambda *a, **k: dict(result))
    monkeypatch.setattr(T, "fly_pid", lambda *a: dict(GOOD))
    monkeypatch.setattr(policy_envelope, "build", lambda path, workers: {"samples": 10})
    out = T.train("touchdown_ppo_clone_test", workers=1)
    saved = json.loads((tmp_path / "touchdown_ppo_clone_test" / "metadata.json").read_text())
    assert out["status"] == saved["status"] == status and saved["reinforcement_learning_steps"] == 0
    assert (CheckpointManager(tmp_path).latest_model_path("touchdown_ppo") is not None) is usable
    with pytest.raises(ValueError, match="already exists"):
        T.train("touchdown_ppo_clone_test")


def test_bad_run_names_are_rejected():
    with pytest.raises(ValueError, match="must start"):
        T.train("../somewhere")


def test_resume_uses_the_saved_model_and_never_repeats_a_saved_test(tmp_path, monkeypatch):
    sb3 = pytest.importorskip("stable_baselines3")
    from machine_learning.evaluation import policy_envelope
    mgr, run = CheckpointManager(tmp_path), "touchdown_ppo_clone_resume"
    monkeypatch.setattr(T, "CheckpointManager", lambda: CheckpointManager(tmp_path))
    rules = {"test_flights": 50, "first_test_seed": 40_000_000, "min_success_rate": 0.9, "max_mean_landing_error_m": 5.0}
    start = {"status": "running", "training": {"bc_epochs": 40}, "pass_rules": rules}
    with pytest.raises(ValueError, match="no saved"):
        T.resume(run)
    mgr.write_meta(run, start)
    (tmp_path / run / "model.zip").write_bytes(b"model")
    tests = []
    monkeypatch.setattr(sb3, "PPO", type("M", (), {"load": staticmethod(lambda path, device: "model")}))
    monkeypatch.setattr(T, "evaluate", lambda *a, **k: tests.append(1) or dict(GOOD))
    monkeypatch.setattr(T, "fly_pid", lambda *a: dict(GOOD))

    def broken(path, workers):
        assert mgr.read_meta(run)["test"] == GOOD           # scores are saved before the guard step
        raise RuntimeError("guard step failed")
    monkeypatch.setattr(policy_envelope, "build", broken)
    with pytest.raises(RuntimeError):
        T.resume(run)
    assert mgr.read_meta(run)["status"] == "failed" and mgr.latest_model_path("touchdown_ppo") is None
    monkeypatch.setattr(policy_envelope, "build", lambda path, workers: {"samples": 10})
    out = T.resume(run)
    assert out["status"] == "completed" and "error" not in out and tests == [1]        # tested only once
    with pytest.raises(ValueError, match="already finished"):
        T.resume(run)
    mgr.write_meta(run, {**start, "pass_rules": {**rules, "min_success_rate": 0.5}})
    with pytest.raises(ValueError, match="rules have changed"):
        T.resume(run)


def test_guard_workers_are_not_forked():
    import inspect

    from machine_learning.evaluation import policy_envelope
    assert 'get_context("spawn")' in inspect.getsource(policy_envelope.build)

"""Training runs show the right status, and can be stopped along with their workers."""
import pytest
from fastapi import HTTPException

from backend.api import routes_touchdown as T
from machine_learning.training.checkpoints import CheckpointManager

RUN = "touchdown_ppo_test"


class Process:
    pid = 4242

    def __init__(self, code=None):
        self.code, self.terminated = code, False

    def poll(self):
        return self.code

    def wait(self, timeout=None):
        self.code = -15

    def terminate(self):
        self.terminated = True


@pytest.fixture
def mgr(tmp_path, monkeypatch):
    m = CheckpointManager(tmp_path)
    m.write_meta(RUN, {"status": "running"})
    monkeypatch.setattr(T, "CheckpointManager", lambda: m)
    monkeypatch.setattr(T, "_training_procs", {})
    return m


def status():
    detail = T.training_run(RUN)["metadata"]["status"]
    assert T._training_runs()[0]["status"] == detail        # the list and the details must agree
    return detail


def test_a_run_from_before_a_restart_is_interrupted(mgr):
    (mgr.root / RUN / "train.log").write_text("")
    assert status() == "interrupted"


def test_a_run_started_outside_the_app_keeps_its_status(mgr):
    assert status() == "running"


def test_a_live_run_is_running_and_a_crashed_one_failed(mgr, monkeypatch):
    (mgr.root / RUN / "train.log").write_text("")
    monkeypatch.setattr(T, "_training_procs", {RUN: Process()})
    assert status() == "running" and T._training_runs()[0]["process_alive"]
    monkeypatch.setattr(T, "_training_procs", {RUN: Process(1)})
    assert status() == "failed"


def test_stop_ends_the_whole_group_and_saves_the_status(mgr, monkeypatch):
    p, sent = Process(), []
    monkeypatch.setattr(T, "_training_procs", {RUN: p})
    monkeypatch.setattr(T.os, "killpg", lambda pid, sig: sent.append((pid, sig)), raising=False)
    assert T.stop_training(RUN)["status"] == "stopped"
    assert (sent == [(4242, T.signal.SIGTERM)]) if T.os.name == "posix" else p.terminated
    assert status() == "stopped" and mgr.latest_model_path("touchdown_ppo") is None
    with pytest.raises(HTTPException) as e:
        T.stop_training(RUN)
    assert e.value.status_code == 409


def test_only_runs_started_in_the_app_can_be_stopped(mgr):
    for run in (RUN, "../somewhere", "missing"):
        with pytest.raises(HTTPException) as e:
            T.stop_training(run)
        assert e.value.status_code == 409


def test_stopping_does_not_hide_a_result_that_just_finished(mgr, monkeypatch):
    monkeypatch.setattr(T, "_training_procs", {RUN: Process()})

    def finished(*a):
        mgr.write_meta(RUN, {"status": "completed"})
        raise ProcessLookupError
    monkeypatch.setattr(T.os, "killpg", finished, raising=False)
    monkeypatch.setattr(Process, "terminate", finished)
    assert T.stop_training(RUN)["status"] == "completed"

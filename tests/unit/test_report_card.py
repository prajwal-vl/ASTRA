"""Report cards: strict pass rules, honest totals, and one safe background run at a time."""
import json

import pytest
from fastapi import HTTPException

from backend.api import routes_report_card as A
from experiments.runners import report_card as R

LANDED = {"outcome": "landed", "abort": False, "isolated": {}}


def test_laser_check_is_only_used_when_there_is_a_laser():
    assert "laser" in R.cases(True) and "laser" not in R.cases(False)
    assert len(R.cases(True)) == 6


@pytest.mark.parametrize("case, row, ok", [
    ("clean", LANDED, True),
    ("clean", {**LANDED, "outcome": "crash"}, False),
    ("clean", {**LANDED, "abort": True}, False),
    ("clean", {**LANDED, "error": "x"}, False),
    ("clean", {**LANDED, "isolated": {"altimeter": 30.0}}, False),
    ("radar", {**LANDED, "isolated": {"altimeter": 24.0}}, True),
    ("radar", LANDED, False),
    ("radar", {**LANDED, "isolated": {"altimeter": 18.0}}, False),                          # before the fault
    ("velo", {**LANDED, "isolated": {"velocimeter": 40.0, "altimeter": 45.0}}, False),      # also blamed a working sensor
    ("late_hazard", {**LANDED, "hazard_on_target": True, "site_changes_after_hazard": 1}, True),
    ("late_hazard", {**LANDED, "hazard_on_target": True, "site_changes_after_hazard": 0}, False),
    ("late_hazard", {**LANDED, "hazard_on_target": False, "site_changes_after_hazard": 1}, False),
])
def test_pass_rules(case, row, ok):
    assert R.passed(case, row) is ok


def test_failed_runs_stay_in_the_totals():
    rows = [{"case": "clean", "passed": True}, {"case": "clean", "passed": False}]
    assert R.groups(rows, ["clean", "radar"]) == [{"case": "clean", "label": "Normal landing", "passed": 1, "runs": 2}]


def test_a_run_error_is_shown_as_a_failure():
    row = R.run_case(("clean", 901, {"lander": {"dry_mass": "not a number"}}))
    assert row["error"] and row["passed"] is False
    json.dumps(row, allow_nan=False)


class FakeProcess:
    pid = 4242

    def __init__(self, *a, **k):
        self.code = None

    def poll(self):
        return self.code

    def wait(self, timeout=None):
        self.code = -15


@pytest.fixture
def api(tmp_path, monkeypatch):
    monkeypatch.setattr(A.settings, "data_dir", tmp_path)
    monkeypatch.setattr(A, "_active", None)
    monkeypatch.setattr(A.subprocess, "Popen", FakeProcess)
    monkeypatch.setattr(A.manager, "get", lambda module: None)
    monkeypatch.setattr(A.os, "killpg", lambda pid, sig: None, raising=False)
    monkeypatch.setattr(FakeProcess, "terminate", lambda self: None, raising=False)
    return tmp_path


def test_start_uses_checked_pid_and_own_sensor_settings_and_one_run_at_a_time(api):
    r = A.start(A.ReportCardIn(preset="vikram", seeds=2))
    job = json.loads((api / "report_cards" / r["id"] / "job.json").read_text())
    assert r["status"] == "starting" and job["seeds"] == 2
    assert job["config"]["controller"] == "pid" and job["config"]["lidar"]["sensor"] == "camera"      # Vikram's own sensor
    assert job["config"]["navigation"] == "bank" and job["config"]["sensors"]["velocity_camera"]
    assert "health_rules" not in job["config"]
    with pytest.raises(HTTPException) as e:
        A.start(A.ReportCardIn(preset="vikram"))
    assert e.value.status_code == 409
    assert A.latest("vikram")["id"] == r["id"] and A.latest("insight") is None
    assert A.stop(r["id"])["status"] == "interrupted"


@pytest.mark.parametrize("preset, code", [("missing", 404), ("pragyan", 422)])
def test_only_known_landers_can_start(api, preset, code):
    with pytest.raises(HTTPException) as e:
        A.start(A.ReportCardIn(preset=preset))
    assert e.value.status_code == code


def test_running_mission_blocks_a_report_card(api, monkeypatch):
    monkeypatch.setattr(A.manager, "get", lambda module: type("S", (), {"status": "running"})() if module == "touchdown" else None)
    with pytest.raises(HTTPException) as e:
        A.start(A.ReportCardIn(preset="vikram"))
    assert e.value.status_code == 409


def test_backend_restart_marks_an_unfinished_card_as_interrupted(api, monkeypatch):
    r = A.start(A.ReportCardIn(preset="vikram"))
    monkeypatch.setattr(A, "_active", None)
    assert A.latest("vikram")["status"] == "interrupted"
    with pytest.raises(HTTPException):
        A.stop("../" + r["id"])


def test_runner_saves_progress_and_fingerprints(tmp_path, monkeypatch):
    class Pool:
        def __enter__(self): return self
        def __exit__(self, *a): return False
        def imap_unordered(self, f, jobs):
            return ({"case": c, "label": R.LABEL[c], "seed": s, "passed": c == "clean"} for c, s, _ in reversed(jobs))
    monkeypatch.setattr(R, "get_context", lambda kind: type("C", (), {"Pool": staticmethod(lambda n: Pool())})())
    job = {"id": "a" * 12, "preset": "vikram", "name": "Vikram", "unchecked": False, "created": 1.0, "seeds": 1,
           "config": {"controller": "pid", "lidar": {"sensor": "lidar"}, "sensors": {"laser_altimeter": True}}}
    (tmp_path / "job.json").write_text(json.dumps(job))
    R.run(tmp_path, workers=1)
    out = json.loads((tmp_path / "status.json").read_text())
    assert out["status"] == "completed" and out["total"] == len(out["rows"]) == 6
    assert [r["case"] for r in out["rows"]] == R.cases(True)
    assert len(out["code_fingerprint"]) == len(out["settings_fingerprint"]) == 64 and "certification" in out["notice"]

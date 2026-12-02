"""Start, stop and read automatic lander tuning, and save accepted settings as a new vehicle. One job runs at a time."""
from __future__ import annotations

import copy
import json
import os
import re
import signal
import subprocess
import sys
import threading
import time
import uuid
from pathlib import Path

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from backend.api import routes_report_card
from backend.core.config import ROOT, settings
from backend.orchestration.session import manager
from simulation import presets as P

router = APIRouter(prefix="/api/tuning", tags=["tuning"])
_lock = threading.Lock()
_active: tuple[str, subprocess.Popen] | None = None
_ID = re.compile(r"[0-9a-f]{12}")
_SETUP = {"controller": "pid"}        # the tuning missions use the vehicle's own hazard sensor


class TuningIn(BaseModel):
    preset: str


class SaveIn(BaseModel):
    id: str = Field(pattern=r"^[a-z0-9_\-]{2,40}$")
    name: str = Field(min_length=1, max_length=80)


def _folder() -> Path:
    p = settings.data_dir / "tuning"
    p.mkdir(parents=True, exist_ok=True)
    return p


def _running_id() -> str | None:
    return _active[0] if _active and _active[1].poll() is None else None


def _read(folder: Path) -> dict | None:
    try:
        out = json.loads((folder / "status.json").read_text())
    except (OSError, ValueError):
        return None
    if out.get("status") in ("starting", "running") and _running_id() != folder.name:
        out["status"] = "interrupted"
    return out


def _checked_config(pid: str) -> tuple[dict, dict]:
    preset = P.get_preset(pid, settings.data_dir)
    if preset is None:
        raise HTTPException(404, f"unknown preset {pid}")
    if preset["module"] != "touchdown":
        raise HTTPException(422, "Automatic tuning is only available for landers.")
    try:
        _, config = P.build_config_dict(pid, _SETUP, settings.data_dir)
        P.check_config("touchdown", config)
        P.check_world(preset, config)
    except (TypeError, ValueError) as e:
        raise HTTPException(422, str(e)) from e
    if {"altimeter", "velocimeter"} & set((config.get("sensors") or {}).get("disabled") or ()):
        raise HTTPException(422, "Automatic tuning needs the radar and velocimeter, because its checks add faults to them.")
    return preset, config


@router.post("")
def start(req: TuningIn):
    global _active
    with _lock:
        if _running_id():
            raise HTTPException(409, "Tuning is already running.")
        if routes_report_card._running_id():
            raise HTTPException(409, "Wait for the report card to finish first.")
        for module in ("touchdown", "rover"):
            s = manager.get(module)
            if s is not None and getattr(s.status, "value", s.status) == "running":
                raise HTTPException(409, f"Finish or pause the {module} mission first. Tuning uses several CPU cores.")
        preset, config = _checked_config(req.preset)
        job_id = uuid.uuid4().hex[:12]
        folder = _folder() / job_id
        folder.mkdir()
        job = {"id": job_id, "preset": req.preset, "name": preset["name"], "unchecked": bool(preset.get("custom")),
               "created": time.time(), "config": config}
        (folder / "job.json").write_text(json.dumps(job))
        (folder / "status.json").write_text(json.dumps({**{k: v for k, v in job.items() if k != "config"}, "status": "starting",
                                                        "done": 0, "total": 0}))
        with (folder / "log.txt").open("w") as log:
            process = subprocess.Popen([sys.executable, "-m", "experiments.runners.tune_lander", str(folder)], cwd=ROOT,
                                       stdout=log, stderr=subprocess.STDOUT, start_new_session=True)
        _active = (job_id, process)
    return _read(folder)


@router.get("/latest")
def latest(preset: str):
    """The newest tuning job for this lander, or null if there isn't one."""
    found = [r for r in (_read(f) for f in _folder().iterdir() if f.is_dir()) if r and r.get("preset") == preset]
    return max(found, key=lambda r: r.get("created", 0.0), default=None)


def _job(job_id: str) -> Path:
    if not _ID.fullmatch(job_id) or not (_folder() / job_id).is_dir():
        raise HTTPException(404, "tuning job not found")
    return _folder() / job_id


@router.post("/{job_id}/stop")
def stop(job_id: str):
    folder = _job(job_id)
    with _lock:
        if _running_id() != job_id:
            raise HTTPException(409, "This tuning job isn't running.")
        process = _active[1]
        if os.name == "posix":
            os.killpg(process.pid, signal.SIGTERM)      # stop the mission workers too
        else:
            process.terminate()
        try:
            process.wait(timeout=10)
        except subprocess.TimeoutExpired as e:
            raise HTTPException(500, "Tuning didn't stop. Try again.") from e
    return _read(folder)


@router.post("/{job_id}/save")
def save(job_id: str, req: SaveIn):
    """Save accepted settings as a new vehicle. The original vehicle never changes."""
    folder = _job(job_id)
    status = _read(folder) or {}
    if status.get("status") != "completed" or not status.get("accepted"):
        raise HTTPException(409, "Only settings that passed every check can be saved.")
    with _lock:
        preset, config = _checked_config(status["preset"])
        if config != json.loads((folder / "job.json").read_text())["config"]:
            raise HTTPException(409, "This vehicle has changed since it was tuned. Tune it again.")
        if P.get_preset(req.id, settings.data_dir) is not None:
            raise HTTPException(409, f'"{req.id}" is already used. Choose another id.')
        new = copy.deepcopy({k: preset[k] for k in ("module", "body", "description", "specs", "sources") if preset.get(k) is not None})
        new.update(id=req.id, name=req.name.strip(),
                   config=P.deep_merge(preset["config"], {**_SETUP, "tuning": status["proposal"]}),
                   assumptions=[f"Flight settings tuned automatically from {preset['name']}. {status['notice']}",
                                *(preset.get("assumptions") or [])])
        try:
            return P.save_custom(new, settings.data_dir)
        except ValueError as e:
            raise HTTPException(422, str(e)) from e

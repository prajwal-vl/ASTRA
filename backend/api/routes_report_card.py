"""Start, stop and read lander report cards. One runs at a time, in its own process."""
from __future__ import annotations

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

from backend.core.config import ROOT, settings
from backend.orchestration.session import manager
from simulation import presets as P

router = APIRouter(prefix="/api/report-card", tags=["report card"])
_lock = threading.Lock()
_active: tuple[str, subprocess.Popen] | None = None
_ID = re.compile(r"[0-9a-f]{12}")


class ReportCardIn(BaseModel):
    preset: str
    seeds: int = Field(1, ge=1, le=3, description="missions per check")


def _folder() -> Path:
    p = settings.data_dir / "report_cards"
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
        out["status"] = "interrupted"         # stopped, failed, or the backend restarted
    return out


@router.post("")
def start(req: ReportCardIn):
    global _active
    with _lock:
        if _running_id():
            raise HTTPException(409, "A report card is already running.")
        from backend.api import routes_tuning
        if routes_tuning._running_id():
            raise HTTPException(409, "Wait for automatic tuning to finish first.")
        for module in ("touchdown", "rover"):
            s = manager.get(module)
            if s is not None and getattr(s.status, "value", s.status) == "running":
                raise HTTPException(409, f"Finish or pause the {module} mission first. A report card uses several CPU cores.")
        preset = P.get_preset(req.preset, settings.data_dir)
        if preset is None:
            raise HTTPException(404, f"unknown preset {req.preset}")
        if preset["module"] != "touchdown":
            raise HTTPException(422, "Report cards are only available for landers.")
        try:
            _, config = P.build_config_dict(req.preset, {"controller": "pid"}, settings.data_dir)
            P.check_config("touchdown", config)
            P.check_world(preset, config)
        except (TypeError, ValueError) as e:
            raise HTTPException(422, str(e)) from e
        job_id = uuid.uuid4().hex[:12]
        folder = _folder() / job_id
        folder.mkdir()
        job = {"id": job_id, "preset": req.preset, "name": preset["name"], "unchecked": bool(preset.get("custom")),
               "created": time.time(), "seeds": req.seeds, "config": config}
        (folder / "job.json").write_text(json.dumps(job))
        status = {k: job[k] for k in ("id", "preset", "name", "unchecked", "created")}
        (folder / "status.json").write_text(json.dumps({**status, "status": "starting", "total": 0, "rows": [], "groups": []}))
        with (folder / "log.txt").open("w") as log:
            process = subprocess.Popen([sys.executable, "-m", "experiments.runners.report_card", str(folder)], cwd=ROOT,
                                       stdout=log, stderr=subprocess.STDOUT, start_new_session=True)
        _active = (job_id, process)
    return _read(folder)


@router.get("/latest")
def latest(preset: str):
    """The newest report card for this lander, or null if there isn't one."""
    found = [r for r in (_read(f) for f in _folder().iterdir() if f.is_dir()) if r and r.get("preset") == preset]
    return max(found, key=lambda r: r.get("created", 0.0), default=None)


@router.post("/{job_id}/stop")
def stop(job_id: str):
    if not _ID.fullmatch(job_id):
        raise HTTPException(404, "report card not found")
    with _lock:
        if _running_id() != job_id:
            raise HTTPException(409, "This report card isn't running.")
        process = _active[1]
        if os.name == "posix":
            os.killpg(process.pid, signal.SIGTERM)      # stop the mission workers too
        else:
            process.terminate()
        try:
            process.wait(timeout=10)
        except subprocess.TimeoutExpired as e:
            raise HTTPException(500, "The report card didn't stop. Try again.") from e
    return _read(_folder() / job_id)

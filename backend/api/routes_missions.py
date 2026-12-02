"""Custom missions: read, check and save. A saved mission is loaded like any other vehicle."""
from __future__ import annotations

import copy
import threading
from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from autonomy.planning.feasibility import preflight
from backend.core.config import settings
from simulation import custom_mission as M
from simulation import presets as P
from simulation.touchdown.mission import TouchdownConfig, TouchdownMission

router = APIRouter(prefix="/api/missions", tags=["missions"])
_lock = threading.Lock()
MIN_START_AGL = 20.0


class MissionIn(BaseModel):
    mission: Any


def _check(doc) -> tuple[dict, dict | None]:
    r = M.check(doc)
    preset = r.pop("preset")
    r["preflight"], r["start_agl_m"] = None, None

    def problem(path: str, message: str) -> None:
        r["problems"].append({"path": path, "message": message, "missing": False})

    if preset:
        r["preflight"] = preflight(TouchdownConfig.from_dict(copy.deepcopy(preset["config"])))
        try:                                       # the ground depends on the seed, so build the mission to check the start
            agl = TouchdownMission(TouchdownConfig.from_dict(copy.deepcopy(preset["config"])))._agl_true()
        except Exception as e:  # noqa: BLE001 - show any setup error in the form
            problem("mission", f"this mission can't be set up: {e}")
        else:
            r["start_agl_m"] = round(agl, 1)
            if agl < MIN_START_AGL:
                problem("landing.start_position", f"with this seed, the start is {agl:.0f} m above the ground. It must be at least "
                        f"{MIN_START_AGL:.0f} m")
        if P.get_preset(preset["id"], settings.data_dir) is not None:
            problem("id", f'"{preset["id"]}" is already used. Choose another id')
    r["ready"] = preset is not None and not r["problems"]
    return r, preset if r["ready"] else None


@router.get("/options")
def options():
    """Every field with its unit and limits, plus planet values, sensors and landers to start from."""
    starts = [{"id": p["id"], "name": p["name"], "custom": bool(p.get("custom")), "mission": bool(p.get("mission"))}
              for p in P.list_presets(settings.data_dir) if p["module"] == "touchdown"]
    return {**M.options(), "blank": M.blank(), "starts": starts}


@router.get("/from/{pid}")
def from_preset(pid: str):
    """A mission that starts from this lander. A saved custom mission is returned exactly as it was saved."""
    p = P.get_preset(pid, settings.data_dir)
    if p is None:
        raise HTTPException(404, f"unknown vehicle {pid}")
    try:
        return M.from_preset(p)
    except (TypeError, ValueError) as e:
        raise HTTPException(422, str(e)) from e


@router.post("/read")
def read(req: MissionIn):
    """Read a mission, a lander file or a list of lander values. Missing values stay missing."""
    try:
        return M.read(req.mission)
    except ValueError as e:
        raise HTTPException(422, str(e)) from e


@router.post("/check")
def check(req: MissionIn):
    return _check(req.mission)[0]


@router.post("")
def save(req: MissionIn):
    """Check a mission again and save it as a new vehicle. This never replaces an existing vehicle."""
    with _lock:
        r, preset = _check(req.mission)
        if preset is None:
            raise HTTPException(422, "; ".join(f"{p['path']}: {p['message']}" for p in r["problems"][:5]))
        saved = P.save_custom(preset, settings.data_dir)
    return {"id": saved["id"], "name": saved["name"], "verdict": r["preflight"]["verdict"]}
